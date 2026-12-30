"""Satu-satunya tempat saldo boleh berubah."""
from django.db import transaction

from .models import Wallet, WalletTransaction

TOPUP_MIN = 10_000
TOPUP_MAX = 2_000_000
BALANCE_MAX = 10_000_000  # hanya membatasi top-up, refund selalu diterima

Type = WalletTransaction.Type


class WalletError(Exception):
    """Pesannya aman ditampilkan ke pengguna."""


def get_wallet(user):
    wallet, _ = Wallet.objects.get_or_create(user=user)
    return wallet


@transaction.atomic
def _apply(user, type_, amount, key, booking=None, description=""):
    """amount selalu positif; arah uang ditentukan oleh jenis mutasi."""
    if type(amount) is not int or amount <= 0:
        raise WalletError("Nominal tidak valid.")
    if not key:
        raise WalletError("Kunci transaksi wajib diisi.")

    # Kunci baris dompet: transaksi lain pada dompet ini menunggu giliran.
    wallet = Wallet.objects.select_for_update().get(pk=get_wallet(user).pk)
    signed = -amount if type_ == Type.PAYMENT else amount

    # Permintaan yang sama dikirim ulang: kembalikan hasil lama, saldo tidak berubah.
    previous = WalletTransaction.objects.filter(idempotency_key=key).first()
    if previous:
        same = (
            previous.wallet_id == wallet.pk
            and previous.type == type_
            and previous.amount == signed
            and previous.booking_id == (booking.pk if booking else None)
        )
        if not same:
            raise WalletError("Kunci transaksi sudah dipakai.")
        return previous

    if type_ == Type.REFUND and WalletTransaction.objects.filter(
        booking=booking, type=Type.REFUND
    ).exists():
        raise WalletError("Pesanan ini sudah pernah dikembalikan dananya.")

    balance = wallet.balance + signed
    if balance < 0:
        raise WalletError("Saldo tidak cukup.")
    if type_ == Type.TOPUP and balance > BALANCE_MAX:
        raise WalletError(f"Saldo maksimal Rp{BALANCE_MAX:,}.".replace(",", "."))

    wallet.balance = balance
    wallet.save(update_fields=["balance", "updated_at"])
    return WalletTransaction.objects.create(
        wallet=wallet,
        type=type_,
        amount=signed,
        balance_after=balance,
        booking=booking,
        idempotency_key=key,
        description=description,
    )


def topup(user, amount, key):
    if type(amount) is not int or not TOPUP_MIN <= amount <= TOPUP_MAX:
        raise WalletError("Top-up minimal Rp10.000 dan maksimal Rp2.000.000.")
    return _apply(user, Type.TOPUP, amount, key, description="Isi saldo")


def pay(user, booking, amount, key):
    if booking.user_id != user.pk:
        raise WalletError("Pesanan tidak ditemukan.")
    return _apply(
        user, Type.PAYMENT, amount, key, booking, f"Bayar {booking.booking_code}"
    )


def refund(booking, amount, key):
    """Dana selalu kembali ke pemilik pesanan."""
    return _apply(
        booking.user, Type.REFUND, amount, key, booking, f"Refund {booking.booking_code}"
    )
