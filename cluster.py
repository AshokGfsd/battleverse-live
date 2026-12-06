#!/usr/bin/env python3
"""Single-controller direct-stream cluster; fail closed on unconfirmed stop."""
import base64, hashlib, hmac, json, os, re, secrets, signal, socket, subprocess, sys, threading, time, urllib.request, urllib.error, shutil
import bgm_playlist as playlist
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

ROOT=Path(__file__).resolve().parent
RUN=ROOT/"runtime"/"cluster"
RUN.mkdir(parents=True,exist_ok=True)
PORT=8090
RELEASE=os.environ.get("BV_RELEASE_SHA","")
BOOT=os.environ.get("BV_WORKER_BOOT") or secrets.token_hex(12)
POLL=3
LEASE=18
STALE=12
MAX_BODY=16*1024*1024
PROFILES={"720p60":(1280,60,8000),"1080p60":(1920,60,17000),"1440p60":(2560,60,34000),"4k30":(3840,30,42000),"4k60":(3840,60,50000),"4k60-40":(3840,60,40000)}
NODE_RE=re.compile(r"^[a-zA-Z0-9_.-]{1,100}$")
KEY_RE=re.compile(r"^[A-Za-z0-9_-]{8,200}$")
def atomic_json(path,value):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value,ensure_ascii=False)); os.chmod(tmp,0o600); tmp.replace(path)
DEFAULT_CFG={"mode":"thread","count":8,"threads":15,"spread":48,"speed":240,"radius":32,"time":55,"minutes":10,"boost":1,"quality":3,"fx":True,"trails":True,"sound":True,"rotation":False,"auto":True,"bounce":True,"demo":False}
MODES=("thread","shield","territory","blade","gravity","rope","bomb","energy","shrink")
def defaults():
    return {"cfg":{**DEFAULT_CFG,"threadCount":True,"cine":cinema_config()},"roster":[{"id":i,"name":n,"color":c,"image":"","enabled":True,"radius":0,"speedScale":1} for i,(n,c) in enumerate(zip(("Osimhen","Ronaldo","Irankunda","Messi","Arif Aiman","Shomurodov","Güler","Ederson"),("#ff5278","#edf4ff","#38dfcb","#5998ff","#ffd467","#b68aff","#57e58a","#ff9d52")))]}
def sanitize(x):
    if not valid_settings(x): raise ValueError("Expected cfg and roster")
    cfg=DEFAULT_CFG.copy()
    for k in cfg:
        v=x["cfg"].get(k)
        if type(v) is type(cfg[k]): cfg[k]=v
    if cfg["mode"] not in MODES: raise ValueError("Unknown game mode")
    for k,lo,hi in (("count",2,8),("threads",3,30),("spread",10,100),("speed",100,500),("radius",17,45),("time",20,180),("minutes",1,60),("boost",.5,2)):
        v=x["cfg"].get(k,cfg[k])
        if type(v) not in (float,int) or not lo<=v<=hi: raise ValueError("Invalid "+k)
        cfg[k]=v if k=="boost" else int(v)
    cfg["threadCount"]=x["cfg"].get("threadCount") is not False
    cfg["cine"]=cinema_config(x["cfg"].get("cine"))
    rr=[]
    for i,q in enumerate(x["roster"]):
        if not isinstance(q,dict): raise ValueError("Invalid player")
        name=q.get("name","Player "+str(i+1)); color=q.get("color","#ffffff"); image=q.get("image","")
        if not isinstance(name,str) or not 1<=len(name)<=60 or not isinstance(color,str) or not re.fullmatch(r"#[0-9a-fA-F]{6}",color): raise ValueError("Invalid player name or color")
        if not isinstance(image,str) or len(image)>850000 or (image and not re.fullmatch(r"data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+",image)): raise ValueError("Invalid image")
        rad=q.get("radius",0); speed=q.get("speedScale",1)
        if type(rad) not in (int,float) or not 0<=rad<=45 or type(speed) not in (int,float) or not .5<=speed<=1.5: raise ValueError("Invalid player radius or speed")
        rr.append({"id":i,"name":name,"color":color,"image":image,"enabled":q.get("enabled") is not False,"radius":rad,"speedScale":speed})
    if sum(p["enabled"] for p in rr)<2: raise ValueError("Enable at least two players")
    for q in defaults()["roster"][len(rr):]: rr.append(dict(q,enabled=False))
    return {"cfg":cfg,"roster":rr}
def audio_config(x):
    if not isinstance(x,dict): raise ValueError("Expected audio configuration")
    backend=x.get("bgm_backend","separate")
    if backend not in ("browser","separate"): raise ValueError("Invalid BGM backend")
    out={"bgm_enabled":x.get("bgm_enabled") is True,"bgm_backend":backend}
    for k,v in (("bgm_volume",.22),("sfx_volume",.65)):
        a=x.get(k,v)
        if type(a) not in (int,float) or not 0<=a<=1: raise ValueError("Invalid volume")
        out[k]=a
    return out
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
from ai_director import Director, game_state
from cinematic_config import cinema_config
import commentary_preview

class Cluster:
    def __init__(self,required_workers=2):
        if required_workers not in (1,2): raise ValueError('Invalid worker count')
        self.required_workers=required_workers
        self.lock=threading.RLock()
        self.nodes={}
        self.want=False
        self.active=None
        self.run_id=None
        self.stopping=False
        self.target=None
        self.profile="1080p60"
        self.key=None
        self.auto=required_workers>1
        self.settings=sanitize(persisted_settings() or defaults())
        try: self.audio=audio_config(json.loads((RUN/"audio.json").read_text()))
        except (OSError,ValueError): self.audio=audio_config({})
        self.bgm=playlist.manifest(RUN)
        self.bgm_version=playlist.version(self.bgm)
        self.preview=False
        self.snapshot=None
        self.game_cmd=None
        self.last_game_command=None
        self.director=Director(); self.game_state=None; self.game_seen=0
        self.events=[]
        self.last_switch=0
        self.updating=False; self.benchmark_id=None; self.update_holds={}; self.performance_failover=False; self.recoveries=0
        self.epoch=secrets.token_hex(12)
        self.note("Controller ready. No automatic stream start.")
    def note(self,msg):
        self.events.append({"time":time.strftime("%H:%M:%S",time.gmtime()),"message":msg})
        self.events=self.events[-40:]
    def fresh(self,n,now): return now-n["seen"]<STALE
    def candidates(self,now,exclude=None):
        return sorted((k for k,n in self.nodes.items() if k!=exclude and self.fresh(n,now) and n["state"]=="idle" and n["good"]>=3 and n["ready"] and not n.get("bgm_syncing") and (not self.audio["bgm_enabled"] or n.get("bgm_version")==self.bgm_version) and (not RELEASE or n.get("revision")==RELEASE) and k not in self.update_holds), key=lambda k:(self.nodes[k]["steal"],self.nodes[k]["load"],k))
    def maintenance(self,m):
        with self.lock:
            k=m.get("node"); n=self.nodes.get(k)
            if not n or not self.fresh(n,time.monotonic()) or n.get("boot")!=m.get("boot"): raise ValueError("Worker not current")
            if m.get("cancel") is True:
                self.update_holds.pop(k,None); return {"granted":False}
            if self.active or self.want or self.stopping or self.updating or self.benchmark_id or any(v["state"]!="idle" for v in self.nodes.values()): return {"granted":False}
            rev=m.get("revision")
            if not isinstance(rev,str) or not re.fullmatch(r"[0-9a-f]{40}",rev): raise ValueError("Invalid revision")
            self.update_holds[k]={"boot":n["boot"],"revision":rev}; self.note("Idle update approved: "+k)
            return {"granted":True}
    def assign(self,k,now):
        self.active=k; self.run_id=secrets.token_hex(16); self.stopping=False; self.target=None; self.last_switch=now
        self.snapshot=None; self.game_cmd=None; self.last_game_command=None; self.game_state=None; self.game_seen=0; self.director.output=None; self.nodes[k]["bad"]=0; self.note("Assigned "+k+" / "+self.profile)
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
                    if self.want and (self.auto or self.target) and self.recoveries<2:
                        choices=self.candidates(now,old)
                        if choices:
                            self.recoveries+=1
                            self.assign(self.target if self.target in choices else choices[0],now)
                        else: self.want=False; self.key=None; self.note("No healthy standby; start manually when ready.")
                    else: self.want=False; self.key=None
                return
            if n["state"]=="idle" and n.get("stopped_id")==self.run_id:
                self.note("Primary exited: "+self.active)
                self.stopping=True
                self.tick(now)
                return
            if self.auto and self.performance_failover and self.want and self.recoveries<2 and now-self.last_switch>=300 and n["bad"]>=20:
                choices=self.candidates(now,self.active)
                if choices:
                    self.target=choices[0]; self.stopping=True
                    self.note("Sustained unhealthy stream; stopping "+self.active+" before switching to "+self.target)
    def poll(self,m):
        with self.lock:
            k=m.get("node")
            if not isinstance(k,str) or not NODE_RE.fullmatch(k): raise ValueError("Invalid node")
            if m.get("state") not in ("idle","starting","running","stopping","blocked"): raise ValueError("Invalid state")
            if self.required_workers==1 and self.nodes and k not in self.nodes: raise ValueError("Only one local worker is allowed")
            now=time.monotonic()
            old=self.nodes.get(k,{})
            stats=m.get("stats",{})
            if not isinstance(stats,dict): stats={}
            n={"seen":now,"state":m["state"],"stopped_id":m.get("stopped_id"),"running_id":m.get("running_id"),"steal":max(0,min(100,number(m.get("steal"),100))),"load":number(m.get("load"),99),"ready":m.get("ready") is True,"stats":{x:number(stats.get(x),None) for x in ("frames","fps","dup","drop","speed","interval_dup_pct","interval_drop_pct","interval_fps")},"good":old.get("good",0),"bad":old.get("bad",0),"error":str(m.get("error",""))[:160]}
            healthy=n["steal"]<=5 and n["ready"]
            n["good"]=min(10,n["good"]+1) if healthy else 0
            bad=n["steal"]>=20 or (n["state"]=="running" and ((n["stats"]["interval_dup_pct"] or 0)>5 or (n["stats"]["interval_drop_pct"] or 0)>5 or (n["stats"]["interval_fps"] is not None and n["stats"]["interval_fps"]<PROFILES[self.profile][1]*.90)))
            n["bad"]=min(20,n["bad"]+1) if bad else 0
            for field in ("cpu","ram","disk","net_mbps"): n[field]=number(m.get(field),None)
            n["audio_path"]=m.get("audio_path") if m.get("audio_path") in ("pulse","silent","ffmpeg-mix","pulse-mix","browser-mix","bgm-error") else None
            n["bgm_version"]=str(m.get("bgm_version",""))[:64]; n["bgm_syncing"]=m.get("bgm_syncing") is True; n["bgm_error"]=str(m.get("bgm_error",""))[:120]
            n["revision"]=str(m.get("revision",""))[:40]; n["boot"]=str(m.get("boot",""))[:40]
            hold=self.update_holds.get(k)
            if hold and n["boot"]!=hold["boot"] and n["revision"]==hold["revision"] and n["state"]=="idle": self.update_holds.pop(k,None)
            self.nodes[k]=n
            if k==self.active and m.get("running_id")==self.run_id:
                gs=game_state(m.get("game_state"))
                if gs: self.game_state=gs; self.game_seen=now
                snap=m.get("snapshot")
                if self.preview and isinstance(snap,str) and len(snap)<500000 and re.fullmatch(r"[A-Za-z0-9+/=]+",snap): self.snapshot=snap
                if self.game_cmd and m.get("command_ack")==self.game_cmd["id"]:
                    result=str(m.get("command_result","unknown"))[:100]
                    self.last_game_command={k:v for k,v in self.game_cmd.items() if k not in ("settings","audio")}; self.last_game_command["result"]=result
                    if self.game_cmd["command"] in ("apply_settings","apply_audio") and result=="applied":
                        try:
                            proposed=self.game_cmd["settings"]
                            if self.game_cmd["command"]=="apply_audio":
                                atomic_json(RUN/"audio.json",self.game_cmd["audio"]); self.audio=self.game_cmd["audio"]
                            atomic_json(RUN/"settings.json",proposed); self.settings=proposed
                        except OSError:self.note("Live command accepted; persistent save failed")
                    if self.game_cmd["command"]=="set_mode" and result=="applied":
                        self.settings["cfg"]["mode"]=self.game_cmd["mode"]
                        self.settings["cfg"]["rotation"]=False
                        try: atomic_json(RUN/"settings.json",self.settings)
                        except OSError: self.note("Game mode applied; persistent save failed")
                    self.note("Game command "+self.game_cmd["command"]+": "+result); self.game_cmd=None
            self.tick(now)
            if k==self.active and self.want and not self.stopping:
                reply={"action":"run","id":self.run_id,"lease":LEASE}
                if m.get("running_id")!=self.run_id:
                    reply.update(profile=self.profile,key=self.key,settings=self.settings,audio=self.audio,bgm_version=self.bgm_version)
                reply.update(preview=self.preview,game=self.game_cmd,ai_enabled=self.director.enabled,ai_output=self.director.payload(self.run_id))
                if self.director.enabled and now>=self.director.next_at: self.director.launch(self)
                return reply
            # Explicit stop also fences a worker left over from a controller restart.
            reply={"action":"stop","id":self.run_id if k==self.active else m.get("running_id")}
            if not (self.active or self.want or self.stopping or self.updating or self.update_holds or self.benchmark_id) and n["state"]=="idle" and not n["bgm_syncing"] and (not RELEASE or n["revision"]==RELEASE) and n["bgm_version"]!=self.bgm_version:
                reply["bgm_sync"]={"version":self.bgm_version,"tracks":self.bgm}
            return reply
    def command(self,m):
        with self.lock:
            now=time.monotonic(); self.tick(now)
            action=m.get("action")
            if action=="stop":
                self.want=False; self.target=None; self.preview=False; self.snapshot=None; self.game_cmd=None
                if self.active: self.stopping=True; self.note("Operator requested stop.")
                else: self.key=None
            elif action=="benchmark_begin":
                if self.active or self.want or self.stopping or self.updating or self.update_holds or self.benchmark_id or any(n["state"]!="idle" or not self.fresh(n,now) for n in self.nodes.values()): raise ValueError("Benchmark requires idle cluster; update or stream in progress")
                bid=m.get("id")
                if not isinstance(bid,str) or not re.fullmatch(r"[0-9a-f]{32}",bid): raise ValueError("Invalid benchmark ID")
                self.benchmark_id=bid; self.note("Local audio benchmark running; live starts disabled")
            elif action=="benchmark_end":
                if m.get("id")!=self.benchmark_id: raise ValueError("Benchmark ID mismatch")
                self.benchmark_id=None; self.note("Local audio benchmark finished")
            elif action=="maintenance_begin":
                if self.benchmark_id or self.active or self.want or self.stopping or any(n["state"]!="idle" for n in self.nodes.values()): raise ValueError("Update deferred until idle")
                self.updating=True; self.note("Idle controller update approved")
            elif action=="maintenance_cancel":
                self.updating=False
            elif action=="start":
                if self.updating or self.update_holds or self.benchmark_id: raise ValueError("Release update or local benchmark in progress")
                if RELEASE and any(n.get("revision")!=RELEASE for n in self.nodes.values()): raise ValueError("Worker must run the controller release; check managed service")
                if self.active or self.want: raise ValueError("Stop existing assignment first")
                if len(self.nodes)<self.required_workers or any(not self.fresh(n,now) or n["state"]!="idle" for n in self.nodes.values()): raise ValueError("Required worker(s) must be online and idle. Stop any external encoder before starting.")
                if self.audio["bgm_enabled"] and not self.bgm: raise ValueError("Upload a playlist before enabling BGM")
                if self.bgm and any(n.get("bgm_version")!=self.bgm_version or n.get("bgm_syncing") for n in self.nodes.values()): raise ValueError("BGM playlist syncing; wait until required workers are ready")
                p=m.get("profile"); key=m.get("key")
                if p not in PROFILES or not isinstance(key,str) or not KEY_RE.fullmatch(key): raise ValueError("Invalid profile or stream key")
                choices=self.candidates(now)
                if not choices: raise ValueError("No healthy idle worker (three low-steal samples required)")
                selected=m.get("node","auto")
                if selected!="auto" and selected not in choices: raise ValueError("Selected worker is not healthy")
                self.key=key; self.profile=p; self.auto=self.required_workers>1 and m.get("auto") is True; self.want=True; self.recoveries=0
                self.performance_failover=self.required_workers>1 and m.get("performance_failover") is True
                self.assign(choices[0] if selected=="auto" else selected,now)
            elif action=="switch":
                if self.required_workers==1: raise ValueError("Single-machine mode has no standby")
                if not self.active or self.stopping or not self.want: raise ValueError("No running assignment")
                choices=self.candidates(now,self.active)
                if not choices: raise ValueError("No healthy standby")
                self.target=choices[0]; self.recoveries=0; self.stopping=True
                self.note("Operator requested switch; waiting for old encoder stop.")
            elif action in ("ai_save","ai_enable"):
                self.director.change(m); self.note("AI director settings updated" if action=="ai_save" else "AI director "+("enabled" if self.director.enabled else "disabled"))
            elif action=="ai_test":
                if not self.director.launch(self,test=True): raise ValueError("AI request already running")
            elif action=="settings":
                x=sanitize(m.get("settings"))
                if self.active or self.want:
                    if self.required_workers!=1 or self.stopping or not self.active or self.nodes[self.active]["state"]!="running" or self.game_cmd: raise ValueError("Live worker unavailable or previous command pending")
                    when=m.get("when","next")
                    if when not in ("now","next"):raise ValueError("Invalid apply timing")
                    x["cfg"]["sound"]=self.settings["cfg"]["sound"]
                    for k in ("sfx","vol","cm","cmPlay","cmPromo","cmRate","cmVol","cmEvery","cmChan","cmPromoTxt","cmVoice","cmPitch"):
                        x["cfg"]["cine"][k]=self.settings["cfg"]["cine"][k]
                    self.game_cmd={"id":secrets.token_hex(8),"command":"apply_settings","settings":x,"when":when}
                    self.director.cfg["rotate"]=False;self.director.output=None;self.director.generation+=1
                    self.note("Game settings queued ("+when+")")
                else:
                    atomic_json(RUN/"settings.json",x); self.settings=x; self.note("Shared game settings updated.")
            elif action=="audio":
                x=audio_config(m.get("audio"))
                if x["bgm_enabled"] and not self.bgm: raise ValueError("Upload MP3 first")
                settings=sanitize(m.get("settings"))
                if self.active or self.want:
                    if self.required_workers!=1 or self.stopping or not self.active or self.nodes[self.active]["state"]!="running" or self.game_cmd:raise ValueError("Live worker unavailable or previous command pending")
                    if x["bgm_backend"]!=self.audio["bgm_backend"]:raise ValueError("Playback engine change requires idle stream")
                    # Audio save cannot overwrite unsaved game rules or roster.
                    saved=json.loads(json.dumps(self.settings))
                    saved["cfg"]["sound"]=settings["cfg"]["sound"]
                    for k in ("sfx","vol","cm","cmPlay","cmPromo","cmRate","cmVol","cmEvery"):
                        saved["cfg"]["cine"][k]=settings["cfg"]["cine"][k]
                    self.game_cmd={"id":secrets.token_hex(8),"command":"apply_audio","settings":saved,"audio":x}
                    self.note("Live audio update queued")
                else:
                    atomic_json(RUN/"audio.json",x); atomic_json(RUN/"settings.json",settings); self.audio=x; self.settings=settings
                    self.note("Shared audio settings saved.")
            elif action in ("bgm","bgm_chunk","bgm_abort","bgm_remove","bgm_reorder","bgm_clear"):
                if self.active or self.want or self.stopping or self.updating or self.update_holds or self.benchmark_id: raise ValueError("Playlist edits require idle cluster; no stream or benchmark")
                if action=="bgm":
                    if m.get("data") is not None:raise ValueError("Refresh Audio Studio to use the new chunked uploader")
                    m={"action":"bgm_clear"}
                try: updated=playlist.edit(RUN,self.bgm,m)
                except OSError:raise ValueError("Playlist storage operation failed") from None
                if updated!=self.bgm:
                    self.bgm=updated; self.bgm_version=playlist.version(updated)
                    self.note("Shared BGM playlist updated; worker sync pending.")
                if not self.bgm and m["action"] in ("bgm_clear","bgm_remove"):
                    self.audio["bgm_enabled"]=False; atomic_json(RUN/"audio.json",self.audio)
            elif action=="preview":
                if not self.active: raise ValueError("Start stream first")
                self.preview=m.get("enabled") is True
                if not self.preview: self.snapshot=None
            elif action=="game":
                if not self.active or self.stopping: raise ValueError("No active stream")
                if self.game_cmd: raise ValueError("Previous game command pending")
                command=m.get("command")
                if command not in ("pause","resume","next","restart_round","new_championship","set_mode","bgm_track","player_boost"): raise ValueError("Unknown game command")
                cmd={"id":secrets.token_hex(8),"command":command}
                if command=="bgm_track":
                    if self.required_workers!=1 or not self.bgm:raise ValueError("No local music playlist")
                    track=m.get("track")
                    if track not in ("next","previous") and not any(x["id"]==track for x in self.bgm):raise ValueError("Unknown music track")
                    cmd["track"]=track
                if command=="player_boost":
                    player=m.get("player")
                    if type(player) is not int or not 0<=player<8:raise ValueError("Invalid player")
                    cmd["player"]=player
                if command=="set_mode":
                    mode=m.get("mode"); when=m.get("when")
                    if mode not in MODES or when not in ("now","next"): raise ValueError("Invalid mode or timing")
                    cmd.update(mode=mode,when=when)
                    self.director.cfg["rotate"]=False
                    self.director.output=None; self.director.generation+=1
                self.game_cmd=cmd; self.note("Game command queued: "+command+((" "+cmd["mode"]+" ("+cmd["when"]+")") if command=="set_mode" else ""))
            else: raise ValueError("Unknown action")
            return self.status()
    def status(self):
        with self.lock:
            now=time.monotonic(); self.tick(now)
            deploy={}
            try: deploy=json.loads((RUN/"deploy-status.json").read_text())
            except (OSError,ValueError): pass
            return {"required_workers":self.required_workers,"bgm_version":self.bgm_version,"bgm_count":len(self.bgm),"bgm_ready":not self.bgm or (len(self.nodes)>=self.required_workers and all(self.fresh(n,now) and n.get("bgm_version")==self.bgm_version and not n.get("bgm_syncing") for n in self.nodes.values())),"release":RELEASE,"deployment":deploy,"updating":self.updating or bool(self.update_holds),"benchmark_running":bool(self.benchmark_id),"game_command_pending":({k:v for k,v in self.game_cmd.items() if k not in ("settings","audio")} if self.game_cmd else None),"last_game_command":self.last_game_command,"ai":self.director.public(),"game_state":self.game_state if self.active and not self.stopping and now-self.game_seen<12 else None,"active":self.active,"desired":self.want,"stopping":self.stopping,"profile":self.profile,"auto":self.auto,"settings_synced":self.settings is not None,"nodes":{k:{x:v for x,v in n.items() if x not in ("seen","stopped_id","running_id")} | {"online":self.fresh(n,now),"age":round(now-n["seen"],1)} for k,n in self.nodes.items()},"events":self.events[-15:]}
def controller(ip):
    cluster=Cluster(required_workers=1 if ip=='127.0.0.1' else 2)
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
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' blob:; frame-ancestors 'none'")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers(); self.wfile.write(body)
        def auth(self,expected):
            if equal(self.headers.get("Authorization"),expected): return True
            self.send_response(401)
            if expected==admin: self.send_header("WWW-Authenticate",'Basic realm="BattleVerse Cluster"')
            self.send_header("Content-Length","0"); self.end_headers(); return False
        def do_GET(self):
            if self.path.startswith("/api/bgm/"):
                if not self.auth(bearer):return
                ident=self.path[len("/api/bgm/"):]
                with cluster.lock:
                    item=next((x for x in cluster.bgm if x["id"]==ident),None)
                    if not item:self.reply(404,{"error":"Track not found"});return
                    try:f=playlist.track_path(RUN,ident).open("rb")
                    except OSError:self.reply(404,{"error":"Track unavailable"});return
                with f:
                    try:
                        self.connection.settimeout(15)
                        self.send_response(200);self.send_header("Content-Type","audio/mpeg");self.send_header("Content-Length",str(item["size"]));self.send_header("Cache-Control","no-store");self.end_headers()
                        shutil.copyfileobj(f,self.wfile,playlist.CHUNK)
                    except OSError:pass
                return
            if not self.auth(admin): return
            if self.path=="/": self.reply(200,(ROOT/("studio.html" if (ROOT/"studio.html").exists() else "cluster.html")).read_bytes(),"text/html; charset=utf-8")
            elif self.path=="/legacy": self.reply(200,(ROOT/"cluster.html").read_bytes(),"text/html; charset=utf-8")
            elif self.path=="/api/commentary/samples":
                self.reply(200,commentary_preview.catalog(ROOT/"runtime"))
            elif self.path.startswith("/api/commentary/audio/"):
                raw=commentary_preview.audio(ROOT/"runtime",self.path.rsplit("/",1)[-1])
                if raw is None:self.reply(404,{"error":"Commentary sample unavailable"})
                else:self.reply(200,raw,"audio/wav")
            elif self.path=="/api/config":
                with cluster.lock: self.reply(200,{"settings":cluster.settings,"audio":cluster.audio,"bgm_present":bool(cluster.bgm),"bgm_playlist":cluster.bgm,"bgm_version":cluster.bgm_version,"bgm_quota":playlist.QUOTA,"bgm_max_tracks":playlist.MAX_TRACKS})
            elif self.path.split("?",1)[0]=="/api/preview":
                with cluster.lock: snap=cluster.snapshot if cluster.preview and cluster.active and not cluster.stopping else None
                if snap: self.reply(200,base64.b64decode(snap),"image/jpeg")
                else: self.reply(404,{"error":"No snapshot available"})
            elif self.path=="/api/status": self.reply(200,cluster.status())
            else: self.reply(404,{"error":"Not found"})
        def do_POST(self):
            worker=self.path in ("/api/worker","/api/worker-update")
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
                self.reply(200,cluster.maintenance(m) if self.path=="/api/worker-update" else cluster.poll(m) if worker else cluster.command(m))
            except (ValueError,KeyError,TypeError,UnicodeError) as e: self.reply(400,{"error":str(e)[:180]})
    print("Cluster dashboard: http://"+ip+":"+str(PORT),flush=True)
    print("Username: admin",flush=True); print("Password: "+password,flush=True)
    print("Worker pairing code: "+ip+":"+token,flush=True)
    print("Private controller only. Do not publish this HTTP port.",flush=True)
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
        self.preview=False; self.last_snapshot=0; self.ai_enabled=False; self.ai_output_id=None; self.ai_state=None; self.ai_state_time=0
        self.command_ack=None; self.command_result=None
        self.prev_net=self.net_total(); self.net_time=time.monotonic()
        self.prev_busy=self.cpu_busy()
        self.bgm_version="" if (ROOT/"runtime/bgm-playlist.json").exists() else playlist.version([])
        self.bgm_syncing=False;self.bgm_error="";self.bgm_retry=0
        self.check_ready()
    def net_total(self):
        return sum(int(x.split(":")[1].split()[i]) for x in Path("/proc/net/dev").read_text().splitlines()[2:] if x.split(":")[0].strip()!="lo" for i in (0,8))
    def cpu_busy(self):
        a=list(map(int,Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
        return sum(a),sum(a[:3])+a[5]+a[6]
    def cdp(self,method,params):
        import websocket
        from urllib.parse import urlsplit
        with urllib.request.urlopen("http://127.0.0.1:9231/json/list",timeout=1) as r: pages=json.load(r)
        page=next(x for x in pages if x.get("type")=="page" and x.get("url","").endswith("/runtime/broadcast.html"))
        url=page["webSocketDebuggerUrl"]; parsed=urlsplit(url)
        if parsed.scheme!="ws" or parsed.hostname not in ("127.0.0.1","localhost") or parsed.port!=9231: raise ValueError("Invalid CDP target")
        ws=websocket.create_connection(url,timeout=1.5,suppress_origin=True,http_no_proxy=["localhost","127.0.0.1"])
        try:
            ws.send(json.dumps({"id":1,"method":method,"params":params}))
            while True:
                msg=json.loads(ws.recv())
                if msg.get("id")==1:
                    if msg.get("error") or msg.get("result",{}).get("exceptionDetails"): raise ValueError("CDP rejected")
                    return msg.get("result",{})
        finally: ws.close()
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
        self.p=None; self.id=None; self.oldstats={}; self.lease=0; self.preview=False; self.command_ack=None; self.ai_enabled=False; self.ai_output_id=None; self.ai_state=None; self.ai_state_time=0
        return True
    def sync_bgm(self,sync):
        if self.p or self.bgm_syncing or time.monotonic()<self.bgm_retry:return
        tracks=sync.get("tracks");rev=sync.get("version")
        if not isinstance(tracks,list) or playlist.version(tracks)!=rev:return
        self.bgm_syncing=True;self.bgm_error=""
        def work():
            try:
                playlist.sync_cache(ROOT,tracks,self.url.rsplit("/",2)[0],self.token)
                self.bgm_version=rev
            except (OSError,ValueError,KeyError,TypeError):
                self.bgm_error="Playlist sync failed; retrying while idle";self.bgm_retry=time.monotonic()+10
            finally:self.bgm_syncing=False
        threading.Thread(target=work,daemon=True,name="bgm-sync").start()
    def start(self,m):
        if self.bgm_syncing:raise ValueError("Playlist sync in progress")
        p=m.get("profile"); key=m.get("key")
        if not self.ready or p not in PROFILES or not isinstance(key,str) or not KEY_RE.fullmatch(key): raise ValueError("Invalid start or missing dependencies")
        h,fps,rate=PROFILES[p]
        self.profile=p
        if subprocess.run(["flock","-n",str(ROOT/"runtime/stream.lock"),"true"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:
            raise ValueError("Existing local stream holds lock")
        if self.log.exists(): self.log.unlink()
        (ROOT/"runtime/audio-path").unlink(missing_ok=True)
        env=os.environ.copy()
        for k in list(env):
            if k.startswith("BATTLEVERSE_BENCH_") or k in ("BATTLEVERSE_CDP_PORT","DISPLAY_NUMBER","YOUTUBE_STREAM_KEY","AUDIO_SOURCE","BATTLEVERSE_CLUSTER_SETTINGS"): env.pop(k,None)
        env.update(BATTLEVERSE_CLUSTER="1",YOUTUBE_STREAM_KEY=key,YOUTUBE_RTMPS_URL="rtmps://a.rtmps.youtube.com/live2",VIDEO_HEIGHT=str(h),VIDEO_FPS=str(fps),VIDEO_BITRATE=str(rate)+"k",VIDEO_PRESET="ultrafast",AUDIO_SOURCE="auto",CHROMIUM_BIN=self.browser)
        env["BATTLEVERSE_CDP_PORT"]="9231"
        initial_audio=audio_config(m.get("audio",{}))
        self.live_audio=initial_audio.copy()
        self.live_bgm_control=ROOT/"runtime/live-bgm-control.json"
        atomic_json(self.live_bgm_control,{"enabled":initial_audio["bgm_enabled"],"volume":initial_audio["bgm_volume"],"serial":"","track":""})
        env["BV_LIVE_BGM_CONTROL"]=str(self.live_bgm_control)
        atomic_json(RUN/"worker-audio.json",initial_audio)
        env["BATTLEVERSE_CLUSTER_AUDIO"]=str(RUN/"worker-audio.json")
        env.pop("BATTLEVERSE_CLUSTER_PLAYLIST",None)
        if initial_audio["bgm_enabled"] or (ROOT/"runtime/bgm-playlist.json").exists() and self.bgm_version!=playlist.version([]):
            if self.bgm_version!=m.get("bgm_version"):raise ValueError("Worker playlist is not synchronized")
            path=ROOT/"runtime/bgm-playlist.json"
            playlist.playback_paths(ROOT,path)
            env["BATTLEVERSE_CLUSTER_PLAYLIST"]=str(path)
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
            stats={}; state="blocked" if self.bgm_syncing else "idle"
            # Refuse to become candidate when an external local stream holds its lock.
            if subprocess.run(["flock","-n",str(ROOT/"runtime/stream.lock"),"true"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode: state="blocked"
        a=self.cpu_busy(); usage=100*(a[1]-self.prev_busy[1])/max(1,a[0]-self.prev_busy[0]); self.prev_busy=a
        memory={l.split(":")[0]:int(l.split()[1]) for l in Path("/proc/meminfo").read_text().splitlines() if l.startswith(("MemTotal:","MemAvailable:"))}
        ram=100*(1-memory["MemAvailable"]/memory["MemTotal"])
        import shutil
        disk=shutil.disk_usage(ROOT); net=self.net_total()
        mbps=max(0,net-self.prev_net)*8/1e6/max(.1,t-self.net_time); self.prev_net=net; self.net_time=t
        snapshot=None
        if self.p and state=="running" and t-self.ai_state_time>=6:
            self.ai_state_time=t
            try:
                v=self.cdp("Runtime.evaluate",{"expression":"window.bvAIState()","returnByValue":True})
                self.ai_state=game_state(v.get("result",{}).get("value"))
            except Exception: self.ai_state=None
        if self.p and self.preview and state=="running" and t-self.last_snapshot>=3:
            self.last_snapshot=t
            try:
                height=PROFILES[self.profile][0]
                result=self.cdp("Page.captureScreenshot",{"format":"jpeg","quality":45,"clip":{"x":0,"y":0,"width":height*9//16,"height":height,"scale":.25}})
                snapshot=result.get("data")
            except Exception: pass
        audio_path=None
        if self.p:
            try:
                audio_path=(ROOT/"runtime/audio-path").read_text().strip()
                if audio_path=="pulse-mix":
                    try:
                        pid=int((ROOT/"runtime/bgm-player.pid").read_text().strip())
                        stat=Path("/proc",str(pid),"stat").read_text().rsplit(")",1)[1].split()
                        if stat[0] in ("Z","X") or int(stat[2])!=self.p.pid: audio_path="bgm-error"
                    except (OSError,ValueError,IndexError): audio_path="bgm-error"
            except OSError: pass
        return {"bgm_version":self.bgm_version,"bgm_syncing":self.bgm_syncing,"bgm_error":self.bgm_error,"revision":RELEASE,"boot":BOOT,"audio_path":audio_path,"game_state":self.ai_state if self.p and t-self.ai_state_time<10 else None,"cpu":round(usage,1),"ram":round(ram,1),"disk":round(100*disk.used/disk.total,1),"net_mbps":round(mbps,2),"snapshot":snapshot,"command_ack":self.command_ack,"command_result":self.command_result,"node":self.node,"state":state,"stopped_id":self.stopped,"running_id":self.id,"steal":round(steal,2),"load":os.getloadavg()[0],"ready":self.ready,"stats":stats,"error":self.error}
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
                    if self.p and self.id==m.get("id"):
                        self.lease=time.monotonic()+min(LEASE,max(1,number(m.get("lease"),1)))
                        self.preview=m.get("preview") is True
                        self.ai_enabled=m.get("ai_enabled") is True
                        out=m.get("ai_output") if self.ai_enabled else None
                        aid=out.get("id") if isinstance(out,dict) else None
                        if aid!=self.ai_output_id:
                            try:
                                self.cdp("Runtime.evaluate",{"expression":"window.bvAIApply("+json.dumps(out,ensure_ascii=True)+")","returnByValue":True})
                                self.ai_output_id=aid
                            except Exception: pass
                        game=m.get("game")
                        if game and game.get("id")!=self.command_ack:
                            commands={"pause":"paused=true;syncPause()","resume":"paused=false;syncPause()","next":"$('next').click()","restart_round":"$('restart').click()","new_championship":"newChamp()"}
                            try:
                                if game["command"]=="set_mode":
                                    expr="window.bvSetGame("+json.dumps(game["mode"])+","+json.dumps(game["when"])+")"
                                elif game["command"]=="apply_settings":
                                    expr="window.bvApplySettings("+json.dumps(game["settings"],ensure_ascii=True)+","+json.dumps(game["when"])+")"
                                elif game["command"]=="apply_audio":
                                    a=game["audio"];cfg=game["settings"]["cfg"]
                                    expr="window.bvApplyAudio("+json.dumps(a)+","+json.dumps(cfg["cine"])+","+json.dumps(cfg["sound"])+")"
                                elif game["command"]=="bgm_track":
                                    expr="window.bvSelectTrack("+json.dumps(game["track"])+")" if self.live_audio["bgm_backend"]=="browser" else "true"
                                elif game["command"]=="player_boost":
                                    expr="Boolean(boost("+str(game["player"])+"))"
                                else: expr=commands[game["command"]]
                                result=self.cdp("Runtime.evaluate",{"expression":expr,"returnByValue":True})
                                if game["command"] in ("set_mode","apply_settings","apply_audio","bgm_track","player_boost") and result.get("result",{}).get("value") is not True:raise ValueError("Browser rejected command")
                                if game["command"] in ("apply_audio","bgm_track"):
                                    control=json.loads(self.live_bgm_control.read_text())
                                    if game["command"]=="apply_audio":
                                        self.live_audio=game["audio"].copy()
                                        control.update(enabled=self.live_audio["bgm_enabled"],volume=self.live_audio["bgm_volume"])
                                    elif self.live_audio["bgm_backend"]=="separate":
                                        control.update(serial=game["id"],track=game["track"])
                                    atomic_json(self.live_bgm_control,control)
                                self.command_result="applied"
                            except Exception: self.command_result="failed; browser not ready"
                            self.command_ack=game["id"]
                else:
                    self.stop(m.get("id"))
                    if isinstance(m.get("bgm_sync"),dict):self.sync_bgm(m["bgm_sync"])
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
