#!/usr/bin/env python3
"""Generate cinematic broadcast with the original user HTML kept byte-for-byte."""
import json,os,sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from cinematic_config import cinema_config
source=(root/"public/index.html").read_text(encoding="utf-8")
settings=Path(os.environ.get("BATTLEVERSE_CLUSTER_SETTINGS",str(root/"config/settings.json")))
data=json.loads(settings.read_text()) if settings.exists() else None
if data is not None and (not isinstance(data,dict) or not isinstance(data.get("cfg"),dict) or not isinstance(data.get("roster"),list)):
    raise SystemExit("Invalid game settings")
height=int(os.environ.get("VIDEO_HEIGHT","1920"))
if height not in (1280,1920,2560,3840):raise SystemExit("Unsupported height")
audio=dict(bgm_enabled=False,bgm_volume=.22,sfx_volume=.65)
try:audio.update(json.loads(Path(os.environ.get("BATTLEVERSE_CLUSTER_AUDIO",str(root/"config/audio.json"))).read_text()))
except FileNotFoundError:pass
external=os.environ.get("BATTLEVERSE_EXTERNAL_BGM")=="1"
bgm_tracks=[os.environ.get("BATTLEVERSE_CLUSTER_BGM","bgm.mp3")]
if os.environ.get("BATTLEVERSE_CLUSTER_PLAYLIST") and (audio.get("bgm_enabled") or os.environ.get("BV_LIVE_BGM_CONTROL")):
    from bgm_playlist import playback_paths
    bgm_tracks=playback_paths(root,os.environ["BATTLEVERSE_CLUSTER_PLAYLIST"])
bench=os.environ.get("BATTLEVERSE_BENCH_AUDIO","")
cine=cinema_config(data["cfg"].get("cine") if data else None)
if bench:
    audio.update(bgm_enabled=False,sfx_volume=.65 if bench=="on" else 0)
    cine["cm"]=0
def patch(old,new):
    global source
    if source.count(old)!=1:raise SystemExit("Cinematic source incompatible: "+old[:100])
    source=source.replace(old,new,1)
for old,new in json.loads("[[\"[\\\"radius\\\", 17, 36]\",\"[\\\"radius\\\", 17, 45]\"],[\"enabled: q.enabled !== false,\",\"enabled: q.enabled !== false,\\n            radius: clamp(Number(q.radius)||0,0,45), speedScale: clamp(Number(q.speedScale)||1,.5,1.5),\"],[\"(cfg.radius + 8) / Math.sin(Math.PI / n)\",\"(Math.max(cfg.radius,...ids.map(p=>p.radius||0))+8) / Math.sin(Math.PI / n)\"],[\"vx: Math.cos(dir) * cfg.speed,\",\"vx: Math.cos(dir) * cfg.speed * (q.speedScale||1),\"],[\"vy: Math.sin(dir) * cfg.speed,\",\"vy: Math.sin(dir) * cfg.speed * (q.speedScale||1),\"],[\"r: cfg.radius,\",\"r: q.radius||cfg.radius, baseRadius:q.radius||cfg.radius,\"],[\"let target = cfg.speed * cfg.boost *\",\"let target = cfg.speed * (p.speedScale||1) * cfg.boost *\"],[\"cfg.radius * Math.sqrt(Math.max(1, p.hp) / 100)\",\"p.baseRadius * Math.sqrt(Math.max(1, p.hp) / 100)\"],[\"              46,\\n            );\\n            target *=\",\"              55,\\n            );\\n            target *=\"],[\"        if (cfg.rotation) nextGame();\\n        else start();\",\"        if(BV_MANUAL_MODE){cfg.mode=BV_MANUAL_MODE;BV_MANUAL_MODE=null;BV_AI_MODE=null;start();}\\n        else if(BV_AI_MODE){cfg.mode=BV_AI_MODE;BV_AI_MODE=null;start();}\\n        else if (cfg.rotation) nextGame();\\n        else start();\"],[\"      function newChamp() {\\n        wins.fill(0);\",\"      function newChamp() {\\n        if(BV_MANUAL_MODE){cfg.mode=BV_MANUAL_MODE;BV_MANUAL_MODE=null;BV_AI_MODE=null;}\\n        wins.fill(0);\"],[\"o.g*c.vol*B\",\"o.g*c.vol*B*BV_AUDIO.sfx_volume\"],[\"if(!eng()||act>48){sfxSkipped++;return;}\",\"if(BV_AUDIO.sfx_volume<=0||!eng()||act>48){sfxSkipped++;return;}\"],[\"p.vx = Math.cos(a + Math.PI * 0.55) * cfg.speed;\",\"p.vx = Math.cos(a + Math.PI * 0.55) * cfg.speed * (p.speedScale||1);\"],[\"p.vy = Math.sin(a + Math.PI * 0.55) * cfg.speed;\",\"p.vy = Math.sin(a + Math.PI * 0.55) * cfg.speed * (p.speedScale||1);\"]]"):
    patch(old,new)
# 1080p broadcast clarity; original standalone game remains unchanged.
for old,new in json.loads("[[\"function threadDraw(p){const n=p.threads.length,cut=Math.floor(n*.55),inR=R-1.4,ar=p.r+5,dens=clamp(1.15-n/110,.45,1);ctx.save();ctx.beginPath();ctx.arc(CX,CY,R-.6,0,TAU);ctx.clip();ctx.lineCap='butt';const pass=(f,t,al,w)=>{ctx.beginPath();for(let i=f;i<t;i++){const q=p.threads[i],ex=CX+(q.x-CX)*inR/R,ey=CY+(q.y-CY)*inR/R,dx=ex-p.x,dy=ey-p.y,d=Math.hypot(dx,dy);if(d<ar+2)continue;ctx.moveTo(p.x+dx/d*ar,p.y+dy/d*ar);ctx.lineTo(ex,ey);}ctx.strokeStyle=p.color+a2h(al*dens);ctx.lineWidth=w;ctx.stroke();};pass(0,cut,.2,.8);pass(cut,n,.55,.9);ctx.restore();}\",\"// Broadcast clarity: one batched path per player, no per-thread blur or glow.\\nconst bvInkCache=new Map();\\nfunction bvInk(color){\\n if(bvInkCache.has(color))return bvInkCache.get(color);\\n const rgb=[1,3,5].map(i=>parseInt(color.slice(i,i+2),16));\\n const l=.2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2];\\n const mix=l<145?Math.min(.65,(145-l)/(255-l)):0;\\n const ink='#'+rgb.map(v=>Math.round(v+(255-v)*mix).toString(16).padStart(2,'0')).join('');\\n bvInkCache.set(color,ink);return ink;\\n}\\nfunction threadDraw(p){\\n const n=p.threads.length,inR=R-1.5,ar=p.r+1.5;\\n if(!n)return;\\n ctx.save();ctx.beginPath();ctx.arc(CX,CY,R-.6,0,TAU);ctx.clip();\\n ctx.lineCap='butt';ctx.globalAlpha=1;ctx.beginPath();\\n for(const q of p.threads){\\n  const ex=CX+(q.x-CX)*inR/R,ey=CY+(q.y-CY)*inR/R,dx=ex-p.x,dy=ey-p.y,d=Math.hypot(dx,dy);\\n  if(d<=ar)continue;\\n  ctx.moveTo(p.x+dx/d*ar,p.y+dy/d*ar);ctx.lineTo(ex,ey);\\n }\\n ctx.strokeStyle=bvInk(p.color);ctx.lineWidth=1.65;ctx.stroke();ctx.restore();\\n}\\nfunction bvThreadCount(p){\\n const w=36,h=18,off=p.r+12;\\n let x=p.x,y=p.y+off;\\n if(Math.hypot(x-CX,y-CY)+Math.hypot(w/2,h/2)>R-2)y=p.y-off;\\n if(Math.hypot(x-CX,y-CY)+Math.hypot(w/2,h/2)>R-2){\\n  const dx=CX-p.x,dy=CY-p.y,d=Math.hypot(dx,dy)||1;\\n  x=p.x+dx/d*off;y=p.y+dy/d*off;\\n }\\n rect(x-w/2,y-h/2,w,h,'#080d16ed',5,'#344252');\\n txt(p.threads.length,x,y,13,bvInk(p.color),'center',900);\\n}\"],[\"        if (mode.id === \\\"thread\\\")\\n          txt(\\n            p.threads.length,\\n            p.x,\\n            p.y + p.r + 11,\\n            11,\\n            p.color,\\n            \\\"center\\\",\\n            800,\\n          );\",\"        if (mode.id === \\\"thread\\\") bvThreadCount(p);\"],[\"        avatar(p, p.x, p.y, p.r);\",\"        avatar(p, p.x, p.y, p.r, bvInk(p.color));\"],[\"g.strokeStyle = mode.c + \\\"13\\\";\",\"g.strokeStyle = mode.c + \\\"0b\\\";\"],[\"g.strokeStyle = \\\"#a8dac02b\\\";\",\"g.strokeStyle = \\\"#a8dac018\\\";\"],[\"const T=s.sd?.55:s.f4?.32:0;\",\"const T=s.sd?.15:s.f4?.10:0;\"],[\"al=hex(.3*c.glow*(.5+.5*pu))\",\"al=hex(.08*c.glow*(.5+.5*pu))\"],[\"for(const p of[a,b])if(p.alive)softGlow(p.x,p.y,p.r*(2.1+pu*.3),p.color);\",\"for(const p of[a,b])if(p.alive)softGlow(p.x,p.y,p.r*1.55,p.color);\"],[\"{const x0=CX-140,y0=CY+214,na=a.threads.length\",\"{const x0=CX-140,y0=925,na=a.threads.length\"],[\"rect(x0,y0,280,54,'#0b111bd8',12,'#ffffff22');\",\"rect(x0,y0,280,54,'#0b111b',8,'#425266');\"],[\"10,a.color,'left',900);txt(fit(b.name.toUpperCase(),100,10),x0+266,y0+44,10,b.color,'right',900);\",\"10,bvInk(a.color),'left',900);txt(fit(b.name.toUpperCase(),100,10),x0+266,y0+44,10,bvInk(b.color),'right',900);\"],[\" const b=s.q[0];if(b){const al=clamp(Math.min(b.a/.2,(b.d-b.a)/.3),0,1),e=E(Math.min(1,b.a/.25));ctx.save();ctx.globalAlpha=al;ctx.translate(CX,CY-262-(1-e)*16);rect(-170,-24,340,48,'#0b111be6',12,b.c+'aa');if(b.p){avatar(b.p,-140,0,17,b.c);txt(b.t,-112,-8,16,b.c,'left',900);txt(fit(b.sub,230,10),-112,11,10,'#c3ceda','left');}else{txt(b.t,0,-6,18,b.c,'center',900);if(b.sub)txt(fit(b.sub,320,10),0,13,10,'#c3ceda','center');}ctx.restore();}}\",\" const b=s.q[0];if(b){\\n  const al=clamp(Math.min(b.a/.15,(b.d-b.a)/.2),0,1);\\n  // HUD strip sits above the arena rather than covering moving players.\\n  ctx.save();ctx.globalAlpha=al;\\n  rect(130,245,460,25,'#0b111bf2',6,bvInk(b.c));\\n  txt(fit(b.t,180,12),220,257.5,12,bvInk(b.c),'center',900);\\n  txt(fit(b.sub||'',260,10),450,257.5,10,'#e4edf6','center',750);\\n  ctx.restore();\\n }}\"],[\"tz=1.06;tx=CX+((s.sd.a.x+s.sd.b.x)/2-CX)*.4;ty=CY+((s.sd.a.y+s.sd.b.y)/2-CY)*.4;\",\"tz=1;tx=CX;ty=CY;\"],[\"const sh=c.shake&&!paused?s.shake*c.shk:0;\",\"const sh=c.shake&&!paused&&phase!=='running'?s.shake*c.shk:0;\"],[\"p.alive ? p.color : \\\"#fa7987\\\",\",\"p.alive ? bvInk(p.color) : \\\"#fa7987\\\",\"]]"):
    patch(old,new)
# Experimental static layer cache; measured 26.28 vs 27.18 FPS on Instabox.
# Keep the original renderer by default until a gain and visual equivalence are verified.
render_cache=os.environ.get("BV_RENDER_CACHE","0")=="1"
if render_cache:
    for old,new in json.loads("[[\"      const cv = $(\\\"arena\\\"),\\n        ctx = cv.getContext(\\\"2d\\\", { alpha: false }),\\n        imgCache = new Map();\",\"      const cv = $(\\\"arena\\\"),imgCache = new Map();\\n      let ctx = cv.getContext(\\\"2d\\\", { alpha: false });\"],[\"      function fit(s, max, size) {\\n        ctx.font = `800 ${size}px system-ui`;\\n        s = String(s);\\n        if (ctx.measureText(s).width <= max) return s;\\n        while (s.length > 1 && ctx.measureText(s + \\\"…\\\").width > max)\\n          s = s.slice(0, -1);\\n        return s + \\\"…\\\";\\n      }\\n\",\"      // Bounded cache of exact fitted strings, not rasterized text.\\n      const bvFitCache=new Map();\\n      function fit(s,max,size){\\n        ctx.font=`800 ${size}px system-ui`;\\n        s=String(s);\\n        const key=JSON.stringify([s,max,size,ctx.font]);\\n        if(bvFitCache.has(key))return bvFitCache.get(key);\\n        let result=s;\\n        if(ctx.measureText(result).width>max){\\n          while(result.length>1&&ctx.measureText(result+\\\"…\\\").width>max)result=result.slice(0,-1);\\n          result+=\\\"…\\\";\\n        }\\n        if(bvFitCache.size>=512)bvFitCache.clear();\\n        bvFitCache.set(key,result);\\n        return result;\\n      }\\n      if(document.fonts)document.fonts.addEventListener(\\\"loadingdone\\\",()=>{bvFitCache.clear();bvInvalidateHud();});\\n\"],[\"      function header() {\",\"      // Native pixel HUD bands. Original drawing routines are retained.\\n      // The arena and every animated overlay are still drawn every render.\\n      const bvHud={top:{key:null,canvas:null},bottom:{key:null,canvas:null}};\\n      const bvImageIds=new WeakMap();\\n      let bvNextImageId=1,bvHudHits=0,bvHudMisses=0;\\n      function bvInvalidateHud(){bvHud.top.key=null;bvHud.bottom.key=null;}\\n      function bvImageKey(p){\\n        const im=getImg(p);\\n        if(!im)return [0,false,0,0];\\n        if(!bvImageIds.has(im))bvImageIds.set(im,bvNextImageId++);\\n        return [bvImageIds.get(im),im.complete,im.naturalWidth,im.naturalHeight];\\n      }\\n      function bvPersonKey(p){return [p.id,p.name,p.color,bvImageKey(p)];}\\n      function bvTopKey(){\\n        return JSON.stringify([bgKey,cv.width,cv.height,battle,timefmt(champ),timefmt(cfg.time-elapsed),\\n          players.map(p=>[bvPersonKey(p),p.alive,voteCharge[p.id]]),\\n          roster.map(p=>[bvPersonKey(p),wins[p.id]])]);\\n      }\\n      function bvBottomKey(){\\n        const n=notices[0];\\n        return JSON.stringify([bgKey,cv.width,cv.height,phase,Math.ceil(bomb),\\n          mode.id===\\\"territory\\\"?players.reduce((s,p)=>s+p.area,0):0,validCells,\\n          n?[n.text,n.why,n.c]:null,\\n          players.map(p=>[bvPersonKey(p),p.alive,p.alive?metric(p):\\\"ELIMINATED\\\",wins[p.id],votes[p.id]]),\\n          roster.map(p=>[p.id,p.name,titles[p.id]])]);\\n      }\\n      function bvBand(kind,key,y0,y1,draw){\\n        const state=bvHud[kind],w=cv.width,h=y1-y0,q=cfg.quality;\\n        if(state.key!==key||!state.canvas||state.canvas.width!==w||state.canvas.height!==h){\\n          const layer=state.canvas||document.createElement(\\\"canvas\\\");\\n          if(layer.width!==w)layer.width=w;\\n          if(layer.height!==h)layer.height=h;\\n          const g=layer.getContext(\\\"2d\\\",{alpha:false});\\n          g.setTransform(1,0,0,1,0,0);\\n          g.globalAlpha=1;g.globalCompositeOperation=\\\"source-over\\\";\\n          g.drawImage(bgCanvas,0,y0,w,h,0,0,w,h);\\n          g.setTransform(q,0,0,q,0,-y0);\\n          g.imageSmoothingEnabled=true;g.imageSmoothingQuality=\\\"high\\\";\\n          const main=ctx;\\n          try{ctx=g;draw();}finally{ctx=main;}\\n          state.canvas=layer;state.key=key;bvHudMisses++;\\n        }else bvHudHits++;\\n        // Copy at identical native pixel dimensions; never downscale/upscale.\\n        ctx.save();ctx.setTransform(1,0,0,1,0,0);ctx.globalAlpha=1;\\n        ctx.drawImage(state.canvas,0,y0);ctx.restore();\\n      }\\n      function bvHeader(){\\n        bvBand(\\\"top\\\",bvTopKey(),0,Math.round(250*cfg.quality),header);\\n      }\\n      function bvFooter(){\\n        bvBand(\\\"bottom\\\",bvBottomKey(),Math.round(920*cfg.quality),cv.height,footer);\\n      }\\n      function header() {\"],[\"      function rim() {\\n        circle(CX, CY, R + 7, null, mode.c + \\\"24\\\", 1);\\n        circle(CX, CY, R, null, \\\"#a4b6c8\\\", 1.4);\\n        circle(CX, CY, R - 4, null, mode.c + \\\"44\\\", 0.8);\\n        for (let i = 0; i < 60; i++) {\\n          let a = (i * TAU) / 60;\\n          line(\\n            CX + (R + 4) * Math.cos(a),\\n            CY + (R + 4) * Math.sin(a),\\n            CX + (R + 7 + (i % 5 === 0 ? 4 : 0)) * Math.cos(a),\\n            CY + (R + 7 + (i % 5 === 0 ? 4 : 0)) * Math.sin(a),\\n            i % 5 === 0 ? mode.c + \\\"a0\\\" : \\\"#64718460\\\",\\n            1,\\n          );\\n        }\\n        if (cfg.fx)\\n          for (let i = 0; i < 3; i++)\\n            arc(\\n              CX,\\n              CY,\\n              R + 2,\\n              clock * 0.21 + (i * TAU) / 3,\\n              clock * 0.21 + (i * TAU) / 3 + 0.25,\\n              mode.c,\\n              2.3,\\n            );\\n      }\\n\",\"      function bvStaticRim() {\\n        circle(CX, CY, R + 7, null, mode.c + \\\"24\\\", 1);\\n        circle(CX, CY, R, null, \\\"#a4b6c8\\\", 1.4);\\n        circle(CX, CY, R - 4, null, mode.c + \\\"44\\\", 0.8);\\n        for (let i = 0; i < 60; i++) {\\n          let a = (i * TAU) / 60;\\n          line(\\n            CX + (R + 4) * Math.cos(a),\\n            CY + (R + 4) * Math.sin(a),\\n            CX + (R + 7 + (i % 5 === 0 ? 4 : 0)) * Math.cos(a),\\n            CY + (R + 7 + (i % 5 === 0 ? 4 : 0)) * Math.sin(a),\\n            i % 5 === 0 ? mode.c + \\\"a0\\\" : \\\"#64718460\\\",\\n            1,\\n          );\\n        }\\n      }\\n      function rim() {\\n        if (cfg.fx)\\n          for (let i = 0; i < 3; i++)\\n            arc(\\n              CX,\\n              CY,\\n              R + 2,\\n              clock * 0.21 + (i * TAU) / 3,\\n              clock * 0.21 + (i * TAU) / 3 + 0.25,\\n              mode.c,\\n              2.3,\\n            );\\n      }\\n\"],[\"          g.restore();\\n        }\\n        ctx.drawImage(bgCanvas, 0, 0, W, H);\",\"          g.restore();\\n          // Cache the unchanged border/ticks with the static background.\\n          const main=ctx;\\n          try{ctx=g;bvStaticRim();}finally{ctx=main;}\\n          bvInvalidateHud();\\n        }\\n        // The header/footer provide opaque native-pixel background bands.\\n        const y0=Math.round(250*cfg.quality),y1=Math.round(920*cfg.quality);\\n        ctx.save();ctx.setTransform(1,0,0,1,0,0);\\n        ctx.drawImage(bgCanvas,0,y0,cv.width,y1-y0,0,y0,cv.width,y1-y0);\\n        ctx.restore();\"],[\"        background();\\n        header();\\n        rim();\",\"        background();\\n        bvHeader();\\n        rim();\"],[\"        ctx.restore();\\n        footer();\",\"        ctx.restore();\\n        bvFooter();\"]]"):
        patch(old,new)
def js(x):return json.dumps(x,ensure_ascii=True).replace("<","\\u003c")
# Replace speech synthesis only in the generated stream; standalone game stays intact.
bank={}
if cine.get("cm") and not bench:
    try:
        bank=json.loads((root/"runtime/commentary-bank.json").read_text())
        if not isinstance(bank,dict):bank={}
    except (OSError,ValueError):pass
voice=(root/"scripts/commentary.js").read_text()
voice=voice.replace("__BV_VOICE_BANK__",js(bank))
begin=source.index("/* ---------- voice commentary (browser speech synthesis) ---------- */")
end=source.index("const ban=",begin)
source=source[:begin]+voice+"\n"+source[end:]

bridge="\nlet BV_AUDIO=__AUDIO__, BV_MANUAL_MODE=null,BV_AI_MODE=null,BV_AI_TEXT='',BV_AI_UNTIL=0;\nconst BV_IMPORTED=__SETTINGS__, BV_CINE=__CINE__;\nif(BV_IMPORTED){cfg=validate(BV_IMPORTED.cfg);roster=validRoster(BV_IMPORTED.roster);}\nelse{cfg.sound=true;cfg.radius=32;}\ncfg.cine=BV_CINE;cfg.quality=__QUALITY__;cfg.auto=true;cfg.demo=false;\n__BENCH__\nchamp=cfg.minutes*60;\ndocument.body.classList.add('stream');$('exit').style.display='none';\nconst bvStyle=document.createElement('style');\nbvStyle.textContent='html,body{margin:0;overflow:hidden;background:#000}.stream .screen{width:100vw;height:100vh;aspect-ratio:auto}.stream .stage{height:100vh;gap:0}';\ndocument.head.append(bvStyle);\nconst BV_TRACKS=__BGM_TRACKS__;\nconst bvMusic=new Audio();bvMusic.loop=BV_TRACKS.length===1;bvMusic.preload='auto';\nlet bvTrack=0,bvTrackChanges=0,bvTrackGeneration=0,bvTrackFailures=0;\nlet bvMusicVersion='',bvMusicError='',bvRenderCount=0,bvMusicAttempts=0,bvMusicWanted=false;\nfunction bvPlayMusic(){\n if(!bvMusicWanted)return;\n const generation=bvTrackGeneration;\n bvMusic.play().then(()=>{if(generation===bvTrackGeneration){bvMusicError='';bvMusicAttempts=0;}}).catch(e=>{if(generation!==bvTrackGeneration||!bvMusicWanted)return;bvMusicError=String(e.name||'Playback failed');if(++bvMusicAttempts<4)setTimeout(()=>{if(generation===bvTrackGeneration)bvPlayMusic();},1000*bvMusicAttempts);});\n}\nfunction bvLoadTrack(i){\n bvTrack=i;bvTrackGeneration++;bvMusicAttempts=0;\n bvMusic.src=new URL(BV_TRACKS[bvTrack],location.href).href;bvPlayMusic();\n}\nfunction bvNextTrack(){bvTrackChanges++;bvLoadTrack((bvTrack+1)%BV_TRACKS.length);}\nbvMusic.addEventListener('playing',()=>{bvTrackFailures=0;});\nbvMusic.addEventListener('ended',()=>{if(bvMusicWanted&&BV_TRACKS.length>1)bvNextTrack();});\nbvMusic.addEventListener('error',()=>{\n bvMusicError='Media error '+(bvMusic.error?.code||'unknown');\n const generation=bvTrackGeneration;\n if(bvMusicWanted&&BV_TRACKS.length>1&&++bvTrackFailures<BV_TRACKS.length)setTimeout(()=>{if(bvMusicWanted&&generation===bvTrackGeneration)bvNextTrack();},500);\n});\nwindow.bvMediaState=()=>({frames:bvRenderCount,clock:performance.now(),render_cache:typeof bvHudHits!=='undefined'?{hits:bvHudHits,misses:bvHudMisses}:null,bgm:{track_index:bvTrack+1,track_count:BV_TRACKS.length,track_changes:bvTrackChanges,wanted:bvMusicWanted,paused:bvMusic.paused,time:bvMusic.currentTime,duration:Number.isFinite(bvMusic.duration)?bvMusic.duration:null,ready:bvMusic.readyState,error:bvMusicError,volume:bvMusic.volume},audio:audio?.state||'uninitialized'});\nfunction bvSetAudio(a,version=''){\n BV_AUDIO={...BV_AUDIO,...a};\n bvMusic.volume=Math.max(0,Math.min(1,Number(BV_AUDIO.bgm_volume)||0));\n bvMusicWanted=!!BV_AUDIO.bgm_enabled&&!__EXTERNAL__;\n if(bvMusicWanted){\n   if(!bvMusic.src||(version&&bvMusicVersion!==version)){bvMusicVersion=version;bvTrackFailures=0;bvLoadTrack(0);}\n   else{bvMusicAttempts=0;bvPlayMusic();}\n }else bvMusic.pause();\n if(cfg.sound){try{audio||=new(window.AudioContext||window.webkitAudioContext)();audio.resume().catch(e=>console.warn('BattleVerse audio:',e.name));}catch(e){console.warn('BattleVerse audio:',e.name);}}\n}\nwindow.bvAIState=()=>({phase,mode:mode.id,battle,winner:winner===null?'':roster[winner]?.name||'',reason,next_mode:BV_MANUAL_MODE,players:players.map(p=>({name:p.name,alive:p.alive,wins:wins[p.id]}))});\nwindow.bvSetGame=(id,when)=>{\n if(!MODES.some(m=>m.id===id)||!['now','next'].includes(when))return false;\n BV_AI_MODE=null;BV_AI_TEXT='';cfg.rotation=false;\n if(when==='next'){BV_MANUAL_MODE=id;return true;}\n BV_MANUAL_MODE=null;cfg.mode=id;start();return true;\n};\nwindow.bvAIApply=x=>{\n if(!x){BV_AI_TEXT='';BV_AI_MODE=null;return false;}\n if(typeof x.commentary!=='string'||x.battle!==battle)return false;\n BV_AI_TEXT=x.commentary.slice(0,140);BV_AI_UNTIL=performance.now()+20000;\n BV_AI_MODE=typeof x.next_mode==='string'&&MODES.some(m=>m.id===x.next_mode)?x.next_mode:null;\n return true;\n};\n"
values={"__AUDIO__":js(audio),"__SETTINGS__":js(data),"__CINE__":js(cine),"__QUALITY__":str(height/1280),"__EXTERNAL__":js(external),"__BGM_TRACKS__":js(bgm_tracks),"__BENCH__":("cfg.sound="+("true" if bench=="on" else "false")+";") if bench else ""}
# One substitution pass: user-provided text cannot become a template placeholder.
import re
bridge=re.sub("|".join(map(re.escape,values)),lambda m:values[m.group(0)],bridge)
# The broadcast bridge is evaluated before the first game frame.
bridge+="\n"+(root/"scripts/live-controls.js").read_text()+"\n"
# Render no faster than the encoder FPS; physics keeps its own fixed timestep.
fps=int(os.environ.get("VIDEO_FPS","60"))
if fps not in (30,60):raise SystemExit("Unsupported video fps")
patch("        update(dt);\n        render();\n        frameCount++;","        update(dt);\n        if (t - (window.BV_LASTR || 0) >= 1000 / %d - 2) { window.BV_LASTR = t; render(); }\n        frameCount++;"%fps)
marker="      setupGames();\n      syncControls();\n      resize();\n      start();\n      requestAnimationFrame(loop);"
patch(marker,bridge+"\n"+marker)
patch("})();\n\n</script></body>","})();\n"+"\nconst bvCinematicRender=render;\nrender=function(){\n bvCinematicRender();bvRenderCount++;\n if(BV_AI_TEXT&&performance.now()<BV_AI_UNTIL){\n  ctx.save();ctx.setTransform(cfg.quality,0,0,cfg.quality,0,0);\n  rect(22,126,676,38,'#101722eb',8);txt(fit(BV_AI_TEXT,642,15),360,145,15,'#e9f4ed','center',700);ctx.restore();\n }\n};\nbvSetAudio(BV_AUDIO);\n"+"\n</script></body>")
# Opt-in timing instrumentation for idle-only benchmark. No changes to draw arguments.
if os.environ.get("BV_RENDER_PROFILE")=="1":
    profile_js="""
const bvProfile={frames:0,skipped:0,phase:{},timings:{},intervals:[],lastFrame:0};
function bvTimed(name,fn){
 return function(...args){
  const began=performance.now();
  try{return fn.apply(this,args);}
  finally{
   const ms=performance.now()-began;
   const t=bvProfile.timings[name]||(bvProfile.timings[name]={calls:0,total:0,max:0});
   t.calls++;t.total+=ms;t.max=Math.max(t.max,ms);
  }
 };
}
background=bvTimed('background',background);
header=bvTimed('header',header);
rim=bvTimed('rim',rim);
modeUnder=bvTimed('modeUnder',modeUnder);
modeLinks=bvTimed('modeLinks',modeLinks);
playerDraw=bvTimed('playerDraw',playerDraw);
avatar=bvTimed('avatar',avatar);
softGlow=bvTimed('softGlow',softGlow);
glowCircle=bvTimed('glowCircle',glowCircle);
drawEffects=bvTimed('drawEffects',drawEffects);
footer=bvTimed('footer',footer);
winnerScreen=bvTimed('winnerScreen',winnerScreen);
update=bvTimed('update',update);
const bvTimedFrame=bvTimed('render_total',render);
render=function(){
 const now=performance.now();
 if(bvProfile.lastFrame){
  const dt=now-bvProfile.lastFrame;
  if(bvProfile.intervals.length>=4096)bvProfile.intervals.shift();
  bvProfile.intervals.push(dt);
 }
 bvProfile.lastFrame=now;bvProfile.frames++;
 bvProfile.phase[phase]=(bvProfile.phase[phase]||0)+1;
 return bvTimedFrame();
};
const bvOldMediaState=window.bvMediaState;
window.bvMediaState=()=>({...bvOldMediaState(),profile:{
 frames:bvProfile.frames,phase:{...bvProfile.phase},
 timings:Object.fromEntries(Object.entries(bvProfile.timings).map(([k,v])=>[k,{calls:v.calls,total_ms:+v.total.toFixed(2),max_ms:+v.max.toFixed(2),ms_per_frame:+(v.total/Math.max(1,bvProfile.frames)).toFixed(3)}])),
 interval_p50_ms:bvProfile.intervals.length?bvProfile.intervals.slice().sort((a,b)=>a-b)[Math.floor(bvProfile.intervals.length*.5)]:null,
 interval_p95_ms:bvProfile.intervals.length?bvProfile.intervals.slice().sort((a,b)=>a-b)[Math.floor(bvProfile.intervals.length*.95)]:null
}});
"""
    # Append after the cinematic wrapper and audio initialization, before RAF runs.
    patch("bvSetAudio(BV_AUDIO);\n\n</script></body>","bvSetAudio(BV_AUDIO);\n"+profile_js+"\n</script></body>")
out=root/"runtime/broadcast.html";out.parent.mkdir(exist_ok=True)
out.write_text(source,encoding="utf-8")
print(out)
