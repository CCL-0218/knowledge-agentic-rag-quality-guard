"""Edit real screen recordings into a silent, captioned walkthrough (Pillow required)."""
import json
from pathlib import Path
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FFMPEG = ROOT.parent / '_review/video-tools/imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe'
BASE = ROOT / 'artifacts/demo'
OUT = ROOT.parent / 'quality-guard-3.2-delivery'
OUT.mkdir(exist_ok=True)
EDIT = BASE / 'edit'
EDIT.mkdir(exist_ok=True)
MAIN = json.loads((BASE / 'main-recording.json').read_text(encoding='utf8'))
FINAL = json.loads((BASE / 'current.json').read_text(encoding='utf8'))
W, H, FPS = 1920, 1200, 15
FONT = Path('C:/Windows/Fonts/msyh.ttc')
BOLD = Path('C:/Windows/Fonts/msyhbd.ttc')


def font(size, bold=False):
    return ImageFont.truetype(str(BOLD if bold else FONT), size)


def run(args):
    subprocess.run([str(FFMPEG), '-hide_banner', '-loglevel', 'error', '-y', *args], check=True)


def card(path, title, subtitle, footer):
    im = Image.new('RGB', (W, H), '#f3f6f7')
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 20, H), fill='#23735e')
    d.rounded_rectangle((130, 140, 270, 280), radius=32, fill='#153e44')
    d.text((165, 150), 'Q', font=font(86, True), fill='#d7ede0')
    d.text((130, 350), 'QUALITY GUARD / RELEASE 3.2', font=font(24, True), fill='#588072')
    d.text((125, 430), title, font=font(68, True), fill='#193f45')
    for i, line in enumerate(subtitle.split('\n')):
        d.text((130, 560+i*65), line, font=font(34), fill='#59737b')
    d.line((130, 925, W-130, 925), fill='#d7e3e2', width=2)
    d.text((130, 977), footer, font=font(26), fill='#7f9298')
    im.save(path)


def caption(path, title, text):
    im = Image.new('RGBA', (W, 130), '#12373ef7')
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, W, 3), fill='#88b99e')
    d.text((44, 18), title, font=font(28, True), fill='#e7f3ec')
    d.text((44, 67), text, font=font(25), fill='#b9cfd0')
    im.save(path)


# These timestamps refer to the genuine recording, not generated UI mockups.
SCENES = [
    (MAIN, 13, 9, '01 质量工作台', '按标准题集、运行、证据复核和报告四个步骤，完成质量闭环。'),
    (MAIN, 38, 8, '02 整洁的标准题集', '可评测、待对齐与已归档分开管理；业务资料保留，试验草稿不干扰日常操作。'),
    (MAIN, 49, 7, '03 标准题与参考证据', '核对问题、标准答案、场景及金标片段；支持搜索、分页与冻结版本。'),
    (MAIN, 82, 12, '04 创建可追溯的评测', '固定题集、top-k、重排和服务版本，启用已保存的真实千问裁判。'),
    (MAIN, 107, 8, '05 真实运行与进度', '逐题请求问答服务并调用裁判；本地样例用于验证流程，不代表生产业务效果。'),
    (MAIN, 123, 12, '06 统一质量政策', '召回≥90%、忠实度≥95%、相关性≥90%；Precision只观察，未知与故障阻断。'),
    (MAIN, 291, 10, '07 逐题结果', '查看单题评分和待复核状态；高均分不能掩盖未知、冲突或缺失证据。'),
    (MAIN, 311, 11, '08 回答与来源对照', '对照标准答案、实际回答、命中证据和评分理由，避免只看一个数字。'),
    (MAIN, 383, 9, '09 逐项证据核验', '事实引文、需求覆盖、专注程度与计算依据均可展开查看。'),
    (MAIN, 412, 9, '10 人工复核留痕', '人工意见独立保存，不改机器原分；本演示未代替业务人员签署验收。'),
]


def encode_still(image, output, seconds):
    run(['-loop', '1', '-framerate', str(FPS), '-i', str(image), '-t', str(seconds),
         '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-threads', '2',
         '-pix_fmt', 'yuv420p', '-r', str(FPS), str(output)])


def main():
    # Add the final polished dashboard/archive captures after observing them.
    for c in FINAL.get('chapters', []):
        if '最终看板' in c['title']:
            SCENES.append((FINAL, c['start']+2, 10, '11 透明的评分覆盖率', '看板展示有效覆盖、有效分母与未知数；不同规则版本不混作同口径趋势。'))
        elif '最终归档' in c['title']:
            SCENES.append((FINAL, c['start']+2, 10, '12 报告归档', '按题集、时间和门禁检索历史记录，查看摘要并进入报告与证据。'))
    SCENES.append((MAIN, 572, 11, '13 导出与交付', '支持Word与JSON报告；门禁、有效样本和待处理问题完整保留。'))
    intro, outro = EDIT/'intro.png', EDIT/'outro.png'
    card(intro, '质量卫士 · 实际操作演示', '标准题集 → 评测 → 证据复核 → 质量门禁 → 报告\n本地问答样例 × 真实千问裁判', '真实页面录制 · 剪去等待 · 中文说明 · 无旁白与音乐')
    card(outro, '有依据，才有质量结论。', '未知分数不填零，也不自动放行。\n正式人工验收仍由业务人员完成。', '当前为人工复核试运行版；业务校准与完整生产联调仍需完成。')
    clips, timeline, previews = [], [], []
    first = EDIT/'clip-00.mp4'; encode_still(intro, first, 4); clips.append(first)
    elapsed = 4.
    for i, (source, start, duration, title, text) in enumerate(SCENES, 1):
        overlay = EDIT/f'caption-{i:02}.png'; caption(overlay, title, text)
        clip, preview = EDIT/f'clip-{i:02}.mp4', EDIT/f'preview-{i:02}.png'
        run(['-ss', str(start+1), '-i', source['output'], '-frames:v', '1', '-update', '1', str(preview)])
        previews.append(preview)
        run(['-ss', str(start), '-i', source['output'], '-loop', '1', '-framerate', str(FPS), '-i', str(overlay),
             '-filter_complex', f'[0:v]fps={FPS},scale={W}:{H},setsar=1[b];[b][1:v]overlay=0:{H-130}:shortest=1,format=yuv420p[v]',
             '-map', '[v]', '-t', str(duration), '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23',
             '-threads', '2', '-r', str(FPS), str(clip)])
        clips.append(clip); timeline.append({'start': elapsed, 'duration': duration, 'title': title, 'caption': text})
        elapsed += duration
        print(f'Edited {i}/{len(SCENES)}: {title}', flush=True)
    last = EDIT/'clip-end.mp4'; encode_still(outro, last, 5); clips.append(last)
    concat = EDIT/'concat.txt'
    concat.write_text('\n'.join("file '"+p.as_posix()+"'" for p in clips), encoding='utf8')
    final = OUT/'质量卫士3.2-操作演示.mp4'
    run(['-f', 'concat', '-safe', '0', '-i', str(concat), '-c', 'copy', '-movflags', '+faststart', str(final)])
    (OUT/'演示视频章节.json').write_text(json.dumps(timeline, ensure_ascii=False, indent=2), encoding='utf8')
    poster = Image.open(previews[0]).convert('RGB'); poster.thumbnail((1280, 800)); poster.save(OUT/'演示视频预览.jpg', quality=90)
    sheet = Image.new('RGB', (1280, ((len(previews)+2)//3)*290), '#e9efef')
    d = ImageDraw.Draw(sheet)
    for i, path in enumerate(previews):
        im = Image.open(path).convert('RGB'); im.thumbnail((414, 258))
        x, y = (i%3)*426, (i//3)*290
        sheet.paste(im, (x, y)); d.text((x+10, y+260), str(i+1), font=font(18), fill='#264e4a')
    sheet.save(EDIT/'contact-sheet.jpg', quality=88)
    print('Saved: '+str(final), flush=True)


if __name__ == '__main__':
    main()
