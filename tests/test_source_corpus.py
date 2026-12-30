import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest

from app.corpus import ROOT, manifest
from app.schemas import CaseIn
from app.metrics import retrieval_metrics
from test_release1 import ds, task_body

pytestmark = pytest.mark.skipif(not (ROOT / "manifest.json").is_file(), reason="Optional private corpus is not included in the GitHub source release")


def test_sources_and_every_quote_are_traceable():
    data=manifest()
    assert len(data['documents'])==11 and data['case_count']==64
    docs={d['source_id']:d for d in data['documents']}
    for d in docs.values():
        assert hashlib.sha256((ROOT/'originals'/d['filename']).read_bytes()).hexdigest()==d['sha256']
    cases=json.loads((ROOT/'cases.json').read_text(encoding='utf8'))
    assert Counter(c['scenario'] for c in cases)=={'positive':40,'multihop':12,'refusal':6,'coreference':6}
    assert len({c['external_id'] for c in cases})==64
    for c in cases:
        CaseIn.model_validate(c)
        assert not c['references'] and c['reference_status']=='source_only'
        for e in c['source_evidence']:
            text=(ROOT/docs[e['source_id']]['text_file']).read_text(encoding='utf8')
            assert text[e['start_offset']:e['end_offset']]==e['quote']
        if c['scenario']=='multihop':
            assert len({e['source_id'] for e in c['source_evidence']})>=2
    assert any('陪产假' in c['question'] and '15' in c['ground_truth'] and not c['expected_refusal'] for c in cases)


def test_load_pending_export_and_block_fake_scores(client,admin):
    r=client.post('/api/corpora/guanglian-v1/load',headers=admin)
    assert r.status_code==201,r.text
    id=r.json()['dataset_id']
    assert client.post('/api/corpora/guanglian-v1/load',headers=admin).json()['dataset_id']==id
    dataset=next(d for d in client.get('/api/datasets',headers=admin).json() if d['id']==id)
    assert dataset['pending_reference_count']==64
    rows=client.get(f'/api/datasets/{id}/export',headers=admin).json()
    assert len(rows)==64 and rows[0]['source_evidence'][0]['quote']
    r=client.post('/api/evaluations',headers=admin,json=task_body(id))
    assert r.status_code==422 and '对齐' in r.text
    assert client.get('/api/corpora/guanglian-v1/download/ingestion',headers=admin).status_code==200
    assert client.get('/api/corpora/guanglian-v1/download/mapping',headers=admin).status_code==200
    assert client.get('/api/corpora/guanglian-v1/download/other',headers=admin).status_code==404
    metrics=retrieval_metrics(rows[0],{'status':'answered','attempts':[]},5)
    assert metrics['recall'] is None and metrics['retrieval_status']=='pending_reference_mapping'


def test_original_evidence_roundtrip_and_mapping_validation(client,admin):
    id=client.post('/api/corpora/guanglian-v1/load',headers=admin).json()['dataset_id']
    content=client.get(f'/api/datasets/{id}/export?format=csv',headers=admin).text
    copy=ds(client,admin,'portable-source-corpus')['id']
    r=client.post(f'/api/datasets/{copy}/import',headers=admin,json={'format':'csv','content':content})
    assert r.json()['success_count']==64,r.text
    case=client.get(f'/api/datasets/{id}/cases',headers=admin).json()[0]
    data={k:v for k,v in case.items() if k!='id'}
    data.update(reference_status='mapped',references=[{'doc_id':'GL-PRD-2024-017','chunk_id':'source-1234'}],reference_chunk_ids=['source-1234'])
    assert client.put(f"/api/datasets/{id}/cases/{case['id']}",headers=admin,json=data).status_code==422
    data.update(references=[{'doc_id':'00000000-0000-4000-8000-000000000011','chunk_id':'00000000-0000-4000-8000-000000000012'}],reference_chunk_ids=['00000000-0000-4000-8000-000000000012'])
    assert client.put(f"/api/datasets/{id}/cases/{case['id']}",headers=admin,json=data).status_code==200
    new=client.get(f'/api/datasets/{id}/cases',headers=admin).json()[0]
    assert new['source_evidence']==case['source_evidence'] and new['reference_status']=='mapped'


def test_source_status_cannot_bypass_with_invalid_or_missing_refs(client,admin):
    id=client.post('/api/corpora/guanglian-v1/load',headers=admin).json()['dataset_id']
    case=client.get(f'/api/datasets/{id}/cases',headers=admin).json()[0]
    data={k:v for k,v in case.items() if k!='id'}
    data['reference_status']='mapped'
    assert client.put(f"/api/datasets/{id}/cases/{case['id']}",headers=admin,json=data).status_code==422
    data['reference_status']='source_only'
    data['references']=[{'doc_id':'d','chunk_id':'c'}]
    assert client.put(f"/api/datasets/{id}/cases/{case['id']}",headers=admin,json=data).status_code==422
