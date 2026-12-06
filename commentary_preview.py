"""Read-only, bounded previews of the actual broadcast voice bank."""
import json,re
from pathlib import Path
EVENTS={"test":"Voice sample","intro":"Battle introduction","go":"Battle start","elim":"Elimination","crit":"Critical moment","f4":"Final four","sd":"Final showdown","sudden":"Sudden death","win":"Round winner","threadwin":"Thread-count winner","streak":"Winning streak","champ":"Champion","draw":"Draw","champdraw":"Championship draw","boost":"Speed boost","promo":"Promotion"}
MAX_BANK=512*1024
MAX_CLIP=2*1024*1024
FILE_RE=re.compile(r"commentary-cache/[a-f0-9]{16}/[0-9]{1,5}\.wav")
def read_samples(runtime):
    runtime=Path(runtime).resolve()
    try:
        with (runtime/"commentary-bank.json").open("rb") as f:raw=f.read(MAX_BANK+1)
        if len(raw)>MAX_BANK:return {}
        bank=json.loads(raw)
        if not isinstance(bank,dict):return {}
    except (OSError,ValueError,UnicodeError):return {}
    found={}
    for key,clips in bank.items():
        try:parts=json.loads(key)
        except (ValueError,TypeError):continue
        if not isinstance(parts,list) or not parts or any(not isinstance(p,str) for p in parts):continue
        if parts[0] not in EVENTS or not isinstance(clips,list):continue
        for item in clips[:4]:
            if not isinstance(item,dict):continue
            rel=item.get("file");line=item.get("text")
            if not isinstance(rel,str) or not FILE_RE.fullmatch(rel) or not isinstance(line,str):continue
            p=runtime/rel
            try:
                if p.is_symlink() or p.resolve()!=p or not p.is_file() or not 44<=p.stat().st_size<=MAX_CLIP:continue
            except OSError:continue
            ident=rel.split("/")[1]+"-"+p.stem
            label=EVENTS[parts[0]]+(" · "+" / ".join(parts[1:]) if len(parts)>1 else "")
            found[ident]=({"id":ident,"event":parts[0],"label":label[:180],"text":line[:240]},p)
            if len(found)>=400:return found
    return found
def catalog(runtime):
    items=[meta for meta,_ in read_samples(runtime).values()]
    order={e:i for i,e in enumerate(EVENTS)}
    items.sort(key=lambda x:(order[x["event"]],x["label"]))
    voice=""
    try:
        with (Path(runtime)/"commentary-meta.json").open("rb") as f:meta=json.loads(f.read(4096))
        if isinstance(meta,dict) and isinstance(meta.get("voice"),str) and items and meta.get("bank")==items[0]["id"].split("-")[0]:voice=meta["voice"][:60]
    except (OSError,ValueError,UnicodeError):pass
    return {"ready":bool(items),"voice":voice,"samples":items}
def audio(runtime,ident):
    if not re.fullmatch(r"[a-f0-9]{16}-[0-9]{1,5}",ident):return None
    entry=read_samples(runtime).get(ident)
    if not entry:return None
    try:
        with entry[1].open("rb") as f:raw=f.read(MAX_CLIP+1)
        return raw if 44<=len(raw)<=MAX_CLIP and raw[:4]==b"RIFF" and raw[8:12]==b"WAVE" else None
    except OSError:return None
