"""Build a local source/runtime bundle with explicit roots; never copies live data."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT.parent / ('quality-guard-3.2.0-rc1-' + datetime.now().strftime('%Y%m%d-%H%M%S'))
ROOT_FILES = ['README.md', 'requirements.txt', 'run.py', 'start-background.ps1', 'start.ps1',
              'compose.yaml', 'Dockerfile', '.gitignore', '.dockerignore', '.env.example', 'pytest.ini']
DIRS = ['app', 'docs', 'fixtures', 'corpora', 'scripts', 'tests']


def main():
    TARGET.mkdir(exist_ok=False)
    for name in ROOT_FILES:
        if (ROOT / name).is_file():
            shutil.copy2(ROOT / name, TARGET / name)
    for name in DIRS:
        shutil.copytree(ROOT / name, TARGET / name, ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '*.log', '*.db'))
    # The browser can run without rebuilding; node_modules are not distributed.
    shutil.copytree(ROOT / 'frontend', TARGET / 'frontend',
                    ignore=shutil.ignore_patterns('node_modules', '__pycache__', '*.log'))
    if (TARGET / 'data').exists() or (TARGET / '.env').exists():
        raise RuntimeError('Private runtime files must not be packaged')
    manifest = {p.relative_to(TARGET).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in TARGET.rglob('*') if p.is_file()}
    (TARGET / 'release-manifest.json').write_text(json.dumps({'version': '3.2.0-rc1',
        'release_policy': 'human_review_required', 'files_sha256': manifest}, ensure_ascii=False, indent=2), encoding='utf8')
    print(TARGET)
    print(f'{len(manifest)} files; no live database, login file, configuration key, API key, .env or node_modules.')


if __name__ == '__main__':
    main()
