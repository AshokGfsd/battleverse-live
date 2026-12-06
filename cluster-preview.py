#!/usr/bin/env python3
"""Opt-in admin-only gateway for a private HTTPS Instabox port preview."""
import base64
import hmac
import http.client
import ipaddress
import os
import secrets
import subprocess
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path

os.umask(0o077)
root=Path(__file__).resolve().parent
run=root/"runtime/cluster"
ip=subprocess.check_output(["tailscale","ip","-4"],text=True).splitlines()[0].strip()
if ipaddress.ip_address(ip) not in ipaddress.ip_network("100.64.0.0/10"):
    raise SystemExit("Tailscale IPv4 required")
password_file=run/"admin.password"
if not password_file.is_file(): raise SystemExit("Start cluster controller first")
def basic(password):
    return "Basic "+base64.b64encode(("admin:"+password).encode()).decode()
upstream_auth=basic(password_file.read_text().strip())
# New gateway credential, separate from the controller credential.
preview_file=run/"preview.password"
if not preview_file.exists():
    try:
        with preview_file.open("x") as f: f.write(secrets.token_urlsafe(32)+"\n")
    except FileExistsError: pass
os.chmod(preview_file,0o600)
password=preview_file.read_text().strip()
auth=basic(password)
max_body=16*1024*1024
class Gateway(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def response(self,status,body=b"",typ="text/plain; charset=utf-8",challenge=False):
        self.send_response(status)
        if challenge: self.send_header("WWW-Authenticate",'Basic realm="BattleVerse private preview"')
        self.send_header("Content-Type",typ)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)
    def forward(self,method):
        # Never forward worker registration or any other endpoint.
        allowed={"/","/legacy","/api/status","/api/config","/api/preview"} if method=="GET" else {"/api/control"}
        if self.path.split("?",1)[0] not in allowed:
            self.response(404,b"Not found"); return
        supplied=self.headers.get("Authorization","")
        if not hmac.compare_digest(supplied.encode(),auth.encode()):
            self.response(401,b"Login required",challenge=True); return
        headers={"Authorization":upstream_auth}
        body=None
        if method=="POST":
            # Browser cross-origin JS cannot send this non-simple header
            # without preflight; this gateway does not enable CORS.
            if self.headers.get("X-Cluster-Request")!="1" or self.headers.get("Sec-Fetch-Site") not in (None,"same-origin"):
                self.response(403,b"Invalid control origin"); return
            if self.headers.get("Content-Type","").split(";")[0].strip()!="application/json":
                self.response(415,b"JSON required"); return
            if self.headers.get("Transfer-Encoding"):
                self.response(400,b"Invalid transfer encoding"); return
            try: n=int(self.headers.get("Content-Length","0"))
            except ValueError: n=0
            if not 0<n<=max_body:
                self.response(413,b"Invalid request size"); return
            self.connection.settimeout(15)
            body=self.rfile.read(n)
            if len(body)!=n:
                self.response(400,b"Incomplete body"); return
            headers.update({"Content-Type":"application/json","X-Cluster-Request":"1","Origin":"http://"+ip+":8090"})
        c=http.client.HTTPConnection(ip,8090,timeout=15)
        try:
            c.request(method,self.path,body=body,headers=headers)
            r=c.getresponse()
            data=r.read(max_body+1)
            if len(data)>max_body: self.response(502,b"Controller response too large"); return
            self.response(r.status,data,r.getheader("Content-Type","application/json"))
        except (OSError,http.client.HTTPException):
            self.response(502,b"Controller unavailable")
        finally: c.close()
    def do_GET(self): self.forward("GET")
    def do_POST(self): self.forward("POST")
    def do_OPTIONS(self): self.response(405,b"Not allowed")

if __name__=="__main__":
    if os.environ.get("BV_PRIVATE_PREVIEW")!="1":
        raise SystemExit("Set BV_PRIVATE_PREVIEW=1 only for a private HTTPS preview or trusted local network")
    # Confirm both upstream APIs before serving the Studio UI.
    for path in ("/api/status","/api/config"):
        c=http.client.HTTPConnection(ip,8090,timeout=5)
        try:
            c.request("GET",path,headers={"Authorization":upstream_auth})
            r=c.getresponse()
            if r.status!=200:
                raise SystemExit("Controller "+path+" returned HTTP "+str(r.status)+". Stop old controller and restart bash cluster.sh.")
            r.read(max_body+1)
        except (OSError,http.client.HTTPException) as e:
            raise SystemExit("Controller not reachable on port 8090. Start cluster.sh first.")
        finally: c.close()
    with ThreadingHTTPServer(("0.0.0.0",8091),Gateway) as server:
        print("Admin-only gateway listening on 8091. Publish ONLY as private HTTPS.",flush=True)
        print("Username: admin",flush=True)
        print("Preview password saved in runtime/cluster/preview.password (private file).",flush=True)
        print("Worker API stays on private Tailscale port 8090.",flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
