"""Cinematic settings shared by controller and broadcast generator."""
CINE_DEFAULT={"intro":1,"elim":1,"f4":1,"show":1,"slow":1,"shake":1,"vic":1,"ach":1,"fw":1,"sfx":1,"dens":1,"glow":1,"shk":1,"spd":1,"slo":0.3,"introD":3,"showD":2.6,"winD":8,"champD":14,"vol":0.6,"cm":0,"cmPlay":1,"cmPromo":0,"cmVoice":"","cmRate":1.05,"cmPitch":1,"cmVol":1,"cmEvery":75,"cmChan":"","cmPromoTxt":"Please subscribe to {channel} and hit the bell!\nWho will win the championship? Comment your prediction!\nThanks for watching BattleVerse!","v":2}
FLAGS=["intro","elim","f4","show","slow","shake","vic","ach","fw","sfx","cm","cmPlay","cmPromo"]
RANGES={"dens":[0.2,2],"glow":[0,2],"shk":[0,2],"spd":[0.5,2],"slo":[0.1,0.8],"introD":[0,8],"showD":[1,6],"winD":[3,30],"champD":[5,40],"vol":[0,1],"cmRate":[0.7,1.5],"cmPitch":[0.6,1.5],"cmVol":[0,1],"cmEvery":[0,300]}
def cinema_config(x=None):
    if x is None:x={}
    if not isinstance(x,dict):raise ValueError("Invalid cinematic settings")
    out=CINE_DEFAULT.copy()
    for k in FLAGS:
        v=x.get(k,out[k])
        if type(v) not in (bool,int) or v not in (0,1):raise ValueError("Invalid cinema toggle "+k)
        out[k]=int(v)
    for k,(lo,hi) in RANGES.items():
        v=x.get(k,out[k])
        if type(v) not in (int,float) or not lo<=v<=hi:raise ValueError("Invalid cinema setting "+k)
        out[k]=v
    for k,lim in (("cmVoice",180),("cmChan",40),("cmPromoTxt",1500)):
        v=x.get(k,out[k])
        if not isinstance(v,str) or len(v)>lim:raise ValueError("Invalid cinema text "+k)
        out[k]=v
    return out
