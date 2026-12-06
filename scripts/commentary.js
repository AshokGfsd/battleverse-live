/* Neural broadcast commentary: clips are rendered while idle, never during live. */
const SP=window.speechSynthesis,KEEP=['sfx','vol','cm','cmPlay','cmPromo','cmVoice','cmRate','cmPitch','cmVol','cmEvery','cmChan','cmPromoTxt'];
const bank=__BV_VOICE_BANK__, key=(...parts)=>JSON.stringify(parts);
const Q={cur:null,serial:0,last:{},recent:{},played:0,skipped:0,errors:0,lastDelay:null};
const voice=new Audio();voice.preload='auto';
let pi=0,PT=0;
function cmReset(){Q.serial++;Q.cur=null;Q.last={};voice.pause();voice.removeAttribute('src');voice.load();}
function clips(k){return Array.isArray(bank[k])?bank[k]:[];}
function cue(event,parts=[],priority=2,maxAge=900,gap=0){
 const c=C(),now=performance.now();
 if(!c.cm||paused||+c.cmVol<=0)return;
 const promo=event==='promo';
 if(promo?!c.cmPromo:!c.cmPlay)return;
 if(gap&&now-(Q.last[event]??-1e9)<gap)return;
 if(Q.cur&&priority<=Q.cur.priority){Q.skipped++;return;}
 const specific=key(event,...parts),generic=key(event),k=clips(specific).length?specific:generic;
 const list=clips(k);if(!list.length){Q.skipped++;return;}
 let idx=Math.floor(Math.random()*list.length);
 if(list.length>1&&idx===Q.recent[k])idx=(idx+1)%list.length;
 const item=list[idx];if(!item||typeof item.file!=='string')return;
 if(!/^commentary-cache\/[a-f0-9]{16}\/[0-9]+\.wav$/.test(item.file))return;
 const serial=++Q.serial,round=battle;
 voice.pause();Q.cur={serial,priority,round,at:now,event};Q.last[event]=now;Q.recent[k]=idx;
 voice.src=new URL(item.file,location.href).href;
 voice.volume=clamp(+c.cmVol,0,1);voice.playbackRate=clamp(+c.cmRate||1,.7,1.5);voice.preservesPitch=true;
 const stale=()=>Q.serial!==serial||battle!==round||paused||performance.now()-now>maxAge;
 const done=()=>{if(Q.serial===serial)Q.cur=null;};
 voice.onplaying=()=>{if(stale()){if(Q.serial===serial){voice.pause();Q.skipped++;done();}return;}Q.lastDelay=Math.round(performance.now()-now);Q.played++;};
 voice.onended=done;voice.onerror=()=>{if(Q.serial===serial){Q.errors++;done();}};
 voice.play().catch(()=>{if(Q.serial===serial){Q.errors++;done();}});
 setTimeout(()=>{if(Q.serial===serial&&Q.cur&&voice.paused){Q.skipped++;done();}},maxAge);
}
window.bvStopCommentary=cmReset;
window.bvCommentaryState=()=>({engine:'cached-neural',available:Object.keys(bank).length>0,playing:!!Q.cur,played:Q.played,skipped:Q.skipped,errors:Q.errors,last_start_ms:Q.lastDelay});
const LN={go:()=> 'go',f4:()=> 'f4',sudden:()=> 'sudden',crit:n=>['crit',n],boost:n=>['boost',n],vote:n=>['vote',n]};
function P(x,pr){const a=Array.isArray(x)?x:[x];cue(a[0],a.slice(1),pr,850,a[0]==='crit'?5000:a[0]==='boost'?2000:0);}
function say(){cue('test',[],5,1200);}
function promoTick(c,cd){if(!c.cm||!c.cmPromo||!(c.cmEvery>0)||phase!=='running')return;PT+=cd;if(PT>=c.cmEvery){PT=0;const lines=String(c.cmPromoTxt||'').split('\n').map(x=>x.trim()).filter(Boolean).slice(0,12);if(lines.length)cue('promo',[String(pi++%lines.length)],1,600);}}
const cmIntro=()=>cue('intro',[mode.name],3,1000);
const cmSd=(a,b)=>cue('sd',[...([a.name,b.name].sort())],4,1000);
const cmElim=(p,w,al)=>{if(al>1)cue('elim',[p.name],2,700,350);};
function cmWin(id){if(id==null){cue('draw',[],5,1200);return;}
 const n=roster[id].name;cue(reason==='VICTORY BY THREAD COUNT'?'threadwin':streak.id===id&&streak.n>=2?'streak':'win',[n],5,1200);}
const cmChamp=()=>winner!=null&&roster[winner]?cue('champ',[roster[winner].name],6,1200):cue('champdraw',[],6,1200);
const _bo=boost;boost=function(id){const r=_bo(id);if(r&&roster[id])cue('boost',[roster[id].name],2,700,1500);return r;};
const _vo=vote;vote=function(id){_vo(id);}; // no fabricated audience-vote announcements
window.BattleVerse&&(window.BattleVerse.say=say);
