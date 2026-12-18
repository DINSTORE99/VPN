#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KYT API : REST API + Web Panel untuk Autoscript VPN (DINSTORE).

Hanya memakai pustaka standar Python 3.7+.

Autentikasi : header  X-API-Key: <key>
              (atau  Authorization: Bearer <key>  /  ?key=<key>)
Key         : /etc/kyt/api.key
Port        : /etc/kyt/api.port   (default 2096, HTTPS)

Endpoint (semua di bawah /api, wajib key):
  GET    /api/status    status layanan server
  GET    /api/info      informasi VPS
  GET    /api/ssh       daftar akun SSH
  GET    /api/vmess     daftar akun VMess
  GET    /api/vless     daftar akun VLESS
  GET    /api/trojan    daftar akun Trojan
  GET    /api/account   detail satu akun + link   (?type=&user=)
  POST   /api/create    buat akun
  POST   /api/trial     buat akun trial (otomatis terhapus)
  DELETE /api/delete    hapus akun               (POST juga diterima)
"""
import base64
import hmac
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import string
import subprocess
import sys
import threading
import time
import traceback
import uuid as uuidlib
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

VERSION = "1.0.0"

# KYT_ROOT hanya dipakai untuk pengujian (awalan path). Di server asli kosong.
ROOT = os.environ.get("KYT_ROOT", "").rstrip("/")


def P(path):
    return ROOT + path


KEY_FILE = P("/etc/kyt/api.key")
PORT_FILE = P("/etc/kyt/api.port")
STATE_DIR = P("/etc/kyt/api")
TRIALS_FILE = STATE_DIR + "/trials.json"
XRAY_CONF = P("/etc/xray/config.json")
USERALL_DB = P("/etc/xray/.userall.db")
SSH_DB = P("/etc/ssh/.ssh.db")
PAGES_DIR = P("/var/www/html")
CERT_FILE = P("/etc/xray/xray.crt")
CERT_KEY = P("/etc/xray/xray.key")
SS_CERT = STATE_DIR + "/selfsigned.crt"
SS_KEY = STATE_DIR + "/selfsigned.key"
PANEL_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")

XRAY = {
    "vmess": {
        "prefix": "### ",
        "markers": ("#vmess", "#vmessgrpc"),
        "dir": P("/etc/vmess"),
        "db": P("/etc/vmess/.vmess.db"),
        "ipdir": P("/etc/kyt/limit/vmess/ip"),
        "usage": P("/etc/limit/vmess"),
    },
    "vless": {
        "prefix": "#& ",
        "markers": ("#vless", "#vlessgrpc"),
        "dir": P("/etc/vless"),
        "db": P("/etc/vless/.vless.db"),
        "ipdir": P("/etc/kyt/limit/vless/ip"),
        "usage": P("/etc/limit/vless"),
    },
    "trojan": {
        "prefix": "#! ",
        "markers": ("#trojanws", "#trojangrpc"),
        "dir": P("/etc/trojan"),
        "db": P("/etc/trojan/.trojan.db"),
        "ipdir": P("/etc/kyt/limit/trojan/ip"),
        "usage": P("/etc/limit/trojan"),
    },
}
TYPES = ("ssh", "vmess", "vless", "trojan")
SSH_IPDIR = P("/etc/kyt/limit/ssh/ip")
SSH_DIR = P("/etc/ssh")
ALL_PREFIXES = ("### ", "#& ", "#! ", "#!# ")  # vmess, vless, trojan, shadowsocks

NAME_NEW = re.compile(r"^[A-Za-z0-9_]{1,32}$")
NAME_LOOKUP = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")
PASS_OK = re.compile(r"^[A-Za-z0-9@#%^&*_+=.,!?-]{1,64}$")

MAX_BODY = 64 * 1024
LOCK = threading.RLock()
NOLOGIN_SHELLS = ("/bin/false", "/usr/sbin/nologin", "/sbin/nologin")


class ApiError(Exception):
    def __init__(self, status, msg, code="error", headers=None):
        Exception.__init__(self, msg)
        self.status = status
        self.msg = msg
        self.code = code
        self.headers = headers or {}


def log(*a):
    sys.stderr.write(" ".join(str(x) for x in a) + "\n")
    sys.stderr.flush()


# ------------------------------------------------------------------ util file
def read_text(path, default=""):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except (OSError, IOError):
        return default


def write_atomic(path, text, mode=None):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    try:
        st = os.stat(path)
    except OSError:
        st = None
    tmp = "%s.tmp%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    if mode is not None:
        os.chmod(tmp, mode)
    elif st is not None:
        os.chmod(tmp, st.st_mode & 0o7777)
        try:
            os.chown(tmp, st.st_uid, st.st_gid)
        except OSError:
            pass
    os.replace(tmp, path)


def append_line(path, line):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(line.rstrip("\n") + "\n")


def drop_lines(path, pred):
    text = read_text(path, None)
    if text is None:
        return 0
    lines = text.split("\n")
    keep = [x for x in lines if not pred(x)]
    if len(keep) != len(lines):
        write_atomic(path, "\n".join(keep))
    return len(lines) - len(keep)


def rm(path):
    try:
        os.remove(path)
    except OSError:
        pass


def to_int(s, default=0):
    s = re.sub(r"[^0-9]", "", str(s or ""))
    return int(s) if s else default


def run(cmd, input_text=None, timeout=20):
    try:
        r = subprocess.run(cmd, input=input_text, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True,
                           timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return 127, "", "perintah tidak ditemukan: %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"


def domain_name():
    return read_text(P("/etc/xray/domain")).strip()


def server_ip():
    ip = read_text(P("/etc/xray/ipvps")).strip()
    if ip:
        return ip
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return ""


# ------------------------------------------------------------------ key & port
def read_key():
    return read_text(KEY_FILE).strip()


def read_port():
    env = os.environ.get("KYT_PORT")
    try:
        p = int((env or read_text(PORT_FILE) or "2096").strip())
        if 1 <= p <= 65535:
            return p
    except ValueError:
        pass
    return 2096


FAILS = {}
FAIL_LOCK = threading.Lock()
MAX_FAILS, FAIL_WINDOW, BLOCK_TIME = 8, 300, 600


def auth_blocked(ip):
    now = time.time()
    with FAIL_LOCK:
        rec = FAILS.get(ip)
        if rec and rec[2] > now:
            return int(rec[2] - now) + 1
    return 0


def auth_fail(ip):
    now = time.time()
    with FAIL_LOCK:
        if len(FAILS) > 5000:
            for k in [k for k, v in FAILS.items() if v[2] < now and now - v[1] > FAIL_WINDOW]:
                FAILS.pop(k, None)
        rec = FAILS.get(ip)
        if not rec or now - rec[1] > FAIL_WINDOW:
            rec = [0, now, 0]
        rec[0] += 1
        if rec[0] >= MAX_FAILS:
            rec[2] = now + BLOCK_TIME
            rec[0] = 0
            rec[1] = now
        FAILS[ip] = rec


def auth_ok(ip):
    with FAIL_LOCK:
        FAILS.pop(ip, None)


# ------------------------------------------------------------------ config xray
def conf_read():
    text = read_text(XRAY_CONF, None)
    if text is None:
        raise ApiError(500, "config xray tidak ditemukan", "no_config")
    return text


def config_valid(text):
    try:
        clean = "\n".join(x for x in text.split("\n") if not x.lstrip().startswith("#"))
        json.loads(clean)
        return True
    except ValueError:
        return False


def client_line(t, uid, user):
    if t == "vmess":
        return '},{"id": "%s","alterId": 0,"email": "%s"' % (uid, user)
    if t == "vless":
        return '},{"id": "%s","email": "%s"' % (uid, user)
    return '},{"password": "%s","email": "%s"' % (uid, user)


def conf_add(text, t, user, exp, uid):
    spec = XRAY[t]
    out, hits = [], 0
    for ln in text.split("\n"):
        out.append(ln)
        s = ln.rstrip()
        for m in spec["markers"]:
            if s.endswith(m):
                out.append("%s%s %s" % (spec["prefix"], user, exp))
                out.append(client_line(t, uid, user))
                hits += 1
                break
    if hits == 0:
        raise ApiError(500, "penanda %s tidak ditemukan di config.json" % spec["markers"][0], "bad_config")
    return "\n".join(out)


def conf_del(text, t, user):
    prefix = XRAY[t]["prefix"]
    lines = text.split("\n")
    out, removed, i = [], 0, 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith(prefix):
            p = ln[len(prefix):].split()
            if p and p[0] == user:
                removed += 1
                i += 1
                if i < len(lines) and lines[i].startswith("},{"):
                    i += 1
                continue
        out.append(ln)
        i += 1
    return "\n".join(out), removed


def conf_accounts(text, t):
    prefix = XRAY[t]["prefix"]
    res = {}
    lines = text.split("\n")
    for i, ln in enumerate(lines):
        if not ln.startswith(prefix):
            continue
        p = ln[len(prefix):].split()
        if len(p) < 2 or p[0] in res:
            continue
        uid = ""
        if i + 1 < len(lines):
            m = re.search(r'"(?:id|password)"\s*:\s*"([^"]+)"', lines[i + 1])
            if m:
                uid = m.group(1)
        res[p[0]] = {"user": p[0], "expired": p[1], "uuid": uid}
    return res


def xray_all_users(text):
    names = set()
    for ln in text.split("\n"):
        for pf in ALL_PREFIXES:
            if ln.startswith(pf):
                p = ln[len(pf):].split()
                if p:
                    names.add(p[0].lower())
                break
    return names


def restart_xray():
    rc, _, _ = run(["systemctl", "restart", "xray"], timeout=60)
    if rc != 0:
        return False
    for _ in range(2):
        time.sleep(0.8)
        rc, out, _ = run(["systemctl", "is-active", "xray"], timeout=10)
        if out.strip() != "active":
            return False
    return True


def apply_conf(old, new):
    """Tulis config baru, restart xray. Jika gagal, kembalikan config lama."""
    if config_valid(old) and not config_valid(new):
        raise ApiError(500, "perubahan dibatalkan: config.json hasil edit tidak valid", "bad_config")
    write_atomic(XRAY_CONF, new)
    if not restart_xray():
        write_atomic(XRAY_CONF, old)
        restart_xray()
        raise ApiError(500, "Xray gagal berjalan dengan config baru, perubahan dibatalkan", "xray_failed")


# ------------------------------------------------------------------ db helper
def is_db_line(line, user):
    p = line.split()
    return len(p) >= 2 and p[0] == "###" and p[1] == user


def db_users(t):
    out = {}
    for ln in read_text(XRAY[t]["db"]).split("\n"):
        p = ln.split()
        if len(p) >= 4 and p[0] == "###":
            out[p[1]] = {
                "uuid": p[3],
                "quota": to_int(p[4]) if len(p) > 4 else 0,
                "iplimit": to_int(p[5]) if len(p) > 5 else 0,
            }
    return out


def usage_gb(t, user):
    try:
        b = int(read_text(XRAY[t]["usage"] + "/" + user).strip() or 0)
    except ValueError:
        b = 0
    return round(b / 1024.0 ** 3, 2)


# ------------------------------------------------------------------ ssh helper
def passwd_entries():
    res = {}
    for ln in read_text(P("/etc/passwd")).split("\n"):
        p = ln.split(":")
        if len(p) >= 7:
            try:
                res[p[0]] = {"uid": int(p[2]), "shell": p[6]}
            except ValueError:
                pass
    return res


def shadow_entries():
    res = {}
    for ln in read_text(P("/etc/shadow")).split("\n"):
        p = ln.split(":")
        if len(p) >= 8:
            res[p[0]] = {"hash": p[1], "expire": p[7]}
    return res


def ssh_db_entries():
    res = {}
    for ln in read_text(SSH_DB).split("\n"):
        p = ln.split()
        if len(p) >= 3 and p[0] == "#ssh#":
            res[p[1]] = {"password": p[2], "iplimit": to_int(p[4]) if len(p) > 4 else 0}
    return res


def ssh_accounts():
    pw, sh, db = passwd_entries(), shadow_entries(), ssh_db_entries()
    today = date.today()
    items = []
    for name, e in pw.items():
        if e["uid"] < 1000 or name == "nobody":
            continue
        if e["shell"] not in NOLOGIN_SHELLS and name not in db:
            continue  # akun admin/cloud-init tidak ikut dikelola API
        s = sh.get(name, {"hash": "", "expire": ""})
        exp, left = "", None
        if s["expire"].strip().isdigit():
            d = date(1970, 1, 1) + timedelta(days=int(s["expire"]))
            exp, left = d.strftime("%Y-%m-%d"), (d - today).days
        locked = s["hash"][:1] in ("!", "*")
        if locked:
            status = "locked"
        elif left is not None and left <= 0:
            status = "expired"
        else:
            status = "active"
        ipl = to_int(read_text(SSH_IPDIR + "/" + name).strip()) or db.get(name, {}).get("iplimit", 0)
        items.append({"user": name, "expired": exp, "days_left": left, "status": status, "ip_limit": ipl})
    items.sort(key=lambda x: x["user"].lower())
    return items


def ssh_find(user):
    for it in ssh_accounts():
        if it["user"] == user:
            return it
    return None


# ------------------------------------------------------------------ trial registry
def trials_load():
    try:
        data = json.loads(read_text(TRIALS_FILE, "[]") or "[]")
    except ValueError:
        data = []
    return data if isinstance(data, list) else []


def trials_save(lst):
    write_atomic(TRIALS_FILE, json.dumps(lst), 0o600)


def trial_register(t, user, expires_at):
    lst = [x for x in trials_load() if not (x.get("type") == t and x.get("user") == user)]
    lst.append({"type": t, "user": user, "expires_at": int(expires_at), "fails": 0})
    trials_save(lst)


def trial_forget(t, user):
    lst = trials_load()
    keep = [x for x in lst if not (x.get("type") == t and x.get("user") == user)]
    if len(keep) != len(lst):
        trials_save(keep)


def trial_map():
    return {(x.get("type"), x.get("user")): x for x in trials_load()}


def sweep_trials():
    now = time.time()
    with LOCK:
        lst = trials_load()
        keep = []
        for it in lst:
            if it.get("expires_at", 0) > now:
                keep.append(it)
                continue
            try:
                delete_account(it.get("type"), it.get("user"))
                log("trial dihapus:", it.get("type"), it.get("user"))
            except ApiError as e:
                if e.status != 404:
                    it["fails"] = it.get("fails", 0) + 1
                    if it["fails"] < 5:
                        keep.append(it)
            except Exception:
                traceback.print_exc()
                it["fails"] = it.get("fails", 0) + 1
                if it["fails"] < 5:
                    keep.append(it)
        if keep != lst:
            trials_save(keep)


def sweeper_loop():
    while True:
        try:
            sweep_trials()
        except Exception:
            traceback.print_exc()
        time.sleep(20)


# ------------------------------------------------------------------ links & pages
def vmess_link(user, uid, dom, port, net, path, tls):
    obj = {"v": "2", "ps": user, "add": dom, "port": str(port), "id": uid, "aid": "0",
           "net": net, "path": path, "type": "none", "host": dom, "tls": tls}
    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    return "vmess://" + base64.b64encode(raw).decode("ascii")


def xray_links(t, user, uid, dom):
    if t == "vmess":
        return {
            "tls": vmess_link(user, uid, dom, 443, "ws", "/vmess", "tls"),
            "ntls": vmess_link(user, uid, dom, 80, "ws", "/vmess", "none"),
            "grpc": vmess_link(user, uid, dom, 443, "grpc", "vmess-grpc", "tls"),
        }
    if t == "vless":
        return {
            "tls": "vless://%s@%s:443?path=/vless&security=tls&encryption=none&type=ws#%s" % (uid, dom, user),
            "ntls": "vless://%s@%s:80?path=/vless&encryption=none&type=ws#%s" % (uid, dom, user),
            "grpc": "vless://%s@%s:443?mode=gun&security=tls&encryption=none&type=grpc&serviceName=vless-grpc&sni=%s#%s" % (uid, dom, dom, user),
        }
    return {
        "tls": "trojan://%s@%s:443?path=%%2Ftrojan-ws&security=tls&host=%s&type=ws&sni=%s#%s" % (uid, dom, dom, dom, user),
        "ntls": "trojan://%s@%s:80?path=%%2Ftrojan-ws&security=none&host=%s&type=ws#%s" % (uid, dom, dom, user),
        "grpc": "trojan://%s@%s:443?mode=gun&security=tls&type=grpc&serviceName=trojan-grpc&sni=%s#%s" % (uid, dom, dom, user),
    }


def page_text(t, user, uid, dom, exp, links):
    nama = read_text(P("/etc/xray/username")).strip()
    head = "\n======================\n%s\n======================\n" % nama
    if t == "vmess":
        body = """# Format Vmess WS TLS

- name: Vmess-{u}-WS TLS
  type: vmess
  server: {d}
  port: 443
  uuid: {i}
  alterId: 0
  cipher: auto
  udp: true
  tls: true
  skip-cert-verify: true
  servername: {d}
  network: ws
  ws-opts:
    path: /vmess
    headers:
      Host: {d}

# Format Vmess WS Non TLS

- name: Vmess-{u}-WS Non TLS
  type: vmess
  server: {d}
  port: 80
  uuid: {i}
  alterId: 0
  cipher: auto
  udp: true
  tls: false
  skip-cert-verify: false
  servername: {d}
  network: ws
  ws-opts:
    path: /vmess
    headers:
      Host: {d}

# Format Vmess gRPC

- name: Vmess-{u}-gRPC (SNI)
  server: {d}
  port: 443
  type: vmess
  uuid: {i}
  alterId: 0
  cipher: auto
  network: grpc
  tls: true
  servername: {d}
  skip-cert-verify: true
  grpc-opts:
    grpc-service-name: vmess-grpc
""".format(u=user, d=dom, i=uid)
        title = "Vmess"
    elif t == "vless":
        body = """# Format Vless WS TLS

- name: Vless-{u}-WS TLS
  server: {d}
  port: 443
  type: vless
  uuid: {i}
  cipher: auto
  tls: true
  skip-cert-verify: true
  servername: {d}
  network: ws
  ws-opts:
    path: /vless
    headers:
      Host: {d}

# Format Vless WS Non TLS

- name: Vless-{u}-WS (CDN) Non TLS
  server: {d}
  port: 80
  type: vless
  uuid: {i}
  cipher: auto
  tls: false
  skip-cert-verify: false
  servername: {d}
  network: ws
  ws-opts:
    path: /vless
    headers:
      Host: {d}
  udp: true

# Format Vless gRPC (SNI)

- name: Vless-{u}-gRPC (SNI)
  server: {d}
  port: 443
  type: vless
  uuid: {i}
  cipher: auto
  tls: true
  skip-cert-verify: true
  servername: {d}
  network: grpc
  grpc-opts:
    grpc-service-name: vless-grpc
""".format(u=user, d=dom, i=uid)
        title = "Vless"
    else:
        body = """# Format Trojan GO/WS

- name: Trojan-{u}-GO/WS
  server: {d}
  port: 443
  type: trojan
  password: {i}
  network: ws
  sni: {d}
  skip-cert-verify: true
  udp: true
  ws-opts:
    path: /trojan-ws
    headers:
        Host: {d}

# Format Trojan gRPC

- name: Trojan-{u}-gRPC
  type: trojan
  server: {d}
  port: 443
  password: {i}
  udp: true
  sni: {d}
  skip-cert-verify: true
  network: grpc
  grpc-opts:
    grpc-service-name: trojan-grpc
""".format(u=user, d=dom, i=uid)
        title = "Trojan"
    tail = """
======================
Link Akun %s
======================
Link TLS         :
%s
======================
Link none TLS    :
%s
======================
Link GRPC        :
%s
======================
Expired  : %s
""" % (title, links["tls"], links["ntls"], links["grpc"], exp)
    return head + body + tail


def ssh_page_text(user, pw, dom, ip, exp):
    return """======================
Format SSH OVPN Account
======================
Username         : %s
Password         : %s
Berakhir Pada    : %s
======================
IP               : %s
Host             : %s
Port OpenSSH     : 443, 80, 22
Port Dropbear    : 443, 109
Port SSH UDP     : 1-65535
Port SSH WS      : 80, 8080, 8081-9999
Port SSH SSL WS  : 443
Port SSL/TLS     : 400-900
Port OVPN WS SSL : 443
Port OVPN SSL    : 443
Port OVPN TCP    : 1194
Port OVPN UDP    : 2200
BadVPN UDP       : 7100, 7300, 7300
======================
Payload : GET / HTTP/1.1[crlf]Host: [host][crlf]Connection: Upgrade[crlf]User-Agent: [ua][crlf]Upgrade: websocket[crlf][crlf]
======================
OVPN Download : https://%s:81/
======================
""" % (user, pw, exp, ip, dom, dom)


# ------------------------------------------------------------------ operasi akun
def create_xray(t, user, exp_date, quota, iplimit):
    spec = XRAY[t]
    text = conf_read()
    if user.lower() in xray_all_users(text):
        raise ApiError(409, "Username sudah dipakai", "exists")
    uid = str(uuidlib.uuid4())
    exp = exp_date.strftime("%Y-%m-%d")
    apply_conf(text, conf_add(text, t, user, exp, uid))
    dom = domain_name()
    links = xray_links(t, user, uid, dom)
    try:
        os.makedirs(spec["dir"], exist_ok=True)
        if iplimit > 0:
            os.makedirs(spec["ipdir"], exist_ok=True)
            write_atomic(spec["ipdir"] + "/" + user, "%d\n" % iplimit)
        if quota > 0:
            write_atomic(spec["dir"] + "/" + user, "%d\n" % (quota * 1024 ** 3))
        drop_lines(spec["db"], lambda x: is_db_line(x, user))
        append_line(spec["db"], "### %s %s %s %d %d" % (user, exp, uid, quota, iplimit))
        write_atomic(PAGES_DIR + "/%s-%s.txt" % (t, user), page_text(t, user, uid, dom, exp, links), 0o644)
    except Exception:
        traceback.print_exc()
    return {
        "ok": True, "type": t, "user": user, "uuid": uid, "domain": dom,
        "created": date.today().strftime("%Y-%m-%d"), "expired": exp,
        "quota_gb": quota, "ip_limit": iplimit,
        "link_tls": links["tls"], "link_nontls": links["ntls"], "link_grpc": links["grpc"],
        "ports": {"tls": 443, "nontls": 80, "grpc": 443},
        "page": "https://%s:81/%s-%s.txt" % (dom, t, user),
    }


def create_ssh(user, password, exp_date, iplimit):
    if user in passwd_entries():
        raise ApiError(409, "Username sudah dipakai", "exists")
    exp = exp_date.strftime("%Y-%m-%d")
    rc, _, err = run(["useradd", "-e", exp, "-s", "/bin/false", "-M", user])
    if rc != 0:
        raise ApiError(400, "useradd gagal: %s" % (err.strip() or "kode %d" % rc), "useradd_failed")
    rc, _, err = run(["chpasswd"], input_text="%s:%s\n" % (user, password))
    if rc != 0:
        run(["userdel", "-f", user])
        raise ApiError(400, "Password ditolak sistem: %s" % (err.strip() or "kode %d" % rc), "password_rejected")
    dom, ip = domain_name(), server_ip()
    expe = exp_date.strftime("%d %b, %Y")
    try:
        if iplimit > 0:
            os.makedirs(SSH_IPDIR, exist_ok=True)
            write_atomic(SSH_IPDIR + "/" + user, "%d\n" % iplimit)
        drop_lines(SSH_DB, lambda x: x.split()[:2] == ["#ssh#", user])
        append_line(SSH_DB, "#ssh# %s %s 0 %d %s" % (user, password, iplimit, expe))
        write_atomic(PAGES_DIR + "/ssh-%s.txt" % user, ssh_page_text(user, password, dom, ip, exp), 0o644)
    except Exception:
        traceback.print_exc()
    return ssh_result(user, password, dom, ip, exp, iplimit)


def ssh_result(user, password, dom, ip, exp, iplimit):
    return {
        "ok": True, "type": "ssh", "user": user, "password": password, "domain": dom, "ip": ip,
        "created": date.today().strftime("%Y-%m-%d"), "expired": exp, "ip_limit": iplimit,
        "ssh_ws": "%s:80@%s:%s" % (dom, user, password),
        "ssh_ssl": "%s:443@%s:%s" % (dom, user, password),
        "ssh_udp": "%s:1-65535@%s:%s" % (dom, user, password),
        "ports": {"openssh": "443, 80, 22", "dropbear": "443, 109", "ssh_ws": "80, 8080, 8081-9999",
                  "ssh_ssl_ws": "443", "ssl_tls": "400-900", "udp": "1-65535"},
        "page": "https://%s:81/ssh-%s.txt" % (dom, user),
    }


def delete_xray(t, user):
    spec = XRAY[t]
    text = conf_read()
    accs = conf_accounts(text, t)
    if user not in accs:
        raise ApiError(404, "Akun tidak ditemukan", "not_found")
    acc = accs[user]
    new, removed = conf_del(text, t, user)
    if removed == 0:
        raise ApiError(500, "Akun tidak bisa dihapus dari config.json", "bad_config")
    apply_conf(text, new)
    uid = acc["uuid"] or db_users(t).get(user, {}).get("uuid", "")
    try:
        append_line(USERALL_DB, "%s%s %s" % (spec["prefix"], user, uid))
        drop_lines(spec["db"], lambda x: is_db_line(x, user))
        for f in (spec["dir"] + "/" + user, spec["ipdir"] + "/" + user,
                  spec["usage"] + "/" + user, PAGES_DIR + "/%s-%s.txt" % (t, user)):
            rm(f)
    except Exception:
        traceback.print_exc()
    trial_forget(t, user)
    return {"ok": True, "type": t, "user": user, "uuid": uid, "expired": acc["expired"], "deleted": True}


def delete_ssh(user):
    info = ssh_find(user)
    if info is None:
        raise ApiError(404, "Akun tidak ditemukan", "not_found")
    pw = ssh_db_entries().get(user, {}).get("password", "")
    run(["pkill", "-KILL", "-u", user])
    rc, _, err = run(["userdel", "-f", user])
    if user in passwd_entries():
        raise ApiError(500, "userdel gagal: %s" % (err.strip() or "kode %d" % rc), "userdel_failed")
    try:
        append_line(USERALL_DB, "#ssh# %s %s" % (user, pw))
        drop_lines(SSH_DB, lambda x: x.split()[:2] == ["#ssh#", user])
        for f in (SSH_DIR + "/" + user, SSH_IPDIR + "/" + user, PAGES_DIR + "/ssh-%s.txt" % user):
            rm(f)
    except Exception:
        traceback.print_exc()
    trial_forget("ssh", user)
    return {"ok": True, "type": "ssh", "user": user, "expired": info["expired"], "deleted": True}


def delete_account(t, user):
    if t not in TYPES:
        raise ApiError(400, "type harus salah satu: %s" % ", ".join(TYPES), "bad_type")
    if not user or not NAME_LOOKUP.match(user):
        raise ApiError(400, "username tidak valid", "bad_user")
    return delete_ssh(user) if t == "ssh" else delete_xray(t, user)


def list_accounts(t):
    if t == "ssh":
        items = ssh_accounts()
    else:
        accs = conf_accounts(conf_read(), t)
        db = db_users(t)
        today = date.today()
        items = []
        for user, a in accs.items():
            d = db.get(user, {})
            try:
                left = (datetime.strptime(a["expired"], "%Y-%m-%d").date() - today).days
            except ValueError:
                left = None
            items.append({
                "user": user, "uuid": a["uuid"] or d.get("uuid", ""), "expired": a["expired"],
                "days_left": left, "status": "expired" if (left is not None and left < 0) else "active",
                "quota_gb": d.get("quota", 0), "used_gb": usage_gb(t, user), "ip_limit": d.get("iplimit", 0),
            })
        items.sort(key=lambda x: x["user"].lower())
    tm = trial_map()
    for it in items:
        tr = tm.get((t, it["user"]))
        it["trial"] = bool(tr)
        if tr:
            it["expires_at"] = datetime.fromtimestamp(tr["expires_at"]).strftime("%Y-%m-%dT%H:%M:%S")
    return items


def account_detail(t, user):
    for it in list_accounts(t):
        if it["user"] != user:
            continue
        dom = domain_name()
        if t == "ssh":
            pw = ssh_db_entries().get(user, {}).get("password", "")
            res = ssh_result(user, pw, dom, server_ip(), it["expired"], it["ip_limit"])
            res.pop("created", None)
            res.update({k: it[k] for k in ("status", "days_left", "trial", "expires_at") if k in it})
            return res
        links = xray_links(t, user, it["uuid"], dom)
        res = dict(it)
        res.update({"ok": True, "type": t, "domain": dom,
                    "link_tls": links["tls"], "link_nontls": links["ntls"], "link_grpc": links["grpc"],
                    "page": "https://%s:81/%s-%s.txt" % (dom, t, user)})
        return res
    raise ApiError(404, "Akun tidak ditemukan", "not_found")


# ------------------------------------------------------------------ parameter
def get_param(params, names):
    for n in names:
        if n in params and params[n] is not None and params[n] != "":
            return params[n]
    return None


def p_int(params, names, default, lo, hi, label):
    v = get_param(params, names)
    if v is None:
        return default
    if isinstance(v, bool):
        raise ApiError(400, "%s harus angka" % label, "bad_param")
    try:
        iv = int(float(str(v).strip())) if isinstance(v, (str, float)) else int(v)
    except (ValueError, TypeError, OverflowError):
        raise ApiError(400, "%s harus angka" % label, "bad_param")
    if iv < lo or iv > hi:
        raise ApiError(400, "%s harus antara %d dan %d" % (label, lo, hi), "bad_param")
    return iv


def p_type(params):
    t = str(get_param(params, ("type", "tipe", "protocol")) or "").strip().lower()
    if t not in TYPES:
        raise ApiError(400, "type wajib diisi: %s" % ", ".join(TYPES), "bad_type")
    return t


def p_user(params, new=False):
    u = get_param(params, ("user", "username"))
    u = str(u).strip() if u is not None else ""
    if not u:
        raise ApiError(400, "user wajib diisi", "bad_user")
    rx = NAME_NEW if new else NAME_LOOKUP
    if not rx.match(u):
        raise ApiError(400, "user hanya boleh huruf, angka, underscore (maks 32 karakter)", "bad_user")
    return u


def rand_pass(n=8):
    alpha = string.ascii_letters + string.digits
    return "".join(secrets.choice(alpha) for _ in range(n))


# ------------------------------------------------------------------ handler endpoint
def h_index(params):
    return 200, {"ok": True, "name": "KYT API", "version": VERSION, "endpoints": [
        {"method": "GET", "path": "/api/status"}, {"method": "GET", "path": "/api/info"},
        {"method": "GET", "path": "/api/ssh"}, {"method": "GET", "path": "/api/vmess"},
        {"method": "GET", "path": "/api/vless"}, {"method": "GET", "path": "/api/trojan"},
        {"method": "GET", "path": "/api/account"}, {"method": "POST", "path": "/api/create"},
        {"method": "POST", "path": "/api/trial"}, {"method": "DELETE", "path": "/api/delete"}]}


def svc_state(names):
    last = "unknown"
    for n in names:
        _, out, _ = run(["systemctl", "is-active", n], timeout=8)
        last = out.strip() or "unknown"
        if last == "active":
            return last
    return last


def human_uptime(sec):
    sec = int(sec)
    d, r = divmod(sec, 86400)
    h, r = divmod(r, 3600)
    m = r // 60
    if d:
        return "%d hari %d jam" % (d, h)
    if h:
        return "%d jam %d menit" % (h, m)
    return "%d menit" % m


def h_status(params):
    spec = [("xray", ["xray"]), ("nginx", ["nginx"]), ("haproxy", ["haproxy"]),
            ("ssh", ["ssh", "sshd"]), ("dropbear", ["dropbear"]), ("ws", ["ws"])]
    services = {}
    for name, units in spec:
        st = svc_state(units)
        services[name] = {"active": st == "active", "state": st}
    services["api"] = {"active": True, "state": "active"}
    try:
        up = float(read_text("/proc/uptime").split()[0])
    except (ValueError, IndexError):
        up = 0
    return 200, {"ok": True, "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 "uptime": human_uptime(up), "uptime_seconds": int(up),
                 "all_active": all(s["active"] for s in services.values()), "services": services}


def h_info(params):
    mem = {}
    for ln in read_text("/proc/meminfo").split("\n"):
        p = ln.split()
        if len(p) >= 2 and p[0].endswith(":"):
            mem[p[0][:-1]] = int(p[1]) if p[1].isdigit() else 0
    total = mem.get("MemTotal", 0) // 1024
    avail = mem.get("MemAvailable", mem.get("MemFree", 0)) // 1024
    osname = ""
    for ln in read_text("/etc/os-release").split("\n"):
        if ln.startswith("PRETTY_NAME="):
            osname = ln.split("=", 1)[1].strip().strip('"')
    try:
        up = float(read_text("/proc/uptime").split()[0])
    except (ValueError, IndexError):
        up = 0
    try:
        du = shutil.disk_usage("/")
        disk = {"total_gb": round(du.total / 1024.0 ** 3, 1), "used_gb": round(du.used / 1024.0 ** 3, 1)}
    except OSError:
        disk = {}
    try:
        load = [round(x, 2) for x in os.getloadavg()]
    except OSError:
        load = []
    counts = {}
    for t in TYPES:
        try:
            counts[t] = len(list_accounts(t))
        except ApiError:
            counts[t] = 0
    return 200, {"ok": True, "name": read_text(P("/etc/xray/username")).strip(),
                 "ip": server_ip(), "domain": domain_name(),
                 "isp": read_text(P("/etc/xray/isp")).strip(), "city": read_text(P("/etc/xray/city")).strip(),
                 "os": osname, "kernel": os.uname().release, "cpu_cores": os.cpu_count(), "load": load,
                 "ram_total_mb": total, "ram_used_mb": max(total - avail, 0), "disk": disk,
                 "uptime": human_uptime(up), "accounts": counts, "api_version": VERSION}


def make_list_handler(t):
    def handler(params):
        items = list_accounts(t)
        q = str(get_param(params, ("search", "q")) or "").strip().lower()
        if q:
            items = [i for i in items if q in i["user"].lower()]
        total = len(items)
        limit = p_int(params, ("limit",), 100, 1, 1000, "limit")
        offset = p_int(params, ("offset",), 0, 0, 10 ** 9, "offset")
        page = items[offset:offset + limit]
        return 200, {"ok": True, "type": t, "total": total, "count": len(page), "data": page}
    return handler


def h_account(params):
    t = p_type(params)
    user = p_user(params)
    return 200, account_detail(t, user)


def h_create(params):
    t = p_type(params)
    user = p_user(params, new=True)
    days = p_int(params, ("days", "hari", "expired"), 30, 1, 3650, "days")
    quota = p_int(params, ("quota", "quota_gb", "limit_gb"), 0, 0, 100000, "quota")
    iplimit = p_int(params, ("ip_limit", "iplimit", "limit_ip"), 0, 0, 1000, "ip_limit")
    exp_date = date.today() + timedelta(days=days)
    with LOCK:
        if t == "ssh":
            pw = get_param(params, ("password", "pass"))
            pw = str(pw) if pw is not None else rand_pass()
            if not PASS_OK.match(pw):
                raise ApiError(400, "password 1-64 karakter: huruf, angka, dan @#%^&*_+=.,!?-", "bad_password")
            res = create_ssh(user, pw, exp_date, iplimit)
        else:
            res = create_xray(t, user, exp_date, quota, iplimit)
    res["days"] = days
    log("create", t, user, "%dhari" % days)
    return 201, res


def h_trial(params):
    t = p_type(params)
    minutes = p_int(params, ("minutes", "menit"), 60, 1, 1440, "minutes")
    quota = p_int(params, ("quota", "quota_gb"), 1, 0, 100, "quota")
    iplimit = p_int(params, ("ip_limit", "iplimit"), 2, 0, 100, "ip_limit")
    now = datetime.now()
    end = now + timedelta(minutes=minutes)
    exp_date = (end + timedelta(days=1)).date()  # cadangan: cron harian tidak memotong trial lebih awal
    with LOCK:
        if len(trials_load()) >= 300:
            raise ApiError(429, "Terlalu banyak trial aktif", "too_many_trials")
        existing = xray_all_users(conf_read()) if t != "ssh" else set()
        pw_taken = passwd_entries()
        user = ""
        for _ in range(20):
            if t == "ssh":  # nama SSH huruf kecil agar diterima useradd di semua distro
                cand = "trial-" + "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(5))
            else:
                cand = "Trial-" + "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(5))
            if cand.lower() not in existing and cand not in pw_taken:
                user = cand
                break
        if not user:
            raise ApiError(500, "gagal membuat nama trial", "name_failed")
        if t == "ssh":
            res = create_ssh(user, rand_pass(6), exp_date, iplimit)
        else:
            res = create_xray(t, user, exp_date, quota, iplimit)
        trial_register(t, user, end.timestamp())
    res.update({"trial": True, "minutes": minutes,
                "expires_at": end.strftime("%Y-%m-%dT%H:%M:%S"), "expired": end.strftime("%Y-%m-%d")})
    log("trial", t, user, "%dmenit" % minutes)
    return 201, res


def h_delete(params):
    t = p_type(params)
    user = p_user(params)
    with LOCK:
        res = delete_account(t, user)
    log("delete", t, user)
    return 200, res


ROUTES = {
    "/api": {"GET": h_index},
    "/api/status": {"GET": h_status},
    "/api/info": {"GET": h_info},
    "/api/ssh": {"GET": make_list_handler("ssh")},
    "/api/vmess": {"GET": make_list_handler("vmess")},
    "/api/vless": {"GET": make_list_handler("vless")},
    "/api/trojan": {"GET": make_list_handler("trojan")},
    "/api/account": {"GET": h_account},
    "/api/create": {"POST": h_create},
    "/api/trial": {"POST": h_trial},
    "/api/delete": {"DELETE": h_delete, "POST": h_delete},
}


# ------------------------------------------------------------------ http server
CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; connect-src https: http:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "KYT-API/" + VERSION
    sys_version = ""
    timeout = 30

    def log_message(self, fmt, *args):
        pass

    def setup(self):
        sock = self.request
        try:
            sock.settimeout(10)
            first = socket.socket.recv(sock, 1, socket.MSG_PEEK)
        except Exception:
            first = b""
        if not first:
            raise ConnectionAbortedError("koneksi kosong")
        if first[0] != 0x16:  # bukan TLS ClientHello
            msg = "Server ini hanya menerima HTTPS. Buka: https://DOMAIN:PORT/\n".encode("utf-8")
            try:
                socket.socket.send(sock, b"HTTP/1.1 400 Bad Request\r\nContent-Type: text/plain; charset=utf-8\r\n"
                                   b"Connection: close\r\nContent-Length: " + str(len(msg)).encode() + b"\r\n\r\n" + msg)
            except Exception:
                pass
            raise ConnectionAbortedError("bukan TLS")
        sock.do_handshake()
        BaseHTTPRequestHandler.setup(self)

    # ---- util respons
    def cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "X-API-Key, Authorization, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Max-Age", "600")

    def send_bytes(self, status, body, ctype, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def send_json(self, status, obj, extra=None):
        pretty = str(self.q.get("pretty", "")) in ("1", "true")
        body = (json.dumps(obj, ensure_ascii=False, indent=2 if pretty else None,
                           separators=None if pretty else (",", ":")) + "\n").encode("utf-8")
        hdr = {"Cache-Control": "no-store", "Access-Control-Allow-Origin": "*",
               "Access-Control-Allow-Headers": "X-API-Key, Authorization, Content-Type",
               "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS"}
        hdr.update(extra or {})
        self.send_bytes(status, body, "application/json; charset=utf-8", hdr)

    # ---- request
    def read_body(self):
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            self.close_connection = True
            raise ApiError(411, "Gunakan Content-Length (chunked tidak didukung)", "length_required")
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n > MAX_BODY:
            self.close_connection = True
            raise ApiError(413, "Body terlalu besar", "too_large")
        return self.rfile.read(n) if n > 0 else b""

    def parse_body(self, raw):
        if not raw:
            return {}
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        text = raw.decode("utf-8", "replace")
        if ctype == "application/x-www-form-urlencoded":
            return {k: v[-1] for k, v in parse_qs(text, keep_blank_values=True).items()}
        try:
            data = json.loads(text)
        except ValueError:
            raise ApiError(400, "Body bukan JSON yang valid", "bad_json")
        if not isinstance(data, dict):
            raise ApiError(400, "Body harus berupa objek JSON", "bad_json")
        return data

    def extract_key(self):
        k = (self.headers.get("X-API-Key") or "").strip()
        if not k:
            a = self.headers.get("Authorization") or ""
            if a.lower().startswith("bearer "):
                k = a[7:].strip()
        if not k:
            k = str(self.q.get("key", "")).strip()
        return k

    def dispatch(self, method):
        self.q = {}
        try:
            u = urlparse(self.path)
            path = u.path.rstrip("/") or "/"
            self.q = {k: v[-1] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
            raw = self.read_body()
            if method == "GET" and path in ("/", "/index.html"):
                return self.serve_panel()
            if method == "GET" and path == "/favicon.ico":
                return self.send_bytes(204, b"", "image/x-icon")
            if method == "GET" and path == "/robots.txt":
                return self.send_bytes(200, b"User-agent: *\nDisallow: /\n", "text/plain")
            # Dokumentasi publik; endpoint API tetap dilindungi API key.
            if method == "GET" and path == "/api/doc":
                return self.serve_docs()
            if method == "GET" and path == "/openapi.json":
                return self.serve_openapi()
            if path != "/api" and not path.startswith("/api/"):
                raise ApiError(404, "Tidak ditemukan", "not_found")
            self.api(method, path, raw)
        except ApiError as e:
            self.send_json(e.status, {"ok": False, "error": e.msg, "code": e.code}, e.headers)
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            try:
                self.send_json(500, {"ok": False, "error": "Kesalahan internal server", "code": "internal"})
            except Exception:
                self.close_connection = True

    def api(self, method, path, raw):
        ip = self.client_address[0]
        wait = auth_blocked(ip)
        if wait:
            raise ApiError(429, "Terlalu banyak percobaan key salah. Coba lagi nanti.",
                           "too_many_attempts", {"Retry-After": str(wait)})
        real = read_key()
        if not real:
            raise ApiError(503, "API key belum dibuat di server", "no_key")
        given = self.extract_key()
        if not given or not hmac.compare_digest(given.encode("utf-8"), real.encode("utf-8")):
            auth_fail(ip)
            raise ApiError(401, "API key salah atau tidak ada", "unauthorized",
                           {"WWW-Authenticate": 'ApiKey realm="kyt"'})
        auth_ok(ip)
        route = ROUTES.get(path)
        if route is None:
            raise ApiError(404, "Endpoint tidak ditemukan", "not_found")
        if method not in route:
            raise ApiError(405, "Method tidak diizinkan untuk endpoint ini", "method_not_allowed",
                           {"Allow": ", ".join(sorted(route))})
        params = dict(self.q)
        if method in ("POST", "DELETE"):
            params.update(self.parse_body(raw))
        status, data = route[method](params)
        self.send_json(status, data)

    def serve_panel(self):
        try:
            with open(PANEL_FILE, "rb") as f:
                body = f.read()
        except OSError:
            raise ApiError(404, "index.html tidak ditemukan", "no_panel")
        self.send_bytes(200, body, "text/html; charset=utf-8",
                        {"Cache-Control": "no-cache", "Content-Security-Policy": CSP,
                         "X-Frame-Options": "DENY"})

    def serve_docs(self):
        domain = domain_name() or "domain-anda"
        page = '''<!doctype html>
<html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>KYT REST API Documentation</title>
<style>
body{font:15px/1.6 system-ui,Arial;background:#f4f7f5;color:#17251d;margin:0;padding:24px}
main{max-width:920px;margin:auto;background:#fff;padding:24px;border-radius:14px}
h1,h2{color:#176b42}code,pre{background:#eef3ef;padding:3px 6px;border-radius:5px}
pre{padding:14px;overflow:auto}table{border-collapse:collapse;width:100%}
td,th{padding:9px;border-bottom:1px solid #dce5df;text-align:left}
</style></head><body><main><h1>KYT REST API</h1>
<p>Dokumentasi endpoint Autoscript VPN. Semua endpoint data memerlukan API key; halaman dokumentasi ini dapat dibuka tanpa key.</p>
<p><b>Base URL:</b> https://DOMAIN_VALUE</p>
<p><b>Autentikasi:</b> kirim header <code>X-API-Key: API_KEY_ANDA</code> atau
<code>Authorization: Bearer API_KEY_ANDA</code>.</p>
<h2>Endpoint</h2><table><tr><th>Method</th><th>Path</th><th>Keterangan</th></tr>
<tr><td>GET</td><td>/api</td><td>Info API</td></tr>
<tr><td>GET</td><td>/api/status</td><td>Status layanan</td></tr>
<tr><td>GET</td><td>/api/info</td><td>Informasi VPS</td></tr>
<tr><td>GET</td><td>/api/ssh</td><td>Daftar akun SSH</td></tr>
<tr><td>GET</td><td>/api/vmess</td><td>Daftar akun VMess</td></tr>
<tr><td>GET</td><td>/api/vless</td><td>Daftar akun VLESS</td></tr>
<tr><td>GET</td><td>/api/trojan</td><td>Daftar akun Trojan</td></tr>
<tr><td>GET</td><td>/api/account?type=&amp;user=</td><td>Detail akun</td></tr>
<tr><td>POST</td><td>/api/create</td><td>Membuat akun</td></tr>
<tr><td>POST</td><td>/api/trial</td><td>Membuat akun trial</td></tr>
<tr><td>DELETE / POST</td><td>/api/delete</td><td>Menghapus akun</td></tr></table>
<h2>Contoh request</h2><pre>curl -H "X-API-Key: API_KEY_ANDA" "https://DOMAIN_VALUE/api/status"</pre>
<p>Body POST dapat berupa JSON atau form-urlencoded. Parameter umum: <code>type</code>,
<code>user</code>, <code>days</code>, <code>quota</code>, dan <code>ip_limit</code>.</p>
<p>OpenAPI JSON: <a href="/openapi.json">/openapi.json</a></p>
</main></body></html>'''.replace('DOMAIN_VALUE', domain).encode('utf-8')
        self.send_bytes(200, page, "text/html; charset=utf-8",
                        {"Cache-Control": "no-store", "Content-Security-Policy": CSP,
                         "X-Frame-Options": "DENY"})

    def serve_openapi(self):
        paths = {
            "/api": {"get": {"summary": "Info API", "responses": {"200": {"description": "OK"}}}},
            "/api/status": {"get": {"summary": "Status layanan", "responses": {"200": {"description": "OK"}}}},
            "/api/info": {"get": {"summary": "Informasi VPS", "responses": {"200": {"description": "OK"}}}},
            "/api/ssh": {"get": {"summary": "Daftar akun SSH", "responses": {"200": {"description": "OK"}}}},
            "/api/vmess": {"get": {"summary": "Daftar akun VMess", "responses": {"200": {"description": "OK"}}}},
            "/api/vless": {"get": {"summary": "Daftar akun VLESS", "responses": {"200": {"description": "OK"}}}},
            "/api/trojan": {"get": {"summary": "Daftar akun Trojan", "responses": {"200": {"description": "OK"}}}},
            "/api/account": {"get": {"summary": "Detail akun", "parameters": [
                {"name": "type", "in": "query", "required": True, "schema": {"type": "string", "enum": list(TYPES)}},
                {"name": "user", "in": "query", "required": True, "schema": {"type": "string"}}], "responses": {"200": {"description": "OK"}}}},
            "/api/create": {"post": {"summary": "Membuat akun", "security": [{"ApiKeyAuth": []}], "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object", "required": ["type", "user"], "properties": {"type": {"type": "string", "enum": list(TYPES)}, "user": {"type": "string"}, "days": {"type": "integer", "default": 30}, "quota": {"type": "integer", "default": 0}, "ip_limit": {"type": "integer", "default": 0}, "password": {"type": "string"}}}}}}, "responses": {"201": {"description": "Created"}}}},
            "/api/trial": {"post": {"summary": "Membuat akun trial", "security": [{"ApiKeyAuth": []}], "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object", "required": ["type"], "properties": {"type": {"type": "string", "enum": list(TYPES)}, "minutes": {"type": "integer", "default": 60}, "quota": {"type": "integer", "default": 1}, "ip_limit": {"type": "integer", "default": 2}}}}}}, "responses": {"201": {"description": "Created"}}}},
            "/api/delete": {
                "delete": {"summary": "Menghapus akun", "parameters": [
                    {"name": "type", "in": "query", "required": True, "schema": {"type": "string", "enum": list(TYPES)}},
                    {"name": "user", "in": "query", "required": True, "schema": {"type": "string"}}], "responses": {"200": {"description": "Deleted"}}},
                "post": {"summary": "Menghapus akun (alternatif POST)", "parameters": [
                    {"name": "type", "in": "query", "required": True, "schema": {"type": "string", "enum": list(TYPES)}},
                    {"name": "user", "in": "query", "required": True, "schema": {"type": "string"}}], "responses": {"200": {"description": "Deleted"}}}}
        }
        spec = {"openapi": "3.0.3", "info": {"title": "KYT REST API", "version": VERSION},
                "servers": [{"url": "https://" + (domain_name() or "domain-anda")}],
                "components": {"securitySchemes": {"ApiKeyAuth": {"type": "apiKey", "in": "header", "name": "X-API-Key"}}},
                "security": [{"ApiKeyAuth": []}], "paths": paths}
        self.send_json(200, spec, {"Cache-Control": "no-store"})

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def do_DELETE(self):
        self.dispatch("DELETE")

    def do_OPTIONS(self):
        self.send_response(204)
        self.cors()
        self.send_header("Content-Length", "0")
        self.end_headers()


class TlsContext(object):
    """Membuat SSLContext dan memuat ulang otomatis bila sertifikat diperbarui."""

    def __init__(self):
        self.ctx = None
        self.sig = None
        self.checked = 0
        self.lock = threading.Lock()

    @staticmethod
    def _stat(path):
        try:
            st = os.stat(path)
            return (st.st_mtime, st.st_size)
        except OSError:
            return None

    def _signature(self):
        return (self._stat(CERT_FILE), self._stat(CERT_KEY))

    @staticmethod
    def _new(cert, key):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert, key)
        return ctx

    def _selfsigned(self):
        if not (os.path.exists(SS_CERT) and os.path.exists(SS_KEY)):
            os.makedirs(STATE_DIR, exist_ok=True)
            cn = domain_name() or "localhost"
            rc, _, err = run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", SS_KEY,
                              "-out", SS_CERT, "-days", "3650", "-subj", "/CN=" + cn], timeout=60)
            if rc != 0:
                raise RuntimeError("gagal membuat sertifikat self-signed: " + err)
            os.chmod(SS_KEY, 0o600)
        return self._new(SS_CERT, SS_KEY)

    def get(self):
        now = time.time()
        with self.lock:
            if self.ctx is None or now - self.checked > 60:
                self.checked = now
                sig = self._signature()
                if self.ctx is None or sig != self.sig:
                    try:
                        self.ctx = self._new(CERT_FILE, CERT_KEY)
                        log("TLS: memakai sertifikat", CERT_FILE)
                    except Exception as e:
                        if self.ctx is None:
                            log("TLS: sertifikat xray tidak bisa dipakai (%s), memakai self-signed" % e)
                            self.ctx = self._selfsigned()
                    self.sig = sig
            return self.ctx


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128

    def __init__(self, addr, handler, tls, ipv6):
        self.tls = tls
        if ipv6:
            self.address_family = socket.AF_INET6
        ThreadingHTTPServer.__init__(self, addr, handler)

    def server_bind(self):
        if self.address_family == socket.AF_INET6:
            try:
                self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            except (OSError, AttributeError):
                pass
        if self.allow_reuse_address:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(self.server_address)
        host, port = self.socket.getsockname()[:2]
        self.server_name, self.server_port = host, port

    def get_request(self):
        sock, addr = self.socket.accept()
        sock.settimeout(10)
        wrapped = self.tls.get().wrap_socket(sock, server_side=True, do_handshake_on_connect=False)
        return wrapped, addr

    def handle_error(self, request, client_address):
        et = sys.exc_info()[0]
        if et is not None and issubclass(et, (ConnectionError, ssl.SSLError, socket.timeout, OSError)):
            return
        traceback.print_exc()


def main():
    port = read_port()
    if "--port" in sys.argv:
        try:
            port = int(sys.argv[sys.argv.index("--port") + 1])
        except (ValueError, IndexError):
            pass
    tls = TlsContext()
    tls.get()  # gagal cepat bila sertifikat bermasalah
    # API hanya untuk reverse proxy lokal Nginx; port 2096 tidak dibuka ke publik.
    srv = Server(("127.0.0.1", port), Handler, tls, False)
    threading.Thread(target=sweeper_loop, daemon=True).start()
    log("KYT API %s aktif di port %d (HTTPS)" % (VERSION, port))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
