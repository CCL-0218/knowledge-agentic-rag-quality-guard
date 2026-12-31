import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator

SCENARIOS = ("positive", "multihop", "refusal", "coreference")


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Login(Input):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=128)


class UserIn(Input):
    username: str = Field(min_length=2, max_length=80, pattern=r"^[\w.-]+$")
    password: str = Field(min_length=10, max_length=128)
    role: Literal["admin", "engineer", "business"]


class DatasetIn(Input):
    name: str = Field(min_length=1, max_length=100)
    kb_id: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=3000)
    corpus_revision: str = Field(min_length=1, max_length=200)


class Reference(Input):
    doc_id: str = Field(min_length=1, max_length=256)
    chunk_id: str = Field(min_length=1, max_length=256)

    @field_validator("doc_id", "chunk_id")
    @classmethod
    def identifier(cls, value):
        if not re.fullmatch(r"[\w.:-]+", value):
            raise ValueError("片段和文档 ID 仅允许字母、数字、下划线、点、冒号、连字符")
        return value


class SourceEvidence(Input):
    evidence_id: str = Field(min_length=1, max_length=100)
    source_id: str = Field(min_length=1, max_length=100)
    source_file: str = Field(min_length=1, max_length=200)
    source_version: str = Field(default="", max_length=80)
    location: str = Field(min_length=1, max_length=300)
    quote: str = Field(min_length=1, max_length=6000)
    start_offset: int = Field(ge=0)
    end_offset: int = Field(gt=0)


class CaseIn(Input):
    external_id: str = Field(default="", max_length=80)
    question: str = Field(min_length=1, max_length=1000)
    ground_truth: str = Field(min_length=1, max_length=10000)
    reference_chunk_ids: list[str] = Field(default_factory=list, max_length=100)
    references: list[Reference] = Field(default_factory=list, max_length=100)
    scenario: Literal["positive", "multihop", "refusal", "coreference"] = "positive"
    expected_refusal: bool = False
    previous_question: str = Field(default="", max_length=1000)
    evidence_preview: list[dict] = Field(default_factory=list, max_length=100)
    history: list["HistoryMessage"] = Field(default_factory=list, max_length=30)
    rationale: str = Field(default="", max_length=5000)
    source_corpus_id: str = Field(default="", max_length=100)
    reference_status: Literal["mapped", "source_only"] = "mapped"
    source_evidence: list[SourceEvidence] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def consistent(self):
        ids = [r.chunk_id for r in self.references]
        if len(set((r.doc_id, r.chunk_id) for r in self.references)) != len(self.references):
            raise ValueError("参考证据不能重复")
        if self.reference_chunk_ids and set(ids) != set(self.reference_chunk_ids):
            raise ValueError("reference_chunk_ids 必须与 references 中的片段一致；请补充文档 ID")
        self.reference_chunk_ids = list(dict.fromkeys(ids))
        if self.expected_refusal != (self.scenario == "refusal"):
            raise ValueError("边界拒答场景与期望拒答标记必须一致")
        pending = self.reference_status == "source_only"
        if pending and (self.references or not self.source_corpus_id):
            raise ValueError("待对齐题必须声明语料 ID，实际检索片段需在对齐完成后填写")
        if not self.expected_refusal and not (self.source_evidence if pending else self.references):
            raise ValueError("非拒答题至少需要一条参考证据")
        if self.expected_refusal and self.references:
            raise ValueError("无依据拒答题应为空参考证据")
        evidence_count = len(self.source_evidence if pending else self.references)
        if self.scenario == "positive" and not 1 <= evidence_count <= 3:
            raise ValueError("正向问答需要 1—3 条参考证据")
        if self.scenario == "multihop" and evidence_count < 2:
            raise ValueError("多跳问题至少需要两条证据")
        if self.source_corpus_id and not pending:
            from uuid import UUID
            try:
                for r in self.references:
                    UUID(r.doc_id)
                    UUID(r.chunk_id)
            except ValueError:
                raise ValueError("资料题集需绑定第一组实际文档与子块 UUID，原文定位编号不能用于评分")
        if self.history:
            questions = [m.content for m in self.history if m.role == "user"]
            if not questions:
                raise ValueError("对话历史至少包含一条用户问题")
            if self.previous_question and self.previous_question != questions[-1]:
                raise ValueError("前一问必须与 history 中最后一条用户问题一致")
            self.previous_question = questions[-1]
        if self.scenario == "coreference" and not self.previous_question:
            raise ValueError("指代问题需要前一问")
        return self


class IndexBinding(Input):
    kb_id: str = Field(min_length=1, max_length=80)
    index_revision: str = Field(min_length=1, max_length=200)
    chunk_size: int = Field(ge=1, le=10000)
    chunk_size_unit: Literal["characters", "tokens"]
    confirmation: str = Field(min_length=1, max_length=300)


class IndexMapping(Input):
    kb_id: str = Field(min_length=1, max_length=80)
    index_revision: str = Field(min_length=1, max_length=200)
    references_by_case: dict[str, list[Reference]]


class ConfigIn(Input):
    mode: Literal["fixture", "http"] = "fixture"
    base_url: str = "http://127.0.0.1:8765"
    api_key: str | None = Field(default=None, max_length=2000)
    timeout_seconds: float = Field(default=30, ge=0.1, le=300)
    concurrency: int = Field(default=2, ge=1, le=8)
    requests_per_second: float = Field(default=2, ge=0.1, le=20)
    knowledge_base_url: str = "http://127.0.0.1:8010"
    authorized_kb_ids: list[str] = Field(default_factory=list, max_length=100)
    index_bindings: list[IndexBinding] = Field(default_factory=list, max_length=100)

    @field_validator("base_url", "knowledge_base_url")
    @classmethod
    def url(cls, value):
        p = urlsplit(value)
        if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password or p.query or p.fragment:
            raise ValueError("请输入无账号、查询参数和片段的 HTTP(S) 服务地址")
        return value.rstrip("/")


class QueryIn(Input):
    kb_id: str = Field(min_length=1, max_length=80)
    question: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=20)
    rerank_enabled: bool = True
    previous_question: str = Field(default="", max_length=1000)


class TaskIn(Input):
    dataset_id: int
    top_k: int = Field(default=5, ge=1, le=20)
    rerank_enabled: bool = True
    brain_version: str = Field(min_length=1, max_length=200)
    index_revision: str = Field(min_length=1, max_length=200)
    chunk_size: int | None = Field(default=None, ge=1, le=10000)
    chunk_size_unit: Literal["characters", "tokens", "unknown"] = "unknown"
    judge_model: str = Field(default="not_enabled_release_1", max_length=200)
    judge_prompt: str = Field(default="not_enabled_release_1", max_length=200)
    acknowledge_fixture: bool = False
    version_id: int | None = None
    judge_enabled: bool = False
    index_mapping: IndexMapping | None = None

    @model_validator(mode="after")
    def chunk_units(self):
        if self.chunk_size is not None and self.chunk_size_unit == "unknown":
            raise ValueError("填写 chunk_size 时必须声明单位；该值仅记录已有索引配置")
        if not self.judge_enabled and (self.judge_model != "not_enabled_release_1" or self.judge_prompt != "not_enabled_release_1"):
            raise ValueError("Release 1 尚未启用 LLM 裁判，不能保存为已生效裁判配置")
        return self


class HistoryMessage(Input):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=5000)


class FreezeIn(Input):
    label: str = Field(default="", max_length=100)


class CopyVersionIn(Input):
    name: str = Field(min_length=1, max_length=100)


class ImportIn(Input):
    format: Literal["csv", "json", "jsonl"]
    content: str = Field(max_length=5_000_000)


class JudgeConfigIn(Input):
    enabled: bool = False
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    api_key: str | None = Field(default=None, max_length=2000)
    model: str = Field(default="", max_length=200)
    prompt_version: Literal["quality-judge-v1", "quality-judge-strict-v1", "quality-judge-evidence-v2", "quality-judge-evidence-v3", "quality-judge-evidence-v4", "quality-judge-evidence-v5"] = "quality-judge-v1"
    provider_revision: str = Field(default="unverified", min_length=1, max_length=200)
    timeout_seconds: float = Field(default=30, ge=.1, le=120)
    max_tokens: int = Field(default=1500, ge=256, le=4000)
    temperature: Literal[0] = 0

    @field_validator("base_url")
    @classmethod
    def url(cls, value):
        return ConfigIn.url(value)

    @model_validator(mode="after")
    def configured(self):
        if self.enabled and not self.model.strip():
            raise ValueError("启用裁判前请填写实际模型名")
        return self


class RetryIn(Input):
    kind: Literal["query", "judge"] = "query"
    result_ids: list[int] = Field(default_factory=list, max_length=500)


class AnnotationIn(Input):
    category: Literal["unclassified", "missed_retrieval", "misranking", "hallucination", "over_refusal", "false_answer", "other"]
    note: str = Field(default="", max_length=3000)


class GateConfigIn(Input):
    """R3 US21: four required metric thresholds, no implicit sample thresholds."""
    enabled: bool = False
    policy: Literal['four_metric_v1', 'unified_v2'] = 'four_metric_v1'
    thresholds: dict[str, float] = Field(default_factory=dict)
    minimum_scored_samples: int = Field(default=1, ge=1, le=100000)
    minimum_refusal_samples: int = Field(default=5, ge=1, le=10000)
    refusal_correct_rate: float = Field(default=.95, ge=0, le=1, allow_inf_nan=False)

    @field_validator("thresholds")
    @classmethod
    def threshold_range(cls, value):
        for key, score in value.items():
            if key not in ("recall", "precision", "faithfulness", "relevancy"):
                raise ValueError("门禁指标仅支持 recall、precision、faithfulness、relevancy")
            if not 0 <= score <= 1:
                raise ValueError("门禁阈值必须在 0—1 之间")
        return value

    @model_validator(mode="after")
    def valid_metrics(self):
        required = {"recall", "precision", "faithfulness", "relevancy"}
        if self.policy == 'unified_v2':
            required.remove('precision')
        if self.enabled and set(self.thresholds) != required:
            raise ValueError("门禁阈值须与政策一致：统一政策为召回/忠实度/相关性，历史政策包含精确率")
        return self


class ArchiveQueryIn(Input):
    dataset_id: int | None = Field(default=None, ge=1)
    version_id: int | None = Field(default=None, ge=1)
    start: str | None = None
    end: str | None = None
    gate_status: Literal["pass", "fail", "inconclusive", "disabled"] | None = None
    task_status: Literal["queued", "running", "completed", "completed_with_errors", "failed", "interrupted"] | None = None
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class ExperimentVariantIn(Input):
    label: str = Field(min_length=1, max_length=100)
    value: StrictInt | StrictBool = 0
    index_revision: str = Field(default="", max_length=200)
    chunk_size_unit: Literal["characters", "tokens"] = "characters"
    kb_id: str = Field(default="", max_length=80)
    reference_mapping: dict[str, list[Reference]] = Field(default_factory=dict, max_length=5000)


class ExperimentIn(Input):
    name: str = Field(min_length=1, max_length=120)
    baseline_task_id: int
    variable: Literal["top_k", "rerank_enabled", "chunk_size"]
    variants: list[ExperimentVariantIn] = Field(min_length=1, max_length=12)
    rationale: str = Field(default="", max_length=3000)

    @model_validator(mode="after")
    def distinct(self):
        if len({v.label for v in self.variants}) != len(self.variants):
            raise ValueError("实验组名称不能重复")
        values = [json_value(v.value) for v in self.variants]
        if len(set(values)) != len(values):
            raise ValueError("实验组参数值不能重复")
        return self


def json_value(value):
    return str(value)


class ExperimentConclusionIn(Input):
    recommendation: str = Field(min_length=1, max_length=120)
    conclusion: str = Field(min_length=1, max_length=5000)
    limitations: str = Field(default="", max_length=3000)


class ScheduleIn(TaskIn):
    name: str = Field(min_length=1, max_length=120)
    version_id: int = Field(gt=0)
    frequency: Literal["daily", "weekly"] = "daily"
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    hour: int = Field(ge=0, le=23)
    minute: int = Field(ge=0, le=59)
    enabled: bool = True

    @model_validator(mode="after")
    def schedule_time(self):
        if self.frequency == "weekly" and self.day_of_week is None:
            raise ValueError("每周计划必须填写 day_of_week（0=周一，6=周日）")
        if self.frequency == "daily" and self.day_of_week is not None:
            raise ValueError("每日计划不应填写 day_of_week")
        return self


class ScheduleToggleIn(Input):
    enabled: bool


class ShareIn(Input):
    evaluation_id: int
    expires_hours: int = Field(default=72, ge=1, le=720)


CaseIn.model_rebuild()
ConfigIn.model_rebuild()
TaskIn.model_rebuild()
