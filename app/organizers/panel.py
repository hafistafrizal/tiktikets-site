"""Panel penyelenggara. Semua query dibatasi ke event milik request.organizer."""
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render

from bookings import services as booking_services
from events.models import Event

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
