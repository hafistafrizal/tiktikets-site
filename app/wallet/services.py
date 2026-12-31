import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import Payment, Wallet, WalletTransaction

TOPUP_MIN = 10_000
TOPUP_MAX = 2_000_000
BALANCE_MAX = 10_000_000  # hanya membatasi top-up, refund selalu diterima

PAYMENT_MINUTES = 30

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



def create_topup(user, amount, method):
    """Membuat tagihan top-up. Saldo baru bertambah setelah confirm_payment."""
    if type(amount) is not int or not TOPUP_MIN <= amount <= TOPUP_MAX:
        raise WalletError("Top-up minimal Rp10.000 dan maksimal Rp2.000.000.")
    if method not in Payment.EXTERNAL_METHODS:
        raise WalletError("Metode pembayaran tidak dikenal.")
    if get_wallet(user).balance + amount > BALANCE_MAX:
        raise WalletError(f"Saldo maksimal Rp{BALANCE_MAX:,}.".replace(",", "."))
    return Payment.objects.create(
        user=user,
        purpose=Payment.Purpose.TOPUP,
        method=method,
        amount=amount,
        reference=f"PAY-{uuid.uuid4().hex[:12].upper()}",
        expires_at=timezone.now() + timedelta(minutes=PAYMENT_MINUTES),
    )


@transaction.atomic
def confirm_payment(reference, success):
    """Hasil pembayaran. Dipakai simulasi sekarang dan webhook gateway nanti.

    Aman dipanggil berulang: tagihan yang sudah selesai tidak diproses lagi.
    """
    payment = Payment.objects.select_for_update().filter(reference=reference).first()
    if payment is None:
        raise WalletError("Tagihan tidak ditemukan.")
    if payment.status != Payment.Status.PENDING:
        return payment

    if payment.purpose == Payment.Purpose.BOOKING:
        from bookings.services import settle_booking_payment  # hindari impor melingkar

        if success:  # uang sudah diterima: untuk tiket, atau masuk ke saldo
            payment.status = Payment.Status.SUCCESS
            payment.paid_at = timezone.now()
            settle_booking_payment(payment)
        else:
            payment.status = Payment.Status.FAILED
    elif payment.expires_at <= timezone.now():
        payment.status = Payment.Status.EXPIRED
    elif success:
        payment.status = Payment.Status.SUCCESS
        payment.paid_at = timezone.now()
        _apply(
            payment.user, Type.TOPUP, payment.amount,
            f"payment-{payment.reference}", description=f"Isi saldo {payment.reference}",
        )
    else:
        payment.status = Payment.Status.FAILED
    payment.save(update_fields=["status", "paid_at"])
    return payment

def new_reference():
    return f"PAY-{uuid.uuid4().hex[:12].upper()}"


def deposit(user, booking, amount, key):
    """Uang yang sudah diterima tetapi tidak bisa dipakai membayar tiket. Tanpa batas saldo."""
    return _apply(
        user, Type.DEPOSIT, amount, key, booking,
        f"Dana pembayaran {booking.booking_code} masuk ke saldo",
    )