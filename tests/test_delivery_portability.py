from app.db import Session,Evaluation,Audit
from app.human_review import state
from scripts.install_delivery_demo import install
from sqlalchemy import select

def test_portable_install_is_idempotent_historical_and_not_human_approval(client,admin):
    result=install()
    assert result['installed'] and result['ai_reviews']==52
    with Session() as db:
        task=db.get(Evaluation,result['task_id'])
        report=state(db,task)
        assert task.snapshot['recorded_demo'] is True
        assert report['progress']['ai_reviewed']==52
        assert report['progress']['human_reviewed']==0
        assert report['status']=='blocked'
        assert any('历史演示' in r for r in report['blockers'])
        assert not list(db.scalars(select(Audit).where(Audit.action=='result.human_review')))
    assert install()['installed'] is False
    output=client.get(f"/api/evaluations/{result['task_id']}/report",headers=admin)
    assert output.status_code==200
    text=output.text
    assert 'api_key_encrypted' not in text
