from django import forms

from accounts.forms import StyledFormMixin
from events.forms import EventForm

from .models import Organizer


class OrganizerForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Organizer
        fields = ["name", "phone", "description"]  # status hanya diubah admin
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}


class OrganizerEventForm(EventForm):
    """Form event milik penyelenggara. Jadwal dikunci begitu ada pesanan aktif."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        event = self.instance
        if event.pk and event.bookings.filter(status__in=["pending", "paid"]).exists():
            field = self.fields["event_date"]
            field.disabled = True
            field.help_text = "Sudah ada pesanan. Hubungi admin untuk mengubah jadwal."
