"""Versioned structural heading handling. Never removes arbitrary prose."""
import json
import re

from . import judge_v3

VERSION = 'quality-judge-evidence-v4'
HEADINGS = {'育儿假', '带薪年休假', '病假', '婚假', '护理假', '事假', '丧假', '公司福利假',
            '审批权限', '适用范围', '申请流程', '注意事项', '说明', '回答', '结论'}
stages = json.loads(judge_v3.PROMPT)
stages['evidence'] += '\n独立章节标题（如婚假、病假、审批权限）不算事实。不要把标题中的短词作为claim后又在正文claim中重复包含它。正文数字、条件与额外承诺必须保留并核验。'
PROMPT = json.dumps(stages, ensure_ascii=False, sort_keys=True)


def calculate(facts, topical, conflict, answer, contexts):
    exclusions = []
    normalized = answer
    # Only a small explicit set of nominal labels, separated by a blank line,
    # is eligible. It must exactly match an actual source paragraph heading.
    match = re.match(r'^\s*([^\n]+)\r?\n\s*\r?\n', answer)
    if match:
        heading = match[1].strip()
        label = heading.rstrip('：:')
        source = next((i for i, c in enumerate(contexts)
                       if re.match(r'^\s*' + re.escape(heading) + r'\r?\n\s*\r?\n', c['text'])), None)
        if label in HEADINGS and source is not None:
            begin, end = match.span(1)
            normalized = answer[:begin] + ' '*(end-begin) + answer[end:]
            exclusions.append({'kind': 'source_heading', 'quote': heading, 'context_index': source})
            facts = {'claims': [c for c in facts['claims'] if c['claim'].strip() != heading]}
            topical = {**topical, 'requirements': [dict(r) for r in topical['requirements']]}
            for req in topical['requirements']:
                quote = req['answer_quote']
                if req['coverage'] != 'missing' and quote and quote in answer:
                    start = answer.index(quote)
                    req['answer_quote'] = normalized[start:start+len(quote)]
    result = judge_v3.calculate(facts, topical, conflict, normalized, contexts)
    result.update(rubric_version=VERSION, format_exclusions=exclusions)
    if result.get('assessment'):
        for req in result['assessment']['requirements']:
            quote = req['answer_quote']
            if quote and quote in normalized:
                start = normalized.index(quote)
                req['answer_quote'] = answer[start:start+len(quote)]
    return result


async def grade(config, case, response, contexts, secret, transport=None):
    return await judge_v3.grade(config, case, response, contexts, secret, transport, calculator=calculate)
