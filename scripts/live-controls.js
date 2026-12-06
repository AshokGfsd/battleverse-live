// Controller-only broadcast bridge. Native resolution and encoder never change.
let bvPendingSettings=null;
const BV_AUDIO_FIELDS=['sfx','vol','cm','cmPlay','cmPromo','cmRate','cmVol','cmEvery','cmChan','cmPromoTxt','cmVoice','cmPitch'];
const bvStartOriginal=start;
start=function(...args){
 if(bvPendingSettings){
  const x=bvPendingSettings;bvPendingSettings=null;
  const before=roster.map(p=>[p.name,p.enabled]), next=validRoster(x.roster);
  const oldMinutes=cfg.minutes, keep=Object.fromEntries(BV_AUDIO_FIELDS.map(k=>[k,cfg.cine[k]]));
  const quality=cfg.quality,sound=cfg.sound;
  cfg=validate(x.cfg);cfg.quality=quality;cfg.auto=true;cfg.demo=false;cfg.sound=sound;
  cfg.cine={...x.cfg.cine,...keep};
  roster=next;imgCache.clear();
  if(JSON.stringify(before)!==JSON.stringify(roster.map(p=>[p.name,p.enabled]))){
   wins.fill(0);votes.fill(0);voteCharge.fill(0);titles.fill(0);champ=cfg.minutes*60;champEnd=false;battle=0;
  }else if(oldMinutes!==cfg.minutes)champ=Math.max(1,champ+(cfg.minutes-oldMinutes)*60);
  BV_MANUAL_MODE=null;BV_AI_MODE=null;BV_AI_TEXT='';
  syncControls();
 }
 return bvStartOriginal.apply(this,args);
};
window.bvApplySettings=(x,when)=>{
 if(!x||!x.cfg||!Array.isArray(x.roster)||!['now','next'].includes(when))return false;
 bvPendingSettings=x;BV_MANUAL_MODE=null;BV_AI_MODE=null;
 if(when==='now')start(true);
 return true;
};
const bvSetGameOriginal=window.bvSetGame;
window.bvSetGame=(id,when)=>{
 if(bvPendingSettings&&MODES.some(m=>m.id===id)){
  bvPendingSettings.cfg.mode=id;bvPendingSettings.cfg.rotation=false;
 }
 return bvSetGameOriginal(id,when);
};
const bvAIStateOriginal=window.bvAIState;
window.bvAIState=()=>({...bvAIStateOriginal(),players:players.map(p=>({id:p.id,name:p.name,alive:p.alive,wins:wins[p.id]}))});
window.bvApplyAudio=(a,c,sound)=>{
 if(!a||!c)return false;
 cfg.sound=!!sound;
 for(const k of ['sfx','vol','cm','cmPlay','cmPromo','cmRate','cmVol','cmEvery'])cfg.cine[k]=c[k];
 // Stop an existing sentence immediately if commentary has been muted.
 if(window.bvStopCommentary&&(!cfg.cine.cm||!cfg.cine.cmPlay||!cfg.cine.cmVol))window.bvStopCommentary();
 bvSetAudio(a);
 return true;
};
window.bvSelectTrack=id=>{
 if(!BV_TRACKS.length)return false;
 let i=id==='next'?(bvTrack+1)%BV_TRACKS.length:id==='previous'?(bvTrack+BV_TRACKS.length-1)%BV_TRACKS.length:BV_TRACKS.findIndex(p=>p.endsWith('/'+id+'.mp3'));
 if(i<0)return false;
 bvLoadTrack(i);return true;
};
