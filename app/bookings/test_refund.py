import threading
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from bookings import services
from bookings.models import Booking
from events.models import Event
from events.tests import make_event
from wallet import services as wallet_services
from wallet.models import WalletTransaction

User = get_user_model()
S = Booking.Status


def make_user(name, saldo=100_000):
    user = User.objects.create_user(name, email=f"{name}@example.com", password="x")
    wallet_services.topup(user, saldo, f"awal-{name}")
    return user


def balance(user):
    return wallet_services.get_wallet(user).balance


def paid_booking(user, event):
    booking = services.create_booking(user, event.pk, 1)
    return services.pay_with_wallet(booking.pk, user)


def refunds():
    return WalletTransaction.objects.filter(type="refund").count()


class RefundTests(TestCase):
    def setUp(self):
        self.user = make_user("budi")
        self.event = make_event(price=40_000, days=10)

    def test_buyer_cancel_refunds_once(self):
        booking = paid_booking(self.user, self.event)
        self.assertEqual(balance(self.user), 60_000)
        with self.captureOnCommitCallbacks(execute=True):
            services.cancel_own_booking(booking.pk, self.user)
        self.assertEqual((balance(self.user), refunds()), (100_000, 1))
        self.assertIn("masuk ke saldo", mail.outbox[-1].body)
        with self.assertRaises(services.BookingError):
            services.cancel_own_booking(booking.pk, self.user)
        self.assertEqual(balance(self.user), 100_000)

    def test_buyer_cannot_cancel_close_to_event(self):
        booking = paid_booking(self.user, self.event)
        Event.objects.filter(pk=self.event.pk).update(event_date=timezone.now() + timedelta(days=2))
        booking.refresh_from_db()
        self.assertFalse(booking.can_cancel)
        with self.assertRaises(services.BookingError):
            services.cancel_own_booking(booking.pk, self.user)
        self.assertEqual(balance(self.user), 60_000)

    def test_admin_cancel_refunds_even_close_to_event(self):
        near = make_event(price=40_000, days=1, title="Dekat")
        booking = paid_booking(self.user, near)
        services.change_status(booking.pk, S.CANCELLED)
        self.assertEqual(balance(self.user), 100_000)

    def test_event_cancel_refunds_paid_only(self):
        paid_booking(self.user, self.event)
        other = make_user("sari")
        services.create_booking(other, self.event.pk, 1)
        services.cancel_event(self.event.pk, "hujan")
        self.assertEqual((balance(self.user), balance(other), refunds()), (100_000, 100_000, 1))

    def test_unpaid_and_free_bookings_get_no_refund(self):
        pending = services.create_booking(self.user, self.event.pk, 1)
        services.cancel_own_booking(pending.pk, self.user)
        free = make_event(price=0, title="Gratis", days=10)
        booking = paid_booking(self.user, free)
        services.cancel_own_booking(booking.pk, self.user)
        self.assertEqual((balance(self.user), refunds()), (100_000, 0))


class RefundConcurrencyTests(TransactionTestCase):
    def test_event_cancel_and_buyer_cancel_together(self):
        event = make_event(price=40_000, days=10)
        users = [make_user(f"u{i}") for i in range(4)]
        bookings = [paid_booking(u, event) for u in users]
        jobs = [lambda: services.cancel_event(event.pk, "batal")]
        jobs += [lambda b=b, u=u: services.cancel_own_booking(b.pk, u) for b, u in zip(bookings, users)]
        barrier = threading.Barrier(len(jobs))
        errors = []

        def work(job):
            try:
                barrier.wait(timeout=10)
                job()
            except services.BookingError:
                pass
            except Exception as exc:
                errors.append(repr(exc))
            finally:
                connection.close()

        threads = [threading.Thread(target=work, args=(j,)) for j in jobs]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)

        self.assertEqual(errors, [])
        self.assertEqual([balance(u) for u in users], [100_000] * 4)
        self.assertEqual(refunds(), 4)
        event.refresh_from_db()
        self.assertEqual(event.quota, event.capacity)