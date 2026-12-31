from datetime import datetime
from typing import Literal

from ninja import Schema


class BookingIn(Schema):
    event_id: int
    quantity: int
    buyer_name: str = ""
    buyer_email: str = ""


class PayIn(Schema):
    method: Literal["wallet", "qris", "va", "ewallet"] = "wallet"


class BookingEventOut(Schema):
    id: int
    title: str
    location: str
    event_date: datetime


class BookingOut(Schema):
    id: int
    booking_code: str
    status: Literal["pending", "paid", "cancelled"]
    status_label: str
    is_expired: bool
    quantity: int
    unit_price: int
    total_price: int
    created_at: datetime
    expires_at: datetime | None = None
    paid_at: datetime | None = None
    cancelled_at: datetime | None = None
    buyer_name: str
    buyer_email: str
    event: BookingEventOut

    @staticmethod
    def resolve_status_label(obj):
        return obj.get_status_display()

    @staticmethod
    def resolve_unit_price(obj):
        return int(obj.unit_price)

    @staticmethod
    def resolve_total_price(obj):
        return int(obj.total_price)


class PayOut(Schema):
    booking: BookingOut
    payment_reference: str | None = None  # terisi untuk QRIS, bank, dan E-Wallet