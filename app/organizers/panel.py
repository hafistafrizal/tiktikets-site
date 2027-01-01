"""Panel penyelenggara. Semua query dibatasi ke event milik request.organizer."""
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.http import HttpResponse

from bookings.models import Booking
from bookings import services as booking_services
from events.models import Event
from events.reports import event_sales, totals, write_csv

from .forms import OrganizerEventForm
from .roles import organizer_required


def _own_events(request):
    return Event.objects.filter(organizer=request.organizer)


@organizer_required
def event_list(request):
    return render(request, "organizers/event_list.html", {
        "events": _own_events(request).order_by("-event_date"),
        "organizer": request.organizer,
    })


@organizer_required
def event_create(request):
    form = OrganizerEventForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        event = form.save(commit=False)
        event.organizer = request.organizer
        event.save()
        messages.success(request, "Event ditambahkan.")
        return redirect("organizers:event_list")
    return render(request, "organizers/event_form.html", {"form": form})


@organizer_required
def event_edit(request, pk):
    with transaction.atomic():
        # Kunci baris supaya sisa kuota tidak tertimpa data lama.
        events = _own_events(request)
        if request.method == "POST":
            events = events.select_for_update()
        event = get_object_or_404(events, pk=pk)
        if event.status == Event.Status.CANCELLED:
            messages.error(request, "Event yang dibatalkan tidak bisa diubah.")
            return redirect("organizers:event_list")
        form = OrganizerEventForm(request.POST or None, request.FILES or None, instance=event)
        if request.method == "POST" and form.is_valid():
            form.save()
            messages.success(request, "Event diperbarui.")
            return redirect("organizers:event_list")
    return render(request, "organizers/event_form.html", {"form": form, "event": event})


@organizer_required
def event_cancel(request, pk):
    event = get_object_or_404(_own_events(request), pk=pk)
    if event.status == Event.Status.CANCELLED:
        return redirect("organizers:event_list")
    active = event.bookings.filter(status__in=["pending", "paid"]).count()
    if request.method == "POST":
        reason = request.POST.get("reason", "").strip()
        if not reason:
            messages.error(request, "Alasan wajib diisi.")
        else:
            try:
                count = booking_services.cancel_event(event.pk, reason)
            except booking_services.BookingError as e:
                messages.error(request, str(e))
            else:
                messages.success(request, f"Event dibatalkan. {count} pesanan ikut dibatalkan.")
            return redirect("organizers:event_list")
    return render(request, "organizers/event_cancel.html", {"event": event, "active": active})

def _own_bookings(request):
    return Booking.objects.filter(event__organizer=request.organizer).select_related("event")


@organizer_required
def order_list(request):
    bookings = _own_bookings(request).order_by("-created_at", "-pk")
    status = request.GET.get("status", "")
    if status in Booking.Status.values:
        bookings = bookings.filter(status=status)
    return render(request, "organizers/orders.html", {
        "bookings": bookings[:100], "statuses": Booking.Status.choices, "status": status,
    })


def _own_sales(request):
    return event_sales().filter(organizer=request.organizer)


@organizer_required
def report(request):
    rows = list(_own_sales(request))
    return render(request, "organizers/report.html", {"rows": rows, "totals": totals(rows)})


@organizer_required
def report_csv(request):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="laporan-event-saya.csv"'
    write_csv(response, _own_sales(request))
    return response


@organizer_required
def verify(request):
    code = request.GET.get("code", "").strip().upper()
    # Kode milik event lain dianggap tidak ditemukan.
    booking = _own_bookings(request).filter(booking_code=code).first() if code else None
    return render(request, "organizers/verify.html", {"code": code, "booking": booking})