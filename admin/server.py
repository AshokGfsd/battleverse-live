#!/usr/bin/env python3
"""BattleVerse operator console. Linux, standard library + optional websocket-client."""
import argparse
import base64
import fcntl
import hmac
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "runtime"
RUN.mkdir(exist_ok=True)
ENV = ROOT / ".env"
CONFIG = ROOT / "config/settings.json"
AUDIO_CONFIG = ROOT / "config/audio.json"
MUSIC = RUN / "bgm.mp3"
AUDIO_DEFAULT = dict(bgm_enabled=False,bgm_volume=.22,sfx_volume=.65)
RECORD = RUN / "admin-stream.json"
PASSWORD = RUN / "admin.password"
MODES = ["thread","shield","territory","blade","gravity","rope","bomb","energy","shrink"]
PRESETS = ["ultrafast","superfast","veryfast","faster","fast","medium"]
NAMES = ["Osimhen","Ronaldo","Irankunda","Messi","Arif Aiman","Shomurodov","Güler","Ederson"]
COLORS = ["#ff5278","#edf4ff","#38dfcb","#5998ff","#ffd467","#b68aff","#57e58a","#ff9d52"]
DEFAULT = dict(mode="thread",count=8,threads=15,spread=48,speed=240,radius=32,time=55,minutes=10,boost=1,quality=1.5,fx=True,trails=True,sound=True,rotation=False,auto=True,bounce=True,demo=False)
MUTEX = threading.RLock()
PREVIEW_LOCK = threading.Lock()
MONITOR_SLOT = threading.BoundedSemaphore(1)
CACHE = (0, None)
CHILD = None
LAST_EXIT = None
CPU_PREV = None
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))
CDP_PORT = 9229

def atomic(path, data, mode=0o600):
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_name(path.name + "." + secrets.token_hex(6))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)

def env_values():
    result = {}
    if ENV.exists():
        for line in ENV.read_text().splitlines():
            m = re.match(r"^\s*(?:export\s+)?([A-Z_][A-Z0-9_]*)=(.*)$", line)
            if m:
                try:
                    parts = shlex.split(m[2], comments=True)
                    result[m[1]] = parts[0] if len(parts)==1 else ""
                except ValueError:
                    pass
    return result

def save_encoder(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid encoder settings")
    rate = data.get("bitrate")
    preset = data.get("preset")
    key = data.get("key","")
    old_values=env_values()
    height=data.get("height",int(old_values.get("VIDEO_HEIGHT","1920")))
    fps=data.get("fps",int(old_values.get("VIDEO_FPS","60")))
    if type(height) is not int or height not in (1280,1920,2560,3840) or type(fps) is not int or fps not in (30,60):
        raise ValueError("Invalid video resolution or FPS")
    if type(rate) is not int or not 3000 <= rate <= 50000 or preset not in PRESETS:
        raise ValueError("Choose 3000–20000 kbps and a valid encoder preset")
    if not isinstance(key,str) or (key and not re.fullmatch(r"[A-Za-z0-9_-]{8,200}",key)):
        raise ValueError("Invalid YouTube stream key")
    updates = {"VIDEO_BITRATE":str(rate)+"k","VIDEO_PRESET":preset,"VIDEO_HEIGHT":str(height),"VIDEO_FPS":str(fps)}
    if key: updates["YOUTUBE_STREAM_KEY"] = key
    old = ENV.read_text() if ENV.exists() else (ROOT/".env.example").read_text()
    lines = [line for line in old.splitlines() if not any(re.match(r"^\s*(?:export\s+)?"+k+r"=",line) for k in updates)]
    lines.extend(k+"="+shlex.quote(v) for k,v in updates.items())
    atomic(ENV,"\n".join(lines)+"\n")

def clean_settings(data):
    if not isinstance(data,dict) or not isinstance(data.get("cfg"),dict) or not isinstance(data.get("roster"),list):
        raise ValueError("Invalid game configuration")
    incoming = data["cfg"]
    cfg = DEFAULT.copy()
    mode = incoming.get("mode","thread")
    if mode not in MODES: raise ValueError("Unknown game")
    cfg["mode"] = mode
    ranges = dict(count=(2,8),threads=(3,30),spread=(10,100),speed=(100,500),radius=(17,45),time=(20,180),minutes=(1,60),boost=(.5,2))
    for k,(lo,hi) in ranges.items():
        v = incoming.get(k,cfg[k])
        if type(v) not in (int,float) or not lo <= v <= hi: raise ValueError("Invalid "+k)
        cfg[k] = float(v) if k=="boost" else int(v)
    for k in ("fx","trails","sound","rotation","bounce"):
        v = incoming.get(k,cfg[k])
        if type(v) is not bool: raise ValueError("Invalid "+k)
        cfg[k] = v
    if len(data["roster"]) != 8: raise ValueError("Exactly eight roster slots required")
    roster = []
    for i,p in enumerate(data["roster"]):
        if not isinstance(p,dict): raise ValueError("Invalid player")
        name, color, image, enabled = p.get("name"),p.get("color"),p.get("image",""),p.get("enabled",True)
        if not isinstance(name,str) or not name.strip() or len(name)>24 or not isinstance(color,str) or not re.fullmatch(r"#[0-9a-fA-F]{6}",color) or type(enabled) is not bool:
            raise ValueError("Invalid player name, color or status")
        if not isinstance(image,str) or len(image)>1500000 or (image and not re.fullmatch(r"data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/]+={0,2}",image)):
            raise ValueError("Invalid player photo")
        radius=p.get("radius",0)
        scale=p.get("speedScale",1)
        if type(radius) not in (int,float) or (radius!=0 and not 17<=radius<=45) or type(scale) not in (int,float) or not .5<=scale<=1.5: raise ValueError("Invalid individual radius or speed")
        roster.append(dict(id=i,name=name.strip(),color=color,image=image,enabled=enabled,radius=int(radius),speedScale=float(scale)))
    if sum(p["enabled"] for p in roster)<2: raise ValueError("Enable at least two players")
    result = dict(cfg=cfg,roster=roster)
    return result

def load_settings():
    if CONFIG.exists(): return clean_settings(json.loads(CONFIG.read_text()))
    return dict(cfg=DEFAULT.copy(),roster=[dict(id=i,name=n,color=COLORS[i],image="",enabled=True,radius=0,speedScale=1) for i,n in enumerate(NAMES)])

def lock_busy():
    with open(RUN/"stream.lock","a") as f:
        try: fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: return True
        fcntl.flock(f,fcntl.LOCK_UN)
        return False

def proc_identity(pid):
    try:
        fields = Path("/proc/"+str(pid)+"/stat").read_text().rsplit(")",1)[1].split()
        return None if fields[0]=="Z" else fields[19]
    except (OSError,IndexError): return None

def managed():
    global CHILD,LAST_EXIT
    if CHILD is not None and CHILD.poll() is not None:
        LAST_EXIT = CHILD.returncode
        CHILD = None
    try:
        r=json.loads(RECORD.read_text())
        if type(r["pid"]) is int and proc_identity(r["pid"])==r["identity"] and r["identity"] is not None: return r
    except (OSError,ValueError,KeyError,TypeError): pass
    return None

def start(mode, duration=30):
    global CHILD,LAST_EXIT,CACHE
    if mode not in ("live","preview"): raise ValueError("Invalid mode")
    if mode=="preview" and (type(duration) is not int or not 5<=duration<=300): raise ValueError("Preview duration: 5–300 seconds")
    if managed() or lock_busy(): raise ValueError("A stream is already running. Stop it first.")
    if mode=="live" and not env_values().get("YOUTUBE_STREAM_KEY"): raise ValueError("Save your YouTube stream key first")
    args=[str(ROOT/"scripts/stream.sh"),mode]
    if mode=="preview": args.append(str(duration))
    env=os.environ.copy()
    env["BATTLEVERSE_CDP_PORT"]=str(CDP_PORT)
    # Do not expose the encoder log or command line to the browser.
    fd=os.open(RUN/"admin-runner.log",os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,"wb") as log:
        CHILD=subprocess.Popen(args,cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
    identity=proc_identity(CHILD.pid)
    if not identity: raise ValueError("Stream runner exited during startup")
    atomic(RECORD,json.dumps(dict(pid=CHILD.pid,identity=identity,mode=mode,started=time.time(),display=env_values().get("DISPLAY_NUMBER","97"),height=int(env_values().get("VIDEO_HEIGHT","1920")),fps=int(env_values().get("VIDEO_FPS","60")))))
    LAST_EXIT=None
    CACHE=(0,None)

def stop():
    r=managed()
    if not r:
        if lock_busy(): raise ValueError("This stream was started outside the admin panel. Stop it in its original terminal first.")
        raise ValueError("No managed stream is running")
    try: os.kill(r["pid"],signal.SIGTERM)
    except ProcessLookupError: pass

def cdp(expr):
    # Only fixed, server-authored expressions are used. No arbitrary JS endpoint.
    if not managed() or not lock_busy(): raise ValueError("Start a stream from this admin panel first")
    try:
        import websocket
    except ImportError:
        raise ValueError("Install python3-websocket for live game controls")
    try:
        with HTTP.open("http://127.0.0.1:"+str(CDP_PORT)+"/json/list",timeout=2) as response:
            pages=json.load(response)
        page=next(p for p in pages if p.get("type")=="page" and p.get("url","").endswith("/runtime/broadcast.html"))
        url=page["webSocketDebuggerUrl"]
        parsed=urlsplit(url)
        if parsed.scheme!="ws" or parsed.hostname not in ("127.0.0.1","localhost") or parsed.port!=CDP_PORT: raise ValueError("Invalid local debugging target")
        ws=websocket.create_connection(url,timeout=2,suppress_origin=True,http_no_proxy=["localhost","127.0.0.1"])
        try:
            ws.send(json.dumps(dict(id=1,method="Runtime.evaluate",params=dict(expression=expr,returnByValue=True))))
            while True:
                msg=json.loads(ws.recv())
                if msg.get("id")==1:
                    res=msg.get("result",{})
                    if msg.get("error") or res.get("exceptionDetails"): raise ValueError("Game rejected the command")
                    return res.get("result",{}).get("value")
        finally: ws.close()
    except ValueError: raise
    except Exception: raise ValueError("Live browser is not ready. Try again after startup.")

def live_action(data):
    action=data.get("action")
    cmds={"pause":"paused=true;syncPause()","resume":"paused=false;syncPause()","next":"$('next').click()","restart_round":"$('restart').click()","new_championship":"newChamp()"}
    if action in cmds: expr=cmds[action]
    elif action=="select":
        mode=data.get("mode")
        if mode not in MODES: raise ValueError("Unknown game")
        expr="cfg.mode="+json.dumps(mode)+";start();syncControls()"
    elif action in ("boost","vote"):
        p=data.get("player")
        if type(p) is not int or not 0<=p<8: raise ValueError("Invalid player")
        expr=("boost" if action=="boost" else "vote")+"("+str(p)+")"
    elif action=="apply":
        s=clean_settings(data.get("settings"))
        payload=json.dumps(s,ensure_ascii=True)
        expr="(()=>{const s="+payload+";cfg=validate(s.cfg);cfg.quality=BV_QUALITY;roster=validRoster(s.roster);bvSetAudio(BV_AUDIO);imgCache.clear();syncControls();resize();newChamp();return true})()"
    elif action=="audio":
        a=load_audio()
        expr="bvSetAudio("+json.dumps(a)+","+json.dumps(music_version())+")"
    else: raise ValueError("Unknown game action")
    cdp(expr)

def music_version():
    return str(MUSIC.stat().st_mtime_ns) if MUSIC.exists() else ""

def load_audio():
    a=AUDIO_DEFAULT.copy()
    if AUDIO_CONFIG.exists(): a.update(json.loads(AUDIO_CONFIG.read_text()))
    return a

def save_audio(data):
    a=load_audio()
    enabled=data.get("bgm_enabled",a["bgm_enabled"])
    if type(enabled) is not bool: raise ValueError("Invalid BGM setting")
    a["bgm_enabled"]=enabled
    for k in ("bgm_volume","sfx_volume"):
        v=data.get(k,a[k])
        if type(v) not in (int,float) or not 0<=v<=1: raise ValueError("Invalid audio volume")
        a[k]=v
    if enabled and not MUSIC.exists(): raise ValueError("Upload an MP3 first")
    atomic(AUDIO_CONFIG,json.dumps(a))
    if managed() and lock_busy():
        try: live_action({"action":"audio"})
        except ValueError: return {"ok":True,"applied":False}
    return {"ok":True,"applied":True}

def upload_music(data):
    raw=data.get("base64")
    if not isinstance(raw,str) or len(raw)>11_000_000: raise ValueError("MP3 limit: 8 MB")
    try: b=base64.b64decode(raw,validate=True)
    except Exception: raise ValueError("Invalid audio file")
    if not 100<len(b)<=8_000_000 or not (b.startswith(b"ID3") or (b[0]==255 and b[1]&224==224)): raise ValueError("Upload a valid MP3 file (max 8 MB)")
    tmp=MUSIC.with_name("bgm-"+secrets.token_hex(6)+".mp3")
    fd=os.open(tmp,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    try:
        with os.fdopen(fd,"wb") as f:f.write(b)
        result=subprocess.run(["ffprobe","-v","error","-select_streams","a:0","-show_entries","stream=codec_name","-of","default=nw=1:nk=1",str(tmp)],capture_output=True,timeout=10)
        if result.returncode or result.stdout.strip()!=b"mp3":raise ValueError("Invalid MP3 audio")
        os.replace(tmp,MUSIC)
    finally:tmp.unlink(missing_ok=True)
    return save_audio({"bgm_enabled":True})

def encoder_stats(mode):
    path=RUN/("encoder.log" if mode=="live" else "admin-runner.log")
    try:
        with path.open("rb") as f:
            f.seek(max(0,path.stat().st_size-24576))
            txt=f.read().decode(errors="replace")
        lines=[l for l in txt.replace("\r","\n").splitlines() if re.search(r"frame=\s*\d+",l)]
        if not lines:return {}
        l=lines[-1]
        out={}
        for key,pat in {"frames":r"frame=\s*(\d+)","fps":r"fps=\s*([\d.]+)","speed":r"speed=\s*([\d.]+)x","bitrate":r"bitrate=\s*([\d.]+)kbits/s","drop":r"drop=\s*(\d+)"}.items():
            m=re.search(pat,l)
            if m:out[key]=float(m[1])
        return out
    except OSError:return {}

def machine():
    global CPU_PREV
    cpu=None
    try:
        vals=list(map(int,Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
        total,idle=sum(vals),vals[3]+vals[4]
        if CPU_PREV and total>CPU_PREV[0]:cpu=round(100*(1-(idle-CPU_PREV[1])/(total-CPU_PREV[0])),1)
        CPU_PREV=(total,idle)
        mem={k:int(v.strip().split()[0]) for k,v in (line.split(":",1) for line in Path("/proc/meminfo").read_text().splitlines()) if k in ("MemTotal","MemAvailable")}
        disk=shutil.disk_usage(ROOT)
        return dict(cpu=cpu,ram=round(100*(1-mem["MemAvailable"]/mem["MemTotal"]),1),ram_total=round(mem["MemTotal"]/1048576,2),disk_free=round(disk.free/1073741824,2),cores=os.cpu_count())
    except (OSError,ValueError,KeyError,IndexError):return dict(cpu=cpu)

def status():
    r=managed()
    busy=lock_busy()
    mode=r["mode"] if r else ("external" if busy else "idle")
    e=env_values()
    metrics=encoder_stats(mode if mode!="external" else "live") if busy else {}
    game=None
    if r and busy:
        try: game=cdp("({fps:document.getElementById('fps').textContent,mode:cfg.mode,paused:paused,battle:battle,phase:phase})")
        except ValueError: pass
    return dict(mode=mode,active=bool(r or busy),managed=bool(r),ready=busy,elapsed=int(time.time()-r["started"]) if r else None,encoder=metrics,game=game,machine=machine(),last_exit=LAST_EXIT,key_set=bool(e.get("YOUTUBE_STREAM_KEY")),bitrate=int(e.get("VIDEO_BITRATE","17000k").rstrip("k")) if re.fullmatch(r"\d+k",e.get("VIDEO_BITRATE","17000k")) else 17000,preset=e.get("VIDEO_PRESET","ultrafast"),preview_file=(ROOT/"recordings/preview.mp4").exists() and not busy and not r,height=int(e.get("VIDEO_HEIGHT","1920")),fps=int(e.get("VIDEO_FPS","60")),active_height=r.get("height",1920) if r else None,active_fps=r.get("fps",60) if r else None,audio_source=(RUN/"audio-source").read_text().strip() if busy and (RUN/"audio-source").exists() else "unknown",audio=load_audio(),music_set=MUSIC.exists())

def screenshot():
    global CACHE
    with PREVIEW_LOCK:
        if not lock_busy(): raise ValueError("Start a stream to see the actual capture")
        if CACHE[1] and time.monotonic()-CACHE[0]<1.2:return CACHE[1]
        r=managed()
        display=r.get("display","97") if r else env_values().get("DISPLAY_NUMBER","97")
        if not re.fullmatch(r"\d+",display):raise ValueError("Invalid display")
        try:
            info=subprocess.check_output(["xdpyinfo","-display",":"+display],stderr=subprocess.DEVNULL,timeout=2).decode()
            size=re.search(r"dimensions:\s+(\d+x\d+) pixels",info)
            if not size:raise ValueError("Display not ready")
            data=subprocess.check_output(["ffmpeg","-hide_banner","-loglevel","error","-f","x11grab","-draw_mouse","0","-video_size",size[1],"-i",":"+display+".0","-frames:v","1","-vf","scale=540:960:flags=fast_bilinear","-c:v","mjpeg","-q:v","4","-threads","1","-f","image2pipe","pipe:1"],stderr=subprocess.DEVNULL,timeout=5)
        except (OSError,subprocess.SubprocessError):raise ValueError("Capture not ready")
        if not data:raise ValueError("Capture not ready")
        CACHE=(time.monotonic(),data)
        return data

class Handler(BaseHTTPRequestHandler):
    server_version="BattleVerseAdmin/1.0"
    def log_message(self,*args):pass
    def reply(self,code,body,kind="application/json"):
        if kind=="application/json":body=json.dumps(body,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Referrer-Policy","no-referrer")
        self.end_headers()
        try:self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError):pass
    def authenticated(self):
        expected="Basic "+base64.b64encode(("admin:"+self.server.password).encode()).decode()
        if hmac.compare_digest(self.headers.get("Authorization",""),expected):return True
        self.send_response(401)
        self.send_header("WWW-Authenticate",'Basic realm="BattleVerse Live"')
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length","0")
        self.end_headers()
        return False

    def monitor(self):
        if not MONITOR_SLOT.acquire(blocking=False):
            return self.reply(429,{"error":"Monitor already in use; use snapshot mode"})
        proc=None
        try:
            if not lock_busy():return self.reply(409,{"error":"No active capture"})
            r=managed()
            display=r.get("display","97") if r else env_values().get("DISPLAY_NUMBER","97")
            if not re.fullmatch(r"\d+",display):raise ValueError("Invalid display")
            info=subprocess.check_output(["xdpyinfo","-display",":"+display],stderr=subprocess.DEVNULL,timeout=2).decode()
            size=re.search(r"dimensions:\s+(\d+x\d+) pixels",info)
            if not size:raise ValueError("Display not ready")
            proc=subprocess.Popen(["ffmpeg","-hide_banner","-loglevel","error","-f","x11grab","-draw_mouse","0","-framerate","5","-video_size",size[1],"-i",":"+display+".0","-vf","scale=540:960:flags=fast_bilinear","-c:v","mjpeg","-q:v","5","-threads","1","-f","image2pipe","pipe:1"],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            self.connection.settimeout(5)
            self.send_response(200)
            self.send_header("Content-Type","multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Accel-Buffering","no")
            self.end_headers()
            import select
            buf=b""
            until=time.monotonic()+120
            while time.monotonic()<until and lock_busy():
                if not select.select([proc.stdout],[],[],3)[0]:break
                chunk=os.read(proc.stdout.fileno(),65536)
                if not chunk:break
                buf+=chunk
                while True:
                    a=buf.find(b"\xff\xd8")
                    if a<0:
                        buf=buf[-1:];break
                    b=buf.find(b"\xff\xd9",a+2)
                    if b<0:
                        buf=buf[a:];break
                    jpg=buf[a:b+2]
                    buf=buf[b+2:]
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "+str(len(jpg)).encode()+b"\r\n\r\n"+jpg+b"\r\n")
                    self.wfile.flush()
                if len(buf)>2_000_000:break
        except (OSError,ValueError,subprocess.SubprocessError):pass
        finally:
            if proc is not None:
                proc.kill()
                proc.wait()
                proc.stdout.close()
            MONITOR_SLOT.release()
            self.close_connection=True

    def do_GET(self):
        if not self.authenticated():return
        path=urlsplit(self.path).path
        try:
            if path=="/":return self.reply(200,(ROOT/"admin/index.html").read_bytes(),"text/html; charset=utf-8")
            if path=="/api/status":
                with MUTEX:return self.reply(200,status())
            if path=="/api/settings":
                with MUTEX:return self.reply(200,load_settings())
            if path=="/api/monitor":return self.monitor()
            if path=="/api/preview.jpg":return self.reply(200,screenshot(),"image/jpeg")
            if path=="/api/recording":
                with MUTEX:
                    if managed() or lock_busy():return self.reply(409,{"error":"Stop the stream before downloading"})
                    try:f=(ROOT/"recordings/preview.mp4").open("rb")
                    except OSError:return self.reply(404,{"error":"No preview recording"})
                with f:
                    self.send_response(200)
                    self.send_header("Content-Type","video/mp4")
                    self.send_header("Content-Disposition",'attachment; filename="battleverse-preview.mp4"')
                    self.send_header("Content-Length",str(os.fstat(f.fileno()).st_size))
                    self.send_header("Cache-Control","no-store")
                    self.end_headers()
                    try:shutil.copyfileobj(f,self.wfile)
                    except (BrokenPipeError,ConnectionResetError):pass
                return
            return self.reply(404,{"error":"Not found"})
        except ValueError as e:return self.reply(409,{"error":str(e)})
        except Exception:return self.reply(500,{"error":"Server error; check local configuration"})
    def do_POST(self):
        if not self.authenticated():return
        # Custom header and JSON require a CORS preflight from foreign origins;
        # this server does not enable CORS.
        if self.headers.get("X-BattleVerse")!="1" or self.headers.get("Content-Type","").split(";")[0]!="application/json":
            return self.reply(403,{"error":"Invalid request"})
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=12_000_000:return self.reply(413,{"error":"Invalid request size"})
            data=json.loads(self.rfile.read(n))
            if not isinstance(data,dict):raise ValueError("Invalid JSON")
            path=urlsplit(self.path).path
            with MUTEX:
                if path=="/api/start":start(data.get("mode"),data.get("duration",30))
                elif path=="/api/stop":stop()
                elif path=="/api/encoder":save_encoder(data)
                elif path=="/api/settings":
                    s=clean_settings(data)
                    atomic(CONFIG,json.dumps(s,ensure_ascii=False))
                elif path=="/api/game":live_action(data)
                elif path=="/api/audio":return self.reply(200,save_audio(data))
                elif path=="/api/music":return self.reply(200,upload_music(data))
                else:return self.reply(404,{"error":"Not found"})
            return self.reply(200,{"ok":True})
        except ValueError as e:return self.reply(400,{"error":str(e)})
        except Exception:return self.reply(500,{"error":"Operation failed; inspect local server logs"})
    def do_OPTIONS(self):return self.reply(403,{"error":"Cross-origin access disabled"})

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--host",default="127.0.0.1")
    parser.add_argument("--port",type=int,default=8088)
    args=parser.parse_args()
    if not PASSWORD.exists():atomic(PASSWORD,secrets.token_urlsafe(24)+"\n")
    password=PASSWORD.read_text().strip()
    if len(password)<20:raise SystemExit("Admin password must have at least 20 characters")
    os.chmod(PASSWORD,0o600)
    server=ThreadingHTTPServer((args.host,args.port),Handler)
    server.password=password
    print("BattleVerse Admin: http://"+args.host+":"+str(args.port),flush=True)
    print("Username: admin | Password: cat runtime/admin.password",flush=True)
    if args.host!="127.0.0.1":print("Use only behind a trusted private HTTPS proxy or VPN; HTTP Basic auth is not encrypted.",flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()

if __name__=="__main__":main()
