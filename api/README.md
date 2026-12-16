# DIN VPN API + Web Dashboard

API dan dashboard diinstal otomatis oleh `setup.sh` dari folder `api/`.

- Dashboard: `http://DOMAIN-ATAU-IP-VPS:8080/`
- API key: `/etc/din-vpn/api.key` (permission 600)
- Service: `din-vpn-api.service`
- Perintah manager: `api`

Menu manager: ON, OFF, RESTART, STATUS, SHOW KEY, LOGS. API key dapat diganti dari Settings dashboard atau dibuat manual melalui endpoint terautentikasi `POST /api/auth/rotate`.

Endpoint yang disediakan: `/api/status`, `/api/info`, `/api/accounts`, `/api/accounts/ssh`, `/api/accounts/vmess`, `/api/accounts/vless`, `/api/accounts/trojan`.

Semua endpoint data membutuhkan `Authorization: Bearer API_KEY`. Endpoint verifikasi login menerima key pada body JSON. Dashboard tidak menyimpan key ke localStorage; key hanya berada di memori tab selama sesi.

Catatan integrasi: paket menu utama di `Cdy/menu.zip` terenkripsi dan di-deploy sebagai binary menu. Karena itu perintah `api` ditambahkan sebagai command terminal terpisah; nomor pilihan pada menu interaktif terenkripsi belum diubah. Data akun yang ditampilkan adalah hasil pembacaan konfigurasi lokal dan bersifat read-only. Fitur create/delete akun belum disediakan.

Untuk akses melalui internet, batasi port 8080 ke IP admin atau pasang reverse proxy HTTPS. Jangan membuka API HTTP tanpa TLS ke jaringan publik.
