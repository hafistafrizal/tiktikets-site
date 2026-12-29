# TiketKu: Website Pemesanan Tiket

Platform pemesanan tiket konser, festival, event, dan bioskop dalam satu sistem.
Dibuat dengan Django, PostgreSQL, Docker Compose, dan Nginx, lengkap dengan REST API
(Django Ninja) dan dokumentasi Swagger.

Kategori tugas: **Layanan pemesanan dan pengelolaan kegiatan**.
Entitas berelasi: `User`, `Category`, `Event`, `Booking`.

## Fitur

**Pengunjung**
- Katalog event dengan filter kategori, pencarian, dan pagination
- Detail event: jadwal, lokasi, harga, sisa kuota, dan keadaan penjualan
  (belum dibuka, dibuka, ditutup, habis, atau dibatalkan)
- Daftar, masuk, keluar
- Checkout, kode booking unik, riwayat tiket, pembatalan pesanan
- Halaman tiket yang bisa dicetak, dengan QR code (hanya untuk tiket lunas)
- Email notifikasi: pesanan dibuat, pembayaran dikonfirmasi, pesanan atau event dibatalkan

**Admin** (`/admin-panel/`)
- Dashboard: total event, tiket terjual, pendapatan, transaksi menunggu
- Kelola kategori dan event (termasuk upload poster dan jendela penjualan)
- **Batalkan event**: semua pesanan aktif ikut dibatalkan, kuota kembali, pembeli diberi tahu
- Kelola transaksi: tandai lunas atau batalkan
- Verifikasi tiket lewat kode booking atau QR
- Laporan penjualan per event dan ekspor CSV

**REST API** (`/api/`, dokumentasi Swagger di `/api/docs`)
- Katalog event dan kategori
- Daftar, masuk, keluar, dan status login
- Buat pesanan, daftar pesanan saya, detail, dan batalkan

## Aturan Bisnis

- **Kuota aman dari balapan.** Setiap perubahan kuota memakai `transaction.atomic()` dan
  `select_for_update()`, sehingga tiket tidak bisa terjual melebihi kuota walau dipesan bersamaan.
- **Satu sumber aturan.** Situs, admin panel, dan API semuanya memanggil `app/bookings/services.py`.
- **Status pesanan:** `pending` menjadi `paid` atau `cancelled`; `paid` menjadi `cancelled`;
  `cancelled` bersifat final. Pembatalan mengembalikan kuota tepat satu kali.
- **Batas waktu bayar.** Pesanan `pending` kedaluwarsa setelah 30 menit (dapat diatur) dan
  dibatalkan otomatis lewat `manage.py expire_bookings`.
- **Siklus hidup event.**
  - `is_active` = tampil di katalog. Tidak aktif berarti draf.
  - `status` = `published` atau `cancelled`. Hanya berubah lewat fitur batalkan event.
  - `sale_start` dan `sale_end` (opsional) membatasi jendela penjualan.
  - `Event.sales_state()` menentukan apakah event bisa dipesan: `open`, `sold_out`, `not_started`,
    `closed`, `started`, `cancelled`, atau `hidden`.
- **Pembayaran dikonfirmasi manual** oleh admin. Belum ada payment gateway.
- **Harga disimpan pada pesanan** (`unit_price`), jadi perubahan harga event tidak memengaruhi pesanan lama.
- **Pendapatan dan tiket terjual** hanya dihitung dari pesanan lunas.
- **Pembatasan percobaan login.** Setelah 5 kali gagal untuk kombinasi username dan alamat IP,
  akses dikunci 15 menit. Berlaku untuk halaman masuk situs, `/admin/`, dan API.

## Menjalankan (Docker)

Prasyarat: Docker Desktop.

```bash
cp .env.example .env        # lalu isi SECRET_KEY dan POSTGRES_PASSWORD
docker compose up -d --build
docker compose exec app python manage.py createsuperuser
docker compose exec app python manage.py seed_data   # data contoh (opsional)
```

Buka http://localhost. Admin panel di http://localhost/admin-panel/ (akun staf),
Django admin di http://localhost/admin/, Swagger di http://localhost/api/docs.

Membuat `SECRET_KEY`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Jika port 80 dipakai program lain, ubah `"80:80"` menjadi `"8080:80"` di `docker-compose.yml`
dan set `CSRF_TRUSTED_ORIGINS=http://localhost:8080` di `.env`.

Untuk pengembangan, buat `docker-compose.override.yml` (tidak ikut Git) agar folder `app/`
terhubung ke container dan kode termuat ulang otomatis.

### Variabel `.env`

| Variabel | Fungsi | Bawaan |
|---|---|---|
| `SECRET_KEY` | Kunci rahasia Django (wajib, beda di server) | tidak ada |
| `DEBUG` | Mode debug | `False` |
| `ALLOWED_HOSTS` | Host yang diizinkan, dipisah koma | `localhost,127.0.0.1` |
| `CSRF_TRUSTED_ORIGINS` | Asal tepercaya untuk CSRF, lengkap dengan `http://` atau `https://` | kosong |
| `SECURE_COOKIES`, `SECURE_SSL_REDIRECT`, `SECURE_HSTS_SECONDS` | Aktifkan setelah HTTPS terpasang | `False`, `False`, `0` |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Database (wajib) | tidak ada |
| `POSTGRES_HOST`, `POSTGRES_PORT` | Alamat database | `db`, `5432` |
| `BOOKING_EXPIRY_MINUTES` | Batas waktu bayar | `30` |
| `SITE_URL` | Alamat dasar untuk tautan di email | `http://localhost` |
| `EMAIL_BACKEND`, `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL` | Pengiriman email | email dicetak di log |
| `AXES_FAILURE_LIMIT`, `AXES_COOLOFF_MINUTES` | Batas gagal login dan lama penguncian | `5`, `15` |

## REST API

Dokumentasi interaktif: `/api/docs`. Spesifikasi: `/api/openapi.json`.

| Endpoint | Fungsi | Login |
|---|---|---|
| `GET /api/categories` | Daftar kategori | tidak |
| `GET /api/events` | Daftar event (`category`, `q`, `page`, `page_size`) | tidak |
| `GET /api/events/{id}` | Detail event | tidak |
| `GET /api/auth/csrf` | Ambil token CSRF | tidak |
| `GET /api/auth/me` | Status login | tidak |
| `POST /api/auth/register` | Daftar | tidak |
| `POST /api/auth/login` | Masuk | tidak |
| `POST /api/auth/logout` | Keluar | ya |
| `POST /api/bookings` | Buat pesanan | ya |
| `GET /api/bookings` | Pesanan saya (`status`, `page`, `page_size`) | ya |
| `GET /api/bookings/{id}` | Detail pesanan saya | ya |
| `POST /api/bookings/{id}/cancel` | Batalkan pesanan yang menunggu | ya |

Cara autentikasi: sesi cookie yang sama dengan situs, ditambah token CSRF.
Ambil token dari `GET /api/auth/csrf`, lalu kirim di header `X-CSRFToken` pada setiap permintaan POST.

Kode hasil: `200`/`201` berhasil, `400` aturan bisnis (pesan di `detail`), `401` belum masuk,
`403` token CSRF salah, `404` tidak ditemukan atau bukan milik Anda, `422` format input salah,
`429` terlalu banyak percobaan login.

Catatan: waktu dalam API berformat UTC (akhiran `Z`). Harga dikirim sebagai angka Rupiah.

## Menjalankan Tes

```bash
docker compose exec app python manage.py test --noinput
```

Tes mencakup perhitungan kuota, validasi input, status pesanan, siklus hidup event dan pembatalan event,
hak akses halaman dan API, perlindungan CSRF, pembatasan login, email notifikasi, laporan dan CSV,
dan pembelian bersamaan (beberapa thread berebut tiket terakhir).

Catatan untuk penulis tes: gunakan `client.force_login(user)`, bukan `client.login(...)`.

## Perintah Berguna

| Tujuan | Perintah |
|---|---|
| Batalkan pesanan kedaluwarsa | `docker compose exec app python manage.py expire_bookings` |
| Isi data contoh | `docker compose exec app python manage.py seed_data` |
| Buka kunci login | `docker compose exec app python manage.py axes_reset` |
| Migrasi setelah ubah model | `makemigrations` lalu `migrate` (lewat `docker compose exec app python manage.py ...`) |
| Log aplikasi | `docker compose logs -f app` |
| Backup database | `scripts/backup.sh` (Linux) |

## Struktur Proyek

```text
app/
  config/      pengaturan, routing, respons penguncian login
  accounts/    daftar, masuk, keluar, dekorator staf
  events/      Category, Event, katalog, admin panel (event, kategori, laporan)
  bookings/    Booking, services.py (semua aturan kuota), email, QR, admin panel (transaksi, verifikasi)
  api/         REST API (Django Ninja): katalog, autentikasi, pemesanan
  templates/   Django Templates + Tailwind CSS (CDN)
nginx/         konfigurasi reverse proxy
scripts/       backup database
```

## Keamanan

- Token CSRF pada semua POST, termasuk API.
- Halaman admin dilindungi dekorator staf di setiap view.
- Pesanan milik orang lain dijawab 404 (tidak membocorkan keberadaan).
- Pembatasan percobaan login per username dan alamat IP (django-axes).
- Alamat IP pengunjung dibaca dari header `X-Real-IP` yang diisi Nginx. Karena itu container aplikasi
  tidak boleh dibuka langsung ke internet; satu-satunya pintu masuk adalah Nginx.
- Rahasia hanya di `.env`, yang tidak ikut Git.

## Batasan Versi Ini

- Satu event memiliki satu jadwal dan satu harga (bioskop: satu jam tayang = satu event).
- Pembayaran dikonfirmasi manual, belum ada payment gateway dan belum ada catatan pembayaran terpisah.
- Satu pesanan memiliki satu kode (belum ada tiket individual dan check-in).
- Email dikirim langsung saat permintaan diproses, belum lewat antrean latar belakang.
- Baru dua peran (pembeli dan staf). Peran Penyelenggara (EO) belum ada, jadi semua event dikelola staf.
- Belum ada lupa kata sandi dan profil pengguna.
- API belum mencakup sisi admin.
- Tailwind dimuat lewat CDN, cukup untuk demo.
- Belum di-deploy ke server publik.

## Rencana Pengembangan

Urutan yang direncanakan: **tiga peran** (Pembeli, Penyelenggara/EO, Admin Platform) dengan kepemilikan event,
pembayaran tercatat (unggah bukti, verifikasi, refund), tiket individual dan check-in, jejak audit dan manajemen
pengguna, akun (lupa dan ganti kata sandi, profil), API penyelenggara dan admin, lalu frontend Vue yang memakai API
ini. Rincian dan keputusan arsitektur ada di [Blueprint_Tiket_App.md](Blueprint_Tiket_App.md).