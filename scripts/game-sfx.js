/* Original procedural game SFX. No media downloads, samples or copyrighted music. */
const bvSfx = (() => {
  let ctx=null, bus=null, compressor=null, noise=null, active=0, lastGlobal=-1;
  const recent=new Map();
  const clampS=(v,a,b)=>Math.min(b,Math.max(a,v));
  function init(){
    if(!audio||audio.state!=='running')return false;
    if(ctx===audio&&bus)return true;
    ctx=audio;active=0;recent.clear();lastGlobal=-1;
    bus=ctx.createGain();compressor=ctx.createDynamicsCompressor();
    compressor.threshold.value=-16;compressor.knee.value=12;compressor.ratio.value=8;
    compressor.attack.value=.003;compressor.release.value=.14;
    bus.connect(compressor);compressor.connect(ctx.destination);
    noise=ctx.createBuffer(1,Math.ceil(ctx.sampleRate*.45),ctx.sampleRate);
    const a=noise.getChannelData(0);let seed=71219;
    for(let i=0;i<a.length;i++){seed=(Math.imul(seed,1664525)+1013904223)>>>0;a[i]=seed/2147483648-1}
    return true;
  }
  function layer(source,t,d,amp,pan,filter){
    if(active>=36)return;
    const g=ctx.createGain();g.gain.setValueAtTime(.0001,t);
    g.gain.exponentialRampToValueAtTime(Math.max(.00011,amp),t+Math.min(.008,d*.25));
    g.gain.exponentialRampToValueAtTime(.0001,t+d);
    if(filter){source.connect(filter);filter.connect(g)}else source.connect(g);
    const p=ctx.createStereoPanner();p.pan.value=pan;g.connect(p);p.connect(bus);
    active++;source.onended=()=>{active=Math.max(0,active-1);source.disconnect();if(filter)filter.disconnect();g.disconnect();p.disconnect()};
    source.start(t);source.stop(t+d+.006);
  }
  function osc(t,d,f,end,amp,pan,type='sine'){
    if(active>=36)return;
    const o=ctx.createOscillator();o.type=type;o.frequency.setValueAtTime(Math.max(20,f),t);o.frequency.exponentialRampToValueAtTime(Math.max(20,end),t+d);
    layer(o,t,d,amp,pan);
  }
  function hiss(t,d,f,amp,pan,type='bandpass',q=.8){
    if(active>=36)return;
    const n=ctx.createBufferSource();n.buffer=noise;n.loop=true;
    const filter=ctx.createBiquadFilter();filter.type=type;filter.frequency.value=f;filter.Q.value=q;
    layer(n,t,d,amp,pan,filter);
  }
  function hit(name,x=360,strength=1){
    if(!cfg.sound||!(Number(BV_AUDIO.sfx_volume)>0))return;
    try{
      if(!init())return;
      const t=ctx.currentTime+.008, pan=clampS((Number(x)-360)/420,-.8,.8), v=clampS(Number(strength)||1,.2,1.3);
      bus.gain.setTargetAtTime(clampS(Number(BV_AUDIO.sfx_volume),0,1)*.85,ctx.currentTime,.015);
      const important=['eliminate','bomb','win','draw','champion','start','final'].includes(name);
      const gaps={wall:.085,collision:.09,cut:.095,attach:.20,blade:.13,shield:.14,territory:.32,crystal:.14,rope:.18,tick:.2,danger:.75,boost:.25,vote:.25,recharge:.25,transfer:.25,drain:.2};
      const gap=gaps[name]??.28;
      if(t-(recent.get(name)??-100)<gap||(!important&&t-lastGlobal<.027)||active>(important?30:22))return;
      recent.set(name,t);if(!important)lastGlobal=t;
      const o=(d,f,e,a,type='sine',delay=0,p=pan)=>osc(t+delay,d,f,e,a*v,p,type);
      const n=(d,f,a,type='bandpass',delay=0,p=pan)=>hiss(t+delay,d,f,a*v,p,type);
      switch(name){
        case 'wall':o(.085,155,65,.095);o(.045,620,240,.028,'triangle');n(.045,1700,.035);break;
        case 'collision':o(.12,110,46,.13);n(.07,900,.065);o(.045,400,180,.034,'triangle');break;
        case 'cut':n(.065,3600,.064);o(.055,1320,440,.035,'triangle');o(.035,240,120,.025);break;
        case 'attach':o(.12,330,650,.046,'triangle');o(.14,700,1120,.034,'sine',.04);break;
        case 'blade':n(.15,4400,.085);o(.21,1480,540,.045,'triangle');o(.11,950,440,.035,'sine',.025);break;
        case 'shield':o(.15,290,85,.09,'triangle');n(.16,2500,.085);o(.18,1020,380,.026);break;
        case 'recharge':o(.13,440,660,.042,'triangle');o(.2,660,990,.045,'sine',.075);break;
        case 'territory':o(.045,430,300,.025,'triangle');n(.03,2200,.018);break;
        case 'rope':n(.11,1800,.055);o(.2,420,90,.065,'triangle');break;
        case 'crystal':o(.12,880,1100,.046);o(.17,1320,1640,.032,'triangle',.045);break;
        case 'drain':o(.16,250,65,.06,'triangle');n(.12,600,.035);break;
        case 'transfer':o(.12,300,750,.054,'triangle');o(.11,800,460,.04,'sine',.06);break;
        case 'tick':o(.075,1050,750,.045,'triangle');break;
        case 'danger':o(.17,155,110,.052,'triangle');o(.14,200,140,.033,'triangle',.12);break;
        case 'boost':n(.26,1600,.055);o(.3,100,720,.075,'triangle');o(.26,350,1250,.035,'sine',.045);break;
        case 'vote':o(.075,660,800,.028);o(.1,880,1050,.025,'sine',.06);break;
        case 'count':o(.13,440,380,.07,'triangle');o(.15,160,95,.045);break;
        case 'start':o(.22,520,880,.075,'triangle');o(.24,780,1170,.05,'sine',.05);o(.18,110,48,.10);break;
        case 'final':o(.35,140,75,.09,'triangle');n(.25,900,.035);o(.26,300,440,.055,'triangle',.15);break;
        case 'bomb':o(.45,120,25,.17);n(.4,450,.13,'lowpass');n(.25,2200,.085);break;
        case 'eliminate':o(.29,170,43,.135);n(.2,1100,.075);o(.23,480,95,.06,'triangle');break;
        case 'draw':o(.26,440,220,.065,'triangle');o(.30,330,165,.05,'sine',.18);break;
        case 'win':o(.20,420,500,.06,'triangle');o(.24,640,760,.055,'triangle',.13);o(.42,850,850,.065,'sine',.27);o(.22,125,60,.075);break;
        case 'champion':{
          o(.5,120,40,.12);n(.35,2500,.05);
          for(const [i,f] of [392,523,659,784,1047].entries()){o(.32,f,f,.045,'triangle',i*.16,0);o(.38,f*1.5,f*1.5,.025,'sine',i*.16,0)}
          o(.85,523,523,.042,'sine',.8,0);o(.85,659,659,.039,'sine',.8,0);o(.95,784,784,.04,'triangle',.8,0);break;
        }
      }
    }catch(e){/* Audio failure must never interrupt physics or video. */}
  }
  function reset(){recent.clear();lastGlobal=-1}
  return {hit,reset};
})();
function bvSound(name,x,strength){bvSfx.hit(name,x,strength)}
let bvLastCount=-1,bvLastBomb=-1,bvFinal=false,bvDangerAt=-1;
function bvRoundSoundReset(){bvSfx.reset();bvLastCount=-1;bvLastBomb=-1;bvFinal=false;bvDangerAt=-1}
function bvAudioTick(){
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
