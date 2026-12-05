#!/usr/bin/env python3
"""Single-controller direct-stream cluster; fail closed on unconfirmed stop."""
import base64, hashlib, hmac, json, os, re, secrets, signal, socket, subprocess, sys, threading, time, urllib.request, urllib.error
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

ROOT=Path(__file__).resolve().parent
RUN=ROOT/"runtime"/"cluster"
RUN.mkdir(parents=True,exist_ok=True)
PORT=8090
POLL=3
LEASE=18
STALE=12
MAX_BODY=8*1024*1024
PROFILES={"1080p60":(1920,60,17000),"1440p60":(2560,60,34000),"4k30":(3840,30,42000),"4k60":(3840,60,50000)}
NODE_RE=re.compile(r"^[a-zA-Z0-9_.-]{1,100}$")
KEY_RE=re.compile(r"^[A-Za-z0-9_-]{8,200}$")
def atomic_json(path,value):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value,ensure_ascii=False)); os.chmod(tmp,0o600); tmp.replace(path)
def valid_settings(x):
    return isinstance(x,dict) and isinstance(x.get("cfg"),dict) and isinstance(x.get("roster"),list) and 2<=len(x["roster"])<=8
def equal(a,b):
    return isinstance(a,str) and hmac.compare_digest(a.encode(),b.encode())
def number(v,default=0):
    return v if type(v) in (int,float) and abs(v)<1e15 else default
def secret_file(name):
    p=RUN/name
    if not p.exists():
        p.write_text(secrets.token_urlsafe(32)+"\n"); os.chmod(p,0o600)
    return p.read_text().strip()
def persisted_settings():
    for p in (RUN/"settings.json",ROOT/"config/settings.json"):
        if p.exists():
            try:
                x=json.loads(p.read_text())
                if valid_settings(x) and len(json.dumps(x).encode())<MAX_BODY-65536: return x
            except Exception: pass
    return None
class Cluster:
    def __init__(self):
        self.lock=threading.RLock()
        self.nodes={}
        self.want=False
        self.active=None
        self.run_id=None
        self.stopping=False
        self.target=None
        self.profile="4k60"
        self.key=None
        self.auto=True
        self.settings=persisted_settings()
        self.events=[]
        self.last_switch=0
        self.epoch=secrets.token_hex(12)
        self.note("Controller ready. No automatic stream start.")
    def note(self,msg):
        self.events.append({"time":time.strftime("%H:%M:%S",time.gmtime()),"message":msg})
        self.events=self.events[-40:]
    def fresh(self,n,now): return now-n["seen"]<STALE
    def candidates(self,now,exclude=None):
        return sorted((k for k,n in self.nodes.items() if k!=exclude and self.fresh(n,now) and n["state"]=="idle" and n["good"]>=3 and n["ready"]), key=lambda k:(self.nodes[k]["steal"],self.nodes[k]["load"],k))
    def assign(self,k,now):
        self.active=k; self.run_id=secrets.token_hex(16); self.stopping=False; self.target=None; self.last_switch=now
        self.nodes[k]["bad"]=0; self.note("Assigned "+k+" / "+self.profile)
    def tick(self,now):
        if self.active:
            n=self.nodes.get(self.active)
            if not n or not self.fresh(n,now):
                if not self.stopping:
                    self.stopping=True; self.target=None
                    self.note("Active node unreachable: lease revoked; waiting for confirmed stop. No second encoder.")
                return
            if self.stopping:
                if n["state"]=="idle" and n.get("stopped_id")==self.run_id:
                    old=self.active
                    self.active=None; self.run_id=None; self.stopping=False
                    self.note("Confirmed stopped: "+old)
                    if self.want and self.auto:
                        choices=self.candidates(now,old)
                        if choices: self.assign(self.target if self.target in choices else choices[0],now)
                        else: self.want=False; self.key=None; self.note("No healthy standby; start manually when ready.")
                    else: self.want=False; self.key=None
                return
            if n["state"]=="idle" and n.get("stopped_id")==self.run_id:
                self.note("Primary exited: "+self.active)
                self.stopping=True
                self.tick(now)
                return
            if self.auto and self.want and now-self.last_switch>=60 and n["bad"]>=3:
                choices=self.candidates(now,self.active)
                if choices:
                    self.target=choices[0]; self.stopping=True
                    self.note("Sustained unhealthy stream; stopping "+self.active+" before switching to "+self.target)
    def poll(self,m):
        with self.lock:
            k=m.get("node")
            if not isinstance(k,str) or not NODE_RE.fullmatch(k): raise ValueError("Invalid node")
            if m.get("state") not in ("idle","starting","running","stopping","blocked"): raise ValueError("Invalid state")
            now=time.monotonic()
            old=self.nodes.get(k,{})
            stats=m.get("stats",{})
            if not isinstance(stats,dict): stats={}
            n={"seen":now,"state":m["state"],"stopped_id":m.get("stopped_id"),"running_id":m.get("running_id"),"steal":max(0,min(100,number(m.get("steal"),100))),"load":number(m.get("load"),99),"ready":m.get("ready") is True,"stats":{x:number(stats.get(x),None) for x in ("frames","fps","dup","drop","speed","interval_dup_pct","interval_drop_pct","interval_fps")},"good":old.get("good",0),"bad":old.get("bad",0),"error":str(m.get("error",""))[:160]}
            healthy=n["steal"]<=5 and n["ready"]
            n["good"]=min(10,n["good"]+1) if healthy else 0
            bad=n["steal"]>=20 or (n["state"]=="running" and ((n["stats"]["interval_dup_pct"] or 0)>5 or (n["stats"]["interval_drop_pct"] or 0)>5 or (n["stats"]["interval_fps"] is not None and n["stats"]["interval_fps"]<PROFILES[self.profile][1]*.90)))
            n["bad"]=min(20,n["bad"]+1) if bad else 0
            self.nodes[k]=n
            self.tick(now)
            if k==self.active and self.want and not self.stopping:
                reply={"action":"run","id":self.run_id,"lease":LEASE}
                if m.get("running_id")!=self.run_id:
                    reply.update(profile=self.profile,key=self.key,settings=self.settings)
                return reply
            # Explicit stop also fences a worker left over from a controller restart.
            return {"action":"stop","id":self.run_id if k==self.active else m.get("running_id")}
    def command(self,m):
        with self.lock:
            now=time.monotonic(); self.tick(now)
            action=m.get("action")
            if action=="stop":
                self.want=False; self.target=None
                if self.active: self.stopping=True; self.note("Operator requested stop.")
                else: self.key=None
            elif action=="start":
                if self.active or self.want: raise ValueError("Stop existing assignment first")
                if len(self.nodes)<2 or any(not self.fresh(n,now) or n["state"]!="idle" for n in self.nodes.values()): raise ValueError("Both workers must be online and idle. Stop any external encoder before starting.")
                p=m.get("profile"); key=m.get("key")
                if p not in PROFILES or not isinstance(key,str) or not KEY_RE.fullmatch(key): raise ValueError("Invalid profile or stream key")
                choices=self.candidates(now)
                if not choices: raise ValueError("No healthy idle worker (three low-steal samples required)")
                selected=m.get("node","auto")
                if selected!="auto" and selected not in choices: raise ValueError("Selected worker is not healthy")
                self.key=key; self.profile=p; self.auto=m.get("auto") is True; self.want=True
                self.assign(choices[0] if selected=="auto" else selected,now)
            elif action=="switch":
                if not self.active or self.stopping or not self.want: raise ValueError("No running assignment")
                choices=self.candidates(now,self.active)
                if not choices: raise ValueError("No healthy standby")
                self.target=choices[0]; self.auto=True; self.stopping=True
                self.note("Operator requested switch; waiting for old encoder stop.")
            elif action=="settings":
                if self.active or self.want: raise ValueError("Stop stream before changing roster")
                x=m.get("settings")
                if not valid_settings(x): raise ValueError("Expected exported game settings with cfg and 2–8 roster entries")
                atomic_json(RUN/"settings.json",x); self.settings=x; self.note("Shared game settings updated.")
            else: raise ValueError("Unknown action")
            return self.status()
    def status(self):
        with self.lock:
            now=time.monotonic(); self.tick(now)
            return {"active":self.active,"desired":self.want,"stopping":self.stopping,"profile":self.profile,"auto":self.auto,"settings_synced":self.settings is not None,"nodes":{k:{x:v for x,v in n.items() if x not in ("seen","stopped_id","running_id")} | {"online":self.fresh(n,now),"age":round(now-n["seen"],1)} for k,n in self.nodes.items()},"events":self.events[-15:]}
def controller(ip):
    cluster=Cluster()
    token=secret_file("pair.token"); password=secret_file("admin.password")
    admin="Basic "+base64.b64encode(("admin:"+password).encode()).decode()
    bearer="Bearer "+token
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def reply(self,code,body,typ="application/json"):
            if isinstance(body,dict): body=json.dumps(body).encode()
            if isinstance(body,str): body=body.encode()
            self.send_response(code)
            self.send_header("Content-Type",typ)
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers(); self.wfile.write(body)
        def auth(self,expected):
            if equal(self.headers.get("Authorization"),expected): return True
            self.send_response(401)
            if expected==admin: self.send_header("WWW-Authenticate",'Basic realm="BattleVerse Cluster"')
            self.send_header("Content-Length","0"); self.end_headers(); return False
        def do_GET(self):
            if not self.auth(admin): return
            if self.path=="/": self.reply(200,(ROOT/"cluster.html").read_bytes(),"text/html; charset=utf-8")
            elif self.path=="/api/status": self.reply(200,cluster.status())
            else: self.reply(404,{"error":"Not found"})
        def do_POST(self):
            worker=self.path=="/api/worker"
            if not worker and self.path!="/api/control": self.reply(404,{"error":"Not found"}); return
            if not self.auth(bearer if worker else admin): return
            if not worker and (self.headers.get("X-Cluster-Request")!="1" or self.headers.get("Origin") not in (None,"http://"+self.headers.get("Host",""))):
                self.reply(403,{"error":"Invalid control origin"}); return
            try:
                self.connection.settimeout(10)
                size=int(self.headers.get("Content-Length","0"))
                if not 0<size<=MAX_BODY: raise ValueError("Invalid request size")
                m=json.loads(self.rfile.read(size))
                if not isinstance(m,dict): raise ValueError("Expected object")
                self.reply(200,cluster.poll(m) if worker else cluster.command(m))
            except (ValueError,KeyError,TypeError,UnicodeError) as e: self.reply(400,{"error":str(e)[:180]})
    print("Cluster dashboard: http://"+ip+":"+str(PORT),flush=True)
    print("Username: admin",flush=True); print("Password: "+password,flush=True)
    print("Worker pairing code: "+ip+":"+token,flush=True)
    print("Private Tailscale only. Do not publish this HTTP port.",flush=True)
    server=ThreadingHTTPServer((ip,PORT),Handler)
    server.serve_forever()
def group_alive(pgid):
    # Zombies cannot send video, but can keep a process group ID alive.
    for p in Path("/proc").iterdir():
        if not p.name.isdigit(): continue
        try:
            tail=(p/"stat").read_text().rsplit(")",1)[1].split()
            if int(tail[2])==pgid and tail[0] not in ("Z","X"): return True
        except (OSError,ValueError,IndexError): pass
    return False
def cpu():
    a=list(map(int,Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    return sum(a),a[7]
def log_stats(path):
    try:
        with path.open("rb") as f: f.seek(max(0,path.stat().st_size-65536)); data=f.read().decode(errors="replace")
    except OSError: return {}
    lines=[l for l in data.splitlines() if re.search(r"frame=\s*\d+",l)]
    if not lines: return {}
    line=lines[-1]
    out={}
    for k,p in {"frames":r"frame=\s*(\d+)","fps":r"fps=\s*([\d.]+)","dup":r"\bdup=\s*(\d+)","drop":r"\bdrop=\s*(\d+)","speed":r"speed=\s*([\d.]+)x"}.items():
        m=re.search(p,line)
        if m: out[k]=float(m.group(1))
        elif k in ("dup","drop"): out[k]=0
    return out
class Worker:
    def __init__(self,ip,token):
        self.url="http://"+ip+":"+str(PORT)+"/api/worker"; self.token=token; self.node=socket.gethostname()
        if not NODE_RE.fullmatch(self.node): raise ValueError("Invalid hostname")
        self.p=None; self.id=None; self.stopped=None; self.lease=0; self.error=""; self.prev=cpu(); self.oldstats={}; self.stat_time=0; self.launched=0
        self.log=ROOT/"runtime/encoder.log"
        self.settings=RUN/"worker-settings.json"
        self.ready=False
        self.check_ready()
    def check_ready(self):
        import shutil
        self.browser=shutil.which("google-chrome") or shutil.which("chromium")
        self.ready=bool(self.browser and all(shutil.which(x) for x in ("ffmpeg","Xvfb","xdpyinfo","pactl","pulseaudio","flock")))
    def stop(self,assignment=None):
        if self.p:
            try:
                if self.p.poll() is None: os.killpg(self.p.pid,signal.SIGTERM)
                self.p.wait(timeout=15)
            except subprocess.TimeoutExpired:
                try: os.killpg(self.p.pid,signal.SIGKILL)
                except ProcessLookupError: pass
                self.p.wait(timeout=5)
            except ProcessLookupError: pass
            # Acknowledge only after all live processes in the encoder group have stopped.
            if group_alive(self.p.pid):
                try: os.killpg(self.p.pid,signal.SIGKILL)
                except ProcessLookupError: pass
                for _ in range(20):
                    if not group_alive(self.p.pid): break
                    time.sleep(.1)
                else:
                    self.error="Cannot confirm encoder process group stopped"
                    return False
        self.stopped=self.id or assignment or self.stopped
        self.p=None; self.id=None; self.oldstats={}; self.lease=0
        return True
    def start(self,m):
        p=m.get("profile"); key=m.get("key")
        if not self.ready or p not in PROFILES or not isinstance(key,str) or not KEY_RE.fullmatch(key): raise ValueError("Invalid start or missing dependencies")
        h,fps,rate=PROFILES[p]
        if subprocess.run(["flock","-n",str(ROOT/"runtime/stream.lock"),"true"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:
            raise ValueError("Existing local stream holds lock")
        if self.log.exists(): self.log.unlink()
        env=os.environ.copy()
        for k in list(env):
            if k.startswith("BATTLEVERSE_BENCH_") or k in ("BATTLEVERSE_CDP_PORT","DISPLAY_NUMBER","YOUTUBE_STREAM_KEY","AUDIO_SOURCE","BATTLEVERSE_CLUSTER_SETTINGS"): env.pop(k,None)
        env.update(BATTLEVERSE_CLUSTER="1",YOUTUBE_STREAM_KEY=key,YOUTUBE_RTMPS_URL="rtmps://a.rtmps.youtube.com/live2",VIDEO_HEIGHT=str(h),VIDEO_FPS=str(fps),VIDEO_BITRATE=str(rate)+"k",VIDEO_PRESET="ultrafast",AUDIO_SOURCE="auto",CHROMIUM_BIN=self.browser)
        if m.get("settings") is not None:
            if not valid_settings(m["settings"]): raise ValueError("Invalid shared game settings")
            atomic_json(self.settings,m["settings"]); env["BATTLEVERSE_CLUSTER_SETTINGS"]=str(self.settings)
        self.error=""; self.oldstats={}; self.launched=time.monotonic()
        with (RUN/"worker.log").open("wb") as f:
            self.p=subprocess.Popen(["bash","scripts/stream.sh","live"],cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=f,start_new_session=True)
        self.id=m["id"]; self.stopped=None
    def report(self):
        t=time.monotonic()
        if self.p and self.p.poll() is not None:
            self.error="Encoder exited ("+str(self.p.returncode)+")"
            self.stop()
        a=cpu(); steal=100*(a[1]-self.prev[1])/max(1,a[0]-self.prev[0]); self.prev=a
        if self.p:
            state="starting" if t-self.launched<12 else "running"
            stats=log_stats(self.log)
            if "frames" in stats and "frames" in self.oldstats:
                df=stats["frames"]-self.oldstats["frames"]
                if t-self.stat_time>0:
                    stats["interval_fps"]=round(df/(t-self.stat_time),2)
                    stats["interval_dup_pct"]=round(100*max(0,stats.get("dup",0)-self.oldstats.get("dup",0))/max(1,df),2)
                    stats["interval_drop_pct"]=round(100*max(0,stats.get("drop",0)-self.oldstats.get("drop",0))/max(1,df),2)
            self.oldstats=stats.copy(); self.stat_time=t
        else:
            stats={}; state="idle"
            # Refuse to become candidate when an external local stream holds its lock.
            if subprocess.run(["flock","-n",str(ROOT/"runtime/stream.lock"),"true"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode: state="blocked"
        return {"node":self.node,"state":state,"stopped_id":self.stopped,"running_id":self.id,"steal":round(steal,2),"load":os.getloadavg()[0],"ready":self.ready,"stats":stats,"error":self.error}
    def loop(self):
        print("Worker registered as "+self.node+"; polling controller.",flush=True)
        while True:
            if self.p and time.monotonic()>=self.lease:
                self.error="Lease expired; stopping encoder"; self.stop()
            try:
                req=urllib.request.Request(self.url,data=json.dumps(self.report()).encode(),headers={"Authorization":"Bearer "+self.token,"Content-Type":"application/json"})
                with urllib.request.urlopen(req,timeout=4) as r: m=json.loads(r.read(MAX_BODY))
                if m.get("action")=="run":
                    if self.p and self.id!=m.get("id"):
                        if not self.stop(): raise ValueError("Previous encoder still active")
                    if not self.p and self.stopped!=m.get("id"):
                        try: self.start(m)
                        except (ValueError,OSError,KeyError):
                            self.error="Encoder startup failed"
                            self.stopped=m.get("id")
                            self.id=None
                    if self.p and self.id==m.get("id"): self.lease=time.monotonic()+min(LEASE,max(1,number(m.get("lease"),1)))
                else:
                    self.stop(m.get("id"))
            except (OSError,ValueError,KeyError,TypeError,urllib.error.URLError) as e:
                self.error="Controller unavailable or invalid assignment"
                if self.p and time.monotonic()>=self.lease: self.stop()
            time.sleep(POLL)
def terminate(*_): raise KeyboardInterrupt
signal.signal(signal.SIGTERM,terminate)
if __name__=="__main__":
    if len(sys.argv)<3: raise SystemExit("cluster.py controller IP | worker IP (token via env)")
    if sys.argv[1]=="controller":
        try: controller(sys.argv[2])
        except KeyboardInterrupt: pass
    elif sys.argv[1]=="worker":
        w=Worker(sys.argv[2],os.environ.pop("BV_CLUSTER_TOKEN"))
        try: w.loop()
        except KeyboardInterrupt: pass
        finally: w.stop()
    else: raise SystemExit("Unknown mode")
