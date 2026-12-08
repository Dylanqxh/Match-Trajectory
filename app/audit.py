"""Context-isolated claim audit.

The full review sees the whole draft. That is good for readability and fit, but
it can let a fluent paragraph hide one sentence that expands the candidate's
role or delivery status. This module selects a few high-risk claims, gives each
one only its own text and the evidence it cites, and turns the structured
verdict into ordinary ``Issue`` objects.

It never confirms a fact. A quote that is not present in the cited evidence is
rejected, and every failure degrades to a warning rather than blocking delivery.
"""

import hashlib
import re
from typing import Literal

from pydantic import Field

from app.generation_models import Claim, Evidence, Issue, Review
from app.models import StrictModel

AUDIT_PREAMBLE = (
    "你是逐条事实核查员。只判断 claim.text 是否被所列 evidence 支持，不评价写作质量，"
    "不补充新事实，不把岗位要求当作候选人经历。"
    "如果原文只写了参与、协助或局部模块，candidate 不能写成主导、独立负责或整个项目。"
    "如果原文写了未上线、试运行或未发布，candidate 不能写成正式上线或已发布。"
    "quote 必须逐字复制 evidence.text 中的一段原文；没有可引用的原文时 quote 留空，并把 verdict 降为 weak。"
)

RESPONSIBILITY = (
    "主导", "负责", "带领", "独立负责", "独立完成", "负责人", "牵头", "统筹", "从零", "从零搭建",
    "整个", "全流程", "全链路", "端到端", "Owner", "推动", "跨团队", "方案评审",
)
STATUS = ("正式上线", "上线", "生产环境", "正式发布", "已发布", "已发表", "录用",
          "日常使用", "投入使用", "生产使用", "落地")
ACHIEVEMENT = ("提升", "增长", "优化", "降低", "节省", "倍", "%", "％", "百万", "万",
               "路线图", "迭代", "扩展")
ATTRIBUTION = ("团队", "组员", "共同完成", "协助", "参与", "个人排名", "个人贡献排名")
NEGATION = ("未", "没有", "没", "尚未", "并未", "不是", "非")
NUMBER = re.compile(r"(?<!\d)(\d+(?:\.\d+)?)(?!\d)")


class AuditVerdict(StrictModel):
    verdict: Literal["supported", "weak", "unsupported", "misattributed"] = Field(
        description="supported=原文支持；weak=证据模糊或只能部分支持；unsupported=原文没有该事实；misattributed=责任或归属被扩大",
    )
    reason: str = Field(min_length=1, max_length=300, description="一句话说明裁决依据，不重复整段原文")
    quote: str = Field(default="", max_length=500, description="必须逐字来自 evidence.text 的原文片段")
    suggestion: str = Field(default="", max_length=300, description="如何收窄到原文支持的范围；不支持时留空")


def _affirmed(term: str, source: str) -> bool:
    """A term counts as supported only if at least one occurrence is not negated."""
    start = 0
    while True:
        index = source.find(term, start)
        if index < 0:
            return False
        prefix = source[max(0, index - 4):index]
        if not any(negation in prefix for negation in NEGATION):
            return True
        start = index + len(term)


def claim_key(claim: Claim) -> str:
    return hashlib.sha256(f"{claim.id}\n{claim.text}".encode()).hexdigest()[:24]


def risk_score(text: str, source: str) -> tuple[int, list[str]]:
    """Score only mismatches between this claim and its own cited evidence."""
    score, reasons = 0, []
    for term in RESPONSIBILITY:
        if _affirmed(term, text) and not _affirmed(term, source):
            score += 4
            reasons.append(f"责任表述「{term}」")
    for term in STATUS:
        if _affirmed(term, text) and not _affirmed(term, source):
            score += 4
            reasons.append(f"状态表述「{term}」")
    for term in ACHIEVEMENT:
        if _affirmed(term, text) and term not in source:
            score += 2
            reasons.append(f"结果表述「{term}」")
    for term in ATTRIBUTION:
        if _affirmed(term, text) and not _affirmed(term, source):
            score += 1
            reasons.append(f"归属表述「{term}」")
    numbers = [number for number in NUMBER.findall(text) if not re.search(rf"(?<!\d){re.escape(number)}(?!\d)", source)]
    if numbers:
        score += 2
        reasons.append("原文没有的数字")
    return score, reasons


def select_claims(candidate, evidence: list[Evidence], audited: set[str], limit: int):
    """Return at most ``limit`` claims, highest risk first, skipping unchanged audits."""
    sources = {row.id: row.text for row in evidence}
    rows = []
    for claim in candidate.claims():
        text = claim.text.strip()
        cited = [sources[ref] for ref in claim.fact_ids if ref in sources]
        if not text or not cited or claim_key(claim) in audited:
            continue
        score, reasons = risk_score(text, "\n".join(cited))
        if score >= 2:
            rows.append((score, claim.id, claim, reasons))
    rows.sort(key=lambda row: (-row[0], row[1]))
    return [(claim, score, reasons) for score, _, claim, reasons in rows[:limit]]


def audit_context(job: dict, claim: Claim, sources: dict[str, str]) -> dict:
    instructions = ((job.get("skill") or {}).get("stage_instructions") or {}).get("audit", "")
    return {
        "instructions": f"{instructions}\n\n{AUDIT_PREAMBLE}".strip(),
        "target_role": (job.get("input") or {}).get("target_role", ""),
        "claim": {"id": claim.id, "text": claim.text},
        "evidence": [{"id": ref, "text": sources[ref]} for ref in claim.fact_ids if ref in sources],
        "_budget_policy": budget_policy(job),
    }


def budget_policy(job: dict) -> dict:
    from app.budget import budget_for_job

    return budget_for_job(job).model_dump()


def verdict_issue(claim: Claim, verdict: AuditVerdict, sources: dict[str, str]) -> Issue | None:
    if verdict.verdict == "supported":
        return None
    cited = "\n".join(sources[ref] for ref in claim.fact_ids if ref in sources)
    quote = verdict.quote.strip()
    if not quote or quote not in cited:
        return Issue(item_id=claim.id, severity="warning", code="quality",
                     message="逐条核查结论没有引用可核对的原文，未采纳。",
                     suggestion="请打开原文人工核对这一句。")
    if verdict.verdict == "weak":
        return Issue(item_id=claim.id, severity="warning", code="quality",
                     message=f"逐条核查：{verdict.reason}", suggestion=verdict.suggestion)
    code = "attribution" if verdict.verdict == "misattributed" else "unsupported"
    return Issue(item_id=claim.id, severity="blocking", code=code,
                 message=f"逐条核查：{verdict.reason}", suggestion=verdict.suggestion)


def failure_issue() -> Issue:
    return Issue(item_id="document", severity="warning", code="quality",
                 message="逐条核查未完成：本次调用失败或超时，当前结论不包含该句的隔离审计。",
                 suggestion="可以重试或人工核对高风险句子。")


def unfinished_issue() -> Issue:
    return Issue(item_id="document", severity="warning", code="quality",
                 message="逐条核查未完成：剩余调用预算不足，当前结论未覆盖全部高风险句子。",
                 suggestion="可以人工核对，或新建任务在更高预算下重试。")


def merge_review(review: Review, issues: list[Issue]) -> Review:
    if not issues:
        return review
    payload = review.model_dump()
    payload["issues"] = [*[issue.model_dump() for issue in issues], *payload.get("issues", [])]
    blocked = review.verdict == "blocked" or any(issue.severity == "blocking" for issue in issues)
    payload["verdict"] = "blocked" if blocked else "pass"
    return type(review).model_validate(payload)


def audit_enabled(job: dict) -> bool:
    """Opt-in, and old pinned skills have no audit instructions and keep their flow."""
    if (job.get("input") or {}).get("audit") is not True:
        return False
    instructions = ((job.get("skill") or {}).get("stage_instructions") or {}).get("audit")
    return isinstance(instructions, str) and bool(instructions.strip())
