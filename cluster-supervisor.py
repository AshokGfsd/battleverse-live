#!/usr/bin/env python3
"""One managed service per node. Pulls never mutate the running release."""
import base64,fcntl,json,os,re,secrets,shutil,signal,socket,subprocess,sys,tarfile,time,urllib.request,urllib.error
from pathlib import Path
os.umask(0o077)
ROOT=Path(__file__).resolve().parent
RUN=ROOT/"runtime"/"cluster"
DEP=RUN/"deploy"
DEP.mkdir(parents=True,exist_ok=True)
CONF=DEP/"service.json"
CFG=json.loads(CONF.read_text())
ROLE=CFG["role"]; HOST=CFG["host"]; NODE=socket.gethostname()
if ROLE!=1 or HOST!="127.0.0.1":raise SystemExit("Single-machine mode requires role 1 and localhost")
lock=(ROOT/"runtime/dual.lock").open("a")
try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
except BlockingIOError:raise SystemExit("Existing cluster/relay session holds lock. Stop it while idle first.")
def local_idle():
    with (ROOT/"runtime/stream.lock").open("a") as f:
        try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);return True
        except BlockingIOError:return False
if not local_idle():raise SystemExit("Existing stream active; managed service must be installed while idle")
def write(path,obj):
    tmp=path.with_suffix(".tmp");tmp.write_text(json.dumps(obj));os.chmod(tmp,0o600);tmp.replace(path)
def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S")+" "+msg,flush=True)
def head():
    return subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
def status(state,message,rev="",target=""):
    try:write(RUN/"deploy-status.json",{"state":state,"message":message,"release":rev,"target":target})
    except OSError:log("Could not write deployment status; leaving services running")
def prepare(rev):
    if not re.fullmatch(r"[0-9a-f]{40}",rev):raise ValueError("Invalid commit")
    dest=DEP/"releases"/rev
    if (dest/".validated").is_file():return dest
    if dest.exists():shutil.rmtree(dest)
    dest.mkdir(parents=True)
    try:
        archive=DEP/"candidate.tar"
        with archive.open("wb") as f:subprocess.run(["git","archive",rev],cwd=ROOT,stdout=f,check=True,timeout=60)
        # Only extract regular files/directories from a trusted local commit.
        with tarfile.open(archive) as t:
            for m in t.getmembers():
                if not (m.isfile() or m.isdir()) or Path(m.name).is_absolute() or ".." in Path(m.name).parts:raise ValueError("Unsafe archive member")
            t.extractall(dest)
        archive.unlink(missing_ok=True)
        env=os.environ.copy()
        for k in ("BV_RELEASE_SHA","BV_WORKER_BOOT","BATTLEVERSE_CLUSTER_SETTINGS","BATTLEVERSE_CLUSTER_AUDIO","BATTLEVERSE_EXTERNAL_BGM","BATTLEVERSE_BENCH_AUDIO"):env.pop(k,None)
        with (DEP/"validation.log").open("wb") as f:
            subprocess.run([sys.executable,"-m","py_compile","cluster.py","cluster-preview.py","scripts/prepare.py","ai_director.py","cinematic_config.py"],cwd=dest,env=env,stdout=f,stderr=subprocess.STDOUT,check=True,timeout=60)
            for name in ("test_cluster.py","test_studio.py","test_ai_director.py","test_live_controls.py","test_cinematic.py","test_managed.py","test_single_machine.py","test_commentary_preview.py","test_live_edit.py"):
                subprocess.run([sys.executable,"-m","unittest","discover","-s","tests","-p",name],cwd=dest,env=env,stdout=f,stderr=subprocess.STDOUT,check=True,timeout=90)
            subprocess.run(["bash","-n","scripts/stream.sh"],cwd=dest,stdout=f,stderr=subprocess.STDOUT,check=True,timeout=20)
        # Validation used disposable runtime, never the live credentials or state.
        for name in ("runtime","recordings","config"):
            path=dest/name
            if path.exists():shutil.rmtree(path)
            (ROOT/name).mkdir(exist_ok=True)
            path.symlink_to(ROOT/name,target_is_directory=True)
        (dest/".validated").write_text(rev)
        return dest
    except BaseException:
        shutil.rmtree(dest,ignore_errors=True)
        raise
def request(path,body=None,worker=False):
    if worker: auth="Bearer "+CFG["token"]
    else:
        secret=(RUN/"admin.password").read_text().strip()
        auth="Basic "+base64.b64encode(("admin:"+secret).encode()).decode()
    headers={"Authorization":auth,"Content-Type":"application/json","X-Cluster-Request":"1"}
    req=urllib.request.Request("http://"+HOST+":8090"+path,data=None if body is None else json.dumps(body).encode(),headers=headers)
    # Do not let shell proxy configuration redirect private credentials.
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=4) as f:return json.loads(f.read(16*1024*1024))
children={}; boot=""; rev=""; release=None
def spawn(name,script,args=(),extra=None):
    env=os.environ.copy();env["BV_RELEASE_SHA"]=rev
    env.update(extra or {})
    with (DEP/(name+".log")).open("ab") as f:
        children[name]=subprocess.Popen([sys.executable,script,*args],cwd=release,env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT)
def stop_child(name):
    p=children.pop(name,None)
    if p and p.poll() is None:
        p.terminate()
        try:p.wait(timeout=25)
        except subprocess.TimeoutExpired:p.kill();p.wait(timeout=5)
def stop_all():
    for n in ("gateway","worker","controller"):stop_child(n)
def alive(n):return n in children and children[n].poll() is None
def start_worker():
    global boot
    if not local_idle():raise RuntimeError("Stream lock held; refusing worker restart")
    token=(RUN/"pair.token").read_text().strip() if ROLE==1 else CFG["token"]
    boot=secrets.token_hex(12)
    spawn("worker","cluster.py",("worker",HOST),{"BV_CLUSTER_TOKEN":token,"BV_WORKER_BOOT":boot})
def ensure():
    if ROLE==1:
        if not alive("controller"):spawn("controller","cluster.py",("controller",HOST))
        # Controller must actually be reachable before worker/gateway start.
        try:request("/api/status")
        except Exception:return
        if not alive("gateway"):spawn("gateway","cluster-preview.py",extra={"BV_PRIVATE_PREVIEW":"1"})
    if not alive("worker") and local_idle():start_worker()
def permission(target,cancel=False):
    if ROLE==1:
        request("/api/control",{"action":"maintenance_cancel" if cancel else "maintenance_begin"})
        return True
    result=request("/api/worker-update",{"node":NODE,"boot":boot,"revision":target,"cancel":cancel},worker=True)
    return result.get("granted") is True
def terminate(*_):raise KeyboardInterrupt
signal.signal(signal.SIGTERM,terminate);signal.signal(signal.SIGINT,terminate)
try:
    rev=head();status("validating","Validating initial release",target=rev)
    release=prepare(rev);status("ready","Managed release running",rev,rev)
    log("Starting release "+rev[:7]);failed=""
    while True:
        try:ensure()
        except (OSError,ValueError,RuntimeError) as e:log("Service check failed: "+type(e).__name__)
        try:target=head()
        except (OSError,subprocess.SubprocessError):
            log("Git HEAD temporarily unavailable; leaving services running")
            time.sleep(5);continue
        if target==rev:
            status("ready","Managed release running",rev,rev)
        elif target==failed:
            status("error","Update validation failed; old release kept. See deploy/validation.log",rev,target)
        else:
            status("pending","New Git release pending; live stream continues until local worker is idle",rev,target)
            if local_idle() and alive("worker"):
                try:granted=permission(target)
                except (OSError,ValueError,KeyError,urllib.error.URLError):granted=False
                if granted:
                    try:
                        status("validating","Stream idle; validating new release before restart",rev,target)
                        candidate=prepare(target)
                    except Exception as e:
                        log("Validation failed: "+type(e).__name__)
                        failed=target
                        try:permission(target,True)
                        except Exception:log("Could not cancel maintenance; restart service while idle")
                    else:
                        # Controller holds the start fence until all children stop.
                        # A worker hold remains until its new boot/revision heartbeat.
                        if not local_idle():
                            log("Stream lock acquired unexpectedly; aborting update without stopping services")
                            try:permission(target,True)
                            except Exception:pass
                            time.sleep(5);continue
                        stop_all()
                        rev=target;release=candidate
                        log("Applied release "+rev[:7])
                        status("ready","Managed release applied; services restarting",rev,rev)
        time.sleep(5)
except KeyboardInterrupt:pass
finally:stop_all()
