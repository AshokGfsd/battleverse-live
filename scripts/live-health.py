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
            ws.send(json.dumps({"id":1,"method":"Runtime.evaluate","params":{"expression":"({...window.bvMediaState(),sfx:window.bvSfxState?.()||null,commentary:window.bvCommentaryState?.()||null})","returnByValue":True}}))
            while True:
                x=json.loads(ws.recv())
                if x.get("id")==1:
                    v=x["result"]["result"]["value"]
                    return {"frames":int(v["frames"]),"clock":float(v["clock"]),"audio":v.get("audio"),"bgm":{k:v.get("bgm",{}).get(k) for k in ("track_index","track_count","wanted","paused","time","ready","volume")},"sfx":v.get("sfx"),"commentary":v.get("commentary")}
        finally:ws.close()
    except Exception:return None
def tcp_rate(s,key):
    m=re.search(r"\b"+key+r"\s+([\d.]+)([KMG]?)bps\b",s)
    if not m:return None
    return float(m[1])*{"":1,"K":1e3,"M":1e6,"G":1e9}[m[2]]/1e6
def tcp_value(s,key):
    m=re.search(r"\b"+key+r":(\d+)",s)
    return int(m[1]) if m else None
def parse_tcp(raw):
    """Keep addresses only in local memory for per-socket deltas; never emit them."""
    rows={};current=None
    for line in raw.splitlines():
        fields=line.split()
        if fields and fields[0] in ("ESTAB","CLOSE-WAIT","SYN-SENT","FIN-WAIT-1","FIN-WAIT-2","TIME-WAIT","LAST-ACK","CLOSING","LISTEN","CLOSED","UNCONN"):
            current=None
            if len(fields)>=5 and '"ffmpeg"' in line and fields[0]=="ESTAB":
                try:
                    current=(fields[3],fields[4])
                    rows[current]={"queue":int(fields[2]),"info":""}
                except ValueError:current=None
        elif current is not None:
            rows[current]["info"]+=" "+line
    return rows
def network(old,dt):
    try:
        raw=subprocess.check_output(["ss","-tinpH"],text=True,timeout=2,stderr=subprocess.DEVNULL)
        rows=parse_tcp(raw);out=[]
        for key,row in rows.items():
            info=row["info"];prev=old.get(key,{}).get("info","")
            d={"send_queue_kib":round(row["queue"]/1024),"delivery_mbps":tcp_rate(info,"delivery_rate"),"pacing_mbps":tcp_rate(info,"pacing_rate")}
            rtt=re.search(r"\brtt:([\d.]+)/",info)
            d["rtt_ms"]=float(rtt[1]) if rtt else None
            for field in ("bytes_acked","bytes_sent","bytes_retrans","busy","rwnd_limited","sndbuf_limited"):
                x,y=tcp_value(info,field),tcp_value(prev,field)
                d[field+"_delta"]=x-y if x is not None and y is not None and x>=y else None
            ack=d.pop("bytes_acked_delta");sent=d.pop("bytes_sent_delta")
            d["acked_mbps"]=round(ack*8/dt/1e6,2) if ack is not None else None
            d["sent_mbps"]=round(sent*8/dt/1e6,2) if sent is not None else None
            busy=d.pop("busy_delta")
            for field in ("rwnd_limited","sndbuf_limited"):
                x=d.pop(field+"_delta")
                d[field+"_pct"]=round(100*x/busy,1) if x is not None and busy else None
            out.append(d)
        return {"ffmpeg_tcp_connections":len(rows),"send_queue_kib":round(sum(r["queue"] for r in rows.values())/1024),"sockets":out},rows
    except (OSError,ValueError,subprocess.SubprocessError):return {},{}
def thread_ticks():
    """Read task CPU counters without command lines or arbitrary thread labels."""
    out={}
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():continue
        try:
            name=(p/"comm").read_text().strip()
            group="chrome" if name.startswith(("chrome","chromium")) else name
            if group not in ("chrome","ffmpeg","Xvfb","pulseaudio"):continue
            for task in (p/"task").iterdir():
                try:
                    fields=(task/"stat").read_text().rsplit(")",1)[1].split()
                    out[(p.name,task.name,fields[19])]=(group,int(fields[11])+int(fields[12]))
                except (OSError,ValueError,IndexError):pass
        except OSError:pass
    return out
def thread_usage(old,new,dt):
    groups={}
    for key,(group,ticks) in new.items():
        prev=old.get(key)
        if prev is None or ticks<prev[1]:continue
        pct=100*(ticks-prev[1])/os.sysconf("SC_CLK_TCK")/dt
        v=groups.setdefault(group,{"total_core_pct":0,"hottest_thread_pct":0,"threads_over_80_pct":0})
        v["total_core_pct"]+=pct
        v["hottest_thread_pct"]=max(v["hottest_thread_pct"],pct)
        v["threads_over_80_pct"]+=int(pct>=80)
    return {k:{a:round(b,1) for a,b in v.items()} for k,v in groups.items()}
def main():
    seconds=int(sys.argv[1]) if len(sys.argv)>1 else 120
    if not 10<=seconds<=1800:raise SystemExit("Duration must be 10–1800 seconds")
    print("LIVE HEALTH (read-only; no stream restart)",flush=True)
    a=cpu();v=counters();old=encoder();b=browser();_,tcp=network({},1);threads=thread_ticks();t=time.monotonic();end=t+seconds
    while time.monotonic()<end:
        time.sleep(min(5,max(0,end-time.monotonic())))
        now=time.monotonic();new=cpu();nv=counters();e=encoder();nb=browser()
        d=max(1,new[0]-a[0]);dt=max(.1,now-t)
        fps=round((e["frames"]-old["frames"])/dt,1) if "frames" in e and "frames" in old and e["frames"]>=old["frames"] else None
        bf=round((nb["frames"]-b["frames"])*1000/(nb["clock"]-b["clock"]),1) if nb and b and nb["clock"]>b["clock"] and nb["frames"]>=b["frames"] else None
        net,tcp=network(tcp,dt);nt=thread_ticks();usage=thread_usage(threads,nt,dt);threads=nt
        if e.get("log_age_s",999)>10 or not net.get("ffmpeg_tcp_connections"):fps=None
        print(json.dumps({"time":time.strftime("%H:%M:%S"),"cpu_busy_pct":round(100*(new[2]-a[2])/d,1),"steal_pct":round(100*(new[1]-a[1])/d,1),"memory_mib":mem(),"vm_delta":{k:nv[k]-v.get(k,nv[k]) for k in nv},"rss_mib":proc(),"encoder_interval_fps":fps,"browser_fps":bf,"browser_audio":{k:nb.get(k) for k in ("audio","bgm","sfx","commentary")} if nb else None,"encoder":e,"network":net,"thread_cpu":usage},separators=(",",":")),flush=True)
        a,v,old,b,t=new,nv,e,nb,now
if __name__=="__main__":main()
