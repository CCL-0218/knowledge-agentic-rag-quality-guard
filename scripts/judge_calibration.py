"""Export a task's v2 scores for blinded human review; summarize agreement after review.

No model calls. Files contain evaluation content: keep them in data/, not Git.
"""
import argparse
import csv
import json
from pathlib import Path
from statistics import mean
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.db import Evaluation, Result, Session
from sqlalchemy import select


def export(task_id):
    with Session() as db:
        task = db.get(Evaluation, task_id)
        if task is None:
            raise SystemExit('Task not found')
        results = db.scalars(select(Result).where(Result.evaluation_id == task_id)).all()
        records = [{'result_id': r.id, 'task_id': task_id, 'question': r.payload['case']['question'],
                    'answer': r.payload['response']['answer'],
                    'contexts': json.dumps((r.payload['response'].get('attempts') or [{}])[-1].get('contexts', []), ensure_ascii=False),
                    'human_faithfulness': '', 'human_relevancy': '', 'reviewer': '', 'notes': ''} for r in results]
        scores = {str(r.id): {'rubric_version': r.payload.get('judge', {}).get('rubric_version'),
                              'faithfulness': r.payload['metrics'].get('faithfulness'),
                              'relevancy': r.payload['metrics'].get('relevancy')} for r in results}
    if not records:
        raise SystemExit('Task has no results')
    dest = ROOT / 'data' / f'judge-human-review-{task_id}.csv'
    with dest.open('x', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    with dest.with_suffix('.scores.json').open('x', encoding='utf8') as f:
        json.dump(scores, f, ensure_ascii=False, indent=2)
    print('Created blinded human-review CSV and separate model scores in data/.')


def compare(path):
    path = path.resolve()
    if not path.is_relative_to((ROOT / 'data').resolve()):
        raise SystemExit('Use a review CSV inside project data/')
    scores = json.loads(path.with_suffix('.scores.json').read_text(encoding='utf8'))
    with path.open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    if len({r['result_id'] for r in rows}) != len(rows):
        raise SystemExit('Duplicate result IDs')
    report = {'purpose': 'agreement with entered human ratings; not ground-truth accuracy', 'metrics': {}}
    for metric in ('faithfulness', 'relevancy'):
        differences = []
        for row in rows:
            value = row['human_' + metric].strip()
            if not value:
                continue
            if not row['reviewer'].strip():
                raise SystemExit('Every human score requires a reviewer identifier')
            human = float(value)
            if not 0 <= human <= 1:
                raise SystemExit('Human scores must be finite values in [0,1]')
            model = scores[row['result_id']][metric]
            if model is not None:
                differences.append(abs(model - human))
        report['metrics'][metric] = {'paired_samples': len(differences),
            'mae': mean(differences) if differences else None,
            'within_0_1_fraction': mean(d <= .1 for d in differences) if differences else None,
            'note': 'Agreement only on scored pairs; review unknowns separately.'}
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest='command', required=True)
    sub.add_parser('export').add_argument('task_id', type=int)
    sub.add_parser('compare').add_argument('file', type=Path)
    args = cli.parse_args()
    export(args.task_id) if args.command == 'export' else compare(args.file)
