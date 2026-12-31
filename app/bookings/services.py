import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from wallet.models import Payment
from wallet import services as wallet_services
from events.models import Event

from .models import REFUND_DEADLINE_DAYS, Booking
from .notifications import notify_after_commit

MAX_PER_BOOKING = 5

ALLOWED_TRANSITIONS = {
    Booking.Status.PENDING: {Booking.Status.PAID, Booking.Status.CANCELLED},
    Booking.Status.PAID: {Booking.Status.CANCELLED},
}


class BookingError(Exception):
    """Kesalahan aturan bisnis. Pesannya aman ditampilkan ke pengguna."""


@transaction.atomic
def create_booking(user, event_id, quantity, buyer_name="", buyer_email=""):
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
        buyer_name=(buyer_name.strip() or user.get_full_name() or user.get_username())[:100],
        buyer_email=buyer_email.strip() or user.email,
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
        # Semua jalur pembatalan (pembeli, admin, event batal) lewat sini.
        if booking.status == Booking.Status.PAID and booking.total_price:
            wallet_services.refund(booking, int(booking.total_price), f"refund-{booking.pk}")
        event = Event.objects.select_for_update().get(pk=booking.event_id)
        event.quota += booking.quantity
        event.save(update_fields=["quota", "updated_at"])
        booking.cancelled_at = timezone.now()

    booking.status = new_status
    booking.save()
    kind = notify_kind or ("paid" if new_status == Booking.Status.PAID else "cancelled")
    notify_after_commit(booking, kind)
    return booking


def _lock_booking(**filters):
    """Kunci event dulu, baru pesanan. Urutan yang sama dengan cancel_event, agar tidak deadlock."""
    event_id = Booking.objects.filter(**filters).values_list("event_id", flat=True).first()
    if event_id is None:
        return None
    Event.objects.select_for_update().get(pk=event_id)
    return Booking.objects.select_for_update().filter(**filters).first()


@transaction.atomic
def change_status(booking_id, new_status):
    booking = _lock_booking(pk=booking_id)
    if booking is None:
        raise BookingError("Booking tidak ditemukan.")
    return _apply_status(booking, new_status)


@transaction.atomic
def cancel_own_booking(booking_id, user):
    booking = _lock_booking(pk=booking_id, user=user)
    if booking is None:
        raise BookingError("Booking tidak ditemukan.")
    if not booking.can_cancel:
        raise BookingError(
            f"Pesanan ini tidak bisa dibatalkan. Batasnya {REFUND_DEADLINE_DAYS} hari sebelum event."
        )
    return _apply_status(booking, Booking.Status.CANCELLED)


@transaction.atomic
def expire_booking(booking_id):
    booking = _lock_booking(pk=booking_id)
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

@transaction.atomic
def pay_with_wallet(booking_id, user):
    """Potong saldo dan lunasi pesanan dalam satu transaksi. Aman jika diklik dua kali."""
    booking = (
        Booking.objects.select_for_update().filter(pk=booking_id, user=user).first()
    )
    if booking is None:
        raise BookingError("Booking tidak ditemukan.")
    if booking.status == Booking.Status.PAID:
        return booking
    if booking.status != Booking.Status.PENDING or booking.is_expired:
        raise BookingError("Pesanan ini sudah tidak bisa dibayar.")

    amount = int(booking.total_price)
    if amount:  # tiket gratis tidak memotong saldo
        try:
            wallet_services.pay(user, booking, amount, f"booking-{booking.pk}")
        except wallet_services.WalletError as e:
            raise BookingError(str(e))
        Payment.objects.create(
            user=user,
            booking=booking,
            purpose=Payment.Purpose.BOOKING,
            method=Payment.Method.WALLET,
            amount=amount,
            status=Payment.Status.SUCCESS,
            reference=f"PAY-{uuid.uuid4().hex[:12].upper()}",
            expires_at=booking.expires_at or timezone.now(),
            paid_at=timezone.now(),
        )
    return _apply_status(booking, Booking.Status.PAID)

@transaction.atomic
def start_payment(booking_id, user, method):
    """Buat tagihan QRIS, bank, atau E-Wallet untuk pesanan yang menunggu."""
    booking = (
        Booking.objects.select_for_update().filter(pk=booking_id, user=user).first()
    )
    if booking is None:
        raise BookingError("Booking tidak ditemukan.")
    if booking.status != Booking.Status.PENDING or booking.is_expired:
        raise BookingError("Pesanan ini sudah tidak bisa dibayar.")
    if method not in Payment.EXTERNAL_METHODS or not booking.total_price:
        raise BookingError("Metode pembayaran tidak bisa dipakai.")

    # Klik ulang memakai tagihan yang sama, bukan membuat tagihan baru.
    existing = booking.payments.filter(
        status=Payment.Status.PENDING, method=method
    ).first()
    if existing:
        return existing
    return Payment.objects.create(
        user=user,
        booking=booking,
        purpose=Payment.Purpose.BOOKING,
        method=method,
        amount=int(booking.total_price),
        reference=wallet_services.new_reference(),
        expires_at=booking.expires_at,
    )


def settle_booking_payment(payment):
    """Dipanggil confirm_payment, di dalam transaksinya, saat pembayaran berhasil."""
    booking = Booking.objects.select_for_update().get(pk=payment.booking_id)
    if booking.status == Booking.Status.PENDING and not booking.is_expired:
        _apply_status(booking, Booking.Status.PAID)
    else:
        wallet_services.deposit(
            booking.user, booking, payment.amount, f"payment-{payment.reference}"
        )