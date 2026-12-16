#!/usr/bin/env python3
"""
vpn-api: REST API kecil untuk mengelola akun skrip VPN (SSH, VMess, VLESS, Trojan).

- Hanya memakai library standar Python 3 (tanpa pip).
- Autentikasi pakai API key (header X-API-Key atau Authorization: Bearer).
- Format file/database sama persis dengan menu bawaan (add-ssh, add-vme, dst),
  jadi akun yang dibuat lewat API tetap muncul di menu, bot, dan auto-delete expired.

Pemakaian:
  vpn-api serve [--host 127.0.0.1] [--port 8787]
  vpn-api keys new <label>      # buat key baru (ditampilkan SEKALI)
  vpn-api keys list
  vpn-api keys revoke <id>
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import pwd
import re
import secrets
import subprocess
import sys
import threading
import time
import uuid as uuidlib
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urlparse

# ---------------------------------------------------------------- konfigurasi
ROOT = os.environ.get("VPN_API_ROOT", "")          # prefix path (untuk testing)
DRY = os.environ.get("VPN_API_DRY_RUN") == "1"      # jangan jalankan useradd/systemctl


def P(path):
    return ROOT + path


KEYS_FILE = P("/etc/vpn-api/keys.json")
XRAY_CFG = P("/etc/xray/config.json")
DOMAIN_FILE = P("/etc/xray/domain")
SSH_DB = P("/etc/ssh/.ssh.db")
SSH_LIMIT_DIR = P("/etc/kyt/limit/ssh/ip")

XRAY_PROTOS = {
    "vmess": {
        "db": P("/etc/vmess/.vmess.db"),
        "quota_dir": P("/etc/vmess"),
        "limit_dir": P("/etc/kyt/limit/vmess/ip"),
        "prefix": "###",
        "markers": ["#vmess", "#vmessgrpc"],
        "entry": lambda u, uid: '},{"id": "%s","alterId": 0,"email": "%s"' % (uid, u),
    },
    "vless": {
        "db": P("/etc/vless/.vless.db"),
        "quota_dir": P("/etc/vless"),
        "limit_dir": P("/etc/kyt/limit/vless/ip"),
        "prefix": "#&",
        "markers": ["#vless", "#vlessgrpc"],
        "entry": lambda u, uid: '},{"id": "%s","email": "%s"' % (uid, u),
    },
    "trojan": {
        "db": P("/etc/trojan/.trojan.db"),
        "quota_dir": P("/etc/trojan"),
        "limit_dir": P("/etc/kyt/limit/trojan/ip"),
        "prefix": "#!",
        "markers": ["#trojanws", "#trojangrpc"],
        "entry": lambda u, uid: '},{"password": "%s","email": "%s"' % (uid, u),
    },
}
ALL_PROTOS = ["ssh"] + list(XRAY_PROTOS)

SSH_PORTS = {"ssh_ws_tls": 443, "ssh_ws_nontls": 8880, "ovpn_ssl_tcp": 1194, "slowdns": 5300}

USER_RE = re.compile(r"^[a-z][a-z0-9_]{2,19}$")
PASS_RE = re.compile(r"^[A-Za-z0-9@#%^_+=.\-]{4,32}$")
MAX_BODY = 4096
LOCK = threading.Lock()          # semua operasi tulis diserialkan
DRY_USERS = set()                # simulasi user sistem saat DRY_RUN
FAILS = {}                       # rate limit auth gagal per IP


class ApiError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code, self.msg = code, msg


# ---------------------------------------------------------------- util sistem
def run(cmd, stdin=None, check=True, timeout=30):
    if DRY:
        return subprocess.CompletedProcess(cmd, 0, "", "")
    r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        raise ApiError(500, "perintah gagal: %s" % cmd[0])
    return r


def sys_user_exists(name):
    if DRY:
        return name in DRY_USERS
    try:
        pwd.getpwnam(name)
        return True
    except KeyError:
        return False


def read_lines(path):
    try:
        with open(path, "r") as f:
            return f.read().split("\n")
    except FileNotFoundError:
        return []


def write_atomic(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp-%d" % os.getpid()
    with open(tmp, "w") as f:
        f.write(text)
    if mode is None and os.path.exists(path):
        mode = os.stat(path).st_mode & 0o777
    os.chmod(tmp, mode if mode is not None else 0o644)
    os.replace(tmp, path)


def db_remove(path, prefix, user):
    lines = read_lines(path)
    keep = []
    for ln in lines:
        p = ln.split()
        if len(p) >= 2 and p[0] == prefix and p[1] == user:
            continue
        keep.append(ln)
    if keep != lines:
        write_atomic(path, "\n".join(keep))


def db_append(path, line):
    lines = [l for l in read_lines(path)]
    while lines and lines[-1] == "":
        lines.pop()
    lines.append(line)
    write_atomic(path, "\n".join(lines) + "\n")


def get_domain():
    d = "\n".join(read_lines(DOMAIN_FILE)).strip()
    return d or "domain-belum-diatur"


def exp_date(days):
    return (date.today() + timedelta(days=days)).strftime("%Y-%m-%d")


# ---------------------------------------------------------------- validasi input
def v_user(body, required=True):
    u = body.get("username")
    if u is None and not required:
        return None
    if not isinstance(u, str) or not USER_RE.match(u):
        raise ApiError(400, "username: huruf kecil/angka/_ , diawali huruf, 3-20 karakter")
    return u


def v_int(body, key, default, lo, hi):
    v = body.get(key, default)
    if isinstance(v, bool):
        raise ApiError(400, "%s harus angka" % key)
    try:
        v = int(v)
    except (TypeError, ValueError):
        raise ApiError(400, "%s harus angka" % key)
    if not lo <= v <= hi:
        raise ApiError(400, "%s harus %d-%d" % (key, lo, hi))
    return v


def v_pass(body):
    p = body.get("password")
    if p is None:
        return secrets.token_urlsafe(9).replace("-", "x").replace("_", "y")
    if not isinstance(p, str) or not PASS_RE.match(p):
        raise ApiError(400, "password: 4-32 karakter, tanpa spasi/titik dua")
    return p


def v_proto(p):
    if p not in ALL_PROTOS:
        raise ApiError(404, "protokol tidak dikenal (%s)" % ", ".join(ALL_PROTOS))
    return p


def check_user_arg(u):
    if not USER_RE.match(u):
        raise ApiError(400, "username tidak valid")
    return u


# ---------------------------------------------------------------- SSH
def ssh_records():
    out = {}
    for ln in read_lines(SSH_DB):
        p = ln.split()
        if len(p) >= 6 and p[0] == "#ssh#":
            try:
                exp = datetime.strptime(" ".join(p[5:]), "%d %b, %Y").strftime("%Y-%m-%d")
            except ValueError:
                exp = " ".join(p[5:])
            out[p[1]] = {"username": p[1], "password": p[2], "quota_gb": p[3],
                         "ip_limit": p[4], "expired": exp}
    return out


def ssh_view(rec):
    d = dict(rec)
    d.update({"protocol": "ssh", "host": get_domain(), "ports": SSH_PORTS})
    return d


def ssh_create(user, pw, days, iplimit, quota):
    if sys_user_exists(user) or user in ssh_records():
        raise ApiError(409, "username sudah ada")
    exp = exp_date(days)
    run(["useradd", "-e", exp, "-s", "/bin/false", "-M", user])
    if DRY:
        DRY_USERS.add(user)
    run(["chpasswd"], stdin="%s:%s\n" % (user, pw))
    if iplimit > 0:
        os.makedirs(SSH_LIMIT_DIR, exist_ok=True)
        write_atomic(os.path.join(SSH_LIMIT_DIR, user), "%d\n" % iplimit)
    if quota > 0:
        write_atomic(P("/etc/ssh/") + user, "%d\n" % (quota * 1024 ** 3))
    shown = datetime.strptime(exp, "%Y-%m-%d").strftime("%d %b, %Y")
    db_append(SSH_DB, "#ssh# %s %s %d %d %s" % (user, pw, quota, iplimit, shown))
    return ssh_records()[user]


def ssh_delete(user):
    recs = ssh_records()
    if user not in recs and not sys_user_exists(user):
        raise ApiError(404, "akun tidak ditemukan")
    if user not in recs:
        raise ApiError(404, "akun tidak dikelola oleh skrip VPN")   # lindungi user sistem
    run(["userdel", user], check=False)
    DRY_USERS.discard(user)
    db_remove(SSH_DB, "#ssh#", user)
    for f in (P("/etc/ssh/") + user, os.path.join(SSH_LIMIT_DIR, user)):
        try:
            os.remove(f)
        except FileNotFoundError:
            pass


def ssh_renew(user, days):
    recs = ssh_records()
    if user not in recs:
        raise ApiError(404, "akun tidak ditemukan")
    try:
        cur = datetime.strptime(recs[user]["expired"], "%Y-%m-%d").date()
    except ValueError:
        cur = date.today()
    new = max(cur, date.today()) + timedelta(days=days)
    run(["usermod", "-e", new.strftime("%Y-%m-%d"), user])
    r = recs[user]
    db_remove(SSH_DB, "#ssh#", user)
    db_append(SSH_DB, "#ssh# %s %s %s %s %s" % (user, r["password"], r["quota_gb"],
                                                 r["ip_limit"], new.strftime("%d %b, %Y")))
    return ssh_records()[user]


# ---------------------------------------------------------------- Xray
def xray_accounts(proto):
    """Baca akun dari config.json (sumber kebenaran, sama seperti menu bawaan)."""
    cfg = XRAY_PROTOS[proto]
    pre = cfg["prefix"] + " "
    lines = read_lines(XRAY_CFG)
    found = {}
    for i, ln in enumerate(lines):
        if ln.startswith(pre):
            p = ln.split()
            if len(p) >= 3 and i + 1 < len(lines):
                m = re.search(r'"(?:id|password)":\s*"([^"]+)"', lines[i + 1])
                found.setdefault(p[1], {"username": p[1], "expired": p[2],
                                        "uuid": m.group(1) if m else None})
    meta = {}
    for ln in read_lines(cfg["db"]):
        p = ln.split()
        if len(p) >= 6 and p[0] == "###":
            meta[p[1]] = {"quota_gb": p[4], "ip_limit": p[5]}
    for u, rec in found.items():
        rec.update(meta.get(u, {"quota_gb": "0", "ip_limit": "0"}))
    return found


def xray_links(proto, rec):
    d, u, uid = get_domain(), rec["username"], rec["uuid"]
    tag = quote(u)

    def vm(port, net, path, tls):
        j = {"v": "2", "ps": u, "add": d, "port": str(port), "id": uid, "aid": "0",
             "net": net, "path": path, "type": "none", "host": d, "tls": tls}
        return "vmess://" + base64.b64encode(json.dumps(j, separators=(",", ":")).encode()).decode()

    if proto == "vmess":
        return {"ws_tls": vm(443, "ws", "/vmess", "tls"),
                "ws_nontls": vm(80, "ws", "/vmess", "none"),
                "grpc": vm(443, "grpc", "vmess-grpc", "tls")}
    if proto == "vless":
        return {"ws_tls": "vless://%s@%s:443?path=/vless&security=tls&encryption=none&type=ws#%s" % (uid, d, tag),
                "ws_nontls": "vless://%s@%s:80?path=/vless&encryption=none&type=ws#%s" % (uid, d, tag),
                "grpc": "vless://%s@%s:443?mode=gun&security=tls&encryption=none&type=grpc&serviceName=vless-grpc&sni=%s#%s" % (uid, d, d, tag)}
    return {"ws_tls": "trojan://%s@%s:443?path=%%2Ftrojan-ws&security=tls&host=%s&type=ws&sni=%s#%s" % (uid, d, d, d, tag),
            "ws_nontls": "trojan://%s@%s:80?path=%%2Ftrojan-ws&security=none&host=%s&type=ws#%s" % (uid, d, d, tag),
            "grpc": "trojan://%s@%s:443?mode=gun&security=tls&type=grpc&serviceName=trojan-grpc&sni=%s#%s" % (uid, d, d, tag)}


def xray_view(proto, rec):
    d = dict(rec)
    d.update({"protocol": proto, "host": get_domain(), "links": xray_links(proto, rec)})
    return d


def xray_test(path):
    """True/False hasil `xray -test`; None bila tidak bisa dites."""
    if DRY:
        return None
    try:
        r = subprocess.run(["xray", "run", "-test", "-config", path],
                           capture_output=True, text=True, timeout=20)
        return r.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None


def xray_apply(new_lines):
    """Tulis config baru dengan backup; rollback bila xray -test gagal."""
    old = open(XRAY_CFG).read()
    baseline = xray_test(XRAY_CFG)
    write_atomic(XRAY_CFG, "\n".join(new_lines))
    if baseline is True and xray_test(XRAY_CFG) is False:
        write_atomic(XRAY_CFG, old)
        raise ApiError(500, "config Xray tidak valid setelah perubahan, dibatalkan")
    run(["systemctl", "restart", "xray"], check=False, timeout=60)


def xray_create(proto, user, days, iplimit, quota):
    cfg = XRAY_PROTOS[proto]
    if user in xray_accounts(proto):
        raise ApiError(409, "username sudah ada")
    uid = str(uuidlib.uuid4())
    exp = exp_date(days)
    lines = read_lines(XRAY_CFG)
    if not lines:
        raise ApiError(500, "config Xray tidak ditemukan")
    out, hit = [], 0
    for ln in lines:
        out.append(ln)
        if any(re.search(r"(^|\s)%s\s*$" % re.escape(m), ln) for m in cfg["markers"]):
            out.append("%s %s %s" % (cfg["prefix"], user, exp))
            out.append(cfg["entry"](user, uid))
            hit += 1
    if hit != len(cfg["markers"]):
        raise ApiError(500, "penanda %s tidak ditemukan di config Xray" % proto)
    xray_apply(out)
    if iplimit > 0:
        os.makedirs(cfg["limit_dir"], exist_ok=True)
        write_atomic(os.path.join(cfg["limit_dir"], user), "%d\n" % iplimit)
    if quota > 0:
        write_atomic(os.path.join(cfg["quota_dir"], user), "%d\n" % (quota * 1024 ** 3))
    db_remove(cfg["db"], "###", user)
    db_append(cfg["db"], "### %s %s %s %d %d" % (user, exp, uid, quota, iplimit))
    return xray_accounts(proto)[user]


def xray_delete(proto, user):
    cfg = XRAY_PROTOS[proto]
    if user not in xray_accounts(proto):
        raise ApiError(404, "akun tidak ditemukan")
    pre = cfg["prefix"] + " "
    lines = read_lines(XRAY_CFG)
    out, i = [], 0
    while i < len(lines):
        p = lines[i].split()
        if lines[i].startswith(pre) and len(p) >= 2 and p[1] == user:
            i += 2                    # hapus baris komentar + baris entri
            continue
        out.append(lines[i])
        i += 1
    xray_apply(out)
    db_remove(cfg["db"], "###", user)
    for f in (os.path.join(cfg["quota_dir"], user), os.path.join(cfg["limit_dir"], user)):
        try:
            os.remove(f)
        except FileNotFoundError:
            pass


def xray_renew(proto, user, days):
    cfg = XRAY_PROTOS[proto]
    rec = xray_accounts(proto).get(user)
    if not rec:
        raise ApiError(404, "akun tidak ditemukan")
    cur = datetime.strptime(rec["expired"], "%Y-%m-%d").date()
    new = (max(cur, date.today()) + timedelta(days=days)).strftime("%Y-%m-%d")
    pre = cfg["prefix"] + " "
    lines = read_lines(XRAY_CFG)
    for i, ln in enumerate(lines):
        p = ln.split()
        if ln.startswith(pre) and len(p) >= 3 and p[1] == user:
            lines[i] = "%s %s %s" % (cfg["prefix"], user, new)
    xray_apply(lines)
    dbl = read_lines(cfg["db"])
    for i, ln in enumerate(dbl):
        p = ln.split()
        if len(p) >= 6 and p[0] == "###" and p[1] == user:
            p[2] = new
            dbl[i] = " ".join(p)
    write_atomic(cfg["db"], "\n".join(dbl))
    return xray_accounts(proto)[user]


# ---------------------------------------------------------------- operasi tingkat atas
def op_list(proto):
    if proto == "ssh":
        return [ssh_view(r) for r in ssh_records().values()]
    return [xray_view(proto, r) for r in xray_accounts(proto).values()]


def op_get(proto, user):
    if proto == "ssh":
        r = ssh_records().get(user)
        if not r:
            raise ApiError(404, "akun tidak ditemukan")
        return ssh_view(r)
    r = xray_accounts(proto).get(user)
    if not r:
        raise ApiError(404, "akun tidak ditemukan")
    return xray_view(proto, r)


def op_create(proto, body, trial=False):
    if trial:
        user = "trial_" + secrets.token_hex(2)
        days = v_int(body, "days", 1, 1, 3)
        iplimit, quota = v_int(body, "ip_limit", 2, 0, 100), 0
    else:
        user = v_user(body)
        days = v_int(body, "days", 30, 1, 365)
        iplimit = v_int(body, "ip_limit", 0, 0, 100)
        quota = v_int(body, "quota_gb", 0, 0, 10000)
    if proto == "ssh":
        pw = v_pass(body)
        rec = ssh_create(user, pw, days, iplimit, quota)
        if trial:   # sama seperti trial-ssh: hapus otomatis setelah N menit
            mins = v_int(body, "minutes", 60, 5, 1440)
            run(["at", "now", "+", "%d" % mins, "minutes"], stdin="userdel %s\n" % user, check=False)
        return ssh_view(rec)
    return xray_view(proto, xray_create(proto, user, days, iplimit, quota))


def op_delete(proto, user):
    if proto == "ssh":
        ssh_delete(user)
    else:
        xray_delete(proto, user)
    return {"deleted": user}


def op_renew(proto, user, body):
    days = v_int(body, "days", 30, 1, 365)
    if proto == "ssh":
        return ssh_view(ssh_renew(user, days))
    return xray_view(proto, xray_renew(proto, user, days))


# ---------------------------------------------------------------- API key
def load_keys():
    try:
        with open(KEYS_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return []


def save_keys(keys):
    write_atomic(KEYS_FILE, json.dumps(keys, indent=2), mode=0o600)


def key_hash(k):
    return hashlib.sha256(k.encode()).hexdigest()


def key_valid(candidate):
    ok = False
    h = key_hash(candidate)
    for k in load_keys():                      # tanpa early-return
        if hmac.compare_digest(h, k.get("hash", "")):
            ok = True
    return ok


def cmd_keys(args):
    keys = load_keys()
    if args.action == "new":
        raw = "vpn_" + secrets.token_urlsafe(32)
        kid = secrets.token_hex(3)
        keys.append({"id": kid, "label": args.label or "", "hash": key_hash(raw),
                     "created": datetime.now().isoformat(timespec="seconds")})
        save_keys(keys)
        print("ID    : %s\nLabel : %s\nKEY   : %s\n\nSimpan key ini sekarang, tidak bisa ditampilkan lagi." % (kid, args.label or "-", raw))
    elif args.action == "list":
        for k in keys:
            print("%s  %-20s %s" % (k["id"], k["label"], k["created"]))
        if not keys:
            print("(belum ada key)")
    elif args.action == "revoke":
        new = [k for k in keys if k["id"] != args.label]
        if len(new) == len(keys):
            sys.exit("id tidak ditemukan")
        save_keys(new)
        print("key %s dicabut" % args.label)


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "vpn-api"
    sys_version = ""

    def log_message(self, fmt, *a):
        sys.stderr.write("%s %s\n" % (self.client_ip(), fmt % a))

    def client_ip(self):
        ip = self.client_address[0]
        if ip in ("127.0.0.1", "::1"):
            xff = self.headers.get("X-Forwarded-For", "")
            if xff:
                return xff.split(",")[-1].strip()[:45]
        return ip

    def send(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ApiError(413, "body terlalu besar")
        if n == 0:
            return {}
        try:
            b = json.loads(self.rfile.read(n))
        except ValueError:
            raise ApiError(400, "body harus JSON")
        if not isinstance(b, dict):
            raise ApiError(400, "body harus objek JSON")
        return b

    def auth(self):
        ip = self.client_ip()
        now = time.time()
        recent = [t for t in FAILS.get(ip, []) if now - t < 60]
        if len(recent) >= 10:
            raise ApiError(429, "terlalu banyak percobaan, coba lagi nanti")
        key = self.headers.get("X-API-Key", "")
        if not key:
            a = self.headers.get("Authorization", "")
            if a.lower().startswith("bearer "):
                key = a[7:].strip()
        if not key or not key_valid(key):
            recent.append(now)
            FAILS[ip] = recent
            raise ApiError(401, "API key tidak valid")

    def route(self, method):
        parts = [p for p in urlparse(self.path).path.split("/") if p]
        if parts == ["health"] and method == "GET":
            return {"status": "ok"}
        self.auth()
        if len(parts) < 3 or parts[:2] != ["v1", "accounts"]:
            raise ApiError(404, "endpoint tidak ada")
        proto = v_proto(parts[2])
        rest = parts[3:]
        if method == "GET" and not rest:
            return {"accounts": op_list(proto)}
        if method == "GET" and len(rest) == 1:
            return op_get(proto, check_user_arg(rest[0]))
        if method == "POST" and not rest:
            with LOCK:
                return op_create(proto, self.body())
        if method == "POST" and rest == ["trial"]:
            with LOCK:
                return op_create(proto, self.body(), trial=True)
        if method == "POST" and len(rest) == 2 and rest[1] == "renew":
            with LOCK:
                return op_renew(proto, check_user_arg(rest[0]), self.body())
        if method == "DELETE" and len(rest) == 1:
            with LOCK:
                return op_delete(proto, check_user_arg(rest[0]))
        raise ApiError(404, "endpoint tidak ada")

    def handle_any(self, method):
        try:
            res = self.route(method)
            self.send(201 if method == "POST" else 200, res)
        except ApiError as e:
            self.send(e.code, {"error": e.msg})
        except Exception as e:                       # jangan bocorkan detail internal
            sys.stderr.write("ERROR %r\n" % (e,))
            self.send(500, {"error": "kesalahan internal"})

    def do_GET(self):
        self.handle_any("GET")

    def do_POST(self):
        self.handle_any("POST")

    def do_DELETE(self):
        self.handle_any("DELETE")


def main():
    ap = argparse.ArgumentParser(prog="vpn-api")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8787)
    k = sub.add_parser("keys")
    k.add_argument("action", choices=["new", "list", "revoke"])
    k.add_argument("label", nargs="?", default="")
    a = ap.parse_args()
    if a.cmd == "keys":
        return cmd_keys(a)
    if not load_keys():
        sys.stderr.write("PERINGATAN: belum ada API key. Jalankan: vpn-api keys new <label>\n")
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    sys.stderr.write("vpn-api listen di %s:%d\n" % (a.host, a.port))
    srv.serve_forever()


if __name__ == "__main__":
    main()
