# TiketKu: Website Pemesanan Tiket

Platform pemesanan tiket konser, festival, event, dan bioskop dalam satu sistem.
Dibangun dengan **Django 5.2**, **Django Ninja** (REST API), **PostgreSQL**, **Docker Compose**, dan **Nginx**.

Kategori tugas: **Layanan pemesanan dan pengelolaan kegiatan**.
Entitas berelasi: `User`, `Category`, `Event`, `Booking`.

## Fitur

**Pengunjung**

- Katalog event dengan filter kategori, pencarian, dan pagination
- Detail event: jadwal, lokasi, harga, dan sisa kuota
- Register, login, logout
- Checkout, kode booking unik, riwayat tiket, dan pembatalan pesanan
- Halaman detail tiket siap cetak lengkap dengan **QR code (SVG)**
- **Notifikasi email** otomatis saat pesanan dibuat, pembayaran dikonfirmasi, dan pesanan dibatalkan

**Admin / Staf** (`/admin-panel/`)

- Dashboard: total event, tiket terjual, pendapatan, transaksi menunggu
- CRUD kategori dan event (termasuk upload poster)
- Kelola transaksi: tandai lunas atau batalkan
- **Verifikasi tiket** melalui kode booking atau tautan dari QR (`/admin-panel/verify/`)
- **Laporan penjualan per event** dengan filter kategori, pencarian, dan waktu (mendatang / lewat)
- **Ekspor CSV** (`/admin-panel/reports/export.csv`) dengan UTF-8 BOM, pemisah titik koma (`;`) untuk Excel berbahasa Indonesia, dan proteksi CSV injection

## REST API (Django Ninja)

API tersedia di `/api/` dengan dokumentasi interaktif Swagger di `/api/docs`.
Autentikasi menggunakan sesi Django (`django_auth`) dan proteksi CSRF melalui header `X-CSRFToken`.

| Grup     | Method | Endpoint                        | Keterangan                                           |
| -------- | ------ | ------------------------------- | ---------------------------------------------------- |
| Kategori | `GET`  | `/api/categories`               | Daftar kategori event                                |
| Event    | `GET`  | `/api/events`                   | Daftar event aktif (filter `category`, `q`, paging)  |
| Event    | `GET`  | `/api/events/{event_id}`        | Detail event aktif (termasuk flag `is_past`)         |
| Akun     | `GET`  | `/api/auth/csrf`                | Ambil token CSRF dan set cookie `csrftoken`          |
| Akun     | `GET`  | `/api/auth/me`                  | Status login dan profil pengguna saat ini            |
| Akun     | `POST` | `/api/auth/register`            | Daftar akun baru dan langsung masuk                  |
| Akun     | `POST` | `/api/auth/login`               | Masuk dengan username dan kata sandi                 |
| Akun     | `POST` | `/api/auth/logout`              | Keluar dari sesi saat ini                            |
| Pesanan  | `POST` | `/api/bookings`                 | Buat pesanan baru (memakai `services.py`)            |
| Pesanan  | `GET`  | `/api/bookings`                 | Daftar pesanan milik sendiri (filter `status`, paging) |
| Pesanan  | `GET`  | `/api/bookings/{booking_id}`    | Detail pesanan milik sendiri                         |
| Pesanan  | `POST` | `/api/bookings/{booking_id}/cancel` | Batalkan pesanan `pending` milik sendiri         |

> Semua endpoint `POST` membutuhkan header `X-CSRFToken` dari `GET /api/auth/csrf`.

## Aturan Bisnis

- Kuota dikunci dengan `transaction.atomic()` dan `select_for_update()`, sehingga
  tiket tidak bisa terjual melebihi kuota walau dipesan bersamaan (baik lewat web maupun API).
- Status booking: `pending` -> `paid` / `cancelled`; `paid` -> `cancelled`. `cancelled` final.
- Pembatalan mengembalikan kuota tepat satu kali.
- Booking `pending` kedaluwarsa setelah 30 menit (dapat diatur lewat `BOOKING_EXPIRY_MINUTES`)
  dan dibatalkan otomatis melalui `manage.py expire_bookings`.
- Pendapatan dan tiket terjual hanya dihitung dari booking `paid`.
- Harga disimpan di booking (`unit_price`), jadi perubahan harga event tidak memengaruhi pesanan lama.
- Email notifikasi dikirim lewat `transaction.on_commit()` sehingga tidak menahan kunci baris database dan kegagalan pengiriman email tidak membatalkan transaksi.
- Seluruh logika kuota dan transaksi dipusatkan di `app/bookings/services.py` dan dipakai ulang oleh web maupun REST API.

## Menjalankan (Docker)

Prasyarat: Docker Desktop.

```bash
cp .env.example .env        # lalu isi SECRET_KEY dan POSTGRES_PASSWORD
docker compose up -d --build
docker compose exec app python manage.py createsuperuser
docker compose exec app python manage.py seed_data   # data contoh (opsional)
```

- Situs utama: http://localhost
- Admin panel: http://localhost/admin-panel/ (login sebagai akun staf)
- Django admin: http://localhost/admin/
- Dokumentasi API (Swagger): http://localhost/api/docs

Membuat `SECRET_KEY`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Jika port 80 dipakai program lain, ubah `"80:80"` menjadi `"8080:80"` di `docker-compose.yml`
dan set `CSRF_TRUSTED_ORIGINS=http://localhost:8080` di `.env`.

### Konfigurasi Email (Opsional)

Secara default di lingkungan lokal, email ditampilkan di log/console aplikasi. Untuk mengirim email sungguhan lewat SMTP, isi variabel berikut di `.env`:

```env
SITE_URL=https://domainanda.com
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.example.com
EMAIL_PORT=587
EMAIL_HOST_USER=user
EMAIL_HOST_PASSWORD=password
EMAIL_USE_TLS=True
DEFAULT_FROM_EMAIL=TiketKu <noreply@domainanda.com>
```

## Menjalankan Tes

```bash
docker compose exec app python manage.py test --noinput
```

Cakupan tes meliputi:

- Perhitungan kuota, validasi input, dan transisi status booking
- Pembelian bersamaan (beberapa thread berebut tiket terakhir)
- Hak akses halaman web & panel admin
- Detail tiket cetak, QR code SVG, dan verifikasi tiket staf
- Laporan penjualan per event dan keamanan ekspor CSV
- Notifikasi email (pembuatan, pembayaran, pembatalan)
- Endpoint REST API: katalog event, autentikasi + CSRF, dan pemesanan

## Perintah Berguna

| Tujuan                       | Perintah                                                                 |
| ---------------------------- | ------------------------------------------------------------------------ |
| Batalkan booking kedaluwarsa | `docker compose exec app python manage.py expire_bookings`               |
| Migrasi setelah ubah model   | `docker compose exec app python manage.py makemigrations` lalu `migrate` |
| Log aplikasi                 | `docker compose logs -f app`                                             |
| Backup database              | `./scripts/backup.sh`                                                    |

## Struktur Proyek

```text
app/
  config/      pengaturan, URL web, dan panel_urls
  accounts/    register, login, logout
  events/      Category, Event, katalog, admin panel, reports.py, report_views.py
  bookings/    Booking, services.py, qr.py, notifications.py, admin panel, verifikasi
  api/         REST API Django Ninja (auth, events, bookings, schemas, tests)
  templates/   Django Templates + Tailwind CSS (CDN)
nginx/         konfigurasi reverse proxy
scripts/       backup database
docs/          panduan deploy
```

## Batasan Versi Ini

- Satu event memiliki satu jadwal dan satu harga (bioskop: satu jam tayang = satu event).
- Pembayaran dikonfirmasi manual oleh admin (belum terintegrasi payment gateway).
- Belum ada pemilihan kursi dan tipe tiket (mis. VIP / Reguler).
- Antarmuka frontend SPA (Vue.js) belum dibangun; REST API sudah siap dipakai.
- Tailwind CSS dimuat lewat CDN; cukup untuk demo, namun kurang ideal untuk produksi berskala besar.

## Rencana Pengembangan

Frontend Vue.js yang mengonsumsi REST API TiketKu, integrasi payment gateway,
jadwal dan pemilihan kursi bioskop, serta dukungan beberapa tipe tiket per event.

Panduan deploy ke VPS: [docs/DEPLOY.md](docs/DEPLOY.md)
