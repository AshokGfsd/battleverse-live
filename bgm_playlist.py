"""Persistent MP3 playlist, bounded uploads, idle worker cache and audio-only player."""
import base64, hashlib, json, os, re, shutil, signal, subprocess, sys, time, urllib.request
from pathlib import Path

QUOTA=512*1024*1024
RESERVE=1024*1024*1024
CHUNK=1024*1024
MAX_TRACKS=100
ID=re.compile(r"[a-f0-9]{32}|legacy")
UPLOAD_ID=re.compile(r"[a-f0-9]{32}")

def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for data in iter(lambda:f.read(CHUNK),b""):h.update(data)
    return h.hexdigest()

def atomic(path,obj):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj,ensure_ascii=False));tmp.chmod(0o600);tmp.replace(path)

def track_path(run,ident):
    if not isinstance(ident,str) or not ID.fullmatch(ident):raise ValueError("Invalid track ID")
    return run/"bgm.mp3" if ident=="legacy" else run/"bgm-tracks"/(ident+".mp3")

def manifest(run):
    path=run/"bgm-playlist.json"
    if path.exists():
        tracks=json.loads(path.read_text())
        if not isinstance(tracks,list):raise ValueError("Invalid playlist manifest")
        return tracks
    old=run/"bgm.mp3"
    if old.is_file():
        tracks=[{"id":"legacy","name":"Previous BGM.mp3","size":old.stat().st_size,"sha256":digest(old)}]
        atomic(path,tracks);return tracks
    return []

def version(tracks):
    return hashlib.sha256(json.dumps(tracks,sort_keys=True,ensure_ascii=True).encode()).hexdigest()

def validate_mp3(path):
    try:
        check=subprocess.run(["ffprobe","-v","error","-select_streams","a:0","-show_entries","stream=codec_name","-of","csv=p=0",str(path)],capture_output=True,text=True,timeout=8)
        if check.returncode or check.stdout.strip()!="mp3":raise ValueError("Uploaded file is not valid MP3 audio")
    except (OSError,subprocess.TimeoutExpired):raise ValueError("MP3 validation failed") from None

def edit(run,tracks,m):
    action=m["action"];folder=run/"bgm-tracks";folder.mkdir(exist_ok=True)
    if action=="bgm_chunk":
        ident=m.get("id");offset=m.get("offset")
        if not isinstance(ident,str) or not UPLOAD_ID.fullmatch(ident) or type(offset) is not int or offset<0:raise ValueError("Invalid upload ID or offset")
        if any(x["id"]==ident for x in tracks):raise ValueError("Track already exists")
        if len(tracks)>=MAX_TRACKS:raise ValueError("Maximum 100 playlist tracks")
        data=m.get("data")
        if not isinstance(data,str) or len(data)>1400000:raise ValueError("Invalid upload chunk")
        try:raw=base64.b64decode(data,validate=True)
        except Exception:raise ValueError("Invalid upload data") from None
        if not 0<len(raw)<=CHUNK:raise ValueError("Invalid upload chunk size")
        stage=folder/(ident+".part")
        for orphan in folder.glob("*.part"):
            if orphan!=stage and time.time()-orphan.stat().st_mtime>86400:orphan.unlink(missing_ok=True)
        if (stage.stat().st_size if stage.exists() else 0)!=offset:raise ValueError("Upload offset mismatch")
        used=sum(x["size"] for x in tracks)+sum(x.stat().st_size for x in folder.glob("*.part"))
        if used+len(raw)>QUOTA or shutil.disk_usage(run).free-len(raw)<RESERVE:raise ValueError("Playlist storage quota or free disk limit reached")
        with stage.open("ab") as f:f.write(raw)
        stage.chmod(0o600)
        if m.get("final") is not True:return tracks
        name=m.get("name")
        if not isinstance(name,str) or not name.strip() or len(name)>180:stage.unlink(missing_ok=True);raise ValueError("Invalid track name")
        try:
            validate_mp3(stage)
            entry={"id":ident,"name":name,"size":stage.stat().st_size,"sha256":digest(stage)}
            target=track_path(run,ident);stage.replace(target)
            updated=tracks+[entry]
            try:atomic(run/"bgm-playlist.json",updated)
            except OSError:target.unlink(missing_ok=True);raise
            return updated
        finally:stage.unlink(missing_ok=True)
    if action=="bgm_abort":
        ident=m.get("id")
        if isinstance(ident,str) and UPLOAD_ID.fullmatch(ident):(folder/(ident+".part")).unlink(missing_ok=True)
        return tracks
    if action=="bgm_reorder":
        order=m.get("ids")
        if not isinstance(order,list) or len(order)!=len(tracks) or any(not isinstance(x,str) for x in order) or set(order)!=set(x["id"] for x in tracks):raise ValueError("Invalid playlist order")
        lookup={x["id"]:x for x in tracks};updated=[lookup[x] for x in order]
        atomic(run/"bgm-playlist.json",updated);return updated
    if action=="bgm_remove":
        ident=m.get("id")
        if not any(x["id"]==ident for x in tracks):raise ValueError("Track not found")
        removed=[x for x in tracks if x["id"]==ident]
    elif action=="bgm_clear":removed=tracks
    else:raise ValueError("Unknown playlist action")
    updated=[x for x in tracks if x not in removed]
    atomic(run/"bgm-playlist.json",updated)
    for x in removed:track_path(run,x["id"]).unlink(missing_ok=True)
    if action=="bgm_clear":
        for path in folder.glob("*.part"):path.unlink(missing_ok=True)
    return updated

def sync_cache(root,tracks,url,token):
    """Download and verify only while the worker is idle; heartbeat remains independent."""
    if not isinstance(tracks,list) or len(tracks)>MAX_TRACKS:raise ValueError("Invalid playlist")
    cache=root/"runtime/bgm-cache";cache.mkdir(parents=True,exist_ok=True)
    total=0;seen=set()
    for x in tracks:
        ident=x["id"];size=x["size"];sha=x["sha256"]
        if not isinstance(ident,str) or not ID.fullmatch(ident) or ident in seen or type(size) is not int or not 0<size<=QUOTA or not isinstance(sha,str) or not re.fullmatch(r"[a-f0-9]{64}",sha):raise ValueError("Invalid playlist metadata")
        seen.add(ident);total+=size
        if total>QUOTA:raise ValueError("Playlist quota exceeded")
        dest=cache/(ident+".mp3")
        if dest.is_file() and dest.stat().st_size==size and digest(dest)==sha:continue
        if shutil.disk_usage(cache).free-size<RESERVE:raise ValueError("Insufficient worker disk")
        req=urllib.request.Request(url+"/api/bgm/"+ident,headers={"Authorization":"Bearer "+token})
        tmp=cache/(ident+".part")
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=15) as response,tmp.open("wb") as f:
                if int(response.headers.get("Content-Length","-1"))!=size:raise ValueError("Track length mismatch")
                count=0;deadline=time.monotonic()+300
                while True:
                    if time.monotonic()>deadline:raise ValueError("Track download timed out")
                    chunk=response.read(CHUNK)
                    if not chunk:break
                    count+=len(chunk)
                    if count>size:raise ValueError("Track too large")
                    f.write(chunk)
            if count!=size or digest(tmp)!=sha:raise ValueError("Track checksum mismatch")
            tmp.chmod(0o600);tmp.replace(dest)
        finally:tmp.unlink(missing_ok=True)
    atomic(root/"runtime/bgm-playlist.json",["bgm-cache/"+x["id"]+".mp3" for x in tracks])
    keep={x["id"]+".mp3" for x in tracks}
    for path in cache.glob("*.mp3"):
        if path.name not in keep:path.unlink(missing_ok=True)

def playback_paths(root,path):
    items=json.loads(Path(path).read_text())
    if not isinstance(items,list) or not 0<len(items)<=MAX_TRACKS:raise ValueError("Empty or invalid BGM playlist")
    if len(set(items))!=len(items):raise ValueError("Duplicate BGM cache paths")
    for item in items:
        if not isinstance(item,str) or not re.fullmatch(r"bgm-cache/(?:[a-f0-9]{32}|legacy)\.mp3",item):raise ValueError("Invalid BGM cache path")
        if not (root/"runtime"/item).is_file():raise ValueError("BGM cache file missing")
    return items

def local_playlist(root,run,tracks):
    """Benchmark snapshot under controller benchmark fence; no repeated large copies."""
    cache=root/"runtime/bgm-cache";cache.mkdir(parents=True,exist_ok=True)
    for entry in tracks:
        src=track_path(run,entry["id"]);dst=cache/(entry["id"]+".mp3")
        try:os.link(src,dst)
        except OSError:shutil.copyfile(src,dst)
    path=root/"runtime/bgm-playlist.json"
    atomic(path,["bgm-cache/"+x["id"]+".mp3" for x in tracks])
    return path

def play(root,path,volume,sink):
    """Sequential independent audio player. Never restart or couple the video encoder."""
    items=playback_paths(root,path)
    if not 0<=volume<=1 or not re.fullmatch(r"battleverse_[0-9]+",sink):raise ValueError("Invalid audio parameters")
    def stop(*_):raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    idx=0;failures=0;child=None
    try:
        while True:
            print("BGM track %d/%d"%(idx+1,len(items)),flush=True)
            args=["ffmpeg","-hide_banner","-nostdin","-loglevel","warning","-re"]
            if len(items)==1:args+=["-stream_loop","-1"]
            args+=["-i",str(root/"runtime"/items[idx]),"-vn","-sn","-dn","-af","volume="+str(volume),"-c:a","pcm_s16le","-ar","44100","-ac","2","-f","pulse","-device",sink,"-name","BattleVerse-BGM","-stream_name","BackgroundMusic","BattleVerse-BGM"]
            child=subprocess.Popen(args,stdin=subprocess.DEVNULL)
            rc=child.wait();child=None
            failures=failures+1 if rc else 0
            if failures>=len(items):raise SystemExit("All playlist tracks failed")
            idx=(idx+1)%len(items)
            if rc:time.sleep(.5)
    except KeyboardInterrupt:pass
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
            try:child.wait(timeout=3)
            except subprocess.TimeoutExpired:child.kill();child.wait()


def play_live(root,path,sink,control):
    """Independent live BGM process; edits never restart the video encoder."""
    items=playback_paths(root,path)
    if not re.fullmatch(r"battleverse_[0-9]+",sink):raise ValueError("Invalid sink")
    def stop(*_):raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    idx=0;serial="";child=None;volume=None;began=0.;offset=0.;fails=0
    def terminate():
        nonlocal child
        if child is not None and child.poll() is None:
            child.terminate()
            try:child.wait(timeout=2)
            except subprocess.TimeoutExpired:child.kill();child.wait()
        child=None
    try:
        while True:
            try:
                c=json.loads(control.read_text())
                enabled=c["enabled"] is True;v=float(c["volume"])
                if not 0<=v<=1:raise ValueError("Invalid gain")
            except (OSError,ValueError,KeyError,TypeError):
                time.sleep(.25);continue
            if c.get("serial","")!=serial:
                serial=c["serial"];track=c.get("track")
                target=(idx+1)%len(items) if track=="next" else (idx-1)%len(items) if track=="previous" else next((i for i,x in enumerate(items) if x.endswith("/"+str(track)+".mp3")),idx)
                terminate();idx=target;offset=0.;fails=0
            if child is not None and child.poll() is not None:
                fails=fails+1 if child.returncode else 0
                child=None;idx=(idx+1)%len(items);offset=0.
                if fails>=len(items):time.sleep(2);fails=0
            if child is not None and (not enabled or v<=0 or v!=volume):
                # Keep approximately the same musical position across a gain change.
                offset+=max(0.,time.monotonic()-began)
                terminate()
            if enabled and v>0 and child is None:
                args=["ffmpeg","-hide_banner","-nostdin","-loglevel","warning","-re"]
                if offset>0:args+=["-ss",str(round(offset,3))]
                args+=["-i",str(root/"runtime"/items[idx]),"-vn","-sn","-dn","-af","volume="+str(v),"-c:a","pcm_s16le","-ar","44100","-ac","2","-f","pulse","-device",sink,"-name","BattleVerse-BGM","-stream_name","BackgroundMusic","BattleVerse-BGM"]
                child=subprocess.Popen(args,stdin=subprocess.DEVNULL);began=time.monotonic();volume=v
                print("Live BGM track %d/%d gain %.2f"%(idx+1,len(items),v),flush=True)
            time.sleep(.25)
    except KeyboardInterrupt:pass
    finally:terminate()

if __name__=="__main__":
    root=Path(__file__).resolve().parent
    if len(sys.argv)==3 and sys.argv[1]=="check":
        print(playback_paths(root,sys.argv[2])[0])
    elif len(sys.argv)==5 and sys.argv[1]=="play":
        control=os.environ.get("BV_LIVE_BGM_CONTROL")
        if control:play_live(root,sys.argv[2],sys.argv[4],Path(control))
        else:play(root,sys.argv[2],float(sys.argv[3]),sys.argv[4])
    else:raise SystemExit("bgm_playlist.py check MANIFEST | play MANIFEST VOLUME SINK")
