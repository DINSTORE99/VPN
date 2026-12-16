import os, sys, json, threading, time, urllib.request, urllib.error
os.environ["VPN_API_ROOT"]="/tmp/sb"; os.environ["VPN_API_DRY_RUN"]="1"
sys.path.insert(0,".")
import vpn_api as A
from http.server import ThreadingHTTPServer
import argparse
A.cmd_keys(argparse.Namespace(action="new",label="web"))
KEY=None
import io, contextlib
buf=io.StringIO()
with contextlib.redirect_stdout(buf): A.cmd_keys(argparse.Namespace(action="new",label="web2"))
KEY=[l for l in buf.getvalue().splitlines() if l.startswith("KEY")][0].split(": ")[1]
srv=ThreadingHTTPServer(("127.0.0.1",18787),A.Handler); threading.Thread(target=srv.serve_forever,daemon=True).start()
def call(m,path,body=None,key=KEY):
    h={"Content-Type":"application/json"}
    if key: h["X-API-Key"]=key
    r=urllib.request.Request("http://127.0.0.1:18787"+path,method=m,headers=h,data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(r) as x: return x.status,json.loads(x.read())
    except urllib.error.HTTPError as e: return e.code,json.loads(e.read())
ok=lambda c,msg: print(("PASS " if c else "FAIL ")+msg) or (c or sys.exit(1))
ok(call("GET","/health",key=None)[0]==200,"health tanpa key")
ok(call("GET","/v1/accounts/ssh",key=None)[0]==401,"tanpa key ditolak")
ok(call("GET","/v1/accounts/ssh",key="salah")[0]==401,"key salah ditolak")
for proto in ["ssh","vmess","vless","trojan"]:
    c,r=call("POST","/v1/accounts/%s"%proto,{"username":"budi","password":"abc123","days":7,"ip_limit":2,"quota_gb":5})
    ok(c==201 and r["username"]=="budi","buat %s -> %s"%(proto,r.get("expired")))
    c,r=call("POST","/v1/accounts/%s"%proto,{"username":"budi"}); ok(c==409,"duplikat %s ditolak"%proto)
    c,r=call("GET","/v1/accounts/%s/budi"%proto); ok(c==200,"detail %s"%proto)
    if proto!="ssh": ok(r["links"]["ws_tls"].split("://")[0]==proto and r["uuid"] in str(r["links"]) or proto=="vmess","link %s ada"%proto)
    c,r=call("POST","/v1/accounts/%s/budi/renew"%proto,{"days":10}); ok(c==201,"renew %s -> %s"%(proto,r.get("expired")))
    c,r=call("POST","/v1/accounts/%s/trial"%proto,{}); ok(c==201 and r["username"].startswith("trial_"),"trial %s"%proto)
    c,r=call("GET","/v1/accounts/%s"%proto); ok(c==200 and len(r["accounts"])==2,"list %s (2 akun)"%proto)
for bad in ["Budi","a","root;ls","../x","bu di","1abc"]:
    ok(call("POST","/v1/accounts/ssh",{"username":bad})[0]==400,"username jahat ditolak: %r"%bad)
ok(call("POST","/v1/accounts/ssh",{"username":"zed","password":"a b"})[0]==400,"password spasi ditolak")
ok(call("POST","/v1/accounts/ssh",{"username":"zed","days":9999})[0]==400,"days di luar batas ditolak")
ok(call("GET","/v1/accounts/foo")[0]==404,"protokol asing 404")
ok(call("DELETE","/v1/accounts/ssh/root")[0] in (404,400),"user sistem tidak bisa dihapus")
for proto in ["ssh","vmess","vless","trojan"]:
    c,r=call("GET","/v1/accounts/%s"%proto)
    for a in r["accounts"]:
        ok(call("DELETE","/v1/accounts/%s/%s"%(proto,a["username"]))[0]==200,"hapus %s/%s"%(proto,a["username"]))
ok(open("/tmp/sb/etc/xray/config.json").read()==open("/tmp/sb/orig.json").read(),"config.json kembali identik dengan aslinya setelah semua dihapus")
for i in range(11): c=call("GET","/v1/accounts/ssh",key="x%d"%i)[0]
ok(c==429,"rate limit auth gagal aktif")
print("SEMUA LULUS")
