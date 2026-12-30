from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.http import HttpResponse
from django.urls import reverse
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.conf import settings

from wallet.models import Payment
from wallet.services import get_wallet

from events.models import Event

from .qr import make_qr_svg
from . import services
from .models import Booking


@login_required
def checkout(request, event_id):
    event = get_object_or_404(Event, pk=event_id, is_active=True)
    external = Payment.EXTERNAL_METHODS if settings.PAYMENT_SIMULATION else []

    if request.method == "POST":
        name = request.POST.get("buyer_name", "").strip()
        email = request.POST.get("buyer_email", "").strip()
        method = request.POST.get("method", "")
        try:
            quantity = int(request.POST.get("quantity", ""))
            if not name or method not in ("wallet", "later", *external):
                raise ValueError
            validate_email(email)
        except (ValueError, ValidationError):
            messages.error(request, "Lengkapi nama, email, jumlah, dan cara bayar.")
            return redirect("bookings:checkout", event_id=event_id)

        try:
            booking = services.create_booking(request.user, event_id, quantity, name, email)
        except services.BookingError as e:
            messages.error(request, str(e))
            return redirect("bookings:checkout", event_id=event_id)

        if method == "later":
            messages.success(request, f"Pesanan {booking.booking_code} dibuat. Segera bayar.")
            return redirect("bookings:my_tickets")
        # Tiket gratis tidak perlu tagihan.
        return _pay(request, booking.pk, method if booking.total_price else "wallet")

    state = event.sales_state()
    if state != "open":
        messages.error(request, Event.SALES_MESSAGES[state])
        return redirect("events:detail", pk=event_id)

    return render(request, "bookings/checkout.html", {
        "event": event,
        "quantities": range(1, min(services.MAX_PER_BOOKING, event.quota) + 1),
        "balance": get_wallet(request.user).balance,
        "buyer_name": request.user.get_full_name() or request.user.username,
        "methods": [(m.value, m.label) for m in external],
    })


def _pay(request, booking_id, method):
    """Pesanan tetap tersimpan bila pembayaran gagal, supaya bisa dibayar lagi."""
    try:
        if method == "wallet":
            services.pay_with_wallet(booking_id, request.user)
        elif settings.PAYMENT_SIMULATION:
            payment = services.start_payment(booking_id, request.user, method)
            return redirect("wallet:simulate", reference=payment.reference)
        else:
            raise services.BookingError("Metode pembayaran belum tersedia.")
    except services.BookingError as e:
        messages.error(request, f"{e} Cek pesanan di Tiket Saya.")
        return redirect("wallet:home" if method == "wallet" else "bookings:my_tickets")
    messages.success(request, "Pembayaran berhasil. Tiket Anda sudah berlaku.")
    return redirect("bookings:my_tickets")


@login_required
@require_POST
def pay(request, pk):
    return _pay(request, pk, request.POST.get("method", "wallet"))


@login_required
def my_tickets(request):
    bookings = Booking.objects.filter(user=request.user).select_related(
        "event", "event__category"
    )
    has_pending = any(b.status == Booking.Status.PENDING for b in bookings)
    return render(
        request,
        "bookings/my_tickets.html",
        {"bookings": bookings, "has_pending": has_pending},
    )


@login_required
@require_POST
def cancel(request, pk):
    try:
        services.cancel_own_booking(pk, request.user)
        messages.success(request, "Pesanan dibatalkan.")
    except services.BookingError as e:
        messages.error(request, str(e))
    return redirect("bookings:my_tickets")

@login_required
def ticket_detail(request, pk):
    # Hanya pemilik. Booking milik orang lain menghasilkan 404.
    booking = get_object_or_404(
        Booking.objects.select_related("event", "event__category", "user"),
        pk=pk,
        user=request.user,
    )
    return render(request, "bookings/ticket_detail.html", {"booking": booking})

@login_required
def ticket_qr(request, pk):
    # Hanya pemilik, dan hanya untuk tiket yang sudah lunas.
    booking = get_object_or_404(
        Booking, pk=pk, user=request.user, status=Booking.Status.PAID
    )
    url = request.build_absolute_uri(
        reverse("panel:verify_code", args=[booking.booking_code])
    )
    response = HttpResponse(make_qr_svg(url), content_type="image/svg+xml")
    response["Cache-Control"] = "private, no-store"
    return response