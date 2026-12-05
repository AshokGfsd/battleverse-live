#!/usr/bin/env bash
# Native encode once, private Tailscale relay with stream copy.
set -Eeuo pipefail
umask 077
die(){ echo "ERROR: $*" >&2; exit 1; }
[[ $EUID != 0 ]] || die "Run as your normal Instabox user, not root."
[[ -r /etc/os-release ]] || die "Linux required"
. /etc/os-release
case " $ID ${ID_LIKE:-} " in *debian*|*ubuntu*) ;; *) die "Debian/Ubuntu required";; esac
ROLE="${RELAY_ROLE:-}"
if [[ -z "$ROLE" ]]; then
  printf '\nBattleVerse 4K native relay\n1. Relay receiver (Machine 1, start FIRST)\n2. Primary encoder (Machine 2)\nChoose [1/2]: ' >/dev/tty
  read -r ROLE </dev/tty
fi
case "$ROLE" in 1|receiver) ROLE=receiver;; 2|primary) ROLE=primary;; *) die "Choose 1 or 2";; esac
need=()
for cmd in git ffmpeg ffprobe python3 flock curl; do command -v "$cmd" >/dev/null || need+=("$cmd"); done
if [[ "$ROLE" == primary ]]; then
  for cmd in Xvfb xdpyinfo xvfb-run pactl pulseaudio; do command -v "$cmd" >/dev/null || need+=("$cmd"); done
fi
if (( ${#need[@]} )); then
  sudo -n apt-get update
  PKG=(git ffmpeg python3 util-linux curl ca-certificates)
  [[ "$ROLE" != primary ]] || PKG+=(xvfb xauth x11-utils pulseaudio pulseaudio-utils fonts-liberation)
  sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y "${PKG[@]}"
fi
if ! command -v tailscale >/dev/null; then
  f="$(mktemp)"; curl -fsSL --proto '=https' https://tailscale.com/install.sh -o "$f"; sudo -n sh "$f"; rm -f "$f"
fi
if ! tailscale ip -4 >/dev/null 2>&1; then sudo -n tailscale up; fi
IP="$(tailscale ip -4 | head -1)"
[[ -n "$IP" ]] || die "Connect both machines to the same Tailscale network."
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="${RELAY_INSTALL_DIR:-$HOME/battleverse-dual}"
if [[ -f "$HERE/scripts/stream.sh" ]]; then ROOT="$HERE"; fi
if [[ ! -d "$ROOT/.git" ]]; then
  [[ ! -e "$ROOT" ]] || die "Install directory already exists"
  git clone --branch dual-node https://github.com/AshokGfsd/battleverse-live.git "$ROOT"
fi
cd "$ROOT"
[[ "$(git branch --show-current)" == dual-node ]] || die "Expected dual-node checkout"
grep -q 'preview|live|relay' scripts/stream.sh || die "Update the checkout with git pull --ff-only first."
mkdir -p runtime recordings
exec 8>runtime/dual.lock
flock -n 8 || die "Stop the other dual-node session first."
if [[ "$ROLE" == primary ]]; then
  flock -n runtime/stream.lock true || die "Stop current stream first."
  if ! command -v google-chrome >/dev/null && ! command -v chromium >/dev/null; then
    if [[ "$(dpkg --print-architecture)" == amd64 ]]; then
      D="$(mktemp -d)"; chmod 755 "$D"
      curl -fL --retry 3 --proto '=https' https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb -o "$D/chrome.deb"
      chmod 644 "$D/chrome.deb"; sudo -n apt-get install -y "$D/chrome.deb"; rm -rf "$D"
    else sudo -n apt-get install -y chromium; fi
  fi
fi
export RELAY_ROLE="$ROLE" RELAY_IP="$IP"
python3 - <<'PY'
import getpass,hmac,ipaddress,json,os,re,secrets,shutil,signal,socket,subprocess,sys,time
from fractions import Fraction
from pathlib import Path
ROOT=Path.cwd()
OUT=ROOT/"recordings"/("relay-"+time.strftime("%Y%m%d-%H%M%S")+"-"+str(os.getpid()))
OUT.mkdir(parents=True)
IP=os.environ["RELAY_IP"]; NET=ipaddress.ip_network("100.64.0.0/10"); PORT=48261
if ipaddress.ip_address(IP) not in NET: raise SystemExit("Expected Tailscale IPv4")
PROFILES={"1080p60":(1080,1920,60,17000),"1440p60":(1440,2560,60,34000),"4k30":(2160,3840,30,42000),"4k60":(2160,3840,60,50000)}
PROCS=[]
def ask(q):
    with open("/dev/tty","w") as f: f.write(q); f.flush()
    with open("/dev/tty") as f:
        s=f.readline()
        if not s: raise EOFError("Terminal closed")
        return s.strip()
def send(s,m): s.sendall(json.dumps(m,separators=(",",":")).encode()+b"\n")
def recv(s):
    b=bytearray()
    while len(b)<16384:
        x=s.recv(1)
        if not x: raise EOFError("Peer disconnected")
        if x==b"\n": return json.loads(b)
        b+=x
    raise ValueError("Invalid control message")
def stop(p):
    if p.poll() is None:
        try: os.killpg(p.pid,signal.SIGTERM); p.wait(timeout=15)
        except (ProcessLookupError,subprocess.TimeoutExpired):
            try: os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError: pass
            p.wait()
def terminate(sig,frame): raise KeyboardInterrupt
signal.signal(signal.SIGTERM,terminate)
def stats(path):
    lines=[l for l in path.read_text(errors="replace").splitlines() if re.search(r"frame=\s*\d+",l)]
    l=lines[-1] if lines else ""
    def val(p,d=None):
        m=re.search(p,l); return float(m.group(1)) if m else d
    return {"frames":val(r"frame=\s*(\d+)"),"fps":val(r"fps=\s*([\d.]+)"),"dup":val(r"\bdup=\s*(\d+)",0 if lines else None),"drop":val(r"\bdrop=\s*(\d+)",0 if lines else None),"speed":val(r"speed=\s*([\d.]+)x")}
def execute(args,log,timeout=None,**kwargs):
    with log.open("wb") as f:
        p=subprocess.Popen(args,stderr=f,start_new_session=True,**kwargs); PROCS.append(p)
        start=time.monotonic(); last=0
        while p.poll() is None:
            now=time.monotonic()
            if timeout and now-start>timeout: stop(p); return 124,now-start
            if now-last>=5:
                last=now
                st=stats(log)
                if st["frames"] is not None: print("Progress:",json.dumps(st),flush=True)
            time.sleep(.5)
        return p.returncode,time.monotonic()-start
def accept(listener,token):
    while True:
        s,addr=listener.accept()
        try:
            s.settimeout(1200)
            m=recv(s)
            if ipaddress.ip_address(addr[0]) not in NET or not isinstance(m.get("token"),str) or not hmac.compare_digest(m["token"],token): raise ValueError("Unauthorized")
            return s
        except (OSError,ValueError,EOFError,AttributeError): s.close()
def connect(ip,token):
    for _ in range(180):
        try:
            s=socket.create_connection((ip,PORT),timeout=5); s.settimeout(1200); send(s,{"token":token}); return s
        except OSError: time.sleep(2)
    raise RuntimeError("Relay connection failed")
def report_video(path,n,profile,rc,elapsed):
    w,h,fps,rate=PROFILES[profile]
    try:
        data=json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-show_entries","stream=codec_type,codec_name,width,height,avg_frame_rate,nb_read_frames,duration","-of","json",str(path)],text=True,timeout=300))
        v=next(x for x in data["streams"] if x["codec_type"]=="video")
        a=next(x for x in data["streams"] if x["codec_type"]=="audio")
        frames=int(v["nb_read_frames"]); dur=float(v["duration"])
        peaklog=subprocess.run(["ffmpeg","-hide_banner","-nostdin","-i",str(path),"-vn","-af","volumedetect","-f","null","-"],capture_output=True,text=True,timeout=180).stderr
        m=re.search(r"max_volume:\s*(-?[\d.]+)\s*dB",peaklog)
        peak=float(m.group(1)) if m else None
        valid=rc==0 and (v["width"],v["height"])==(w,h) and float(Fraction(v["avg_frame_rate"]))==fps and frames==n*fps and abs(dur-n)<.15 and v["codec_name"]=="h264" and a["codec_name"]=="aac"
        passed=valid and peak is not None and peak>-60 and elapsed<=n+20
        return {"status":"PASS" if passed else "FAIL","valid_video":valid,"frames":frames,"duration":dur,"resolution":[w,h],"fps":fps,"audio_peak_db":peak,"relay_elapsed_seconds":round(elapsed,2),"relay_exit":rc,"bytes":path.stat().st_size,"relay_codec":"copy"}
    except Exception as e: return {"status":"FAIL","error":str(e),"relay_exit":rc}
def primary_job(s,job):
    profile=job.get("profile"); n=job.get("seconds")
    if profile not in PROFILES or type(n) is not int or (n!=0 and not 15<=n<=600): raise ValueError("Invalid job")
    log=OUT/("live.primary.log" if n==0 else "test.primary.log")
    env=os.environ.copy()
    env.update(BATTLEVERSE_BENCH_AUDIO="on",BATTLEVERSE_BENCH_PROFILE=profile)
    browser=shutil.which("google-chrome") or shutil.which("chromium")
    if browser: env["BATTLEVERSE_BENCH_BROWSER"]=browser
    # FFmpeg inherits a blocking socket, not Python timeout-mode O_NONBLOCK.
    s.setblocking(True)
    # stdout contains encoded MPEG-TS only; stderr retains encoder statistics.
    rc,elapsed=execute(["bash","scripts/stream.sh","relay",str(n)],log,None if n==0 else n+90,stdout=s.fileno(),env=env)
    try: s.shutdown(socket.SHUT_WR)
    except OSError: pass
    if n==0:
        print("Live primary exited:",rc,flush=True)
        return None
    st=stats(log)
    fps=PROFILES[profile][2]
    passed=rc==0 and n>0 and st["frames"]==n*fps and st["speed"] is not None and st["speed"]>=.95 and st["dup"] is not None and st["drop"] is not None and st["dup"]/(n*fps)<=.01 and st["drop"]/(n*fps)<=.01 and elapsed<=n+20
    result={"status":"PASS" if passed else "FAIL","primary_exit":rc,"elapsed_seconds":round(elapsed,2),**st}
    if n: (OUT/"primary-report.json").write_text(json.dumps(result,indent=2)+"\n")
    print("Primary:",json.dumps(result,indent=2),flush=True)
    return result
def relay_job(s,profile,n,key=None):
    send(s,{"type":"job","profile":profile,"seconds":n})
    log=OUT/("live.relay.log" if key else "test.relay.log")
    path=OUT/"relay-preview.mp4"
    args=["ffmpeg","-hide_banner","-nostdin","-loglevel","warning","-stats","-f","mpegts","-i","pipe:0","-map","0:v:0","-map","0:a:0","-c","copy"]
    if key: args+=["-f","flv","rtmps://a.rtmps.youtube.com/live2/"+key]
    else: args+=["-movflags","+faststart","-y",str(path)]
    s.setblocking(True)
    rc,elapsed=execute(args,log,None if key else n+100,stdin=s.fileno(),stdout=subprocess.DEVNULL)
    if key: print("Relay exit:",rc,flush=True); return
    return report_video(path,n,profile,rc,elapsed)
def receiver():
    print("1=1080p60, 2=1440p60, 3=4K30, 4=4K60")
    choice=ask("Profile [4]: ") or "4"
    if choice not in ("1","2","3","4"): raise ValueError("Unknown profile")
    profile=list(PROFILES)[int(choice)-1]
    n=int(ask("Relay benchmark seconds [60]: ") or "60")
    if not 15<=n<=600: raise ValueError("15–600 seconds required")
    if shutil.disk_usage(OUT).free<n*PROFILES[profile][3]*1000/8*1.2+200_000_000: raise RuntimeError("Insufficient disk for preview")
    token=secrets.token_urlsafe(24)
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); listener.bind((IP,PORT)); listener.listen(3); listener.settimeout(1200)
        print("PAIRING CODE:",IP+":"+token,flush=True)
        with accept(listener,token) as s: result=relay_job(s,profile,n)
        with accept(listener,token) as s:
            m=recv(s)
            if m.get("type")!="primary-report": raise ValueError("Missing primary report")
            primary=m["report"]
            report={"profile":profile,"seconds":n,"primary":primary,"relay":result,"transport":"MPEG-TS over private Tailscale TCP; H.264/AAC stream copy"}
            passed=primary.get("status")=="PASS" and result["status"]=="PASS"
            report["status"]="PASS" if passed else "FAIL"
            (OUT/"report.json").write_text(json.dumps(report,indent=2)+"\n")
            (ROOT/"runtime/relay-report.json").write_text(json.dumps(report,indent=2)+"\n")
            print(json.dumps(report,indent=2),flush=True)
            print("Report:",OUT/"report.json",flush=True)
            live=passed and ask("Both tests passed. Start YouTube live now? [y/N]: ").lower()=="y"
            key=None
            if live:
                key=getpass.getpass("YouTube stream key (hidden): ")
                if not re.fullmatch(r"[A-Za-z0-9_-]{8,200}",key): raise ValueError("Invalid stream key")
            send(s,{"type":"decision","live":live})
        if live:
            print("Starting one explicit live output; check YouTube Studio.",flush=True)
            with accept(listener,token) as s: relay_job(s,profile,0,key)
def primary():
    ip,token=ask("Paste receiver pairing code: ").split(":",1)
    if ipaddress.ip_address(ip) not in NET or not re.fullmatch(r"[A-Za-z0-9_-]{32}",token): raise ValueError("Invalid pairing code")
    with connect(ip,token) as s:
        job=recv(s)
        if job.get("type")!="job" or job.get("seconds")==0: raise ValueError("Expected benchmark")
        result=primary_job(s,job)
    with connect(ip,token) as s:
        send(s,{"type":"primary-report","report":result})
        decision=recv(s)
    if decision.get("live"):
        with connect(ip,token) as s:
            job=recv(s)
            if job.get("type")!="job" or job.get("seconds")!=0: raise ValueError("Expected live job")
            primary_job(s,job)
try:
    if os.environ["RELAY_ROLE"]=="receiver": receiver()
    else: primary()
except KeyboardInterrupt: print("\nStopped.",flush=True)
except Exception as e: print("ERROR:",e,file=sys.stderr); sys.exit(1)
finally:
    for p in reversed(PROCS): stop(p)
PY
