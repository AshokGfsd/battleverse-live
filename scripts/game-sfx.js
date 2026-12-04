/* Original melodic gameplay soundscape. All cues are synthesized, not sampled. */
const bvSfx = (() => {
  let ctx=null,bus=null,compressor=null,active=0,lastGlobal=-100,phrase=0,bar=0,lastMix=-1;
  const recent=new Map();
  const scale=[0,2,4,7,9]; // C major pentatonic; overlapping notes stay consonant.
  const motif=[0,2,3,4,3,2,1,3,2,4,5,3,2,1,0,2];
  const clampS=(v,a,b)=>Math.min(b,Math.max(a,v));
  const hz=m=>440*2**((m-69)/12);
  const degree=(d,root=60)=>root+12*Math.floor(d/5)+scale[((d%5)+5)%5];
  function init(){
    if(!audio||audio.state!=='running')return false;
    if(ctx===audio&&bus)return true;
    ctx=audio;active=0;recent.clear();lastGlobal=-100;lastMix=-1;
    bus=ctx.createGain();compressor=ctx.createDynamicsCompressor();
    compressor.threshold.value=-19;compressor.knee.value=16;compressor.ratio.value=5;
    compressor.attack.value=.008;compressor.release.value=.20;
    bus.connect(compressor);compressor.connect(ctx.destination);return true;
  }
  function mix(){
    if(!bus||!ctx)return;
    const level=cfg.sound?clampS(Number(BV_AUDIO.sfx_volume)||0,0,1)*.72:0;
    if(level!==lastMix){bus.gain.setTargetAtTime(level,ctx.currentTime,.025);lastMix=level;}
  }
  function note(m,t,d,amp,pan,type='sine'){
    if(active>=28)return;
    const o=ctx.createOscillator(),g=ctx.createGain(),p=ctx.createStereoPanner();
    const attack=Math.min(.027,d*.2),decay=Math.min(.11,d*.4);
    o.type=type;o.frequency.setValueAtTime(hz(m),t);p.pan.value=pan;
    g.gain.setValueAtTime(.0001,t);
    g.gain.exponentialRampToValueAtTime(Math.max(.00012,amp),t+attack);
    g.gain.exponentialRampToValueAtTime(Math.max(.00011,amp*.40),t+attack+decay);
    g.gain.exponentialRampToValueAtTime(.0001,t+d);
    o.connect(g);g.connect(p);p.connect(bus);active++;
    o.onended=()=>{active=Math.max(0,active-1);o.disconnect();g.disconnect();p.disconnect()};
    o.start(t);o.stop(t+d+.01);
  }
  function hit(name,x=360,strength=1){
    if(!cfg.sound||!(Number(BV_AUDIO.sfx_volume)>0))return;
    try{
      if(!init())return;mix();
      const t=ctx.currentTime+.008,pan=clampS((Number(x)-360)/600,-.55,.55),v=clampS(Number(strength)||1,.45,1.15);
      const important=['eliminate','bomb','win','draw','champion','start','final'].includes(name);
      const gaps={wall:.14,collision:.18,cut:.23,attach:.32,blade:.28,shield:.30,territory:.55,crystal:.27,rope:.32,tick:.36,danger:1.1,boost:.45,vote:.38,recharge:.45,transfer:.40,drain:.40,count:.55};
      if(t-(recent.get(name)??-100)<(gaps[name]??.6)||(!important&&t-lastGlobal<.105)||active>(important?20:16))return;
      recent.set(name,t);lastGlobal=t;
      const n=(m,d=.40,a=.06,delay=0,p=pan,type='sine')=>note(m,t+delay,d,a*v,p,type);
      const pluck=(m,a=.075,d=.43,delay=0)=>{n(m,d,a,delay);n(m+12,d*.62,a*.16,delay,pan,'triangle')};
      const tune=(seq,spacing=.16,amp=.065)=>seq.forEach((m,i)=>n(m,.50,amp,i*spacing,pan,i===0?'triangle':'sine'));
      const next=()=>degree(motif[phrase++%motif.length]+(bar%2?1:0));
      switch(name){
        case 'wall':pluck(next(),.075,.38);break;
        case 'collision':{const m=next();pluck(m,.083,.47);break;}
        case 'cut':pluck(next()+12,.038,.25);break;
        case 'attach':tune([next(),76],.12,.040);break;
        case 'blade':pluck(next()+12,.055,.45);break;
        case 'shield':tune([67,64],.13,.052);break;
        case 'recharge':tune([64,67,72],.13,.052);break;
        case 'territory':pluck(next(),.032,.29);break;
        case 'rope':tune([69,64],.12,.047);break;
        case 'crystal':tune([72,76,79],.12,.048);break;
        case 'drain':tune([64,60],.14,.048);break;
        case 'transfer':tune([62,67],.14,.052);break;
        case 'tick':n(76,.20,.042);break;
        case 'danger':tune([57,60],.23,.045);break;
        case 'boost':tune([60,64,67,72],.10,.056);break;
        case 'vote':n(79,.30,.035);break;
        case 'count':n(67,.35,.058);break;
        case 'start':tune([60,64,67,72],.13,.078);n(48,.65,.044,0,0);break;
        case 'final':tune([57,60,64,69],.20,.061);n(45,.8,.038,0,0);break;
        case 'bomb':tune([67,64,60,48],.14,.065);break;
        case 'eliminate':tune([69,64,60],.19,.055);break;
        case 'draw':tune([64,62,60],.23,.061);break;
        case 'win':tune([60,64,67,69,72],.16,.075);n(48,1.1,.045,0,0);n(67,.75,.036,.64,0);break;
        case 'champion':
          tune([60,64,67,72,69,76,72,79],.20,.074);
          n(48,1.1,.046,0,0);n(55,1.1,.044,.80,0);
          n(60,1.25,.042,1.6,0);n(64,1.25,.040,1.6,0);n(67,1.35,.038,1.6,0);n(72,1.35,.040,1.6,0);
          break;
      }
    }catch(e){/* Audio failure must never interrupt gameplay. */}
  }
  function reset(){recent.clear();lastGlobal=-100;phrase=0;bar++}
  return {hit,reset,mix};
})();
function bvSound(name,x,strength){bvSfx.hit(name,x,strength)}
let bvLastCount=-1,bvLastBomb=-1,bvFinal=false,bvDangerAt=-1;
function bvRoundSoundReset(){bvSfx.reset();bvLastCount=-1;bvLastBomb=-1;bvFinal=false;bvDangerAt=-1}
function bvAudioTick(){
  bvSfx.mix();
  if(phase==='ready'){
    const left=Math.max(1,Math.ceil(2.2-phaseTime));
    if(left!==bvLastCount){bvLastCount=left;bvSound('count')}
  }else if(phase==='running'){
    const survivors=players.filter(p=>p.alive);
    if(survivors.length===2&&!bvFinal){bvFinal=true;bvSound('final')}
    if(mode.id==='bomb'){
      const left=Math.ceil(bomb);
      if(left<=3&&left>0&&left!==bvLastBomb)bvSound('tick',players.find(p=>p.id===carrier)?.x??360);
      bvLastBomb=left;
    }
    if((mode.id==='shrink'||mode.id==='gravity')&&elapsed-bvDangerAt>=1.5){
      const threatened=survivors.find(p=>mode.id==='shrink'?Math.hypot(p.x-CX,p.y-CY)+p.r*.6>safe:Math.hypot(p.x-CX,p.y-CY)<hole+p.r+35);
      if(threatened){bvDangerAt=elapsed;bvSound('danger',threatened.x)}
    }
  }
}
