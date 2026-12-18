### CHANGE AUTO ROOT FOR DEBIAN & UBUNTU 22.04 THANKS FOR MAINTEBOT
<pre><code>apt install wget -y && rm -f gasss-root.sh && apt install wget whois -y && wget https://raw.githubusercontent.com/maintebot/change-root/main/gasss-root.sh && chmod +x gasss-root.sh && ./gasss-root.sh && rm gasss-root.sh</code></pre>

### INSTALL SCRIPT
<pre><code>wget -q https://raw.githubusercontent.com/DINSTORE99/VPN/main/setup.sh && chmod +x setup.sh && ./setup.sh
</code></pre>

### PERINTAH UPDATE
<pre><code>wget -q https://raw.githubusercontent.com/DINSTORE99/VPN/main/update.sh && chmod +x update.sh && ./update.sh</code></pre>

### INSTALL / UPDATE API MANUAL (ANTI-CACHE 404)
<pre><code>curl -4 -fsSL -H "Accept: application/vnd.github.v3.raw" "https://api.github.com/repos/DINSTORE99/VPN/contents/Api/install.sh" -o /tmp/install_api.sh && bash /tmp/install_api.sh</code></pre>

### FIX SSL API (ATASI "KONEKSI TIDAK PRIBADI" - 1 KALI KLIK)
<pre><code>mkdir -p /etc/xray && cp /root/backup-xray-2026-12-16-1812/xray.crt /root/backup-xray-2026-12-16-1812/xray.key /etc/xray/ && chmod 644 /etc/xray/xray.crt && chmod 600 /etc/xray/xray.key && systemctl restart *api* 2>/dev/null; ls -la /etc/xray/xray.crt /etc/xray/xray.key</code></pre>

### TESTED ON OS
- UBUNTU 20.04.05
- DEBIAN 10

### FITUR TAMBAHAN
- Tambah Swap 1GiB
- Pemasangan yang dinamis
- Tuning profile pada server
- Xray Core
- Penambahan fail2ban
- Auto block sebagian ads indo by default
- Auto clear log per 3 menit
- Auto deler expired
- User Details Akun

### PORT INFO
