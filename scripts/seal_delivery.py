"""Seal acceptance evidence and check against local credential values."""
import hashlib,json,shutil,sys,zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
from app.db import Session,Setting,DATA
from app.security import CIPHER,JWT_SECRET
root=Path(__file__).resolve().parents[1]
target=root.parent/'quality-guard-3.3-交付版'
shutil.copy2(root/'data/exports/3.3-交付验收/独立交付副本验收.json',target/'验收证据/独立交付副本验收.json')
values=[JWT_SECRET.encode()]
for name in ('.jwt-key','.config-key'):
    if (DATA/name).exists():values.append((DATA/name).read_bytes().strip())
def collect(obj):
    if isinstance(obj,dict):
        for key,value in obj.items():
            if isinstance(value,str) and value and any(s in key.lower() for s in ('encrypted','token','api_key','password','secret')) and len(value)>16:
                values.append(value.encode())
                if 'encrypted' in key:
                    try:values.append(CIPHER.decrypt(value.encode()))
                    except Exception:pass
            elif isinstance(value,(dict,list)):collect(value)
    elif isinstance(obj,list):
        for item in obj:collect(item)
with Session() as db:
    for row in db.scalars(select(Setting)):collect(row.payload)
files=[p for p in target.rglob('*') if p.is_file() and p.name!='SHA256清单.json']
for p in files:
    raw=p.read_bytes()
    if any(v in raw for v in values if len(v)>16):raise RuntimeError('Credential detected: '+str(p.relative_to(target)))
manifest={p.relative_to(target).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
(target/'SHA256清单.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
archive=shutil.make_archive(str(target),'zip',target.parent,target.name)
with zipfile.ZipFile(archive) as z:
    assert not any(Path(n).suffix in ('.db','.sqlite','.sqlite3','.pyc','.log') or '/node_modules/' in n or '/data/' in n for n in z.namelist())
    for name,digest in manifest.items():assert hashlib.sha256(z.read(target.name+'/'+name)).hexdigest()==digest
print(json.dumps({'files':len(manifest),'credential_scan':'passed','zip_integrity':'passed','sha256':hashlib.sha256(Path(archive).read_bytes()).hexdigest(),'zip_bytes':Path(archive).stat().st_size}))
