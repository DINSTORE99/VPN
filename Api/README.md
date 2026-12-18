# REST API & Web Panel (KYT API)

REST API untuk mengelola akun SSH, VMess, VLESS dan Trojan dari website atau bot, plus web panel untuk
melihat endpoint dan hasil responsnya langsung dari browser.

- Terpasang **otomatis** saat `setup.sh` dan saat `update.sh` (menu 8 UPDATE SCRIPT).
- Berjalan sebagai service `kyt-api`, lewat **HTTPS**, port bawaan **2096**.
- Tidak butuh paket tambahan: hanya Python 3.7+ bawaan sistem.
- Setiap VPS punya **API key sendiri** yang dibuat otomatis saat install (`din` + 24 karakter acak).

> Kenapa bukan 8443? Port 8443 sudah dipakai NoobzVPN (TCP_SSL) di script ini. Port 2096 bebas dan juga
> termasuk port HTTPS yang diizinkan Cloudflare. Port bisa diganti kapan saja lewat menu `12`.

## Mulai cepat

1. Install atau update script seperti biasa. Di akhir proses, URL dan API key ditampilkan.
2. Lihat lagi kapan saja dengan perintah `apikey` di VPS.
3. Buka `https://DOMAIN:2096` di browser, isi **domain**, **port** dan **API key**, lalu klik Masuk.
4. Buka port `2096/TCP` di firewall provider VPS kalau provider kamu memakai firewall. Script ini sendiri tidak
   memasang aturan yang memblokir port tersebut.

Contoh pemanggilan dari terminal:

```bash
curl -k -H "X-API-Key: din****" https://vpn.contoh.com:2096/api/status
```

`-k` hanya perlu bila server memakai sertifikat self-signed (lihat bagian Sertifikat).

## Autentikasi

Semua endpoint di bawah `/api` wajib memakai key. Cara kirim:

| Cara | Contoh |
|---|---|
| Header (disarankan) | `X-API-Key: <key>` |
| Bearer | `Authorization: Bearer <key>` |
| Query string (kurang aman, masuk log proxy) | `?key=<key>` |

Key salah: `401`. Setelah **8 kali salah dalam 5 menit** dari satu IP, IP itu diblokir **10 menit** (`429`, ada
header `Retry-After`), walaupun nanti memakai key yang benar.

## Endpoint

| Method | Path | Fungsi |
|---|---|---|
| GET | `/api` | Daftar endpoint |
| GET | `/api/status` | Status layanan (xray, nginx, haproxy, ssh, dropbear, ws, api) |
| GET | `/api/info` | Informasi VPS dan jumlah akun |
| GET | `/api/ssh` | Daftar akun SSH |
| GET | `/api/vmess` | Daftar akun VMess |
| GET | `/api/vless` | Daftar akun VLESS |
| GET | `/api/trojan` | Daftar akun Trojan |
| GET | `/api/account` | Detail satu akun beserta link (`?type=vmess&user=budi`) |
| POST | `/api/create` | Buat akun |
| POST | `/api/trial` | Buat akun trial (terhapus otomatis) |
| DELETE | `/api/delete` | Hapus akun (`POST` juga diterima untuk klien yang tidak bisa `DELETE`) |

Body untuk `POST`/`DELETE` berupa JSON (`Content-Type: application/json`). Format form biasa
(`application/x-www-form-urlencoded`) juga diterima.

### Daftar akun: `GET /api/ssh|vmess|vless|trojan`

| Parameter | Keterangan |
|---|---|
| `search` | Cari username (mengandung teks ini) |
| `limit` | Jumlah data, 1 sampai 1000, bawaan 100 |
| `offset` | Lewati sekian data pertama |

### Buat akun: `POST /api/create`

| Field | Wajib | Keterangan |
|---|---|---|
| `type` | ya | `ssh`, `vmess`, `vless` atau `trojan` |
| `user` | ya | 1 sampai 32 karakter: huruf, angka, underscore. Tidak boleh sama dengan akun lain, termasuk beda protokol |
| `days` | tidak | Masa aktif dalam hari, 1 sampai 3650, bawaan 30 |
| `quota` | tidak | Kuota GB, `0` = tanpa batas, bawaan 0. Tidak berlaku untuk SSH |
| `ip_limit` | tidak | Batas IP bersamaan, `0` = tanpa batas, bawaan 0 |
| `password` | tidak | Khusus SSH, 1 sampai 64 karakter. Kosong = dibuat acak |

```bash
curl -X POST https://vpn.contoh.com:2096/api/create \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"type":"vmess","user":"budi","days":30,"quota":10,"ip_limit":2}'
```

Respons `201`:

```json
{
  "ok": true,
  "type": "vmess",
  "user": "budi",
  "uuid": "f9e15a8a-96f3-4871-8129-72d91125fbd8",
  "domain": "vpn.contoh.com",
  "created": "2026-12-18",
  "expired": "2027-01-17",
  "quota_gb": 10,
  "ip_limit": 2,
  "link_tls": "vmess://eyJ2Ijog...",
  "link_nontls": "vmess://eyJ2Ijog...",
  "link_grpc": "vmess://eyJ2Ijog...",
  "ports": { "tls": 443, "nontls": 80, "grpc": 443 },
  "page": "https://vpn.contoh.com:81/vmess-budi.txt",
  "days": 30
}
```

Untuk SSH, respons berisi `password`, `ip`, `ssh_ws`, `ssh_ssl`, `ssh_udp` dan daftar `ports` (bukan `uuid` dan
link).

### Trial: `POST /api/trial`

| Field | Wajib | Keterangan |
|---|---|---|
| `type` | ya | `ssh`, `vmess`, `vless` atau `trojan` |
| `minutes` | tidak | Durasi menit, 1 sampai 1440, bawaan 60 |
| `quota` | tidak | Kuota GB, bawaan 1 |
| `ip_limit` | tidak | Batas IP, bawaan 2 |

Username dibuat otomatis (`Trial-XXXXX`, untuk SSH `trial-xxxxx`). Respons sama seperti `create` ditambah
`"trial": true`, `"minutes"` dan `"expires_at"`. Akun dihapus otomatis oleh API (dicek tiap 20 detik) begitu
waktunya habis. Di daftar akun, trial ditandai `"trial": true`. Maksimal 300 trial aktif.

### Hapus akun: `DELETE /api/delete`

```bash
curl -X DELETE https://vpn.contoh.com:2096/api/delete \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"type":"vmess","user":"budi"}'
```

```json
{ "ok": true, "type": "vmess", "user": "budi", "uuid": "f9e15a8a-...", "expired": "2027-01-17", "deleted": true }
```

Akun yang dihapus juga dicatat di `/etc/xray/.userall.db`, sama seperti menu bawaan, jadi masih bisa dipulihkan
lewat menu recover.

### Status dan info

`GET /api/status` mengembalikan `services.<nama>.active` (true/false) dan `all_active`.
`GET /api/info` mengembalikan `ip`, `domain`, `isp`, `city`, `os`, `cpu_cores`, `load`, `ram_*`, `disk`, `uptime`
dan `accounts` (jumlah per tipe).

## Kode status

| Kode | Arti |
|---|---|
| 200 / 201 | Berhasil / akun dibuat |
| 400 | Parameter salah atau kurang (`error` menjelaskan) |
| 401 | API key salah atau tidak ada |
| 404 | Endpoint atau akun tidak ditemukan |
| 405 | Method tidak diizinkan untuk endpoint itu |
| 409 | Username sudah dipakai |
| 413 | Body lebih dari 64 KB |
| 429 | Terlalu banyak percobaan key salah, atau trial aktif sudah 300 |
| 500 | Kesalahan server (mis. xray gagal restart). Perubahan dikembalikan otomatis |

Semua error berbentuk `{"ok": false, "error": "pesan", "code": "kode_singkat"}`.

## Dipakai dari website

Panggil API dari **backend** website (PHP, Node, dll) dan simpan key di sisi server. Jangan menaruh key di
JavaScript halaman publik: siapa pun yang membuka halaman bisa mengambilnya, lalu membuat atau menghapus akun.

PHP:

```php
$ch = curl_init("https://vpn.contoh.com:2096/api/trial");
curl_setopt_array($ch, [
  CURLOPT_RETURNTRANSFER => true,
  CURLOPT_POST => true,
  CURLOPT_HTTPHEADER => ["X-API-Key: " . getenv("VPN_API_KEY"), "Content-Type: application/json"],
  CURLOPT_POSTFIELDS => json_encode(["type" => "vmess", "minutes" => 60]),
]);
$akun = json_decode(curl_exec($ch), true);
```

Node:

```js
const res = await fetch("https://vpn.contoh.com:2096/api/create", {
  method: "POST",
  headers: { "X-API-Key": process.env.VPN_API_KEY, "Content-Type": "application/json" },
  body: JSON.stringify({ type: "vless", user: "pelanggan1", days: 30, quota: 20, ip_limit: 2 }),
});
const akun = await res.json();
```

CORS diaktifkan (`Access-Control-Allow-Origin: *`) supaya halaman admin pribadi yang kamu buat sendiri bisa
memanggil API langsung dari browser.

## Menu di terminal VPS

Menu utama menampilkan status `API` di baris layanan, serta baris `API` (port, ON/OFF) dan `AUTH KEY`
(disamarkan, contoh `din****ranodm`).

| Perintah | Fungsi |
|---|---|
| `menu`, lalu `12` (atau perintah `api`) | API MANAGER: ON/OFF, ganti key manual, generate key baru, lihat key lengkap, ganti port, restart |
| `apikey` | Tampilkan URL dan key lengkap |
| `apikey -q` | Hanya key, untuk dipakai di skrip |

Mengganti key langsung berlaku tanpa restart. Web panel yang sedang terbuka otomatis keluar dan meminta login
ulang. Kalau API dimatikan lewat menu, statusnya tetap OFF setelah update atau reboot.

## Catatan operasional

- **xray di-restart** setiap akun dibuat atau dihapus, sama seperti menu bawaan. Koneksi yang sedang berjalan
  terputus sesaat. Kalau xray gagal start, perubahan config dikembalikan dan API membalas `500`.
- **Sertifikat**: API memakai sertifikat domain (`/etc/xray/xray.crt` dan `xray.key`) dan memuat ulang otomatis
  saat diperbarui. Kalau berkas itu tidak ada, dibuat sertifikat self-signed (browser akan memberi peringatan).
- **Cloudflare**: kalau domain VPS berstatus DNS only (awan abu-abu), port apa pun bisa dipakai. Kalau diproxy
  (awan oranye), gunakan port HTTPS yang didukung Cloudflare (2096 sudah cocok, SSL/TLS mode Full). Perlu diingat,
  batas percobaan key salah dihitung per IP yang terlihat server, yaitu IP Cloudflare kalau lewat proxy.
- **Akun SSH**: API hanya mengelola akun yang dibuat lewat script ini (UID 1000 ke atas, shell `/bin/false`).
  User admin atau user bawaan provider tidak bisa dilihat atau dihapus lewat API.
- **Log**: `journalctl -u kyt-api -n 50 --no-pager`. API key tidak pernah ditulis ke log.
- **Mematikan API sepenuhnya**: menu `12` lalu `1`, atau `systemctl disable --now kyt-api`.

## Berkas

| Berkas | Isi |
|---|---|
| `Api/api.py` | Server API dan web panel (Python standar) |
| `Api/index.html` | Halaman web panel |
| `Api/install.sh` | Pemasang/pembaruan otomatis (dipanggil `setup.sh` dan `update.sh`) |
| `/usr/local/kyt/api/` | Lokasi terpasang di VPS |
| `/etc/kyt/api.key` | API key (izin 600) |
| `/etc/kyt/api.port` | Port API |
| `/etc/kyt/api/trials.json` | Daftar trial yang menunggu dihapus |
