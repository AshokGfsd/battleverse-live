#!/usr/bin/env python3
"""Generate broadcast-only enhancements; original public/index.html remains unchanged."""
import base64
import json
import os
from pathlib import Path

root = Path(__file__).resolve().parents[1]
source = (root / 'public/index.html').read_text(encoding='utf-8')
settings = root / 'config/settings.json'
encoded = ''
if settings.exists():
    data = json.loads(settings.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not isinstance(data.get('cfg'), dict) or not isinstance(data.get('roster'), list):
        raise SystemExit('Invalid BattleVerse exported settings JSON')
    encoded = base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()
height = int(os.environ.get('VIDEO_HEIGHT', '1920'))
if height not in (1280,1920,2560): raise SystemExit('Unsupported video height')
audio_settings = dict(bgm_enabled=False,bgm_volume=.22,sfx_volume=.65)
try:
    audio_settings.update(json.loads((root/'config/audio.json').read_text()))
except FileNotFoundError:
    pass

def patch(old, new):
    global source
    if source.count(old) != 1:
        raise SystemExit('Original game changed: incompatible broadcast patch: '+old[:70])
    source=source.replace(old,new,1)

patch("['radius',17,36]","['radius',17,45]")
patch("enabled:q.enabled!==false","enabled:q.enabled!==false,radius:clamp(Number(q.radius)||0,0,45),speedScale:clamp(Number(q.speedScale)||1,.5,1.5)")
patch("(cfg.radius+8)/Math.sin(Math.PI/n)","(Math.max(cfg.radius,...ids.map(p=>p.radius||0))+8)/Math.sin(Math.PI/n)")
patch("Math.cos(dir)*cfg.speed,vy:Math.sin(dir)*cfg.speed,r:cfg.radius","Math.cos(dir)*cfg.speed*(q.speedScale||1),vy:Math.sin(dir)*cfg.speed*(q.speedScale||1),r:q.radius||cfg.radius,baseRadius:q.radius||cfg.radius")
patch("let target=cfg.speed*cfg.boost*","let target=cfg.speed*(p.speedScale||1)*cfg.boost*")
patch("cfg.radius*Math.sqrt(Math.max(1,p.hp)/100),13,46","p.baseRadius*Math.sqrt(Math.max(1,p.hp)/100),13,55")
patch("g.gain.setValueAtTime(.04,audio.currentTime)","g.gain.setValueAtTime(Math.max(.0001,.04*BV_AUDIO.sfx_volume),audio.currentTime)")
patch("if(!cfg.sound||!audio||audio.state!=='running')return;","if(!cfg.sound||!audio||audio.state!=='running'||BV_AUDIO.sfx_volume<=0)return;")
# Add a vector trophy, animated halo and gold confetti to the existing champion card.
patch("txt(phase==='champion'?'GRAND CHAMPION'","if(phase==='champion'&&cfg.fx){let t=phaseTime,fade=Math.min(1,t*2);ctx.save();ctx.globalAlpha=fade;for(let j=0;j<3;j++){let a=clock*.75+j*TAU/3;arc(CX,CY-18,112+j*9,a,a+1.3,'#ffdb87',2.5-j*.5);}ctx.translate(CX,CY-132);ctx.scale(1+Math.sin(clock*3)*.06,1+Math.sin(clock*3)*.06);ctx.fillStyle='#ffdb87';ctx.beginPath();ctx.moveTo(-15,-14);ctx.lineTo(15,-14);ctx.quadraticCurveTo(14,10,0,12);ctx.quadraticCurveTo(-14,10,-15,-14);ctx.fill();ctx.strokeStyle='#ffdb87';ctx.lineWidth=3;ctx.beginPath();ctx.moveTo(-15,-10);ctx.quadraticCurveTo(-31,-12,-16,4);ctx.moveTo(15,-10);ctx.quadraticCurveTo(31,-12,16,4);ctx.stroke();ctx.fillRect(-2,10,4,9);ctx.fillRect(-10,19,20,4);ctx.restore();}txt(phase==='champion'?'GRAND CHAMPION'")
patch("else if(phase==='champion'&&phaseTime>=4&&cfg.auto)newChamp()","else if(phase==='champion'&&phaseTime>=7&&cfg.auto)newChamp()")
patch("celebrate();save();buildHistory();","celebrate();tone(520,.20);setTimeout(()=>tone(660,.22),180);setTimeout(()=>tone(880,.35),360);save();buildHistory();")
patch("Math.ceil(4-phaseTime)","Math.ceil((phase==='champion'?7:4)-phaseTime)")
marker = 'setupGames();syncControls();resize();start();requestAnimationFrame(loop);'
insert = '''
const BV_QUALITY = __BVQ__;
let BV_AUDIO = AUDIO_SETTINGS;
const bvMusic = new Audio();
bvMusic.loop = true;
bvMusic.preload = 'auto';
let bvMusicVersion = '';
function bvSetAudio(a,version='') {
  BV_AUDIO = {...BV_AUDIO,...a};
  bvMusic.volume = Math.max(0,Math.min(1,Number(BV_AUDIO.bgm_volume)||0));
  if (BV_AUDIO.bgm_enabled) {
    if (!bvMusic.src || (version && bvMusicVersion!==version)) {
      bvMusicVersion=version;
      bvMusic.src='bgm.mp3?v='+encodeURIComponent(version||Date.now());
    }
    bvMusic.play().catch(()=>{});
  } else bvMusic.pause();
  if(cfg.sound) {
    try {audio ||= new (window.AudioContext||window.webkitAudioContext)(); audio.resume().catch(()=>{});}catch{}
  }
}
if (PAYLOAD) {
  const imported = JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(PAYLOAD), c => c.charCodeAt(0))));
  cfg = validate(imported.cfg); roster = validRoster(imported.roster);
} else { cfg.sound=true; cfg.radius=32; }
cfg.quality = BV_QUALITY;
cfg.auto = true;
cfg.demo = false;
document.body.classList.add('stream');
$('exit').style.display = 'none';
const clean = document.createElement('style');
clean.textContent = 'html,body{margin:0;overflow:hidden;background:#000}.stream .screen{width:100vw;height:100vh;aspect-ratio:auto}.stream .stage{height:100vh;gap:0}';
document.head.append(clean);
'''.replace('__BVQ__',str(height/1280)).replace('AUDIO_SETTINGS',json.dumps(audio_settings)).replace('PAYLOAD',json.dumps(encoded))
patch(marker,insert+'\n'+marker+'\nbvSetAudio(BV_AUDIO, '+json.dumps(str((root/'runtime/bgm.mp3').stat().st_mtime_ns) if (root/'runtime/bgm.mp3').exists() else '')+');')
output = root / 'runtime/broadcast.html'
output.parent.mkdir(exist_ok=True)
output.write_text(source, encoding='utf-8')
print(output)
