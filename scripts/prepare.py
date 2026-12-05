#!/usr/bin/env python3
"""Generate broadcast-only enhancements; original public/index.html remains unchanged."""
import base64
import json
import os
from pathlib import Path

root = Path(__file__).resolve().parents[1]
source = (root / 'public/index.html').read_text(encoding='utf-8')
settings = Path(os.environ['BATTLEVERSE_CLUSTER_SETTINGS']) if os.environ.get('BATTLEVERSE_CLUSTER_SETTINGS') else root / 'config/settings.json'
encoded = ''
if settings.exists():
    data = json.loads(settings.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not isinstance(data.get('cfg'), dict) or not isinstance(data.get('roster'), list):
        raise SystemExit('Invalid BattleVerse exported settings JSON')
    encoded = base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()
height = int(os.environ.get('VIDEO_HEIGHT', '1920'))
if height not in (1280,1920,2560,3840): raise SystemExit('Unsupported video height')
audio_settings = dict(bgm_enabled=False,bgm_volume=.22,sfx_volume=.65)
try:
    audio_settings.update(json.loads(Path(os.environ.get('BATTLEVERSE_CLUSTER_AUDIO',str(root/'config/audio.json'))).read_text()))
except FileNotFoundError:
    pass

if os.environ.get('BATTLEVERSE_EXTERNAL_BGM') == '1':
    audio_settings['bgm_enabled'] = False

bench_audio = os.environ.get('BATTLEVERSE_BENCH_AUDIO', '')
if bench_audio:
    audio_settings.update(bgm_enabled=False, sfx_volume=.65 if bench_audio=='on' else 0)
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
patch("celebrate();save();buildHistory();","celebrate();bvSound(winner===null?'draw':'champion');save();buildHistory();")
patch("Math.ceil(4-phaseTime)","Math.ceil((phase==='champion'?7:4)-phaseTime)")
patch("function start(same=false){","function start(same=false){bvRoundSoundReset();")
patch("impact(p.x,p.y,p.color,32);tone(850);","impact(p.x,p.y,p.color,32);bvSound('boost',p.x);")
patch("impact(p.x,p.y,p.color,45);tone(135,.2);","impact(p.x,p.y,p.color,45);bvSound(why==='BOMB DETONATED'?'bomb':'eliminate',p.x);")
patch("celebrate();tone(750,.3);","celebrate();bvSound(id===null?'draw':'win',360);")
patch("impact(CX+R*nx,CY+R*ny,p.color,4);","impact(CX+R*nx,CY+R*ny,p.color,4);bvSound('wall',p.x,Math.min(1.3,Math.abs(dot)/260));")
patch("impact(at.x,at.y,p.color,8);tone(620);","impact(at.x,at.y,p.color,8);bvSound('blade',at.x);")
patch("impact(p.x,p.y,p.color,14);tone(350);","impact(p.x,p.y,p.color,14);bvSound('shield',p.x);")
patch("if(rel>0){if(cfg.bounce","if(rel>0){if(rel>35)bvSound('collision',(a.x+b.x)/2,Math.min(1.3,rel/280));if(cfg.bounce")
patch("impact(b.x,b.y,'#ffab78',12);tone(520);","impact(b.x,b.y,'#ffab78',12);bvSound('transfer',b.x);")
patch("impact(small.x,small.y,big.color,8);","impact(small.x,small.y,big.color,8);bvSound('drain',small.x);")
patch("p.hp=Math.min(100,p.hp+25);","p.hp=Math.min(100,p.hp+25);bvSound('attach',p.x);")
patch("if(hit){if(cfg.fx","if(hit){bvSound('cut',hit.x);if(cfg.fx")
patch("for(let [p,a] of contacts)if(p.alive)addThreads(p,a);","for(let [p,a] of contacts)if(p.alive){addThreads(p,a);bvSound('attach',p.x,.7);}")
patch("p.recharge=4;impact(p.x,p.y,p.color,15);","p.recharge=4;impact(p.x,p.y,p.color,15);bvSound('recharge',p.x);")
patch("p.rope=null;impact(q.x,q.y,p.color,10);","p.rope=null;impact(q.x,q.y,p.color,10);bvSound('rope',q.x);")
patch("impact(c.x,c.y,p.color,6);crystals[i]=spawnCrystal();","impact(c.x,c.y,p.color,6);bvSound('crystal',c.x);crystals[i]=spawnCrystal();")
patch("own=grid[iy*gridN+ix];p.hp=","own=grid[iy*gridN+ix];if(own>=0&&own!==p.id)bvSound('territory',p.x,.65);p.hp=")
patch("function vote(id){votes[id]++;","function vote(id){bvSound('vote',players.find(p=>p.id===id)?.x??360);votes[id]++;")
patch("phase='running';phaseTime=0;acc=0;}if(phase==='running')","phase='running';phaseTime=0;acc=0;bvSound('start');}if(phase==='running')")
patch("function update(dt){if(paused)return;","function update(dt){if(paused)return;bvAudioTick();")
# Optional AI overlay and manual game switching (no encoder restart).
patch("function newChamp(){wins.fill(0);","function newChamp(){if(BV_MANUAL_MODE){cfg.mode=BV_MANUAL_MODE;BV_MANUAL_MODE=null;BV_AI_MODE=null;}wins.fill(0);")
patch("function nextRound(){if(champEnd){newChamp();return;}if(cfg.rotation)nextGame();else start();}","function nextRound(){if(champEnd){newChamp();return;}if(BV_MANUAL_MODE){cfg.mode=BV_MANUAL_MODE;BV_MANUAL_MODE=null;BV_AI_MODE=null;start();}else if(BV_AI_MODE&&MODES.some(m=>m.id===BV_AI_MODE)){cfg.mode=BV_AI_MODE;BV_AI_MODE=null;start();}else if(cfg.rotation)nextGame();else start();}")
patch("ctx.restore();footer();}","ctx.restore();footer();if(BV_AI_TEXT&&performance.now()<BV_AI_UNTIL){rect(22,126,676,38,'#101722eb',8);txt(fit(BV_AI_TEXT,642,15),360,145,15,'#e9f4ed','center',700);}}")
marker = 'setupGames();syncControls();resize();start();requestAnimationFrame(loop);'
insert = '''
const BV_QUALITY = __BVQ__;
let BV_AI_TEXT='',BV_AI_UNTIL=0,BV_AI_MODE=null,BV_MANUAL_MODE=null;
window.bvAIState=()=>({phase,mode:mode.id,battle,winner:winner===null?'':roster[winner]?.name||'',reason,next_mode:BV_MANUAL_MODE,players:players.map(p=>({name:p.name,alive:p.alive,wins:wins[p.id]}))});
window.bvSetGame=(id,when)=>{
  if(!MODES.some(m=>m.id===id)||!['now','next'].includes(when))return false;
  BV_AI_MODE=null;cfg.rotation=false;
  if(when==='next'){BV_MANUAL_MODE=id;return true;}
  BV_MANUAL_MODE=null;cfg.mode=id;start();return true;
};
window.bvAIApply=x=>{
  if(!x){BV_AI_TEXT='';BV_AI_MODE=null;return false;}
  if(typeof x.commentary!=='string'||x.battle!==battle)return false;
  BV_AI_TEXT=x.commentary.slice(0,140);BV_AI_UNTIL=performance.now()+20000;
  BV_AI_MODE=typeof x.next_mode==='string'&&MODES.some(m=>m.id===x.next_mode)?x.next_mode:null;
  return true;
};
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
      bvMusic.src=__BVBGM__+'?v='+encodeURIComponent(version||Date.now());
    }
    bvMusic.play().catch(e=>console.warn('BattleVerse browser BGM:',e.name));
  } else bvMusic.pause();
  if(cfg.sound) {
    try {audio ||= new (window.AudioContext||window.webkitAudioContext)(); audio.resume().catch(()=>{});}catch{}
  }
}
if (PAYLOAD) {
  const imported = JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(PAYLOAD), c => c.charCodeAt(0))));
  cfg = validate(imported.cfg); roster = validRoster(imported.roster);
} else { cfg.sound=true; cfg.radius=32; }
BENCH_SOUND
cfg.quality = BV_QUALITY;
cfg.auto = true;
cfg.demo = false;
document.body.classList.add('stream');
$('exit').style.display = 'none';
const clean = document.createElement('style');
clean.textContent = 'html,body{margin:0;overflow:hidden;background:#000}.stream .screen{width:100vw;height:100vh;aspect-ratio:auto}.stream .stage{height:100vh;gap:0}';
document.head.append(clean);
'''.replace('__BVBGM__',json.dumps(os.environ.get('BATTLEVERSE_CLUSTER_BGM','bgm.mp3'))).replace('__BVQ__',str(height/1280)).replace('AUDIO_SETTINGS',json.dumps(audio_settings)).replace('PAYLOAD',json.dumps(encoded)).replace('BENCH_SOUND', ('cfg.sound='+('true' if bench_audio=='on' else 'false')+';') if bench_audio else '')
sound_engine = (root / 'scripts/game-sfx.js').read_text(encoding='utf-8')
patch(marker,insert+'\n'+sound_engine+'\n'+marker+'\nbvSetAudio(BV_AUDIO, '+json.dumps(str((root/'runtime/bgm.mp3').stat().st_mtime_ns) if (root/'runtime/bgm.mp3').exists() else '')+');')
output = root / 'runtime/broadcast.html'
output.parent.mkdir(exist_ok=True)
output.write_text(source, encoding='utf-8')
print(output)
