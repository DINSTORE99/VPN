#!/usr/bin/env python3
"""DIN VPN API: authenticated read-only API and dashboard."""
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
import json, os, secrets, time, re, urllib.parse, subprocess, platform

ROOT = Path('/etc/din-vpn')
KEY_FILE = ROOT / 'api.key'
WEB = Path('/usr/local/share/din-vpn-api/web')
PORT = int(os.environ.get('DIN_API_PORT', '8080'))
STARTED = time.time()

ROOT.mkdir(parents=True, exist_ok=True)
if not KEY_FILE.exists():
    KEY_FILE.write_text('din' + secrets.token_urlsafe(24).replace('-', '').replace('_', '') + 'rendem\n')
    KEY_FILE.chmod(0o600)

def current_key():
    return KEY_FILE.read_text().strip()

def read_text(path):
    try: return Path(path).read_text(errors='ignore')
    except Exception: return ''

def account_list(kind):
    cfg = read_text('/etc/xray/config.json')
    patterns = {'vmess': r'^###\s+(\S+)\s+(\S+)', 'vless': r'^#&\s+(\S+)\s+(\S+)', 'trojan': r'^#!\s+(\S+)\s+(\S+)'}
    found = []
    for m in re.finditer(patterns[kind], cfg, re.M):
        found.append({'username': m.group(1), 'expiry': m.group(2), 'protocol': kind})
    if kind == 'ssh':
        for line in read_text('/etc/passwd').splitlines():
            p=line.split(':')
            if len(p)>6 and p[6] in ('/bin/bash','/bin/sh') and p[0] not in ('root','daemon','bin','sys','sync','games','man','lp','mail','news','uucp','proxy','www-data','backup','list','irc','gnats','nobody','systemd-network','systemd-resolve','messagebus','sshd'):
                found.append({'username':p[0], 'protocol':'ssh'})
    return found

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*a,**kw): super().__init__(*a,directory=str(WEB),**kw)
    def log_message(self, fmt, *args):
        Path('/var/log/din-vpn-api').parent.mkdir(parents=True,exist_ok=True)
        with open('/var/log/din-vpn-api','a') as f: f.write('%s %s\n'%(self.log_date_time_string(),fmt%args))
    def send_json(self, code, data):
        raw=json.dumps(data).encode(); self.send_response(code); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(raw))); self.send_header('Cache-Control','no-store'); self.send_header('Access-Control-Allow-Origin','*'); self.send_header('Access-Control-Allow-Headers','Authorization, Content-Type'); self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS'); self.end_headers(); self.wfile.write(raw)
    def authorized(self):
        token=self.headers.get('Authorization','')
        if token.startswith('Bearer '): token=token[7:]
        return secrets.compare_digest(token,current_key())
    def do_OPTIONS(self):
        self.send_response(204); self.send_header('Access-Control-Allow-Origin','*'); self.send_header('Access-Control-Allow-Headers','Authorization, Content-Type'); self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS'); self.end_headers()
    def do_GET(self):
        path=urllib.parse.urlparse(self.path).path
        if path in ('/','/index.html'): return super().do_GET()
        if path == '/api/health': return self.send_json(200,{'ok':True,'service':'DIN VPN API'})
        if not self.authorized(): return self.send_json(401,{'ok':False,'error':'Unauthorized'})
        if path == '/api/status': return self.send_json(200,{'ok':True,'api':'ON','uptime_seconds':int(time.time()-STARTED),'port':PORT})
        if path == '/api/info':
            try: domain=subprocess.check_output("hostname -f",shell=True,text=True,stderr=subprocess.DEVNULL).strip()
            except: domain=''
            return self.send_json(200,{'ok':True,'hostname':platform.node(),'domain':domain,'os':platform.platform(),'uptime_seconds':int(time.time()-STARTED)})
        if path == '/api/accounts': return self.send_json(200,{k:account_list(k) for k in ('ssh','vmess','vless','trojan')})
        for kind in ('ssh','vmess','vless','trojan'):
            if path == '/api/accounts/'+kind: return self.send_json(200,{'ok':True,'data':account_list(kind)})
        return self.send_json(404,{'ok':False,'error':'Endpoint not found'})
    def do_POST(self):
        path=urllib.parse.urlparse(self.path).path
        size=int(self.headers.get('Content-Length','0'))
        if size>4096: return self.send_json(413,{'ok':False,'error':'Request too large'})
        try: data=json.loads(self.rfile.read(size) or b'{}')
        except: return self.send_json(400,{'ok':False,'error':'Invalid JSON'})
        if path == '/api/auth/verify':
            key=str(data.get('key',''))
            return self.send_json(200 if secrets.compare_digest(key,current_key()) else 401,{'ok':secrets.compare_digest(key,current_key())})
        if not self.authorized(): return self.send_json(401,{'ok':False,'error':'Unauthorized'})
        if path == '/api/auth/rotate':
            new=str(data.get('key','')).strip()
            if not re.fullmatch(r'[A-Za-z0-9_-]{16,96}',new): return self.send_json(400,{'ok':False,'error':'Key must be 16-96 letters, numbers, _ or -'})
            tmp=KEY_FILE.with_suffix('.tmp'); tmp.write_text(new+'\n'); tmp.chmod(0o600); tmp.replace(KEY_FILE)
            return self.send_json(200,{'ok':True,'message':'Auth key changed. Login again with the new key.'})
        return self.send_json(404,{'ok':False,'error':'Endpoint not found'})

if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0',PORT),Handler).serve_forever()
