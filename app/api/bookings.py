from typing import Literal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.shortcuts import get_object_or_404
from ninja import Router
from ninja.pagination import PageNumberPagination, paginate
from ninja.security import django_auth

from bookings import services
from bookings.models import Booking

from .auth import CSRF_HEADER
from .booking_schemas import BookingIn, BookingOut, PayIn, PayOut
from .schemas import DetailOut

# auth=django_auth: semua endpoint butuh sesi login, dan CSRF diperiksa pada POST.
router = Router(tags=["Pesanan"], auth=django_auth)


def _own_bookings(request):
    """Selalu dibatasi ke pemilik, bahkan untuk staf."""
    return Booking.objects.filter(user=request.user).select_related("event")


@router.post(
    "",
    response={201: BookingOut, 400: DetailOut, 404: DetailOut},
    summary="Buat pesanan",
)
def create_booking(request, payload: BookingIn, csrf_header: str | None = CSRF_HEADER):
    """Aturan kuota, batas jumlah, dan batas waktu bayar sama persis dengan situs (`services.py`)."""
    email = payload.buyer_email.strip()
    if email:
        try:
            validate_email(email)
        except ValidationError:
            return 400, {"detail": "Email tidak valid."}
    try:
        booking = services.create_booking(
            request.user, payload.event_id, payload.quantity, payload.buyer_name, email
        )
    except services.BookingError as e:
        return 400, {"detail": str(e)}
    return 201, booking


@router.get("", response=list[BookingOut], summary="Daftar pesanan saya")
@paginate(PageNumberPagination, page_size=10)
def list_bookings(request, status: Literal["pending", "paid", "cancelled"] | None = None):
    """Pesanan milik pengguna yang sedang masuk, terbaru lebih dulu."""
    bookings = _own_bookings(request).order_by("-created_at", "-pk")
    if status:
        bookings = bookings.filter(status=status)
    return bookings


@router.get(
    "/{booking_id}",
    response={200: BookingOut, 404: DetailOut},
    summary="Detail pesanan saya",
)
def booking_detail(request, booking_id: int):
    return get_object_or_404(_own_bookings(request), pk=booking_id)


@router.post(
    "/{booking_id}/cancel",
    response={200: BookingOut, 400: DetailOut, 404: DetailOut},
    summary="Batalkan pesanan",
)
def cancel_booking(request, booking_id: int, csrf_header: str | None = CSRF_HEADER):
    """Hanya pesanan yang masih menunggu pembayaran. Kuota dikembalikan tepat satu kali."""
    booking = get_object_or_404(_own_bookings(request), pk=booking_id)
    try:
        services.cancel_own_booking(booking.pk, request.user)
    except services.BookingError as e:
        return 400, {"detail": str(e)}
    return 200, get_object_or_404(_own_bookings(request), pk=booking_id)


@router.post(
    "/{booking_id}/pay",
    response={200: PayOut, 400: DetailOut, 404: DetailOut},
    summary="Bayar pesanan",
)
def pay_booking(request, booking_id: int, payload: PayIn, csrf_header: str | None = CSRF_HEADER):
    """`wallet` langsung lunas. Metode lain membuat tagihan yang diselesaikan di /api/payments."""
    get_object_or_404(_own_bookings(request), pk=booking_id)
    reference = None
    try:
        if payload.method == "wallet":
            services.pay_with_wallet(booking_id, request.user)
        elif settings.PAYMENT_SIMULATION:
            reference = services.start_payment(booking_id, request.user, payload.method).reference
        else:
            return 400, {"detail": "Metode pembayaran belum tersedia."}
    except services.BookingError as e:
        return 400, {"detail": str(e)}
    booking = get_object_or_404(_own_bookings(request), pk=booking_id)
    return 200, {"booking": booking, "payment_reference": reference}