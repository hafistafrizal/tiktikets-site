from datetime import datetime
from typing import Literal

from django.conf import settings
from django.http import Http404
from django.shortcuts import get_object_or_404
from ninja import Router, Schema
from ninja.pagination import PageNumberPagination, paginate
from ninja.security import django_auth

from wallet import services
from wallet.models import Payment, WalletTransaction

from .auth import CSRF_HEADER
from .schemas import DetailOut


class BalanceOut(Schema):
    balance: int


class TransactionOut(Schema):
    id: int
    type: str
    amount: int
    balance_after: int
    booking_id: int | None = None
    description: str
    created_at: datetime


class TopupIn(Schema):
    amount: int
    method: Literal["qris", "va", "ewallet"]


class SimulateIn(Schema):
    success: bool


class PaymentOut(Schema):
    reference: str
    purpose: str
    method: str
    amount: int
    status: str
    booking_id: int | None = None
    expires_at: datetime
    paid_at: datetime | None = None
    credited_to_wallet: bool

    @staticmethod
    def resolve_credited_to_wallet(obj):
        key = f"payment-{obj.reference}"
        return WalletTransaction.objects.filter(idempotency_key=key).exists()


wallet_router = Router(tags=["Saldo"], auth=django_auth)
payments_router = Router(tags=["Pembayaran"], auth=django_auth)


def _require_simulation():
    if not settings.PAYMENT_SIMULATION:
        raise Http404


@wallet_router.get("", response=BalanceOut, summary="Saldo saya")
def balance(request):
    return services.get_wallet(request.user)


@wallet_router.get("/transactions", response=list[TransactionOut], summary="Riwayat saldo")
@paginate(PageNumberPagination, page_size=10)
def transactions(request):
    return services.get_wallet(request.user).transactions.all()


@wallet_router.post(
    "/topup", response={201: PaymentOut, 400: DetailOut, 404: DetailOut},
    summary="Buat tagihan isi saldo (simulasi)",
)
def topup(request, payload: TopupIn, csrf_header: str | None = CSRF_HEADER):
    _require_simulation()
    try:
        return 201, services.create_topup(request.user, payload.amount, payload.method)
    except services.WalletError as e:
        return 400, {"detail": str(e)}


@payments_router.get(
    "/{reference}", response={200: PaymentOut, 404: DetailOut}, summary="Status tagihan"
)
def payment_detail(request, reference: str):
    return get_object_or_404(Payment, reference=reference, user=request.user)


@payments_router.post(
    "/{reference}/simulate", response={200: PaymentOut, 400: DetailOut, 404: DetailOut},
    summary="Simulasikan hasil pembayaran",
)
def simulate(request, reference: str, payload: SimulateIn, csrf_header: str | None = CSRF_HEADER):
    _require_simulation()
    get_object_or_404(Payment, reference=reference, user=request.user)
    try:
        return 200, services.confirm_payment(reference, payload.success)
    except services.WalletError as e:
        return 400, {"detail": str(e)}
