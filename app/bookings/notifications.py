import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from events.templatetags.formats import rupiah

from .models import Booking

logger = logging.getLogger(__name__)


def _when(value):
    return date_format(timezone.localtime(value), "j F Y, H:i") + " WIB"


def _build(booking, kind):
    event = booking.event
    name = booking.user.get_full_name() or booking.user.username
    ticket_url = settings.SITE_URL + reverse("bookings:ticket_detail", args=[booking.pk])

    summary = (
        f"Event  : {event.title}\n"
        f"Jadwal : {_when(event.event_date)}\n"
        f"Lokasi : {event.location}\n"
        f"Jumlah : {booking.quantity} tiket\n"
        f"Total  : {rupiah(booking.total_price)}\n"
        f"Kode   : {booking.booking_code}\n"
    )

    if kind == "created":
        subject = f"Pesanan {booking.booking_code} menunggu pembayaran"
        intro = "Pesanan Anda sudah kami terima."
        action = (
            f"Selesaikan pembayaran sebelum {_when(booking.expires_at)}. "
            "Jika lewat, pesanan dibatalkan otomatis.\n"
            f"Instruksi pembayaran dan status pesanan: {ticket_url}"
        )
    elif kind == "paid":
        subject = f"Pembayaran {booking.booking_code} dikonfirmasi"
        intro = "Pembayaran Anda sudah dikonfirmasi dan tiket Anda berlaku."
        action = f"Tunjukkan kode atau QR pada halaman tiket saat masuk: {ticket_url}"
    elif kind == "event_cancelled":
        subject = f"Event dibatalkan, pesanan {booking.booking_code}"
        intro = "Mohon maaf, event berikut dibatalkan oleh penyelenggara."
        action = ""
        if event.cancel_reason:
            action += f"Alasan: {event.cancel_reason}\n"
        action += "Pesanan Anda otomatis dibatalkan."
        if booking.paid_at:
            if booking.total_price:
                action += (
                    f" Karena sudah dibayar, pengembalian dana penuh sebesar "
                    f"{rupiah(booking.total_price)} sudah masuk ke saldo Anda."
                )
        else:
            action += " Anda tidak perlu melakukan pembayaran."
    else:
        subject = f"Pesanan {booking.booking_code} dibatalkan"
        intro = "Pesanan berikut sudah dibatalkan."
        action = "Tiket ini tidak lagi berlaku."
        if booking.paid_at and booking.total_price:
            action += (
                f" Karena sudah dibayar, pengembalian dana {rupiah(booking.total_price)} "
                "sudah masuk ke saldo Anda."
            )

    body = f"Halo {name},\n\n{intro}\n\n{summary}\n{action}\n\nSalam,\nTiketKu\n"
    return f"[TiketKu] {subject}", body


def send_booking_email(booking_id, kind):
    """Kegagalan kirim email hanya dicatat di log dan tidak membatalkan pesanan."""
    try:
        booking = Booking.objects.select_related("event", "user").get(pk=booking_id)
        recipient = booking.buyer_email or booking.user.email
        if not recipient:
            return
        subject, body = _build(booking, kind)
        send_mail(subject, body, None, [recipient])
    except Exception:
        logger.exception("Gagal mengirim email '%s' untuk booking %s", kind, booking_id)


def notify_after_commit(booking, kind):
    """Email dikirim setelah transaksi database selesai, bukan di dalamnya.

    Dengan begitu: (1) tidak ada email untuk transaksi yang dibatalkan, dan
    (2) pengiriman email yang lambat tidak menahan kunci baris event.
    """
    pk = booking.pk
    transaction.on_commit(lambda: send_booking_email(pk, kind))
