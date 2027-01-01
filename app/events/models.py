from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.text import slugify


class Category(models.Model):
    name = models.CharField(max_length=50, unique=True)
    slug = models.SlugField(max_length=60, unique=True, blank=True)

    class Meta:
        verbose_name_plural = "categories"
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Event(models.Model):
    class Status(models.TextChoices):
        PUBLISHED = "published", "Terbit"
        CANCELLED = "cancelled", "Dibatalkan"

    # Pesan untuk setiap keadaan penjualan yang tidak bisa dipesan.
    SALES_MESSAGES = {
        "cancelled": "Event ini dibatalkan.",
        "hidden": "Event ini belum tersedia.",
        "started": "Event ini sudah berlangsung.",
        "not_started": "Penjualan tiket belum dibuka.",
        "closed": "Penjualan tiket sudah ditutup.",
        "sold_out": "Maaf, tiket sudah habis.",
    }

    organizer = models.ForeignKey(
        "organizers.Organizer", on_delete=models.PROTECT, null=True, blank=True,
        editable=False, related_name="events",
    )
    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name="events"
    )
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    description = models.TextField(blank=True)
    location = models.CharField(max_length=200)
    event_date = models.DateTimeField()
    price = models.DecimalField(
        max_digits=12, decimal_places=0, validators=[MinValueValidator(0)]
    )
    capacity = models.PositiveIntegerField(
        validators=[MinValueValidator(1)], help_text="Total tiket yang disediakan"
    )
    quota = models.PositiveIntegerField(
        default=0, editable=False, help_text="Sisa tiket (diatur otomatis)"
    )
    poster = models.ImageField(upload_to="posters/", blank=True)
    poster_url = models.URLField(blank=True)

    # Siklus hidup: is_active = tampil di katalog (tidak aktif = draf),
    # status = terbit atau dibatalkan (hanya berubah lewat layanan pembatalan event).
    is_active = models.BooleanField(default=True)
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PUBLISHED,
        db_index=True,
        editable=False,
    )
    sale_start = models.DateTimeField(
        null=True, blank=True, help_text="Kosong = langsung dibuka"
    )
    sale_end = models.DateTimeField(
        null=True, blank=True, help_text="Kosong = sampai event dimulai"
    )
    cancelled_at = models.DateTimeField(null=True, blank=True, editable=False)
    cancel_reason = models.CharField(max_length=200, blank=True, editable=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["event_date"]

    @property
    def poster_src(self):
        if self.poster:
            return self.poster.url
        return self.poster_url or ""

    @property
    def lifecycle_label(self):
        if self.status == self.Status.CANCELLED:
            return "Dibatalkan"
        if not self.is_active:
            return "Draf"
        return "Terbit"

    def sales_state(self, now=None):
        """Keadaan penjualan saat ini. Hanya 'open' yang boleh dipesan."""
        now = now or timezone.now()
        if self.status == self.Status.CANCELLED:
            return "cancelled"
        if not self.is_active:
            return "hidden"
        if self.event_date <= now:
            return "started"
        if self.sale_start and now < self.sale_start:
            return "not_started"
        if self.sale_end and now >= self.sale_end:
            return "closed"
        if self.quota == 0:
            return "sold_out"
        return "open"

    def clean(self):
        errors = {}

        if self.sale_start and self.sale_end and self.sale_end <= self.sale_start:
            errors["sale_end"] = "Penutupan penjualan harus setelah pembukaan."
        if self.event_date:
            if self.sale_end and self.sale_end > self.event_date:
                errors["sale_end"] = "Penjualan harus ditutup paling lambat saat event dimulai."
            if self.sale_start and self.sale_start >= self.event_date:
                errors["sale_start"] = "Pembukaan penjualan harus sebelum event dimulai."

        # Kapasitas tidak boleh lebih kecil dari tiket yang sudah terpesan
        if self.pk and self.capacity is not None:
            old = (
                Event.objects.filter(pk=self.pk)
                .values_list("capacity", flat=True)
                .first()
            )
            if old is not None and self.capacity < old - self.quota:
                errors["capacity"] = (
                    "Kapasitas lebih kecil dari jumlah tiket yang sudah dipesan."
                )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.title) or "event"
            slug, n = base, 2
            while Event.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base}-{n}"
                n += 1
            self.slug = slug

        if self.pk is None:
            self.quota = self.capacity
        else:
            old = (
                Event.objects.filter(pk=self.pk)
                .values_list("capacity", flat=True)
                .first()
            )
            if old is not None and old != self.capacity:
                self.quota += self.capacity - old
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title
