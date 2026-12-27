import json

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

User = get_user_model()

GOOD = {
    "username": "budi",
    "email": "budi@example.com",
    "password1": "Rahasia-123-xyz",
    "password2": "Rahasia-123-xyz",
}


class AuthApiTests(TestCase):
    def setUp(self):
        # Klien yang benar-benar memeriksa CSRF, seperti browser.
        self.client = Client(enforce_csrf_checks=True)

    def token(self):
        return self.client.get("/api/auth/csrf").json()["csrf_token"]

    def post(self, path, data=None, token="auto"):
        """token='auto': ambil token dulu. token=None: tanpa header. Lainnya: dipakai apa adanya."""
        headers = {}
        if token == "auto":
            token = self.token()
        if token:
            headers["HTTP_X_CSRFTOKEN"] = token
        return self.client.post(
            path, data=json.dumps(data or {}), content_type="application/json", **headers
        )

    def me(self):
        return self.client.get("/api/auth/me").json()

    # --- csrf dan me ---
    def test_csrf_endpoint_sets_cookie_and_returns_token(self):
        resp = self.client.get("/api/auth/csrf")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["csrf_token"])
        self.assertIn("csrftoken", resp.cookies)

    def test_me_when_anonymous(self):
        self.assertEqual(self.me(), {"is_authenticated": False, "user": None})

    # --- register ---
    def test_register_creates_user_and_logs_in(self):
        resp = self.post("/api/auth/register", GOOD)
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertEqual(data["username"], "budi")
        self.assertFalse(data["is_staff"])
        self.assertNotIn("password", json.dumps(data))
        self.assertTrue(User.objects.filter(username="budi").exists())
        me = self.me()
        self.assertTrue(me["is_authenticated"])
        self.assertEqual(me["user"]["email"], "budi@example.com")

    def test_register_requires_csrf(self):
        for token in (None, "token-palsu"):
            with self.subTest(token=token):
                resp = self.post("/api/auth/register", GOOD, token=token)
                self.assertEqual(resp.status_code, 403)
        self.assertEqual(User.objects.count(), 0)

    def test_register_validation_errors(self):
        User.objects.create_user("lama", email="Budi@Example.com", password="x")
        cases = {
            "password_mismatch": ({**GOOD, "password2": "Beda-123-xyz"}, "password2"),
            "weak_password": ({**GOOD, "username": "baru1", "email": "b1@example.com",
                               "password1": "12345678", "password2": "12345678"}, "password2"),
            "duplicate_email": (GOOD, "email"),
            "duplicate_username": ({**GOOD, "username": "lama", "email": "lain@example.com"}, "username"),
            "invalid_email": ({**GOOD, "username": "baru2", "email": "bukan-email"}, "email"),
        }
        for name, (payload, field) in cases.items():
            with self.subTest(case=name):
                resp = self.post("/api/auth/register", payload)
                self.assertEqual(resp.status_code, 400)
                self.assertIn(field, resp.json()["errors"])
        self.assertEqual(User.objects.count(), 1)

    # --- login ---
    def test_login_success(self):
        User.objects.create_user("budi", email="budi@example.com", password="Rahasia-123-xyz")
        resp = self.post("/api/auth/login", {"username": "budi", "password": "Rahasia-123-xyz"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["username"], "budi")
        self.assertTrue(self.me()["is_authenticated"])

    def test_login_wrong_password(self):
        User.objects.create_user("budi", password="Rahasia-123-xyz")
        resp = self.post("/api/auth/login", {"username": "budi", "password": "salah"})
        self.assertEqual(resp.status_code, 401)
        self.assertTrue(resp.json()["detail"])
        self.assertFalse(self.me()["is_authenticated"])

    def test_login_requires_csrf(self):
        User.objects.create_user("budi", password="Rahasia-123-xyz")
        resp = self.post("/api/auth/login", {"username": "budi", "password": "Rahasia-123-xyz"}, token=None)
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(self.me()["is_authenticated"])

    def test_inactive_user_cannot_login(self):
        User.objects.create_user("budi", password="Rahasia-123-xyz", is_active=False)
        resp = self.post("/api/auth/login", {"username": "budi", "password": "Rahasia-123-xyz"})
        self.assertEqual(resp.status_code, 401)

    def test_login_rotates_session_key(self):
        User.objects.create_user("budi", password="Rahasia-123-xyz")
        session = self.client.session
        session["tanda"] = 1
        session.save()
        before = self.client.session.session_key
        self.post("/api/auth/login", {"username": "budi", "password": "Rahasia-123-xyz"})
        self.assertNotEqual(self.client.session.session_key, before)

    def test_staff_flag_is_reported(self):
        User.objects.create_user("admin1", password="Rahasia-123-xyz", is_staff=True)
        resp = self.post("/api/auth/login", {"username": "admin1", "password": "Rahasia-123-xyz"})
        self.assertTrue(resp.json()["is_staff"])

    # --- logout ---
    def test_logout(self):
        self.post("/api/auth/register", GOOD)
        resp = self.post("/api/auth/logout")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(self.me()["is_authenticated"])

    def test_logout_requires_login(self):
        self.assertEqual(self.post("/api/auth/logout").status_code, 401)

    def test_logout_requires_csrf(self):
        self.post("/api/auth/register", GOOD)
        resp = self.post("/api/auth/logout", token=None)
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(self.me()["is_authenticated"])  # tetap masuk

    # --- dokumentasi ---
    def test_auth_endpoints_are_documented(self):
        paths = self.client.get("/api/openapi.json").json()["paths"]
        for path in ("/api/auth/csrf", "/api/auth/me", "/api/auth/register",
                     "/api/auth/login", "/api/auth/logout"):
            self.assertIn(path, paths)