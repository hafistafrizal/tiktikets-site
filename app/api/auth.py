from django.contrib.auth import login, logout
from django.middleware.csrf import get_token
from ninja import Header, Router
from ninja.errors import HttpError
from ninja.security import django_auth
from ninja.utils import check_csrf

from accounts.forms import LoginForm, RegisterForm

from .schemas import (
    CsrfOut,
    DetailOut,
    FieldErrorsOut,
    LoginIn,
    MeOut,
    RegisterIn,
    UserOut,
)

# Ada dua backend autentikasi (axes dan bawaan Django), jadi login() harus diberi tahu yang dipakai.
AUTH_BACKEND = "django.contrib.auth.backends.ModelBackend"

router = Router(tags=["Akun"])

# Hanya untuk dokumentasi dan Swagger: pemeriksaan sebenarnya memakai cookie + header ini.
CSRF_HEADER = Header(None, alias="X-CSRFToken", description="Token dari GET /api/auth/csrf")


def _require_csrf(request):
    """Django Ninja tidak memeriksa CSRF untuk endpoint tanpa auth, jadi diperiksa di sini."""
    if check_csrf(request) is not None:
        raise HttpError(403, "Token CSRF tidak ada atau tidak valid.")


def _user_payload(user):
    return {
        "id": user.pk,
        "username": user.get_username(),
        "email": user.email,
        "is_staff": user.is_staff,
    }


def _form_errors(form):
    return {field: [str(e) for e in errors] for field, errors in form.errors.items()}


@router.get("/csrf", response=CsrfOut, summary="Ambil token CSRF")
def csrf(request):
    """Mengirim cookie `csrftoken` dan mengembalikan tokennya.

    Kirim token ini di header `X-CSRFToken` pada setiap permintaan POST.
    """
    return {"csrf_token": get_token(request)}


@router.get("/me", response=MeOut, summary="Status login saat ini")
def me(request):
    """Selalu 200. `is_authenticated` bernilai false jika belum masuk."""
    if request.user.is_authenticated:
        return {"is_authenticated": True, "user": _user_payload(request.user)}
    return {"is_authenticated": False, "user": None}


@router.post(
    "/register",
    response={201: UserOut, 400: FieldErrorsOut},
    summary="Daftar akun baru",
)
def register(request, payload: RegisterIn, csrf_header: str | None = CSRF_HEADER):
    """Aturan sama dengan halaman Daftar di situs. Berhasil: langsung masuk (sesi dibuat)."""
    _require_csrf(request)
    form = RegisterForm(
        {
            "username": payload.username,
            "email": payload.email,
            "password1": payload.password1,
            "password2": payload.password2,
        }
    )
    if not form.is_valid():
        return 400, {"errors": _form_errors(form)}
    user = form.save()
    login(request, user, backend=AUTH_BACKEND)
    return 201, _user_payload(user)


@router.post("/login", response={200: UserOut, 401: DetailOut, 429: DetailOut}, summary="Masuk")
def login_view(request, payload: LoginIn, csrf_header: str | None = CSRF_HEADER):
    _require_csrf(request)
    form = LoginForm(
        request, data={"username": payload.username, "password": payload.password}
    )
    if not form.is_valid():
        errors = form.non_field_errors()
        return 401, {"detail": errors[0] if errors else "Username atau sandi tidak valid."}
    user = form.get_user()
    login(request, user)
    return 200, _user_payload(user)


@router.post("/logout", auth=django_auth, response=DetailOut, summary="Keluar")
def logout_view(request, csrf_header: str | None = CSRF_HEADER):
    """Butuh sesi login. Pemeriksaan CSRF dilakukan oleh `django_auth`."""
    logout(request)
    return {"detail": "Berhasil keluar."}
