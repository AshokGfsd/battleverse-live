#!/usr/bin/env bash
# BattleVerse dual-node: run this same file on both machines.
set -Eeuo pipefail
umask 077
die(){ echo "ERROR: $*" >&2; exit 1; }
[[ -r /etc/os-release ]] || die "Linux required"
. /etc/os-release
case " $ID ${ID_LIKE:-} " in *debian*|*ubuntu*) ;; *) die "Debian/Ubuntu required";; esac
[[ -r /dev/tty ]] || die "Run in an interactive terminal"
ROLE="${DUAL_ROLE:-}"
if [[ -z "$ROLE" ]]; then
  printf '\nBattleVerse dual-node\n1. Encoder / receiver (start FIRST)\n2. Renderer / sender\nChoose [1/2]: ' >/dev/tty
  read -r ROLE </dev/tty
fi
case "$ROLE" in 1|encoder) ROLE=encoder;; 2|renderer) ROLE=renderer;; *) die "Choose 1 or 2";; esac
if [[ $EUID == 0 ]]; then PRIV=(); else PRIV=(sudo -n); fi
if [[ "${DUAL_DEPS_READY:-0}" != 1 && $EUID != 0 ]]; then "${PRIV[@]}" true || die "Passwordless sudo or root required for installing dependencies"; fi
if [[ "${DUAL_DEPS_READY:-0}" != 1 ]]; then
  echo "Installing required packages for $ROLE"
  "${PRIV[@]}" apt-get update
  PKG=(ca-certificates curl git python3 ffmpeg procps iproute2 util-linux)
  if [[ "$ROLE" == renderer ]]; then PKG+=(xvfb xauth x11-utils fonts-liberation pulseaudio pulseaudio-utils); fi
  "${PRIV[@]}" env DEBIAN_FRONTEND=noninteractive apt-get install -y "${PKG[@]}"
  if ! command -v tailscale >/dev/null; then
    T="$(mktemp)"
    curl -fsSL --proto '=https' https://tailscale.com/install.sh -o "$T"
    "${PRIV[@]}" sh "$T"; rm -f "$T"
  fi
  if ! tailscale ip -4 >/dev/null 2>&1; then
    echo "Sign in to the SAME Tailscale account on both machines."
    "${PRIV[@]}" tailscale up
  fi
  if [[ "$ROLE" == renderer ]]; then
    if ! command -v google-chrome >/dev/null && ! command -v chromium >/dev/null; then
      if [[ "$(dpkg --print-architecture)" == amd64 ]]; then
        D="$(mktemp -d)"; chmod 755 "$D"
        curl -fL --retry 3 --proto '=https' https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb -o "$D/chrome.deb"
        chmod 644 "$D/chrome.deb"
        "${PRIV[@]}" env DEBIAN_FRONTEND=noninteractive apt-get install -y "$D/chrome.deb"
        rm -rf "$D"
      else
        "${PRIV[@]}" env DEBIAN_FRONTEND=noninteractive apt-get install -y chromium
      fi
    fi
  fi
fi
if [[ $EUID == 0 ]]; then
  APP="${SUDO_USER:-battleverse}"
  [[ "$APP" != root ]] || APP=battleverse
  id "$APP" >/dev/null 2>&1 || useradd -m -s /bin/bash "$APP"
  [[ "$(id -u "$APP")" != 0 ]] || die "Non-root app account required"
  H="$(getent passwd "$APP" | cut -d: -f6)"
  T="$(mktemp -d /tmp/bv-dual.XXXXXX)"; chmod 755 "$T"
  trap 'rm -rf -- "$T"' EXIT
  install -m 755 "$0" "$T/dual-node.sh"
  cd "$H"
  runuser -u "$APP" -- env HOME="$H" DUAL_ROLE="$ROLE" DUAL_DEPS_READY=1 bash "$T/dual-node.sh"
  exit $?
fi
IP="$(tailscale ip -4 | head -1)"
[[ -n "$IP" ]] || die "Tailscale is not connected"
ROOT="${DUAL_INSTALL_DIR:-$HOME/battleverse-dual}"
if [[ ! -d "$ROOT/.git" ]]; then
  [[ ! -e "$ROOT" ]] || die "Install directory already exists"
  git clone --branch dual-node https://github.com/AshokGfsd/battleverse-live.git "$ROOT"
fi
cd "$ROOT"
[[ "$(git branch --show-current)" == dual-node ]] || die "Expected dual-node checkout"
mkdir -p runtime/dual recordings config
exec 9>runtime/dual.lock
flock -n 9 || die "Another dual-node session is running"
export DUAL_ROLE="$ROLE" DUAL_IP="$IP"
python3 - <<'PY'
import base64, getpass, hashlib, hmac, ipaddress, json, os, re, secrets, shutil, signal, socket, subprocess, sys, tempfile, time
from pathlib import Path
ROOT=Path.cwd()
LOG=ROOT/"runtime/dual"
OUT=ROOT/"recordings"/("dual-"+time.strftime("%Y%m%d-%H%M%S")+"-"+str(os.getpid()))
PORT=48260
NET=ipaddress.ip_network("100.64.0.0/10")
IP=os.environ["DUAL_IP"]
if ipaddress.ip_address(IP) not in NET: raise SystemExit("Expected a Tailscale IPv4 address")
PROFILES={"1":(1080,1920,60,17000),"2":(1440,2560,60,34000),"3":(2160,3840,30,42000),"4":(2160,3840,60,50000)}
PROBE=256*1024*1024
PROCS=[]
def ask(prompt):
    with open("/dev/tty","w") as output:
        output.write(prompt); output.flush()
    with open("/dev/tty","r") as tty:
        s=tty.readline()
        if not s: raise EOFError("Terminal closed")
        return s.strip()
def run(args,**kwargs): return subprocess.run(args,check=True,**kwargs)
def popen(args,**kwargs):
    p=subprocess.Popen(args,start_new_session=True,**kwargs); PROCS.append(p); return p
def stop(p):
    if p and p.poll() is None:
        try: os.killpg(p.pid,signal.SIGTERM); p.wait(timeout=8)
        except (ProcessLookupError,subprocess.TimeoutExpired):
            try: os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError: pass
            p.wait()
def clear():
    for p in reversed(PROCS): stop(p)
    PROCS.clear()
def abort(signum,frame): raise KeyboardInterrupt
signal.signal(signal.SIGTERM,abort)
def send(s,obj): s.sendall(json.dumps(obj,separators=(",",":")).encode()+b"\n")
def recv(s):
    buf=bytearray()
    while len(buf)<4096:
        x=s.recv(1)
        if not x: raise EOFError("Peer disconnected")
        if x==b"\n": return json.loads(buf)
        buf.extend(x)
    raise ValueError("Invalid control message")
def auth(s,token):
    s.settimeout(30)
    msg=recv(s)
    if not isinstance(msg,dict) or not isinstance(msg.get("token"),str) or not hmac.compare_digest(msg["token"],token): raise ValueError("Pairing rejected")
def accept(listener,token):
    while True:
        s,addr=listener.accept()
        try:
            if ipaddress.ip_address(addr[0]) not in NET: raise ValueError("Non-tailnet peer")
            auth(s,token); return s
        except (ValueError,OSError,EOFError,TypeError):
            s.close(); print("Rejected connection",flush=True)
def connect(ip,token):
    for _ in range(180):
        try:
            s=socket.create_connection((ip,PORT),timeout=5); s.settimeout(900); send(s,{"token":token}); return s
        except OSError: time.sleep(2)
    raise RuntimeError("Cannot reach encoder")
def network_receive(s):
    send(s,{"type":"probe","bytes":PROBE})
    s.settimeout(120); t=time.monotonic(); remaining=PROBE
    while remaining:
        b=s.recv(min(1024*1024,remaining))
        if not b: raise EOFError("Network test interrupted")
        remaining-=len(b)
    mbps=PROBE*8/1e6/max(.001,time.monotonic()-t)
    send(s,{"type":"probe-result","mbps":round(mbps,1)})
    return mbps
def network_send(s,msg):
    if msg.get("bytes")!=PROBE: raise ValueError("Invalid network test")
    block=b"\x00"*(1024*1024); s.settimeout(120)
    for _ in range(PROBE//len(block)): s.sendall(block)
    print("Network:",recv(s),flush=True)
def last_stats(path):
    lines=[l for l in path.read_text(errors="replace").splitlines() if re.search(r"frame=\s*\d+",l)]
    last=lines[-1] if lines else ""
    def val(pattern,default=None):
        m=re.search(pattern,last); return float(m.group(1)) if m else default
    return {"frames":val(r"frame=\s*(\d+)"),"fps":val(r"fps=\s*([\d.]+)"),"dup":val(r"dup=\s*(\d+)",0 if lines else None),"drop":val(r"drop=\s*(\d+)",0 if lines else None),"speed":val(r"speed=\s*([\d.]+)x")}
def wait_progress(p,log,timeout=None):
    start=time.monotonic(); last=0
    while p.poll() is None:
        now=time.monotonic()
        if timeout is not None and now-start>timeout:
            stop(p); return 124
        if now-last>=5:
            last=now
            try:
                st=last_stats(log)
                if st["frames"] is not None: print("Progress:",json.dumps(st),flush=True)
            except OSError: pass
        time.sleep(.5)
    return p.returncode
def stats_monitor(path):
    f=path.open("wb")
    try: return popen(["vmstat","1"],stdout=f,stderr=subprocess.DEVNULL)
    finally: f.close()
def steal(path):
    rows=[]; idx=None
    for l in path.read_text(errors="replace").splitlines():
        a=l.split()
        if "st" in a: idx=a.index("st")
        elif idx is not None and len(a)>idx and all(x.isdigit() for x in a): rows.append(int(a[idx]))
    rows=rows[1:]
    return round(sum(rows)/len(rows),2) if rows else None
def decode_report(path,log,seconds,fps,w,h,audio,rc,elapsed,cpu):
    from fractions import Fraction
    st=last_stats(log)
    try:
        p=json.loads(run(["ffprobe","-v","error","-select_streams","v:0","-count_frames","-show_entries","stream=width,height,avg_frame_rate,nb_read_frames,duration","-of","json",str(path)],capture_output=True,text=True).stdout)["streams"][0]
        count=int(p["nb_read_frames"]); dur=float(p["duration"])
        valid=(rc==0 and (p["width"],p["height"])==(w,h) and float(Fraction(p["avg_frame_rate"]))==fps and abs(dur-seconds)<.1 and count==seconds*fps)
        audio_log=subprocess.run(["ffmpeg","-hide_banner","-i",str(path),"-vn","-af","volumedetect","-f","null","-"],capture_output=True,text=True).stderr
        m=re.search(r"max_volume:\s*(-?[\d.]+)\s*dB",audio_log)
        peak=float(m.group(1)) if m else None
        audio_ok=peak is not None and (peak>-60 if audio else peak<=-80)
    except Exception:
        count=0; dur=None; peak=None; audio_ok=False; valid=False
    healthy=valid and audio_ok and st["speed"] is not None and st["speed"]>=.95 and st["dup"] is not None and st["drop"] is not None and st["dup"]/max(count,1)<=.01 and st["drop"]/max(count,1)<=.01 and elapsed<=seconds+12 and (cpu is None or cpu<=10)
    return {"status":"PASS" if healthy else "WARNING" if valid else "FAIL","valid_video":valid,"frames_decoded":count,"duration":dur,"audio_peak_db":peak,"audio_verified":audio_ok,"encoder_elapsed_sec":round(elapsed,2),"encoder_cpu_steal_pct":cpu,**st}
def encoder_job(s,job,key=None):
    send(s,job); s.settimeout(60)
    ready=recv(s)
    if ready.get("type")!="ready": raise RuntimeError("Renderer failed: "+str(ready.get("error","unknown")))
    s.settimeout(None)
    w,h,fps,rate=job["profile"]
    out=OUT/(job["name"]+".mp4")
    log=OUT/(job["name"]+".encoder.log"); cpu=OUT/(job["name"]+".encoder.cpu")
    args=["ffmpeg","-hide_banner","-nostdin","-loglevel","warning","-stats","-f","nut","-i","pipe:0","-map","0:v:0","-map","0:a:0","-c:v","libx264","-preset","ultrafast","-pix_fmt","yuv420p","-r",str(fps),"-fps_mode","cfr","-g",str(fps*2),"-keyint_min",str(fps*2),"-sc_threshold","0","-b:v",str(rate)+"k","-minrate",str(rate)+"k","-maxrate",str(rate)+"k","-bufsize",str(rate*2)+"k","-x264-params","nal-hrd=cbr:force-cfr=1","-colorspace","bt709","-color_primaries","bt709","-color_trc","bt709","-c:a","aac","-b:a","128k","-ar","44100","-ac","2"]
    if key: args+=["-f","flv","rtmps://a.rtmps.youtube.com/live2/"+key]
    else: args+=["-movflags","+faststart","-y",str(out)]
    monitor=stats_monitor(cpu); start=time.monotonic()
    try:
        with log.open("wb") as f:
            p=popen(args,stdin=s.fileno(),stdout=subprocess.DEVNULL,stderr=f)
            rc=wait_progress(p,log,None if key else job["seconds"]+90)
    finally: stop(monitor)
    elapsed=time.monotonic()-start
    if key: print("Live encoder exited:",rc,flush=True); return None
    return decode_report(out,log,job["seconds"],fps,w,h,job["audio"],rc,elapsed,steal(cpu))
def browser():
    for name in ("google-chrome","google-chrome-stable","chromium","chromium-browser"):
        path=shutil.which(name)
        if not path: continue
        with tempfile.TemporaryDirectory() as d:
            try:
                r=subprocess.run(["xvfb-run","-a",path,"--headless","--disable-dev-shm-usage","--user-data-dir="+d,"--dump-dom","about:blank"],capture_output=True,timeout=30)
                if r.returncode==0 and b"<html" in r.stdout: return path
            except subprocess.TimeoutExpired: pass
    raise RuntimeError("No sandbox-enabled browser works")
def renderer_job(s,job,chrome):
    if not isinstance(job,dict) or job.get("profile") not in [list(x) for x in PROFILES.values()] or job.get("transport") not in ("raw","ffv1") or type(job.get("audio")) is not bool or job.get("name") not in ("audio-off","audio-on","live"):
        raise ValueError("Invalid job")
    seconds=job.get("seconds")
    if seconds is not None and (type(seconds) is not int or not 15<=seconds<=600): raise ValueError("Invalid duration")
    w,h,fps,_=job["profile"]
    env=os.environ.copy(); env.update(VIDEO_HEIGHT=str(h),VIDEO_FPS=str(fps),BATTLEVERSE_BENCH_AUDIO="on" if job["audio"] else "off")
    if seconds is None and job["audio"]: env.pop("BATTLEVERSE_BENCH_AUDIO",None)
    mod=None; xv=None; br=None; cap=None; monitor=None
    work=Path(tempfile.mkdtemp(prefix="bv-render-",dir=LOG))
    sent=False
    try:
        run(["python3","scripts/prepare.py"],env=env,stdout=subprocess.DEVNULL)
        # Select display through Xvfb's atomic displayfd allocation.
        with (work/"display").open("wb") as f,(work/"xvfb.log").open("wb") as e:
            xv=popen(["Xvfb","-displayfd","1","-screen","0",f"{w}x{h}x24","-nolisten","tcp"],stdout=f,stderr=e)
        for _ in range(100):
            display=(work/"display").read_text().strip()
            if display.isdigit(): break
            if xv.poll() is not None: raise RuntimeError("Xvfb exited")
            time.sleep(.1)
        else: raise RuntimeError("Xvfb startup timeout")
        env["DISPLAY"]=":"+display
        if job["audio"]:
            if subprocess.run(["pactl","info"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:
                run(["pulseaudio","--start","--exit-idle-time=-1"])
            sink="battleverse_dual_"+str(os.getpid())
            mod=run(["pactl","load-module","module-null-sink","sink_name="+sink,"rate=44100","channels=2"],capture_output=True,text=True).stdout.strip()
            env["PULSE_SINK"]=sink
            audio=["-thread_queue_size","256","-f","pulse","-i",sink+".monitor"]
        else: audio=["-thread_queue_size","64","-f","lavfi","-i","anullsrc=channel_layout=stereo:sample_rate=44100"]
        with (work/"browser.log").open("wb") as f:
            br=popen([chrome,"--user-data-dir="+str(work/"profile"),"--disable-dev-shm-usage","--no-first-run","--no-default-browser-check","--disable-session-crashed-bubble","--disable-infobars","--disable-background-timer-throttling","--disable-renderer-backgrounding","--disable-backgrounding-occluded-windows","--autoplay-policy=no-user-gesture-required","--window-position=0,0",f"--window-size={w},{h}","--kiosk",(ROOT/"runtime/broadcast.html").as_uri()],env=env,stdout=f,stderr=f)
        time.sleep(4)
        if br.poll() is not None: raise RuntimeError("Browser exited; inspect "+str(work/"browser.log"))
        args=["ffmpeg","-hide_banner","-nostdin","-loglevel","warning","-stats","-thread_queue_size","64","-f","x11grab","-draw_mouse","0","-framerate",str(fps),"-video_size",f"{w}x{h}","-i",env["DISPLAY"]+".0",*audio,"-map","0:v:0","-map","1:a:0","-fps_mode","passthrough","-pix_fmt","bgr0"]
        args+=["-c:v","rawvideo","-threads:v","1"] if job["transport"]=="raw" else ["-c:v","ffv1","-level","3","-g","1","-slices","16","-slicecrc","1","-threads:v",str(min(4,os.cpu_count() or 1))]
        args+=["-c:a","pcm_s16le","-ar","44100","-ac","2"]
        if seconds is not None: args+=["-t",str(seconds)]
        args+=["-f","nut","pipe:1"]
        send(s,{"type":"ready"}); sent=True; s.settimeout(None)
        monitor=stats_monitor(work/"cpu.log")
        with (work/"capture.log").open("wb") as f:
            cap=popen(args,env=env,stdout=s.fileno(),stderr=f)
            rc=wait_progress(cap,work/"capture.log",None if seconds is None else seconds+75)
        try: s.shutdown(socket.SHUT_WR)
        except OSError: pass
        stop(monitor)
        print(json.dumps({"job":job["name"],"renderer_exit":rc,"renderer_stats":last_stats(work/"capture.log"),"renderer_cpu_steal_pct":steal(work/"cpu.log"),"logs":str(work)},indent=2),flush=True)
        return rc
    except Exception as e:
        if not sent:
            try: send(s,{"type":"error","error":str(e)})
            except OSError: pass
        print("Renderer error:",e,flush=True)
        return 1
    finally:
        for p in (cap,monitor,br,xv): stop(p)
        if mod: subprocess.run(["pactl","unload-module",mod],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        shutil.rmtree(work/"profile",ignore_errors=True)
def receiver():
    print("Choose target: 1=1080p60, 2=1440p60, 3=4K30, 4=4K60")
    choice=ask("Profile [1]: ") or "1"
    if choice not in PROFILES: raise ValueError("Unknown profile")
    profile=PROFILES[choice]
    seconds=int(ask("Seconds per audio test [60]: ") or "60")
    if not 15<=seconds<=600: raise ValueError("15–600 seconds required")
    w,h,fps,rate=profile
    OUT.mkdir(parents=True)
    if shutil.disk_usage(OUT).free < int(seconds*rate*1000/8*2.4)+200_000_000: raise RuntimeError("Insufficient recording disk space")
    token=secrets.token_urlsafe(24)
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        listener.bind((IP,PORT)); listener.listen(3); listener.settimeout(900)
        print("\nPAIRING CODE (paste on renderer): "+IP+":"+token,flush=True)
        print("Private Tailscale listener; awaiting renderer.",flush=True)
        with accept(listener,token) as s: mbps=network_receive(s)
        raw=w*h*fps*32/1e6
        transport="raw" if mbps>=raw*1.25 else "ffv1"
        print(f"Measured TCP {mbps:.1f} Mbps; raw BGR0 {raw:.1f} Mbps; selected {transport} (lossless).",flush=True)
        report={"profile":list(profile),"tcp_mbps":round(mbps,2),"raw_mbps":raw,"transport":transport}
        for mode in ("audio-off","audio-on"):
            with accept(listener,token) as s:
                try: result=encoder_job(s,{"type":"job","name":mode,"profile":list(profile),"transport":transport,"seconds":seconds,"audio":mode=="audio-on"})
                except Exception as e: result={"status":"FAIL","error":str(e)}
            report[mode]=result
            print(mode,json.dumps(result,indent=2),flush=True)
        (OUT/"report.json").write_text(json.dumps(report,indent=2)+"\n")
        print("Benchmark report:",OUT/"report.json",flush=True)
        if all(report[m]["status"]=="PASS" for m in ("audio-off","audio-on")) and ask("Both tests passed. Start ONE YouTube live stream now? [y/N]: ").lower()=="y":
            key=getpass.getpass("YouTube stream key (hidden): ")
            if not re.fullmatch(r"[A-Za-z0-9_-]{8,200}",key): raise ValueError("Invalid stream key")
            with accept(listener,token) as s: encoder_job(s,{"type":"job","name":"live","profile":list(profile),"transport":transport,"seconds":None,"audio":True},key)
        else:
            if not all(report[m]["status"]=="PASS" for m in ("audio-off","audio-on")): print("Profile not verified; no live start. Retry at a lower selected profile or improve network/CPU.",flush=True)
            with accept(listener,token) as s: send(s,{"type":"stop"})
def renderer():
    chrome=browser()
    pair=ask("Paste encoder pairing code: ")
    ip,token=pair.split(":",1)
    if ipaddress.ip_address(ip) not in NET or not re.fullmatch(r"[A-Za-z0-9_-]{32}",token): raise ValueError("Invalid Tailscale pairing code")
    with connect(ip,token) as s:
        msg=recv(s)
        if msg.get("type")!="probe": raise ValueError("Expected network test")
        network_send(s,msg)
    while True:
        with connect(ip,token) as s:
            job=recv(s)
            if job.get("type")=="stop": return
            if job.get("type")!="job": raise ValueError("Invalid message")
            renderer_job(s,job,chrome)
            if job.get("name")=="live": return
try:
    if os.environ["DUAL_ROLE"]=="encoder": receiver()
    else: renderer()
except KeyboardInterrupt:
    print("\nStopped.")
except Exception as e:
    print("ERROR:",e,file=sys.stderr); sys.exit(1)
finally:
    clear()
PY
