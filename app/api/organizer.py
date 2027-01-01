from datetime import datetime

from ninja import Router, Schema
from ninja.errors import HttpError
from ninja.pagination import PageNumberPagination, paginate
from ninja.security import django_auth

from bookings.models import Booking
from events.models import Event
from events.reports import event_sales, totals
from organizers.roles import get_organizer

router = Router(tags=["Penyelenggara"], auth=django_auth)


class OrganizerEventOut(Schema):
    id: int
    title: str
    event_date: datetime
    capacity: int
    quota: int
    status: str
    is_active: bool


class OrganizerBookingOut(Schema):
    booking_code: str
    status: str
    quantity: int
    total_price: int
    buyer_name: str
    buyer_email: str
    event_id: int


class ReportOut(Schema):
    events: int
    paid_tickets: int
    paid_revenue: int
    pending_tickets: int


def _organizer(request):
    organizer = get_organizer(request.user)
    if organizer is None:
        raise HttpError(403, "Hanya untuk penyelenggara yang disetujui.")
    return organizer


@router.get("/events", response=list[OrganizerEventOut], summary="Event saya")
@paginate(PageNumberPagination, page_size=20)
def events(request):
    return Event.objects.filter(organizer=_organizer(request)).order_by("-event_date", "-pk")


@router.get("/bookings", response=list[OrganizerBookingOut], summary="Pesanan pada event saya")
@paginate(PageNumberPagination, page_size=20)
def bookings(request):
    return Booking.objects.filter(event__organizer=_organizer(request)).order_by("-created_at", "-pk")


@router.get("/report", response=ReportOut, summary="Ringkasan penjualan")
def report(request):
    return totals(list(event_sales().filter(organizer=_organizer(request))))