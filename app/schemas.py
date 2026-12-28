import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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
        if not self.expected_refusal and not self.references:
            raise ValueError("非拒答题至少需要一条参考证据")
        if self.expected_refusal and self.references:
            raise ValueError("无依据拒答题应为空参考证据")
        if self.scenario == "positive" and not 1 <= len(self.references) <= 3:
            raise ValueError("正向问答需要 1—3 条参考证据")
        if self.scenario == "multihop" and len(self.references) < 2:
            raise ValueError("多跳问题至少需要两条证据")
        if self.scenario == "coreference" and not self.previous_question:
            raise ValueError("指代问题需要前一问")
        return self


class ConfigIn(Input):
    mode: Literal["fixture", "http"] = "fixture"
    base_url: str = "http://127.0.0.1:8765"
    api_key: str | None = Field(default=None, max_length=2000)
    timeout_seconds: float = Field(default=30, ge=0.1, le=300)
    concurrency: int = Field(default=2, ge=1, le=8)
    requests_per_second: float = Field(default=2, ge=0.1, le=20)
    knowledge_base_url: str = "http://127.0.0.1:8010"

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

    @model_validator(mode="after")
    def chunk_units(self):
        if self.chunk_size is not None and self.chunk_size_unit == "unknown":
            raise ValueError("填写 chunk_size 时必须声明单位；该值仅记录已有索引配置")
        if self.judge_model != "not_enabled_release_1" or self.judge_prompt != "not_enabled_release_1":
            raise ValueError("Release 1 尚未启用 LLM 裁判，不能保存为已生效裁判配置")
        return self
