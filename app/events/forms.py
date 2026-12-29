from django import forms
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.utils import timezone
from django.utils.text import slugify

from accounts.forms import StyledFormMixin

from .models import Category, Event

MAX_POSTER_BYTES = 2 * 1024 * 1024  # 2 MB
DATETIME_LOCAL = "%Y-%m-%dT%H:%M"


def _datetime_field(label, required=True, help_text=""):
    return forms.DateTimeField(
        label=label,
        required=required,
        help_text=help_text,
        input_formats=[DATETIME_LOCAL],
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format=DATETIME_LOCAL),
    )


class CategoryForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Category
        fields = ["name"]
        labels = {"name": "Nama kategori"}

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        slug = slugify(name)
        if not slug:
            raise ValidationError("Nama kategori tidak valid.")
        clash = Category.objects.filter(slug=slug).exclude(pk=self.instance.pk)
        if clash.exists():
            raise ValidationError("Nama ini terlalu mirip dengan kategori yang sudah ada.")
        return name


class EventForm(StyledFormMixin, forms.ModelForm):
    event_date = _datetime_field("Tanggal dan jam")
    sale_start = _datetime_field(
        "Penjualan dibuka", required=False, help_text="Kosong = langsung dibuka."
    )
    sale_end = _datetime_field(
        "Penjualan ditutup", required=False, help_text="Kosong = sampai event dimulai."
    )

    class Meta:
        model = Event
        fields = [
            "category", "title", "description", "location", "event_date",
            "sale_start", "sale_end",
            "price", "capacity", "poster", "poster_url", "is_active",
        ]
        labels = {
            "category": "Kategori",
            "title": "Judul",
            "description": "Deskripsi",
            "location": "Lokasi",
            "price": "Harga per tiket (Rp)",
            "capacity": "Kapasitas (total tiket)",
            "poster": "Poster (upload)",
            "poster_url": "Atau URL poster",
            "is_active": "Tampilkan di katalog (hilangkan centang = draf)",
        }
        help_texts = {
            "price": "Isi 0 untuk event gratis.",
            "poster": "Maksimal 2 MB. Jika diisi, mengalahkan URL poster.",
        }
        widgets = {
            "description": forms.Textarea(attrs={"rows": 5}),
            "is_active": forms.CheckboxInput(attrs={"class": "h-4 w-4 rounded"}),
            "poster": forms.ClearableFileInput(
                attrs={"class": "text-sm", "accept": "image/*"}
            ),
        }

    def clean_event_date(self):
        date = self.cleaned_data["event_date"]
        # Event lama boleh diedit walau sudah lewat. Event baru harus di masa depan.
        if not self.instance.pk and date <= timezone.now():
            raise ValidationError("Tanggal event baru harus di masa depan.")
        return date

    def clean_poster(self):
        poster = self.cleaned_data.get("poster")
        if isinstance(poster, UploadedFile) and poster.size > MAX_POSTER_BYTES:
            raise ValidationError("Ukuran poster maksimal 2 MB.")
        return poster
