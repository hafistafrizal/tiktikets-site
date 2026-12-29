from datetime import datetime
from typing import Literal

from django.utils import timezone
from ninja import Schema


class CategoryOut(Schema):
    id: int
    name: str
    slug: str


class EventListOut(Schema):
    id: int
    title: str
    slug: str
    category: CategoryOut
    location: str
    event_date: datetime
    price: int
    capacity: int
    quota: int
    poster: str
    status: Literal["published", "cancelled"]
    sales_state: Literal[
        "open", "sold_out", "not_started", "closed", "started", "cancelled", "hidden"
    ]
    sale_start: datetime | None = None
    sale_end: datetime | None = None
    is_sold_out: bool
    is_past: bool

    @staticmethod
    def resolve_price(obj):
        return int(obj.price)  # Rupiah tanpa desimal, dikirim sebagai angka

    @staticmethod
    def resolve_poster(obj, context):
        src = obj.poster_src
        if src.startswith("/"):  # file upload: jadikan alamat lengkap
            return context["request"].build_absolute_uri(src)
        return src

    @staticmethod
    def resolve_sales_state(obj):
        return obj.sales_state()

    @staticmethod
    def resolve_is_sold_out(obj):
        return obj.quota == 0

    @staticmethod
    def resolve_is_past(obj):
        return obj.event_date <= timezone.now()


class EventDetailOut(EventListOut):
    description: str
    cancelled_at: datetime | None = None
    cancel_reason: str = ""


class DetailOut(Schema):
    detail: str


class FieldErrorsOut(Schema):
    errors: dict[str, list[str]]


class CsrfOut(Schema):
    csrf_token: str


class UserOut(Schema):
    id: int
    username: str
    email: str
    is_staff: bool


class MeOut(Schema):
    is_authenticated: bool
    user: UserOut | None = None


class LoginIn(Schema):
    username: str
    password: str


class RegisterIn(Schema):
    username: str
    email: str
    password1: str
    password2: str
