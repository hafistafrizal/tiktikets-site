from django.conf import settings
from django.db import models


class Wallet(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="wallet"
    )
    balance = models.PositiveBigIntegerField(default=0)  # Rupiah, tidak bisa minus
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Dompet {self.user}"


class WalletTransaction(models.Model):
    """Buku mutasi: hanya boleh ditambah, tidak diubah atau dihapus."""

    class Type(models.TextChoices):
        TOPUP = "topup", "Isi saldo"
        PAYMENT = "payment", "Pembayaran"
        REFUND = "refund", "Pengembalian dana"

    wallet = models.ForeignKey(Wallet, on_delete=models.PROTECT, related_name="transactions")
    type = models.CharField(max_length=10, choices=Type.choices)
    amount = models.BigIntegerField()  # positif = masuk, negatif = keluar
    balance_after = models.PositiveBigIntegerField()
    booking = models.ForeignKey(
        "bookings.Booking",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="wallet_transactions",
    )
    idempotency_key = models.CharField(max_length=100, unique=True)
    description = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["booking"],
                condition=models.Q(type="refund"),
                name="wallet_one_refund_per_booking",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Mutasi saldo tidak boleh diubah.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Mutasi saldo tidak boleh dihapus.")

    def __str__(self):
        return f"{self.get_type_display()} {self.amount}"
