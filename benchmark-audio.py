#!/usr/bin/env python3
"""Local, idle-only audio A/B/C or native 4K renderer A/B. No YouTube output."""
import base64,fcntl,json,os,re,secrets,shutil,signal,socket,statistics,subprocess,sys,tarfile,tempfile,time,urllib.request
from pathlib import Path
from fractions import Fraction
from contextlib import contextmanager
import urllib.error
ROOT=Path(__file__).resolve().parent
RUN=ROOT/"runtime/cluster"
PROFILE_TEST=sys.argv[1:]==["--profile"]
PIPELINE_TEST=sys.argv[1:]==["--pipeline"]
RASTER_TEST=sys.argv[1:]==["--raster"]
RENDER_TEST=PROFILE_TEST or PIPELINE_TEST or RASTER_TEST or sys.argv[1:]==["--render"]
if sys.argv[1:] not in ([],["--render"],["--profile"],["--pipeline"],["--raster"]):raise SystemExit("Usage: python3 benchmark-audio.py [--render|--profile|--pipeline|--raster]")
RASTER_FLAGS={"default":"","software":"--disable-gpu","raster4":"--num-raster-threads=4","software-raster4":"--disable-gpu --num-raster-threads=4"}
HEIGHT,WIDTH,RATE=(3840,2160,50000) if RENDER_TEST else (1920,1080,17000)
os.umask(0o077)
def run(*args,**kw):return subprocess.check_output(args,text=True,**kw).strip()
def cpu():
    x=list(map(int,Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    return sum(x),x[7],sum(x[:3])+x[5]+x[6]
def request(path,data=None):
    req=urllib.request.Request("http://"+host+":8090"+path,data=json.dumps(data).encode() if data is not None else None,headers={"Authorization":auth,"Content-Type":"application/json","X-Cluster-Request":"1"})
    with opener.open(req,timeout=10) as f:return json.load(f)
def media():
    with opener.open("http://127.0.0.1:9232/json/list",timeout=1) as f:pages=json.load(f)
    page=next(x for x in pages if x.get("type")=="page" and x.get("url","").endswith("/runtime/broadcast.html"))
    url=page["webSocketDebuggerUrl"]
    if not url.startswith("ws://127.0.0.1:9232/"):raise ValueError("Unexpected browser debugger")
    ws=websocket.create_connection(url,timeout=2,suppress_origin=True,http_no_proxy=["127.0.0.1","localhost"])
    try:
        ws.send(json.dumps({"id":1,"method":"Runtime.evaluate","params":{"expression":"window.bvMediaState()","returnByValue":True}}))
        while True:
            x=json.loads(ws.recv())
            if x.get("id")==1:return x["result"]["result"]["value"]
    finally:ws.close()
def stop(p):
    if p.poll() is None:
        try:os.killpg(p.pid,signal.SIGTERM)
        except ProcessLookupError:pass
        try:p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid,signal.SIGKILL);p.wait(timeout=5)
@contextmanager
def private_pulse(dest,env):
    """Use a private local audio server, never kill or reconfigure the live daemon."""
    for cmd in ("pulseaudio","pactl","dbus-run-session"):
        if not shutil.which(cmd):raise RuntimeError("Missing required audio dependency: "+cmd)
    # UNIX socket paths have a small length limit; keep this path short.
    with tempfile.TemporaryDirectory(prefix="bv-pulse-",dir="/tmp") as tmp:
        path=Path(tmp)
        runtime=path/"run";runtime.mkdir(mode=0o700)
        state=path/"state";state.mkdir(mode=0o700)
        sock=path/"native";cookie=path/"cookie"
        cookie.write_bytes(secrets.token_bytes(256));cookie.chmod(0o600)
        client=path/"client.conf"
        client.write_text("autospawn = no\n")
        client.chmod(0o600)
        for key in list(env):
            if key.startswith("PULSE_"):env.pop(key,None)
        env.update(PULSE_SERVER="unix:"+str(sock),PULSE_RUNTIME_PATH=str(runtime),
                   PULSE_STATE_PATH=str(state),PULSE_COOKIE=str(cookie),
                   PULSE_CLIENTCONFIG=str(client),BV_BENCH_PRIVATE_PULSE="1")
        log=dest/"runtime/pulse.log"
        # PulseAudio also claims org.PulseAudio1 on the session bus. A private
        # Unix socket alone cannot isolate that name from the existing daemon.
        args=["dbus-run-session","--","pulseaudio","--daemonize=no","--use-pid-file=no","--exit-idle-time=-1",
              "--log-target=stderr","--disable-shm=yes","-n",
              "-L","module-native-protocol-unix socket="+str(sock)+" auth-cookie="+str(cookie)]
        daemon_env=env.copy()
        for key in ("DBUS_SESSION_BUS_ADDRESS","DBUS_SESSION_BUS_PID","DBUS_SESSION_BUS_WINDOWID","DBUS_STARTER_ADDRESS","DBUS_STARTER_BUS_TYPE"):
            daemon_env.pop(key,None)
        with log.open("wb") as f:
            daemon=subprocess.Popen(args,env=daemon_env,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
            try:
                ready=False
                deadline=time.monotonic()+12
                while time.monotonic()<deadline and daemon.poll() is None:
                    if sock.exists():
                        try:
                            if subprocess.run(["pactl","info"],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=2).returncode==0:
                                ready=True;break
                        except subprocess.TimeoutExpired:pass
                    time.sleep(.25)
                if not ready:raise RuntimeError("Private PulseAudio server did not start; see runtime/pulse.log")
                # Verify the exact sink module before starting Chromium or FFmpeg.
                check=subprocess.run(["pactl","load-module","module-null-sink","sink_name=bv_preflight","rate=44100","channels=2"],env=env,capture_output=True,text=True,timeout=5)
                module=check.stdout.strip()
                if check.returncode or not module.isdecimal():
                    with log.open("a") as out:out.write("\nNull sink preflight: "+check.stderr[:500]+"\n")
                    raise RuntimeError("Private PulseAudio null sink preflight failed; see runtime/pulse.log")
                subprocess.run(["pactl","unload-module",module],env=env,check=True,timeout=5,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                yield
            finally:
                stop(daemon)
def controller_status(revision):
    """Retry only transient controller unavailability during an idle release update."""
    deadline=time.monotonic()+60
    announced=False
    while True:
        try:
            st=request("/api/status")
            if st.get("release")==revision:return st
        except urllib.error.HTTPError as e:
            raise SystemExit("Controller API HTTP "+str(e.code)+"; check local admin service")
        except (urllib.error.URLError,TimeoutError,OSError):pass
        if time.monotonic()>=deadline:
            raise SystemExit("Controller not ready on private port 8090 or release mismatch. Check managed service status; do not force restart a live stream.")
        if not announced:
            print("Controller not ready for this release; checking for managed update completion.",flush=True)
            announced=True
        time.sleep(2)
def benchmark_blockers(st,revision):
    blockers=[]
    if st.get("active") or st.get("desired") or st.get("stopping"):
        blockers.append("Live stream assignment active or stopping")
    if st.get("benchmark_running"):
        blockers.append("Another benchmark holds the controller fence")
    if st.get("updating"):
        blockers.append("Managed update in progress")
    if st.get("release")!=revision:
        blockers.append("Controller release mismatch")
    nodes=st.get("nodes",{})
    if len(nodes)<2:blockers.append("Fewer than two registered workers")
    for name,node in nodes.items():
        if not node.get("online"):blockers.append(name+": offline")
        if node.get("state")!="idle":blockers.append(name+": state="+str(node.get("state")))
        if node.get("revision")!=revision:blockers.append(name+": release not synchronized")
    return blockers

def acquire_benchmark(bid,revision):
    # The controller remains the authority. Never clear another owner's fence.
    deadline=time.monotonic()+90
    last=None
    while True:
        st=controller_status(revision)
        blockers=benchmark_blockers(st,revision)
        if st.get("active") or st.get("desired") or st.get("benchmark_running"):
            raise SystemExit("Benchmark not started: "+"; ".join(blockers)+". Existing stream/benchmark left untouched.")
        if not blockers:
            try:
                request("/api/control",{"action":"benchmark_begin","id":bid})
                return
            except urllib.error.HTTPError as e:
                try:reason=str(json.loads(e.read(8192)).get("error","Unknown controller error"))[:180]
                except (ValueError,AttributeError):reason="No JSON error detail"
                if e.code!=400 or reason!="Benchmark requires idle cluster; update or stream in progress":
                    raise SystemExit("Benchmark rejected: HTTP "+str(e.code)+": "+reason)
                blockers=[reason]
        msg="; ".join(blockers)
        if msg!=last:
            print("Benchmark not yet admitted: "+msg,flush=True)
            last=msg
        if time.monotonic()>=deadline:
            raise SystemExit("Benchmark not started: "+msg+". Check both worker revisions and managed service status. No locks were bypassed.")
        time.sleep(3)
def capture(mode,folder,settings,audio,mp3,n):
    dest=folder/mode;dest.mkdir()
    archive=dest/"source.tar"
    with archive.open("wb") as f:subprocess.run(["git","archive",rev,"scripts/stream.sh","scripts/prepare.py","public/index.html","cinematic_config.py","bgm_playlist.py"],cwd=ROOT,stdout=f,check=True)
    with tarfile.open(archive) as tf:
        for member in tf.getmembers():
            if not (member.isfile() or member.isdir()) or Path(member.name).is_absolute() or ".." in Path(member.name).parts:raise ValueError("Unexpected archive member")
        if sys.version_info >= (3,12):tf.extractall(dest,filter="data")
        else:tf.extractall(dest)
    archive.unlink()
    (dest/"runtime").mkdir()
    (dest/"settings.json").write_text(json.dumps(settings))
    cfg=audio.copy() if RENDER_TEST else {**audio,"bgm_enabled":mode!="sfx-only","bgm_backend":"browser" if mode=="chrome" else "separate"}
    (dest/"audio.json").write_text(json.dumps(cfg))
    manifest_path=None
    if cfg["bgm_enabled"]:
        from bgm_playlist import local_playlist
        manifest_path=local_playlist(dest,RUN,mp3)
    env={k:v for k,v in os.environ.items() if not k.startswith(("BATTLEVERSE_","YOUTUBE_","VIDEO_","AUDIO_SOURCE","DISPLAY","PULSE_SINK","CHROMIUM_BIN"))}
    env.update(BATTLEVERSE_CLUSTER="1",BATTLEVERSE_CLUSTER_SETTINGS=str(dest/"settings.json"),BATTLEVERSE_CLUSTER_AUDIO=str(dest/"audio.json"),BATTLEVERSE_CLUSTER_BGM="cluster-bgm.mp3",VIDEO_HEIGHT=str(HEIGHT),VIDEO_FPS="60",VIDEO_BITRATE=str(RATE)+"k",BV_RENDER_CACHE="1" if mode=="cached" else "0",BV_RENDER_PROFILE="1" if PROFILE_TEST else "0",BV_BENCH_BROWSER_ONLY="1" if mode=="browser-only" else "0",VIDEO_PRESET="ultrafast",AUDIO_SOURCE="auto",DISPLAY_NUMBER="98",BATTLEVERSE_CDP_PORT="9232",BATTLEVERSE_BENCH_OUTPUT=str(dest/"capture.mp4"))
    if manifest_path:env["BATTLEVERSE_CLUSTER_PLAYLIST"]=str(manifest_path)
    if RASTER_TEST:
        env["CHROMIUM_EXTRA_FLAGS"]=RASTER_FLAGS[mode]
    samples=[];beg=time.monotonic();a=cpu()
    rc=1
    try:
        with private_pulse(dest,env):
            with (dest/"capture.log").open("wb") as log:
                p=subprocess.Popen(["bash","scripts/stream.sh","preview",str(n)],cwd=dest,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
                capture_beg=time.monotonic()
                try:
                    while p.poll() is None:
                        if time.monotonic()-capture_beg>n*2+60:raise TimeoutError("Capture did not finish")
                        try:
                            x=media()
                            if isinstance(x,dict) and "frames" in x:samples.append(x)
                        except Exception:pass
                        time.sleep(1.5)
                    rc=p.returncode
                finally:stop(p)
    except (RuntimeError,OSError,subprocess.SubprocessError) as e:
        with (dest/"capture.log").open("a") as log:log.write("\nBenchmark startup/capture failed: "+str(e)[:500]+"\n")
    b=cpu();elapsed=time.monotonic()-beg
    log=(dest/"capture.log").read_text(errors="replace")
    lines=[x for x in log.splitlines() if re.search(r"frame=\s*\d+",x)]
    last=lines[-1] if lines else ""
    def val(pattern,default=None,text=last):
        x=re.search(pattern,text);return float(x.group(1)) if x else default
    out={"exit":rc,"elapsed_s":round(elapsed,2),"encoded_frames":0,"encoder_fps":val(r"fps=\s*([\d.]+)"),"speed":val(r"speed=\s*([\d.]+)x"),"dup":val(r"\bdup=\s*(\d+)",0 if lines else None),"drop":val(r"\bdrop=\s*(\d+)",0 if lines else None),"cpu_steal_pct":round(100*(b[1]-a[1])/max(1,b[0]-a[0]),2),"cpu_busy_pct":round(100*(b[2]-a[2])/max(1,b[0]-a[0]),2)}
    # Discard the first sample and use browser monotonic timestamps, not encoder FPS.
    fps=[]
    for x,y in zip(samples[1:],samples[2:]):
        dt=(y["clock"]-x["clock"])/1000
        if dt>0:fps.append((y["frames"]-x["frames"])/dt)
    out["browser_fps_median"]=round(statistics.median(fps),2) if fps else None
    out["browser_fps_min"]=round(min(fps),2) if fps else None
    out["browser_samples"]=len(samples)
    if RASTER_TEST:out["chromium_extra_flags"]=RASTER_FLAGS[mode]
    if rc!=0 or not samples:
        out["capture_log_path"]=str(dest/"capture.log")
        # Preview mode has no stream key in its environment; report startup errors only.
        # Avoid printing full shell command lines, arbitrary media metadata, or URLs.
        def safe_tail(path):
            try: raw=path.read_text(errors="replace").splitlines()[-12:]
            except OSError:return []
            return [re.sub(r"(?:rtmps?|https?|file)://\S+","<url>",line)[:350] for line in raw if line.strip()]
        out["startup_log_tail"]=safe_tail(dest/"capture.log")
        for name in ("pulse.log","xvfb.log","browser.log","bgm.log"):
            tail=safe_tail(dest/"runtime"/name)
            if tail:out[name]=tail
    if samples and RENDER_TEST:out["render_cache"]=samples[-1].get("render_cache")
    if samples and PROFILE_TEST:
        out["render_profile"]=samples[-1].get("profile")
        if out["render_profile"]:
            out["render_profile"]["note"]="Inclusive JS wall time; nested timings overlap and deferred raster/compositor work may not be counted."
    chrome_bgm=cfg["bgm_enabled"] and cfg["bgm_backend"]=="browser"
    if chrome_bgm:
        good=[x["bgm"] for x in samples if x["bgm"]["wanted"] and not x["bgm"]["paused"] and x["bgm"]["ready"]>=2 and not x["bgm"]["error"]]
        advances=sum(1 for x,y in zip(good,good[1:]) if abs(y["time"]-x["time"])>.1)
        out["chrome_bgm_playing_samples"]=len(good);out["chrome_bgm_time_changes"]=advances
        out["chrome_bgm_last"]=samples[-1]["bgm"] if samples else None
    try:out["audio_path"]=(dest/"runtime/audio-path").read_text().strip()
    except OSError:out["audio_path"]=None
    video=dest/"capture.mp4";valid=False
    if video.is_file():
        try:
            v=json.loads(run("ffprobe","-v","error","-select_streams","v:0","-count_frames","-show_entries","stream=width,height,avg_frame_rate,nb_read_frames,duration","-of","json",str(video),timeout=240 if RENDER_TEST else 90))["streams"][0]
            out["encoded_frames"]=int(v["nb_read_frames"]);out["resolution"]=[v["width"],v["height"]]
            valid=rc==0 and (v["width"],v["height"])==(WIDTH,HEIGHT) and Fraction(v["avg_frame_rate"])==60 and out["encoded_frames"]==n*60 and abs(float(v["duration"])-n)<.1
        except (ValueError,KeyError,IndexError,subprocess.SubprocessError):pass
        try:
            x=subprocess.run(["ffmpeg","-hide_banner","-nostdin","-i",str(video),"-vn","-af","volumedetect","-f","null","-"],capture_output=True,text=True,timeout=90)
            out["audio_peak_db"]=val(r"max_volume:\s*(-?[\d.]+)\s*dB",text=x.stderr)
        except subprocess.SubprocessError:out["audio_peak_db"]=None
    peak=out.get("audio_peak_db")
    audible=(not cfg["bgm_enabled"] and not settings["cfg"].get("sound")) or (peak is not None and peak>-60)
    playback=not chrome_bgm or out.get("chrome_bgm_time_changes",0)>=3
    path_ok=out["audio_path"]==("browser-mix" if chrome_bgm else "pulse-mix" if cfg["bgm_enabled"] else "pulse")
    if RENDER_TEST:
        cache=out.get("render_cache")
        path_ok=path_ok and (isinstance(cache,dict) and cache.get("hits",0)>0 if mode=="cached" else cache is None)
        if PROFILE_TEST:path_ok=path_ok and bool(out.get("render_profile"))
    if mode=="browser-only":
        out["encoded_frames"]=None
        out["note"]="Browser-only case has no video capture, encoder, or recorded audio peak by design. BGM playback telemetry is retained."
        valid=rc==0 and len(fps)>=5 and path_ok and playback
        out["status"]="PASS" if valid and (out["browser_fps_median"] or 0)>=55 and out["cpu_steal_pct"]<=10 else "WARNING" if valid else "FAIL"
    else:
        out["status"]="PASS" if valid and path_ok and audible and playback and (out["browser_fps_median"] or 0)>=55 and (out["speed"] or 0)>=.95 and out["dup"] is not None and out["drop"] is not None and (out["dup"]+out["drop"])/max(1,out["encoded_frames"])<=.01 and out["cpu_steal_pct"]<=10 else "WARNING" if valid else "FAIL"
    (dest/"result.json").write_text(json.dumps(out,indent=2))
    (dest/"samples.json").write_text(json.dumps(samples))
    # Keep report and logs; delete large test video and fresh browser cache.
    video.unlink(missing_ok=True)
    shutil.rmtree(dest/"runtime/chromium",ignore_errors=True)
    shutil.rmtree(dest/"runtime/bgm-cache",ignore_errors=True)
    return out
def interrupt(*_):raise KeyboardInterrupt
signal.signal(signal.SIGTERM,interrupt)
if os.geteuid()==0:raise SystemExit("Run as normal Instabox user")
n=int(os.environ.get("RENDER_TEST_SECONDS","60") if RENDER_TEST else os.environ.get("BGM_TEST_SECONDS","45"))
if not 15<=n<=90:raise SystemExit("Test duration must be 15–90 seconds")
import websocket
host=run("tailscale","ip","-4").splitlines()[0]
auth="Basic "+base64.b64encode(("admin:"+(RUN/"admin.password").read_text().strip()).encode()).decode()
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
rev=run("git","rev-parse","HEAD",cwd=ROOT)
st=controller_status(rev)
if st.get("active") or st.get("desired") or st.get("benchmark_running"):
    raise SystemExit("Benchmark not started: "+"; ".join(benchmark_blockers(st,rev))+". Current stream or benchmark left untouched.")
cfg=request("/api/config")
from bgm_playlist import track_path
mp3=cfg.get("bgm_playlist",[])
if not RENDER_TEST or cfg["audio"].get("bgm_enabled"):
    if not mp3 or any(not track_path(RUN,x["id"]).is_file() for x in mp3):raise SystemExit("Upload a valid MP3 playlist in Audio Studio first")
if shutil.disk_usage(ROOT).free<max(800*1024**2,int(n*RATE*1000/8)*3+400*1024**2):raise SystemExit("Insufficient free disk")
settings=cfg["settings"];audio=cfg["audio"].copy()
if not RENDER_TEST:
    settings["cfg"]["sound"]=True;settings["cfg"].setdefault("cine",{})["cm"]=0;settings["cfg"]["cine"]["sfx"]=1
    if audio.get("bgm_volume",0)<=0:audio["bgm_volume"]=.25
    if audio.get("sfx_volume",0)<=0:audio["sfx_volume"]=.65
bid=secrets.token_hex(16);granted=False
folder=ROOT/"recordings"/(("render-bench-" if RENDER_TEST else "bgm-bench-")+time.strftime("%Y%m%d-%H%M%S")+"-"+bid[:6]);folder.mkdir(parents=True)
report={"machine":socket.gethostname(),"revision":rev,"seconds_each":n,"resolution":[WIDTH,HEIGHT],"bitrate_kbps":RATE,"test":"raster" if RASTER_TEST else "pipeline" if PIPELINE_TEST else "render-profile" if PROFILE_TEST else "renderer" if RENDER_TEST else "audio","sfx_volume":audio["sfx_volume"],"bgm_volume":audio["bgm_volume"],"results":{}}
lock=None
try:
    acquire_benchmark(bid,rev);granted=True
    if request("/api/config").get("bgm_version")!=cfg.get("bgm_version"):raise SystemExit("Playlist changed during preflight; retry benchmark")
    lock=(ROOT/"runtime/stream.lock").open("a")
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:raise SystemExit("Local stream lock is busy. Benchmark canceled without interrupting any process.")
    for mode in (tuple(RASTER_FLAGS) if RASTER_TEST else ("browser-only","capture-encode") if PIPELINE_TEST else ("profiled",) if PROFILE_TEST else ("baseline","cached") if RENDER_TEST else ("sfx-only","chrome","separate")):
        print("\n===== "+mode.upper()+" / LOCAL "+str(WIDTH)+"x"+str(HEIGHT)+" 60 FPS =====",flush=True)
        report["results"][mode]=capture(mode,folder,settings,audio,mp3,n)
        print(json.dumps(report["results"][mode],indent=2),flush=True)
        (folder/"report.json").write_text(json.dumps(report,indent=2))
        if report["results"][mode]["exit"]!=0 and not report["results"][mode]["browser_samples"]:
            print("Startup failed before rendering. Inspect startup_log_tail before retrying; no FPS comparison is valid.",flush=True)
            break
finally:
    if lock:lock.close()
    if granted:
        try:request("/api/control",{"action":"benchmark_end","id":bid})
        except Exception:print("Benchmark fence could not be released. Restart managed controller ONLY when idle.",file=sys.stderr)
print("\n===== COMPARISON =====\n"+json.dumps(report,indent=2))
print("Report:",folder/"report.json")
print("No YouTube stream started. This measures local rendering/capture, not network quality. Mixed audio peak does not prove the music alone is audible.")
