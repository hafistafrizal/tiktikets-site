import threading

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, TransactionTestCase

from bookings import services as booking_services
from events.tests import make_event

from . import services
from .models import Wallet, WalletTransaction

User = get_user_model()


def make_user(name):
    return User.objects.create_user(name, password="x")


def balance(user):
    return Wallet.objects.get(user=user).balance


class WalletServiceTests(TestCase):
    def setUp(self):
        self.user = make_user("budi")
        self.event = make_event(price=50_000)
        self.booking = booking_services.create_booking(self.user, self.event.pk, 1)

    def test_topup_pay_and_refund(self):
        services.topup(self.user, 100_000, "t1")
        services.pay(self.user, self.booking, 50_000, "p1")
        self.assertEqual(balance(self.user), 50_000)
        row = services.refund(self.booking, 50_000, "r1")
        self.assertEqual((balance(self.user), row.balance_after), (100_000, 100_000))
        self.assertEqual(sum(t.amount for t in WalletTransaction.objects.all()), 100_000)

    def test_insufficient_balance(self):
        services.topup(self.user, 10_000, "t1")
        with self.assertRaisesMessage(services.WalletError, "tidak cukup"):
            services.pay(self.user, self.booking, 50_000, "p1")
        self.assertEqual(balance(self.user), 10_000)

    def test_invalid_amounts_and_topup_limits(self):
        for amount in (0, -5, 9_999, 2_000_001, 10_000.5, "20000", True):
            with self.subTest(amount=amount):
                with self.assertRaises(services.WalletError):
                    services.topup(self.user, amount, f"k{amount}")
        with self.assertRaises(services.WalletError):
            services.pay(self.user, self.booking, -50_000, "neg")
        self.assertEqual(WalletTransaction.objects.count(), 0)

    def test_balance_cap_limits_topup_only(self):
        for i in range(5):
            services.topup(self.user, 2_000_000, f"t{i}")
        with self.assertRaises(services.WalletError):
            services.topup(self.user, 10_000, "over")
        services.refund(self.booking, 50_000, "r1")  # refund tetap diterima
        self.assertEqual(balance(self.user), 10_050_000)

    def test_same_key_applies_once(self):
        first = services.topup(self.user, 20_000, "t1")
        again = services.topup(self.user, 20_000, "t1")
        self.assertEqual(first.pk, again.pk)
        self.assertEqual(balance(self.user), 20_000)

    def test_key_cannot_be_reused_for_something_else(self):
        services.topup(self.user, 20_000, "t1")
        for user, amount in ((self.user, 30_000), (make_user("sari"), 20_000)):
            with self.assertRaises(services.WalletError):
                services.topup(user, amount, "t1")

    def test_one_refund_per_booking(self):
        services.refund(self.booking, 50_000, "r1")
        with self.assertRaisesMessage(services.WalletError, "sudah pernah"):
            services.refund(self.booking, 50_000, "r2")
        self.assertEqual(balance(self.user), 50_000)

    def test_cannot_pay_someone_elses_booking(self):
        other = make_user("sari")
        services.topup(other, 100_000, "t1")
        with self.assertRaises(services.WalletError):
            services.pay(other, self.booking, 50_000, "p1")

    def test_ledger_cannot_be_changed(self):
        row = services.topup(self.user, 20_000, "t1")
        row.amount = 999
        with self.assertRaises(ValueError):
            row.save()
        with self.assertRaises(ValueError):
            row.delete()


class WalletConcurrencyTests(TransactionTestCase):
    """Butuh PostgreSQL (penguncian baris)."""

    def run_together(self, jobs):
        barrier = threading.Barrier(len(jobs))
        results = []

        def worker(job):
            try:
                barrier.wait(timeout=10)
                job()
                results.append("ok")
            except services.WalletError:
                results.append("ditolak")
            except Exception as exc:
                results.append(repr(exc))
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(j,)) for j in jobs]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        return results

    def setUp(self):
        self.user = make_user("budi")
        event = make_event(price=50_000)
        self.booking = booking_services.create_booking(self.user, event.pk, 1)
        services.topup(self.user, 100_000, "awal")

    def test_balance_never_goes_negative(self):
        results = self.run_together(
            [lambda i=i: services.pay(self.user, self.booking, 50_000, f"p{i}") for i in range(6)]
        )
        self.assertEqual((results.count("ok"), results.count("ditolak")), (2, 4), results)
        self.assertEqual(balance(self.user), 0)

    def test_double_click_charges_once(self):
        results = self.run_together(
            [lambda: services.pay(self.user, self.booking, 50_000, "sama")] * 6
        )
        self.assertEqual(results.count("ok"), 6, results)
        self.assertEqual(balance(self.user), 50_000)
