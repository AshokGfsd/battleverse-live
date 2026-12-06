#!/usr/bin/env python3
"""Prepare the voice bank only while the single-machine controller is idle."""
import argparse,base64,hashlib,itertools,json,os,secrets,shutil,subprocess,time,urllib.request,wave
from pathlib import Path
ROOT=Path(__file__).resolve().parent
RUN=ROOT/"runtime"
MODELS=RUN/"commentary-model"
CACHE=RUN/"commentary-cache"
MANIFEST=RUN/"commentary-bank.json"
VOICES=("af_bella","am_fenrir","am_michael","am_adam","af_heart","af_sarah")
MODES=("Thread Battle","Shield Break","Territory Conquest","Orbit Blade","Black Hole","Rope Swing","Bomb Pass","Energy Drain","Shrinking Arena")
def phrase_bank(settings):
    names=sorted({p["name"] for p in settings["roster"] if p.get("enabled",True)})
    out={}
    def add(event,parts,*lines):
        out[json.dumps([event,*parts],ensure_ascii=False,separators=(",",":"))]=list(lines)
    add("intro",[],"Here we go! A fresh battle, and everything to play for.","The arena is set. Let's see who comes out on top.")
    for mode in MODES:add("intro",[mode],f"Time for {mode}. Who takes this round?")
    add("go",[],"And we're off!","Let's go!")
    add("f4",[],"Down to four! This is getting interesting.","Only four fighters left!")
    add("sd",[],"It's the final two! Here we go!","Just two left. This could go either way!")
    add("sudden",[],"Sudden death! Every move matters now.")
    add("draw",[],"It's a draw! Neither fighter takes the round.")
    add("champdraw",[],"And the championship ends level. What a contest!")
    add("test",[],"What a battle! We're down to the final two!")
    generic={"elim":("Oh, another fighter is out!","And that's another elimination!"),"crit":("Careful! That's a dangerous position.",),"boost":("There's a speed boost!",),"win":("What a finish! We have a winner!",),"threadwin":("The round goes to the fighter with more threads!",),"streak":("Another win! What a run!",),"champ":("There's our champion! What a performance!",)}
    for e,lines in generic.items():add(e,[],*lines)
    for n in names:
        add("elim",[n],f"Oh, {n} is out!",f"And that is it for {n}!")
        add("crit",[n],f"{n} is in real danger here!")
        add("boost",[n],f"Here comes a speed boost for {n}!")
        add("win",[n],f"{n} takes the round! What a finish!",f"And {n} wins it!")
        add("threadwin",[n],f"{n} wins on thread count!")
        add("streak",[n],f"Another win for {n}! What a run!")
        add("champ",[n],f"{n} is our champion! What a performance!")
    for a,b in itertools.combinations(names,2):
        add("sd",[a,b],f"It's down to {a} and {b}! Who's taking this one?")
    c=settings.get("cfg",{}).get("cine",{})
    for i,line in enumerate([x.strip() for x in c.get("cmPromoTxt","").splitlines() if x.strip()][:12]):
        add("promo",[str(i)],line.replace("{channel}",c.get("cmChan") or "the channel")[:180])
    return out
def request(path,data=None):
    auth=base64.b64encode(("admin:"+(RUN/"cluster/admin.password").read_text().strip()).encode()).decode()
    req=urllib.request.Request("http://127.0.0.1:8090"+path,data=None if data is None else json.dumps(data).encode(),headers={"Authorization":"Basic "+auth,"Content-Type":"application/json","X-Cluster-Request":"1"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=6) as r:return json.load(r)
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--voice",choices=VOICES,default="af_bella")
    args=ap.parse_args()
    if os.geteuid()==0:raise SystemExit("Run as normal Instabox user")
    status=request("/api/status")
    if status.get("required_workers")!=1 or status.get("active") or status.get("desired") or status.get("updating") or status.get("benchmark_running"):raise SystemExit("Stop live and wait for idle managed service first")
    bid=secrets.token_hex(16)
    request("/api/control",{"action":"benchmark_begin","id":bid})
    try:
        settings=request("/api/config")["settings"]
        phrases=phrase_bank(settings)
        from kokoro_onnx import Kokoro
        import soundfile as sf
        engine=Kokoro(str(MODELS/"kokoro-v1.0.int8.onnx"),str(MODELS/"voices-v1.0.bin"))
        CACHE.mkdir(parents=True,exist_ok=True)
        ident=secrets.token_hex(8)
        folder=CACHE/ident;folder.mkdir()
        manifest={}
        try:
            i=0; total=sum(map(len,phrases.values()))
            for k,lines in phrases.items():
                manifest[k]=[]
                for line in lines:
                    i+=1; path=folder/(str(i)+".wav")
                    samples,rate=engine.create(line,voice=args.voice,speed=1.0,lang="en-us")
                    sf.write(str(path),samples,rate,subtype="PCM_16")
                    with wave.open(str(path)) as w:
                        duration=w.getnframes()/w.getframerate()
                        if not 0.1<duration<20:raise ValueError("Invalid speech duration")
                    manifest[k].append({"file":str(path.relative_to(RUN)),"text":line})
                    if i%10==0 or i==total:print(f"Prepared {i}/{total} clips",flush=True)
            tmp=MANIFEST.with_suffix(".tmp")
            tmp.write_text(json.dumps(manifest,ensure_ascii=False));tmp.replace(MANIFEST)
            meta=RUN/"commentary-meta.json";tmp_meta=meta.with_suffix(".tmp")
            tmp_meta.write_text(json.dumps({"voice":args.voice,"bank":ident}));tmp_meta.replace(meta)
        except BaseException:
            shutil.rmtree(folder,ignore_errors=True);raise
        print("Voice bank ready:",args.voice,"| clips:",i)
        print("Sample:",folder/"1.wav")
        print("Enable voice commentary in Audio Studio and save before next live.")
        # Only remove older banks while the controller holds the idle fence.
        for old in CACHE.iterdir():
            if old!=folder and old.is_dir() and len(old.name)==16 and all(ch in "0123456789abcdef" for ch in old.name):shutil.rmtree(old)
    finally:
        request("/api/control",{"action":"benchmark_end","id":bid})
if __name__=="__main__":main()
