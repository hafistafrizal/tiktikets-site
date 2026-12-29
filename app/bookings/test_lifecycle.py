from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.http import Http404
from django.test import TestCase
from django.utils import timezone

from bookings import services
from bookings.models import Booking
from events.models import Event
from events.tests import make_event

User = get_user_model()
S = Booking.Status


def make_user(name):
    return User.objects.create_user(name, email=f"{name}@example.com", password="x")


class SalesWindowServiceTests(TestCase):
    def setUp(self):
        self.user = make_user("pembeli")

    def test_cancelled_event_cannot_be_booked(self):
        event = make_event(status=Event.Status.CANCELLED)
        with self.assertRaisesMessage(services.BookingError, "dibatalkan"):
            services.create_booking(self.user, event.pk, 1)
        self.assertEqual(Booking.objects.count(), 0)

    def test_sale_not_started(self):
        event = make_event(sale_start=timezone.now() + timedelta(days=1))
        with self.assertRaisesMessage(services.BookingError, "belum dibuka"):
            services.create_booking(self.user, event.pk, 1)
        event.refresh_from_db()
        self.assertEqual(event.quota, event.capacity)

    def test_sale_closed(self):
        event = make_event(sale_end=timezone.now() - timedelta(minutes=1))
        with self.assertRaisesMessage(services.BookingError, "sudah ditutup"):
            services.create_booking(self.user, event.pk, 1)

    def test_booking_inside_the_window_works(self):
        event = make_event(
            sale_start=timezone.now() - timedelta(days=1),
            sale_end=timezone.now() + timedelta(days=1),
        )
        booking = services.create_booking(self.user, event.pk, 2)
        self.assertEqual(booking.status, S.PENDING)

    def test_sold_out_has_its_own_message(self):
        event = make_event(capacity=1)
        services.create_booking(self.user, event.pk, 1)
        with self.assertRaisesMessage(services.BookingError, "habis"):
            services.create_booking(make_user("lain"), event.pk, 1)


class CancelEventTests(TestCase):
    def setUp(self):
        self.a = make_user("andi")
        self.b = make_user("budi")
        self.c = make_user("cici")
        self.event = make_event(capacity=10, price=100000, title="Konser Batal")

        self.paid = services.create_booking(self.a, self.event.pk, 2)
        services.change_status(self.paid.pk, S.PAID)
        self.pending = services.create_booking(self.b, self.event.pk, 3)
        self.earlier = services.create_booking(self.c, self.event.pk, 1)
        services.change_status(self.earlier.pk, S.CANCELLED)
        self.earlier.refresh_from_db()

    def test_cancels_active_bookings_and_restores_quota(self):
        self.event.refresh_from_db()
        self.assertEqual(self.event.quota, 5)  # 10 - 2 (lunas) - 3 (menunggu)

        count = services.cancel_event(self.event.pk, "Cuaca buruk")

        self.assertEqual(count, 2)
        self.event.refresh_from_db()
        self.assertEqual(self.event.status, Event.Status.CANCELLED)
        self.assertEqual(self.event.cancel_reason, "Cuaca buruk")
        self.assertIsNotNone(self.event.cancelled_at)
        self.assertEqual(self.event.quota, 10)  # semua kuota kembali
        for booking in (self.paid, self.pending):
            booking.refresh_from_db()
            self.assertEqual(booking.status, S.CANCELLED)
            self.assertIsNotNone(booking.cancelled_at)

    def test_already_cancelled_booking_is_untouched(self):
        before = self.earlier.cancelled_at
        services.cancel_event(self.event.pk, "x")
        self.earlier.refresh_from_db()
        self.assertEqual(self.earlier.cancelled_at, before)

    def test_paid_booking_keeps_paid_at_as_refund_trail(self):
        services.cancel_event(self.event.pk, "x")
        self.paid.refresh_from_db()
        self.assertIsNotNone(self.paid.paid_at)

    def test_emails_tell_buyers_what_happens(self):
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            services.cancel_event(self.event.pk, "Cuaca buruk")
        self.assertEqual(len(mail.outbox), 2)
        by_user = {m.to[0]: m for m in mail.outbox}

        paid_mail = by_user["andi@example.com"]
        self.assertIn(self.paid.booking_code, paid_mail.subject)
        self.assertIn("Cuaca buruk", paid_mail.body)
        self.assertIn("pengembalian dana penuh", paid_mail.body)

        pending_mail = by_user["budi@example.com"]
        self.assertIn("Cuaca buruk", pending_mail.body)
        self.assertIn("tidak perlu melakukan pembayaran", pending_mail.body)
        self.assertNotIn("pengembalian dana", pending_mail.body)
        self.assertNotIn("cici@example.com", by_user)  # sudah batal lebih dulu

    def test_cancelling_twice_is_rejected(self):
        services.cancel_event(self.event.pk, "x")
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            with self.assertRaises(services.BookingError):
                services.cancel_event(self.event.pk, "lagi")
        self.assertEqual(len(mail.outbox), 0)
        self.event.refresh_from_db()
        self.assertEqual(self.event.quota, 10)  # tidak bertambah dua kali

    def test_event_without_bookings(self):
        empty = make_event(title="Kosong")
        self.assertEqual(services.cancel_event(empty.pk, "batal"), 0)
        empty.refresh_from_db()
        self.assertEqual(empty.status, Event.Status.CANCELLED)

    def test_new_booking_is_rejected_after_cancellation(self):
        services.cancel_event(self.event.pk, "x")
        with self.assertRaises(services.BookingError):
            services.create_booking(self.c, self.event.pk, 1)

    def test_reason_is_trimmed_and_limited(self):
        services.cancel_event(self.event.pk, "  " + "a" * 300 + "  ")
        self.event.refresh_from_db()
        self.assertEqual(len(self.event.cancel_reason), 200)
        self.assertFalse(self.event.cancel_reason.startswith(" "))

    def test_unknown_event(self):
        with self.assertRaises(Http404):
            services.cancel_event(999999, "x")
