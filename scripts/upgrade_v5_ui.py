from pathlib import Path
p=Path(__file__).resolve().parents[1]/'frontend/src/workflow.js'
s=p.read_text(encoding='utf8')
s=s.replace('推荐：证据核验评分 v4','推荐：逐段证据核验 v5').replace('v4 将事实核验','v5 由程序完整划分回答，再将事实核验')
s=s.replace('<option value="quality-judge-evidence-v4">证据核验 v4（来源标题识别 · 推荐）</option>', '<option value="quality-judge-evidence-v5">逐段核验 v5（完整覆盖 · 推荐）</option><option value="quality-judge-evidence-v4">证据核验 v4（历史规则）</option>')
p.write_text(s,encoding='utf8')
p=Path(__file__).resolve().parents[1]/'frontend/src/release2.js'
s=p.read_text(encoding='utf8').replace('GATE_LABELS[dashPoint.gate_status]||"未启用"','gateTitle(dashPoint.gate)')
p.write_text(s,encoding='utf8')
