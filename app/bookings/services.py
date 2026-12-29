import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from events.models import Event

from .models import Booking
from .notifications import notify_after_commit

MAX_PER_BOOKING = 5

ALLOWED_TRANSITIONS = {
    Booking.Status.PENDING: {Booking.Status.PAID, Booking.Status.CANCELLED},
    Booking.Status.PAID: {Booking.Status.CANCELLED},
}


class BookingError(Exception):
    """Kesalahan aturan bisnis. Pesannya aman ditampilkan ke pengguna."""


@transaction.atomic
def create_booking(user, event_id, quantity):
    if not 1 <= quantity <= MAX_PER_BOOKING:
        raise BookingError(f"Jumlah tiket harus antara 1 dan {MAX_PER_BOOKING}.")

    # Kunci baris event: pembeli lain, dan pembatalan event, menunggu sampai transaksi ini selesai.
    event = get_object_or_404(
        Event.objects.select_for_update(), pk=event_id, is_active=True
    )

    state = event.sales_state()
    if state != "open":
        raise BookingError(Event.SALES_MESSAGES[state])
    if event.quota < quantity:
        raise BookingError("Maaf, sisa kuota tidak mencukupi.")

    event.quota -= quantity
    event.save(update_fields=["quota", "updated_at"])

    booking = Booking.objects.create(
        user=user,
        event=event,
        quantity=quantity,
        unit_price=event.price,
        total_price=event.price * quantity,
        booking_code=f"TKT-{uuid.uuid4().hex[:10].upper()}",
        status=Booking.Status.PENDING,
        expires_at=timezone.now() + timedelta(minutes=settings.BOOKING_EXPIRY_MINUTES),
    )
    notify_after_commit(booking, "created")
    return booking


def _apply_status(booking, new_status, notify_kind=None):
    """Wajib dipanggil di dalam transaksi, dengan booking yang sudah dikunci."""
    if new_status not in ALLOWED_TRANSITIONS.get(booking.status, set()):
        raise BookingError("Perubahan status tidak diizinkan.")

    if new_status == Booking.Status.PAID:
        if booking.is_expired:
            raise BookingError("Booking sudah kedaluwarsa.")
        booking.paid_at = timezone.now()

    if new_status == Booking.Status.CANCELLED:
        event = Event.objects.select_for_update().get(pk=booking.event_id)
        event.quota += booking.quantity
        event.save(update_fields=["quota", "updated_at"])
        booking.cancelled_at = timezone.now()

    booking.status = new_status
    booking.save()
    kind = notify_kind or ("paid" if new_status == Booking.Status.PAID else "cancelled")
    notify_after_commit(booking, kind)
    return booking


@transaction.atomic
def change_status(booking_id, new_status):
    try:
        booking = Booking.objects.select_for_update().get(pk=booking_id)
    except Booking.DoesNotExist:
        raise BookingError("Booking tidak ditemukan.")
    return _apply_status(booking, new_status)


@transaction.atomic
def cancel_own_booking(booking_id, user):
    booking = (
        Booking.objects.select_for_update().filter(pk=booking_id, user=user).first()
    )
    if booking is None:
        raise BookingError("Booking tidak ditemukan.")
    if booking.status != Booking.Status.PENDING:
        raise BookingError(
            "Hanya pesanan yang menunggu pembayaran yang bisa dibatalkan."
        )
    return _apply_status(booking, Booking.Status.CANCELLED)


@transaction.atomic
def expire_booking(booking_id):
    booking = Booking.objects.select_for_update().filter(pk=booking_id).first()
    if booking is None or not booking.is_expired:
        return False
    _apply_status(booking, Booking.Status.CANCELLED)
    return True


@transaction.atomic
def cancel_event(event_id, reason=""):
    """Membatalkan event beserta semua pesanannya yang masih berlaku.

    Mengembalikan jumlah pesanan yang ikut dibatalkan. Pesanan lunas tetap
    mencatat `paid_at`, sebagai tanda bahwa dananya perlu dikembalikan.
    """
    event = get_object_or_404(Event.objects.select_for_update(), pk=event_id)
    if event.status == Event.Status.CANCELLED:
        raise BookingError("Event ini sudah dibatalkan.")

    event.status = Event.Status.CANCELLED
    event.cancelled_at = timezone.now()
    event.cancel_reason = (reason or "").strip()[:200]
    event.save(update_fields=["status", "cancelled_at", "cancel_reason", "updated_at"])

    active = Booking.objects.select_for_update().filter(
        event_id=event.pk,
        status__in=[Booking.Status.PENDING, Booking.Status.PAID],
    ).order_by("pk")
    count = 0
    for booking in active:
        _apply_status(booking, Booking.Status.CANCELLED, notify_kind="event_cancelled")
        count += 1
    return count
