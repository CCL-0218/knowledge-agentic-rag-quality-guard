import json
from pathlib import Path
import sys
import time

path = Path(__file__).resolve().parents[1] / 'artifacts' / 'demo' / 'current.json'
meta = json.loads(path.read_text(encoding='utf8'))
meta.setdefault('chapters', []).append({'start': time.time()-meta['started_epoch'],
    'title': sys.argv[1], 'caption': sys.argv[2]})
path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf8')
print('Chapter marked: ' + sys.argv[1])
