"""Portable, line-aware case import/export. No implicit upsert or ID guessing."""
import csv
import io
import json

from pydantic import ValidationError
from .schemas import CaseIn

FIELDS = ["external_id", "question", "ground_truth", "reference_chunk_ids", "references", "scenario", "expected_refusal", "previous_question", "history", "rationale", "evidence_preview", "source_corpus_id", "reference_status", "source_evidence"]
JSON_FIELDS = {"reference_chunk_ids", "references", "history", "evidence_preview", "source_evidence"}


def export_content(cases, format):
    rows = [{k: c.get(k, [] if k in JSON_FIELDS else "mapped" if k == "reference_status" else "") for k in FIELDS} for c in cases]
    if format == "json":
        return json.dumps(rows, ensure_ascii=False, indent=2), "application/json"
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=FIELDS)
    writer.writeheader()
    for row in rows:
        writer.writerow({k: json.dumps(v, ensure_ascii=False) if k in JSON_FIELDS else v for k, v in row.items()})
    return "\ufeff" + output.getvalue(), "text/csv; charset=utf-8"


def parse_content(content, format):
    content = content.lstrip("\ufeff")
    errors, rows = [], []
    try:
        if format == "csv":
            reader = csv.DictReader(io.StringIO(content, newline=""))
            if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames) or not {"question", "ground_truth"}.issubset(reader.fieldnames):
                raise ValueError("CSV 需要不重复的字段名及 question、ground_truth 列")
            while True:
                start_line = reader.line_num + 1
                try:
                    row = next(reader)
                except StopIteration:
                    break
                rows.append((start_line, row))
        elif format == "jsonl":
            for line_no, line in enumerate(content.splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    rows.append((line_no, json.loads(line)))
                except ValueError:
                    errors.append({"row": line_no, "error": "JSONL 语法错误"})
        else:
            parsed = json.loads(content)
            if not isinstance(parsed, list):
                raise ValueError("JSON 顶层必须为样例数组")
            rows = list(enumerate(parsed, 1))
    except (ValueError, csv.Error) as exc:
        return [], [{"row": getattr(exc, "lineno", 1), "error": "文件格式错误，请使用模板；" + str(exc)[:180]}]
    if len(rows) + len(errors) > 5000:
        return [], [{"row": 1, "error": "单次导入最多 5000 条，请拆分文件"}]
    valid = []
    for line, row in rows:
        try:
            if not isinstance(row, dict):
                raise ValueError("样例必须为对象")
            row = dict(row)
            if format == "csv":
                row = {k: v for k, v in row.items() if v != ""}
                for k in JSON_FIELDS & row.keys():
                    row[k] = json.loads(row[k])
                if "expected_refusal" in row:
                    value = row["expected_refusal"].lower()
                    if value not in {"true", "false", "1", "0"}:
                        raise ValueError("expected_refusal 只能为 true/false 或 1/0")
                    row["expected_refusal"] = value in {"true", "1"}
            case = CaseIn.model_validate(row).model_dump()
            valid.append((line, case))
        except ValidationError as exc:
            error = "; ".join(".".join(map(str, e["loc"])) + ":" + e["msg"] for e in exc.errors(include_input=False, include_context=False))
            errors.append({"row": line, "error": error[:1000]})
        except (ValueError, TypeError, AttributeError):
            errors.append({"row": line, "error": "样例字段或数组格式错误，请按模板填写"})
    return valid, errors
