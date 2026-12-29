import json

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse

User = get_user_model()
GOOD_PASSWORD = "Rahasia-123-xyz"


class LoginThrottleTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.limit = settings.AXES_FAILURE_LIMIT
        User.objects.create_user("budi", email="budi@example.com", password=GOOD_PASSWORD)
        User.objects.create_user("sari", email="sari@example.com", password=GOOD_PASSWORD)

    def api_login(self, username, password, client=None, **extra):
        client = client or self.client
        token = client.get("/api/auth/csrf").json()["csrf_token"]
        return client.post(
            "/api/auth/login",
            data=json.dumps({"username": username, "password": password}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
            **extra,
        )

    def fail_until_locked(self, username="budi", **extra):
        """Gagal berulang sampai terkunci. Mengembalikan jumlah percobaan yang dibutuhkan."""
        for attempt in range(1, self.limit + 3):
            resp = self.api_login(username, "salah", **extra)
            if resp.status_code == 429:
                return attempt, resp
            self.assertEqual(resp.status_code, 401)
        self.fail("akun tidak pernah terkunci")

    def test_api_login_is_locked_after_too_many_failures(self):
        attempts, resp = self.fail_until_locked()
        self.assertEqual(attempts, self.limit)
        self.assertIn("Terlalu banyak", resp.json()["detail"])
        self.assertEqual(resp["Retry-After"], str(int(settings.AXES_COOLOFF_TIME.total_seconds())))

    def test_correct_password_is_refused_while_locked(self):
        self.fail_until_locked()
        resp = self.api_login("budi", GOOD_PASSWORD)
        self.assertEqual(resp.status_code, 429)
        self.assertFalse(self.client.get("/api/auth/me").json()["is_authenticated"])

    def test_other_usernames_are_not_locked(self):
        self.fail_until_locked("budi")
        resp = self.api_login("sari", GOOD_PASSWORD)
        self.assertEqual(resp.status_code, 200)

    def test_success_resets_the_counter(self):
        for _ in range(self.limit - 1):
            self.assertEqual(self.api_login("budi", "salah").status_code, 401)
        self.assertEqual(self.api_login("budi", GOOD_PASSWORD).status_code, 200)
        fresh = Client(enforce_csrf_checks=True)
        for _ in range(self.limit - 1):
            self.assertEqual(self.api_login("budi", "salah", client=fresh).status_code, 401)

    def test_lock_is_per_ip(self):
        self.fail_until_locked(HTTP_X_REAL_IP="8.8.4.4")
        # alamat IP lain, username yang sama: tetap boleh mencoba
        resp = self.api_login("budi", GOOD_PASSWORD, HTTP_X_REAL_IP="9.9.9.9")
        self.assertEqual(resp.status_code, 200)
        # alamat IP yang dikunci tetap ditolak
        resp = self.api_login("budi", GOOD_PASSWORD, client=Client(enforce_csrf_checks=True),
                              HTTP_X_REAL_IP="8.8.4.4")
        self.assertEqual(resp.status_code, 429)

    def test_site_login_page_is_locked_too(self):
        client = Client()  # halaman situs: CSRF tidak dipaksa agar tes fokus ke penguncian
        url = reverse("accounts:login")
        for _ in range(self.limit):
            resp = client.post(url, {"username": "budi", "password": "salah"})
        self.assertEqual(resp.status_code, 429)
        self.assertContains(resp, "Terlalu banyak", status_code=429)
        resp = client.post(url, {"username": "budi", "password": GOOD_PASSWORD})
        self.assertEqual(resp.status_code, 429)

    def test_admin_can_unlock_with_axes_reset(self):
        self.fail_until_locked()
        call_command("axes_reset")
        resp = self.api_login("budi", GOOD_PASSWORD)
        self.assertEqual(resp.status_code, 200)
