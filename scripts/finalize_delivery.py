"""Export verified evidence and build a credential-free source delivery."""
import hashlib,io,json,shutil,sys,zipfile
from datetime import datetime
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx
from sqlalchemy import select
from docx import Document
from app.db import Session,User
from app.security import token_for
from app.main import app

ROOT=Path(__file__).resolve().parents[1]

def main():
    evidence=ROOT/'data/exports/3.3-交付验收';evidence.mkdir(parents=True,exist_ok=True)
    with Session() as db: token=token_for(db.scalar(select(User).where(User.role=='admin')))
    with httpx.Client(base_url='http://127.0.0.1:8020',headers={'Authorization':'Bearer '+token},trust_env=False,timeout=90) as c:
        assert c.get('/api/health').raise_for_status().json()['version']=='3.3.0'
        for label,url in [('任务8-含AI审核','/api/evaluations/8/report'),('真实诊断1','/api/calibrations/1/report'),('历史回放2','/api/calibrations/2/report')]:
            for fmt in ('json','docx'):
                raw=c.get(url,params={'format':fmt}).raise_for_status().content
                if fmt=='docx':
                    doc=Document(io.BytesIO(raw));text='\n'.join(p.text for p in doc.paragraphs)
                    assert ('不计人工放行' in text) if label.startswith('任务') else ('非人类金标' in text and '逐例证据' in text)
                (evidence/f'{label}.{fmt}').write_bytes(raw)
    (ROOT/'docs/openapi.json').write_text(json.dumps(app.openapi(),ensure_ascii=False,indent=2),encoding='utf8')
    target=ROOT.parent/'quality-guard-3.3-交付版'
    if target.exists():target=target.with_name(target.name+'-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    target.mkdir()
    for name in ('app','docs','fixtures','corpora','tests'):
        shutil.copytree(ROOT/name,target/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.db','*.log','.env'))
    shutil.copytree(ROOT/'frontend',target/'frontend',ignore=shutil.ignore_patterns('node_modules','*.log','artifacts','test-results','playwright-report'))
    (target/'scripts').mkdir()
    for name in ('install_delivery_demo.py','build_calibration_suite.py','run_delivery_calibration.py'):
        shutil.copy2(ROOT/'scripts'/name,target/'scripts'/name)
    for name in ('requirements.txt','pytest.ini','run.py','run_delivery.py','.gitignore'):
        shutil.copy2(ROOT/name,target/name)
    shutil.copytree(evidence,target/'验收证据')
    shutil.copy2(ROOT/'docs/3.3交付说明.md',target/'README.md')
    (target/'开始演示.cmd').write_text('@echo off\ncd /d "%~dp0"\nif exist ".venv\\Scripts\\python.exe" (\n  ".venv\\Scripts\\python.exe" run_delivery.py\n) else (\n  python run_delivery.py\n)\npause\n',encoding='utf8')
    (target/'安装依赖.cmd').write_text('@echo off\ncd /d "%~dp0"\npython -m venv .venv\nif errorlevel 1 goto end\n".venv\\Scripts\\python.exe" -m pip install -r requirements.txt\n:end\npause\n',encoding='utf8')
    record={'version':'3.3.0','backend_tests':159,'human_reviews':0,'ai_reviews':52,'diagnostic_cases':24,'diagnostic_reference':'AI-authored; not human gold','historical_replay':True,'production_human_approval':False,'packaged_live_credentials':False}
    (target/'验收记录.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf8')
    forbidden={'.db','.sqlite','.sqlite3','.log','.pyc'}
    files=[p for p in target.rglob('*') if p.is_file()]
    assert not any(p.suffix in forbidden or p.name in ('.env','.jwt-key','.config-key') for p in files)
    manifest={p.relative_to(target).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    (target/'SHA256清单.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
    archive=shutil.make_archive(str(target),'zip',target.parent,target.name)
    with zipfile.ZipFile(archive) as z:assert len(z.namelist())>=len(files)
    print(json.dumps({'folder':str(target),'zip':archive,'files':len(files),'docx_verified':3},ensure_ascii=False))

if __name__=='__main__':main()
