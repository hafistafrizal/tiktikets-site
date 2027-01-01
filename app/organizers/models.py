from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models


class Organizer(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Menunggu persetujuan"
        APPROVED = "approved", "Disetujui"
        REJECTED = "rejected", "Ditolak"
        SUSPENDED = "suspended", "Dibekukan"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="organizer"
    )
    name = models.CharField("Nama penyelenggara", max_length=100, unique=True)
    phone = models.CharField(
        "Nomor telepon", max_length=16,
        validators=[RegexValidator(r"^\+?\d{9,15}$", "Isi 9 sampai 15 angka.")],
    )
    description = models.TextField("Deskripsi kegiatan", max_length=1000)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    review_note = models.CharField(max_length=200, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return self.name
