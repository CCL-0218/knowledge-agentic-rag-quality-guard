"""Acceptance in an isolated copy; never create runtime secrets in delivery."""
import json,os,secrets,shutil,subprocess,sys
from datetime import datetime
from pathlib import Path
root=Path(__file__).resolve().parents[1]
source=root.parent/'quality-guard-3.3-交付版'
target=root.parent/'_review'/('delivery-acceptance-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
shutil.copytree(source,target)
tests=subprocess.run([sys.executable,'-m','pytest','-q'],cwd=target,capture_output=True,text=True,encoding='utf8',errors='replace')
assert tests.returncode==0,tests.stdout+tests.stderr
probe=r'''
import json
from fastapi.testclient import TestClient
from app.main import app
from scripts.install_delivery_demo import install
with TestClient(app) as c:
    login=c.post('/api/auth/login',json={'username':'admin','password':__import__('os').environ['BOOTSTRAP_ADMIN_PASSWORD']})
    assert login.status_code==200
    c.headers['Authorization']='Bearer '+login.json()['access_token']
    installed=install();assert installed['installed']
    report=c.get('/api/tasks/'+str(installed['task_id'])+'/human-review').raise_for_status().json()
    assert report['progress']['ai_reviewed']==52 and report['progress']['human_reviewed']==0
    assert report['status']=='blocked'
    runs=c.get('/api/calibrations').raise_for_status().json()
    assert runs[0]['progress']==24 and runs[0]['mode']=='recorded'
    assert c.get('/api/calibrations/'+str(runs[0]['id'])+'/report?format=docx').status_code==200
    assert c.get('/').status_code==200
    assert install()['installed'] is False
    print(json.dumps({'health':c.get('/api/health').json(),'ai':52,'human':0,'offline_diagnostic':24,'idempotent':True}))
'''
env=os.environ.copy();env.update(DATABASE_URL='sqlite:///'+(target/'acceptance.db').as_posix(),BOOTSTRAP_ADMIN_PASSWORD=secrets.token_urlsafe(22),SCHEDULER_ENABLED='0',JWT_SECRET=secrets.token_urlsafe(48))
check=subprocess.run([sys.executable,'-c',probe],cwd=target,env=env,capture_output=True,text=True,encoding='utf8',errors='replace')
assert check.returncode==0,check.stdout+check.stderr
result={'test_output':tests.stdout,'isolated_install':json.loads(check.stdout.strip().splitlines()[-1]),'source_delivery_untouched':not (source/'data').exists()}
(root/'data/exports/3.3-交付验收/独立交付副本验收.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(result,ensure_ascii=True))
