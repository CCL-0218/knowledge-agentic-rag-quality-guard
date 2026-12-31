"""Capture only the explicitly selected browser window; no audio or music."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--title', required=True)
    parser.add_argument('--seconds', type=int, default=600)
    parser.add_argument('--desktop', action='store_true', help='Use only while selected application covers the display.')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root.parent / '_review' / 'video-tools'))
    import imageio_ffmpeg
    base = root / 'artifacts' / 'demo'
    base.mkdir(parents=True, exist_ok=True)
    folder = base / time.strftime('take-%Y%m%d-%H%M%S')
    folder.mkdir(parents=True, exist_ok=True)
    stop = folder / 'stop-recording'
    if stop.exists():
        raise SystemExit('Stop marker already exists; preserve old recording and choose a fresh session.')
    output = folder / 'quality-guard-demo-raw.mp4'
    if output.exists():
        raise SystemExit('Recording already exists; do not overwrite it.')
    command = [imageio_ffmpeg.get_ffmpeg_exe(), '-hide_banner', '-loglevel', 'warning',
        '-f', 'gdigrab', '-framerate', '15', '-draw_mouse', '1', '-i', 'desktop' if args.desktop else 'title=' + args.title,
        '-t', str(args.seconds), '-vf', 'pad=ceil(iw/2)*2:ceil(ih/2)*2',
        '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '22', '-pix_fmt', 'yuv420p',
        '-movflags', '+faststart', str(output)]
    with (folder / 'capture.log').open('w', encoding='utf8') as log:
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=log, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        status = {'started_epoch': time.time(), 'output': str(output), 'pid': proc.pid, 'title': args.title}
        (folder / 'recording.json').write_text(json.dumps(status, ensure_ascii=False), encoding='utf8')
        (base / 'current.json').write_text(json.dumps({**status, 'folder': str(folder)}, ensure_ascii=False), encoding='utf8')
        print('Recording selected browser window.', flush=True)
        while proc.poll() is None and not stop.exists():
            time.sleep(.25)
        if proc.poll() is None:
            proc.communicate(input=b'q', timeout=30)
        if proc.returncode:
            raise SystemExit(f'FFmpeg capture failed ({proc.returncode}); see artifacts/demo/capture.log')
    print('Saved: ' + str(output), flush=True)


if __name__ == '__main__':
    main()
