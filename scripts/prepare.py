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
bench=os.environ.get("BATTLEVERSE_BENCH_AUDIO","")
cine=cinema_config(data["cfg"].get("cine") if data else None)
if bench:
    audio.update(bgm_enabled=False,sfx_volume=.65 if bench=="on" else 0)
    cine["cm"]=0
def patch(old,new):
    global source
    if source.count(old)!=1:raise SystemExit("Cinematic source incompatible: "+old[:100])
    source=source.replace(old,new,1)
for old,new in json.loads("[[\"[\\\"radius\\\", 17, 36]\",\"[\\\"radius\\\", 17, 45]\"],[\"enabled: q.enabled !== false,\",\"enabled: q.enabled !== false,\\n            radius: clamp(Number(q.radius)||0,0,45), speedScale: clamp(Number(q.speedScale)||1,.5,1.5),\"],[\"(cfg.radius + 8) / Math.sin(Math.PI / n)\",\"(Math.max(cfg.radius,...ids.map(p=>p.radius||0))+8) / Math.sin(Math.PI / n)\"],[\"vx: Math.cos(dir) * cfg.speed,\",\"vx: Math.cos(dir) * cfg.speed * (q.speedScale||1),\"],[\"vy: Math.sin(dir) * cfg.speed,\",\"vy: Math.sin(dir) * cfg.speed * (q.speedScale||1),\"],[\"r: cfg.radius,\",\"r: q.radius||cfg.radius, baseRadius:q.radius||cfg.radius,\"],[\"let target = cfg.speed * cfg.boost *\",\"let target = cfg.speed * (p.speedScale||1) * cfg.boost *\"],[\"cfg.radius * Math.sqrt(Math.max(1, p.hp) / 100)\",\"p.baseRadius * Math.sqrt(Math.max(1, p.hp) / 100)\"],[\"              46,\\n            );\\n            target *=\",\"              55,\\n            );\\n            target *=\"],[\"        if (cfg.rotation) nextGame();\\n        else start();\",\"        if(BV_MANUAL_MODE){cfg.mode=BV_MANUAL_MODE;BV_MANUAL_MODE=null;BV_AI_MODE=null;start();}\\n        else if(BV_AI_MODE){cfg.mode=BV_AI_MODE;BV_AI_MODE=null;start();}\\n        else if (cfg.rotation) nextGame();\\n        else start();\"],[\"      function newChamp() {\\n        wins.fill(0);\",\"      function newChamp() {\\n        if(BV_MANUAL_MODE){cfg.mode=BV_MANUAL_MODE;BV_MANUAL_MODE=null;BV_AI_MODE=null;}\\n        wins.fill(0);\"],[\"o.g*c.vol*B\",\"o.g*c.vol*B*BV_AUDIO.sfx_volume\"],[\"if(!eng()||act>48)return;\",\"if(BV_AUDIO.sfx_volume<=0||!eng()||act>48)return;\"],[\"p.vx = Math.cos(a + Math.PI * 0.55) * cfg.speed;\",\"p.vx = Math.cos(a + Math.PI * 0.55) * cfg.speed * (p.speedScale||1);\"],[\"p.vy = Math.sin(a + Math.PI * 0.55) * cfg.speed;\",\"p.vy = Math.sin(a + Math.PI * 0.55) * cfg.speed * (p.speedScale||1);\"]]"):
    patch(old,new)
def js(x):return json.dumps(x,ensure_ascii=True).replace("<","\\u003c")
bridge="\nlet BV_AUDIO=__AUDIO__, BV_MANUAL_MODE=null,BV_AI_MODE=null,BV_AI_TEXT='',BV_AI_UNTIL=0;\nconst BV_IMPORTED=__SETTINGS__, BV_CINE=__CINE__;\nif(BV_IMPORTED){cfg=validate(BV_IMPORTED.cfg);roster=validRoster(BV_IMPORTED.roster);}\nelse{cfg.sound=true;cfg.radius=32;}\ncfg.cine=BV_CINE;cfg.quality=__QUALITY__;cfg.auto=true;cfg.demo=false;\n__BENCH__\nchamp=cfg.minutes*60;\ndocument.body.classList.add('stream');$('exit').style.display='none';\nconst bvStyle=document.createElement('style');\nbvStyle.textContent='html,body{margin:0;overflow:hidden;background:#000}.stream .screen{width:100vw;height:100vh;aspect-ratio:auto}.stream .stage{height:100vh;gap:0}';\ndocument.head.append(bvStyle);\nconst bvMusic=new Audio();bvMusic.loop=true;bvMusic.preload='auto';\nlet bvMusicVersion='';\nfunction bvSetAudio(a,version=''){\n BV_AUDIO={...BV_AUDIO,...a};\n bvMusic.volume=Math.max(0,Math.min(1,Number(BV_AUDIO.bgm_volume)||0));\n if(BV_AUDIO.bgm_enabled&&!__EXTERNAL__){\n   if(!bvMusic.src||(version&&bvMusicVersion!==version)){bvMusicVersion=version;bvMusic.src=__BGM__+'?v='+encodeURIComponent(version||Date.now());}\n   bvMusic.play().catch(e=>console.warn('BattleVerse BGM:',e.name));\n }else bvMusic.pause();\n if(cfg.sound){try{audio||=new(window.AudioContext||window.webkitAudioContext)();audio.resume().catch(e=>console.warn('BattleVerse audio:',e.name));}catch(e){console.warn('BattleVerse audio:',e.name);}}\n}\nwindow.bvAIState=()=>({phase,mode:mode.id,battle,winner:winner===null?'':roster[winner]?.name||'',reason,next_mode:BV_MANUAL_MODE,players:players.map(p=>({name:p.name,alive:p.alive,wins:wins[p.id]}))});\nwindow.bvSetGame=(id,when)=>{\n if(!MODES.some(m=>m.id===id)||!['now','next'].includes(when))return false;\n BV_AI_MODE=null;BV_AI_TEXT='';cfg.rotation=false;\n if(when==='next'){BV_MANUAL_MODE=id;return true;}\n BV_MANUAL_MODE=null;cfg.mode=id;start();return true;\n};\nwindow.bvAIApply=x=>{\n if(!x){BV_AI_TEXT='';BV_AI_MODE=null;return false;}\n if(typeof x.commentary!=='string'||x.battle!==battle)return false;\n BV_AI_TEXT=x.commentary.slice(0,140);BV_AI_UNTIL=performance.now()+20000;\n BV_AI_MODE=typeof x.next_mode==='string'&&MODES.some(m=>m.id===x.next_mode)?x.next_mode:null;\n return true;\n};\n"
values={"__AUDIO__":js(audio),"__SETTINGS__":js(data),"__CINE__":js(cine),"__QUALITY__":str(height/1280),"__EXTERNAL__":js(external),"__BGM__":js(os.environ.get("BATTLEVERSE_CLUSTER_BGM","bgm.mp3")),"__BENCH__":("cfg.sound="+("true" if bench=="on" else "false")+";") if bench else ""}
# One substitution pass: user-provided text cannot become a template placeholder.
import re
bridge=re.sub("|".join(map(re.escape,values)),lambda m:values[m.group(0)],bridge)
marker="      setupGames();\n      syncControls();\n      resize();\n      start();\n      requestAnimationFrame(loop);"
patch(marker,bridge+"\n"+marker)
patch("})();\n\n</script></body>","})();\n"+"\nconst bvCinematicRender=render;\nrender=function(){\n bvCinematicRender();\n if(BV_AI_TEXT&&performance.now()<BV_AI_UNTIL){\n  ctx.save();ctx.setTransform(cfg.quality,0,0,cfg.quality,0,0);\n  rect(22,126,676,38,'#101722eb',8);txt(fit(BV_AI_TEXT,642,15),360,145,15,'#e9f4ed','center',700);ctx.restore();\n }\n};\nbvSetAudio(BV_AUDIO);\n"+"\n</script></body>")
out=root/"runtime/broadcast.html";out.parent.mkdir(exist_ok=True)
out.write_text(source,encoding="utf-8")
print(out)
