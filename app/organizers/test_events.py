from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking
from events.models import Category, Event
from events.tests import make_event

from . import services
from .models import Organizer

User = get_user_model()


def make_organizer(name, status="approved"):
    user = User.objects.create_user(name, email=f"{name}@example.com", password="x")
    return Organizer.objects.create(
        user=user, name=f"EO {name}", phone="081234567890", description="x", status=status
    )


class OrganizerEventTests(TestCase):
    def setUp(self):
        self.mine = make_organizer("budi")
        self.other = make_organizer("sari")
        self.event = make_event(title="Punya Budi", organizer=self.mine)
        self.foreign = make_event(title="Punya Sari", organizer=self.other)
        self.client.force_login(self.mine.user)

    def data(self, **extra):
        category, _ = Category.objects.get_or_create(name="Konser")
        date = timezone.localtime() + timedelta(days=30)
        return {"category": category.pk, "title": "Baru", "location": "Kediri",
                "event_date": date.strftime("%Y-%m-%dT%H:%M"), "price": "50000",
                "capacity": "20", "is_active": "on", **extra}

    def url(self, name, event=None):
        return reverse(f"organizers:{name}", args=[event.pk] if event else [])

    def booking_fields(self):
        fields = {"event": self.event, "status": "pending"}
        names = {f.name for f in Booking._meta.fields}
        extra = {"user": self.other.user, "quantity": 1, "unit_price": 0,
                 "total_price": 0, "booking_code": "TKT-UJI"}
        fields.update({k: v for k, v in extra.items() if k in names})
        return fields

    def test_list_shows_only_own_events(self):
        resp = self.client.get(self.url("event_list"))
        self.assertContains(resp, "Punya Budi")
        self.assertNotContains(resp, "Punya Sari")

    def test_create_sets_owner_from_login_not_from_form(self):
        self.client.post(self.url("event_create"), self.data(organizer=self.other.pk))
        self.assertEqual(Event.objects.get(title="Baru").organizer, self.mine)

    def test_cannot_touch_someone_elses_event(self):
        for name in ("event_edit", "event_cancel"):
            url = self.url(name, self.foreign)
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url, self.data(reason="x")).status_code, 404)
        self.foreign.refresh_from_db()
        self.assertEqual((self.foreign.title, self.foreign.status), ("Punya Sari", "published"))

    def test_edit_own_event(self):
        self.client.post(self.url("event_edit", self.event), self.data(title="Ganti"))
        self.event.refresh_from_db()
        self.assertEqual(self.event.title, "Ganti")

    def test_date_is_locked_once_there_are_bookings(self):
        Booking.objects.create(**self.booking_fields())
        before = self.event.event_date
        self.client.post(self.url("event_edit", self.event), self.data(title="Ganti"))
        self.event.refresh_from_db()
        self.assertEqual(self.event.title, "Ganti")
        self.assertEqual(self.event.event_date, before.replace(microsecond=0))

    def test_cancel_needs_reason(self):
        self.client.post(self.url("event_cancel", self.event), {"reason": " "})
        self.event.refresh_from_db()
        self.assertEqual(self.event.status, "published")
        self.client.post(self.url("event_cancel", self.event), {"reason": "hujan"})
        self.event.refresh_from_db()
        self.assertEqual(self.event.status, "cancelled")

    def test_non_organizers_are_refused(self):
        pending = make_organizer("cici", status="pending")
        self.client.force_login(pending.user)
        self.assertEqual(self.client.get(self.url("event_list")).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(self.url("event_list")).status_code, 302)

    def test_suspension_stops_sales_and_access(self):
        admin = User.objects.create_user("admin1", password="x", is_staff=True)
        services.review(self.mine.pk, "suspended", admin, "melanggar")
        self.event.refresh_from_db()
        self.assertFalse(self.event.is_active)
        self.assertEqual(self.client.get(self.url("event_list")).status_code, 403)
