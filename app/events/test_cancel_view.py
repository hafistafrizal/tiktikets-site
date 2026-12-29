from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from bookings import services
from bookings.models import Booking
from events.models import Event
from events.tests import make_event

User = get_user_model()
S = Booking.Status


class CancelEventViewTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user("admin1", email="a@example.com", password="x", is_staff=True)
        self.user = User.objects.create_user("budi", email="b@example.com", password="x")
        self.event = make_event(capacity=10, price=100000, title="Konser Admin")
        self.paid = services.create_booking(self.user, self.event.pk, 2)
        services.change_status(self.paid.pk, S.PAID)
        self.pending = services.create_booking(self.user, self.event.pk, 1)
        self.url = reverse("panel:event_cancel", args=[self.event.pk])

    def test_requires_staff(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)  # ke halaman masuk
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"reason": "x"}).status_code, 403)
        self.event.refresh_from_db()
        self.assertEqual(self.event.status, Event.Status.PUBLISHED)

    def test_get_shows_impact_and_changes_nothing(self):
        self.client.force_login(self.staff)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["affected"], {"pending": 1, "paid": 1, "paid_total": 200000})
        self.assertContains(resp, "Konser Admin")
        self.assertContains(resp, "Rp200.000")
        self.event.refresh_from_db()
        self.assertEqual(self.event.status, Event.Status.PUBLISHED)

    def test_post_without_reason_does_nothing(self):
        self.client.force_login(self.staff)
        resp = self.client.post(self.url, {"reason": "   "})
        self.assertEqual(resp.status_code, 200)  # form ditampilkan lagi
        self.event.refresh_from_db()
        self.assertEqual(self.event.status, Event.Status.PUBLISHED)

    def test_post_with_reason_cancels_event_and_bookings(self):
        self.client.force_login(self.staff)
        resp = self.client.post(self.url, {"reason": "Pembicara berhalangan"})
        self.assertRedirects(resp, reverse("panel:event_list"), fetch_redirect_response=False)
        self.event.refresh_from_db()
        self.assertEqual(self.event.status, Event.Status.CANCELLED)
        self.assertEqual(self.event.cancel_reason, "Pembicara berhalangan")
        self.assertEqual(self.event.quota, 10)
        self.assertEqual(Booking.objects.filter(event=self.event, status=S.CANCELLED).count(), 2)

    def test_already_cancelled_event_redirects_away(self):
        services.cancel_event(self.event.pk, "x")
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertEqual(self.client.post(self.url, {"reason": "lagi"}).status_code, 302)
