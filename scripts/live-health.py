#!/usr/bin/env python3
"""Read-only live sampler. Does not print command lines, URLs, credentials, or raw logs."""
import json,os,re,shutil,subprocess,sys,time,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
LOG=ROOT/"runtime/encoder.log"
def cpu():
    a=list(map(int,Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    return sum(a),a[7],sum(a[:3])+a[5]+a[6]
def mem():
    return {l.split(":")[0]:int(l.split()[1])//1024 for l in Path("/proc/meminfo").read_text().splitlines() if l.startswith(("MemAvailable:","SwapTotal:","SwapFree:"))}
def counters():
    return {k:int(v) for k,v in (l.split() for l in Path("/proc/vmstat").read_text().splitlines()) if k in ("pswpin","pswpout","oom_kill")}
def proc():
    out={}
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():continue
        try:
            n=(p/"comm").read_text().strip()
            group="chrome" if n.startswith(("chrome","chromium")) else n
            if group not in ("chrome","ffmpeg","Xvfb","pulseaudio"):continue
            rss=next(int(l.split()[1]) for l in (p/"status").read_text().splitlines() if l.startswith("VmRSS:"))
            out[group]=out.get(group,0)+rss
        except (OSError,StopIteration,ValueError):pass
    return {k:round(v/1024) for k,v in out.items()}
def encoder():
    try:
        with LOG.open("rb") as f:f.seek(max(0,LOG.stat().st_size-65536));s=f.read().decode(errors="replace")
        lines=[x for x in s.splitlines() if re.search(r"frame=\s*\d+",x)]
        line=lines[-1] if lines else ""
        out={}
        for k,pat in {"frames":r"frame=\s*(\d+)","fps":r"fps=\s*([\d.]+)","speed":r"speed=\s*([\d.]+)x","dup":r"dup=\s*(\d+)","drop":r"drop=\s*(\d+)"}.items():
            m=re.search(pat,line)
            if m:out[k]=float(m.group(1))
        out["log_age_s"]=round(time.time()-LOG.stat().st_mtime,1)
        out["queue_warnings_recent"]=s.count("Thread message queue blocking")
        return out
    except OSError:return {}
def browser():
    try:
        import websocket
        op=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with op.open("http://127.0.0.1:9231/json/list",timeout=1) as f:pages=json.load(f)
        page=next(x for x in pages if x.get("type")=="page" and x.get("url","").endswith("/runtime/broadcast.html"))
        url=page["webSocketDebuggerUrl"]
        if not url.startswith("ws://127.0.0.1:9231/"):return None
        ws=websocket.create_connection(url,timeout=1.5,suppress_origin=True,http_no_proxy=["127.0.0.1","localhost"])
        try:
            ws.send(json.dumps({"id":1,"method":"Runtime.evaluate","params":{"expression":"window.bvMediaState()","returnByValue":True}}))
            while True:
                x=json.loads(ws.recv())
                if x.get("id")==1:
                    v=x["result"]["result"]["value"]
                    return {"frames":int(v["frames"]),"clock":float(v["clock"])}
        finally:ws.close()
    except Exception:return None
def network():
    try:
        # Report only aggregate queue metrics from FFmpeg-owned TCP sockets.
        s=subprocess.check_output(["ss","-tinpH"],text=True,timeout=2,stderr=subprocess.DEVNULL)
        rows=[]
        for line in s.splitlines():
            if '"ffmpeg"' in line:
                f=line.split()
                if len(f)>=3 and f[0] in ("ESTAB","CLOSE-WAIT","SYN-SENT"):
                    rows.append(int(f[2]))
        return {"ffmpeg_tcp_connections":len(rows),"send_queue_kib":round(sum(rows)/1024)}
    except (OSError,ValueError,subprocess.SubprocessError):return {}
def main():
    seconds=int(sys.argv[1]) if len(sys.argv)>1 else 120
    if not 10<=seconds<=1800:raise SystemExit("Duration must be 10–1800 seconds")
    print("LIVE HEALTH (read-only; no stream restart)",flush=True)
    a=cpu();v=counters();old=encoder();b=browser();t=time.monotonic();end=t+seconds
    while time.monotonic()<end:
        time.sleep(min(5,max(0,end-time.monotonic())))
        now=time.monotonic();new=cpu();nv=counters();e=encoder();nb=browser()
        d=max(1,new[0]-a[0]);dt=max(.1,now-t)
        fps=round((e["frames"]-old["frames"])/dt,1) if "frames" in e and "frames" in old and e["frames"]>=old["frames"] else None
        bf=round((nb["frames"]-b["frames"])*1000/(nb["clock"]-b["clock"]),1) if nb and b and nb["clock"]>b["clock"] and nb["frames"]>=b["frames"] else None
        print(json.dumps({"time":time.strftime("%H:%M:%S"),"cpu_busy_pct":round(100*(new[2]-a[2])/d,1),"steal_pct":round(100*(new[1]-a[1])/d,1),"memory_mib":mem(),"vm_delta":{k:nv[k]-v.get(k,nv[k]) for k in nv},"rss_mib":proc(),"encoder_interval_fps":fps,"browser_fps":bf,"encoder":e,"network":network()},separators=(",",":")),flush=True)
        a,v,old,b,t=new,nv,e,nb,now
if __name__=="__main__":main()
