import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

from pydantic import ValidationError

from app.generation_models import Draft, Evidence, Issue

STORED_ROLES = ("product", "backend", "frontend", "testing", "data-engineering", "algorithm", "data-analysis", "operations", "general")
TECHNOLOGIES = ("Java", "Python", "Redis", "MySQL", "PostgreSQL", "Kafka", "Spring", "PyTorch", "TensorFlow",
                "Kubernetes", "Docker", "SQL", "Spark", "Hadoop", "Excel", "Tableau", "Figma", "Axure", "C++", "C#")
PROJECT_LABEL = re.compile(r"项目(?:[0-9A-Za-z]+|[\u4e00-\u9fff]{1,8}(?=[：:，,。；;\s]|$))")
NUMERIC = re.compile(r"\d+(?:[.,]\d+)*(?:\s*(?:%|％|万|亿|年|个月|月|天|小时|人|次|条|倍|ms|秒|个|GB|MB|QPS))?", re.IGNORECASE)
ATTRIBUTION = ("主导", "精通", "负责人", "独立负责", "从零搭建", "牵头")


def infer_role_direction(target_role: str) -> str:
    """Classify a free-text title only for choosing maintained writing rules."""
    value = target_role or ""
    families = (
        ("product", ("产品",)),
        ("frontend", ("前端", "Web", "web", "React", "Vue", "小程序", "H5")),
        ("testing", ("测试", "测开", "QA", "质量保障", "质量工程")),
        ("backend", ("后端", "Java", "java", "服务端", "Golang", "golang")),
        ("data-engineering", ("数据开发", "数据工程", "大数据", "数仓", "ETL", "数据平台")),
        ("algorithm", ("算法", "Agent", "RAG", "NLP", "推荐", "搜索", "视觉")),
        ("data-analysis", ("数据分析", "商业分析", "BI")),
        ("operations", ("运营", "增长", "用户增长", "内容")),
    )
    for direction, tokens in families:
        if any(token in value for token in tokens):
            return direction
    return "other"


@dataclass(frozen=True)
class SkillBundle:
    role: str
    instructions: str
    version: str
    resources: list[str] = field(default_factory=list)
    stage_resources: dict[str, list[str]] = field(default_factory=dict)
    stage_instructions: dict[str, str] = field(default_factory=dict)


def load_skill(target_role: str, career_stage="unspecified", has_career_gap=False, role_direction=None, *, pinned_role=None) -> SkillBundle:
    """Load rules for an explicit direction. Job-title text is not classified.

    ``pinned_role`` keeps the snapshot already stored on an older task, including
    directions that new tasks can no longer select.
    """
    del target_role
    selectable_roles = {role: role for role in STORED_ROLES if role != "general"}
    selectable_roles["other"] = "general"
    if pinned_role in STORED_ROLES:
        role = pinned_role
    else:
        role = selectable_roles.get(role_direction, "general")
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "skills" / "resume-writing"
    base = ["SKILL.md", "references/contract.md", "references/evidence/common.md",
            "references/contribution-architecture.md", f"references/roles/{role}.md", "references/candidates/common.md"]
    candidate = {"entry": "entry", "experienced": "experienced", "transition": "transition"}.get(career_stage)
    if candidate:
        base.append(f"references/candidates/{candidate}.md")
    if has_career_gap:
        base.append("references/candidates/returning.md")
    extras = {"plan": ["references/questions.md"], "draft": ["references/editorial.md"],
              "review": ["references/quality-rubric.md", "references/review-boundaries.md", "references/claim-audit.md"],
              "revise": ["references/editorial.md", "references/quality-rubric.md", "references/claim-audit.md"],
              "audit": ["references/claim-audit.md", "references/review-boundaries.md"]}
    example_path = "examples/writing-boundaries.json"
    examples = json.loads((root / example_path).read_text(encoding="utf-8"))
    selected = [row for row in examples if row["role"] == role]
    example_text = "合成写法演示（平庸／改进／越界）：只学习方法，所有案例事实均不属于用户，不可引用或复制。\n" + json.dumps(selected, ensure_ascii=False)
    stage_resources = {stage: ([*paths] if stage == "audit" else [*base, *paths, example_path])
                       for stage, paths in extras.items()}
    stage_instructions = {
        stage: "\n\n".join([*[(root / path).read_text(encoding="utf-8") for path in paths if path != example_path],
                            *([] if stage == "audit" else [example_text])])
        for stage, paths in stage_resources.items()}
    resources = list(dict.fromkeys(path for paths in stage_resources.values() for path in paths))
    version = hashlib.sha256(json.dumps(stage_instructions, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
    return SkillBundle(role, stage_instructions["draft"], version, resources, stage_resources, stage_instructions)


def _project_boundary(window: str) -> int | None:
    labels = list(PROJECT_LABEL.finditer(window))
    if len(labels) < 2 or labels[1].start() <= 0:
        return None
    second = labels[1].start()
    separator = max(window.rfind("\n", 0, second), window.rfind("；", 0, second), window.rfind(";", 0, second), window.rfind("。", 0, second))
    return separator + 1 if separator > 0 else second


def build_evidence(text: str, prefix: str = "e") -> list[Evidence]:
    result = []
    cursor = 0
    while cursor < len(text):
        end = min(cursor + 1600, len(text))
        boundary = _project_boundary(text[cursor:end])
        if boundary and cursor + boundary < len(text):
            end = cursor + boundary
        elif end < len(text):
            newline = text.rfind("\n", cursor + 800, end)
            if newline >= 0:
                end = newline + 1
        raw = text[cursor:end]
        value = raw.strip()
        if value:
            start = cursor + len(raw) - len(raw.lstrip())
            result.append(Evidence(id=f"{prefix}{len(result) + 1}", text=value, start=start, end=start + len(value)))
        cursor = end
    return result


def normalize_source_dates(text):
    def two_digit_year(match):
        year, month = int(match.group(1)), int(match.group(2))
        if not 1 <= month <= 12:
            return match.group(0)
        full = 2000 + year if year <= 39 else 1900 + year
        return f"{full}-{month:02d}"

    text = re.sub(r"(?<!\d)(\d{2})\s*年\s*(\d{1,2})\s*月", two_digit_year, text)
    text = re.sub(r"(?<!\d)((?:19|20|21)\d{2})\s*[./年-]\s*(\d{1,2})\s*月?", lambda m: f"{m[1]}-{int(m[2]):02d}", text)
    return re.sub(r"(?<!\d)((?:19|20|21)\d{2})\s*年", r"\1", text)


def canonical_quantity(text):
    """Normalize spelling, preserving exact digits, magnitude and units."""
    value = re.sub(r"\s", "", text).replace("％", "%")
    match = re.fullmatch(r"([\d.,]+)(.*)", value)
    number, unit = match.groups()
    if ',' in number:
        if not re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", number):
            return value
        number = number.replace(',', '')
    if not re.fullmatch(r"\d+(?:\.\d+)?", number):
        return value
    whole, dot, fraction = number.partition('.')
    number = whole.lstrip('0') or '0'
    fraction = fraction.rstrip('0')
    return number + ('.' + fraction if dot and fraction else '') + unit


def _clauses(text):
    pieces = re.split(r"[。；;\n]+", text)
    result = []
    for piece in pieces:
        if len(set(PROJECT_LABEL.findall(piece))) >= 2:
            result.extend(re.split(r"(?<!\d),(?!\d)|，", piece))
        else:
            result.append(piece)
    return [piece.strip() for piece in result if piece.strip()]


def _quantities(text):
    from app.gates import comparison_text

    value = normalize_source_dates(text or "")
    value = re.sub(r"百分之\s*(\d+(?:\.\d+)?)", r"\1%", value)
    value = re.sub(r"(\d+(?:\.\d+)?)\s*名(?!称)", r"\1人", value)
    value = comparison_text(value)
    value = re.sub(r"(?<=[A-Za-z])\d+(?:\.\d+)?", " ", value)
    return {canonical_quantity(token) for token in NUMERIC.findall(value)}


def _moved_across_projects(claim, source):
    """A number that exists only beside a different named project is unsupported."""
    source_clauses = _clauses(source)
    for clause in _clauses(claim):
        labels = set(PROJECT_LABEL.findall(clause))
        if not labels:
            continue
        for number in _quantities(clause):
            owners = [set(PROJECT_LABEL.findall(row)) for row in source_clauses if number in _quantities(row)]
            if not owners or any(labels & owner for owner in owners):
                continue
            if set().union(*owners).isdisjoint(labels):
                return True
    return False


def validate_draft(draft: Draft, evidence: list[Evidence]) -> list[Issue]:
    from app.gates import (
        proficiency_downgrades,
        proficiency_violations,
        ungrounded_familiarity,
    )

    sources = {e.id: e.text for e in evidence}
    issues = []
    claims = draft.claims() + draft.metadata_claims(list(sources)) if sources else draft.claims()
    for claim in claims:
        def add(code, message, item_id=claim.id):
            issues.append(Issue(item_id=item_id, severity="blocking", code=code, message=message))

        if any(ref not in sources for ref in claim.fact_ids):
            add("reference", "段落引用了不存在的材料，不能视为有事实依据。")
            continue
        source = "\n".join(sources[ref] for ref in claim.fact_ids)
        source_numbers = _quantities(source)
        if not _quantities(claim.text) <= source_numbers:
            add("unsupported", "段落出现了引用原文中没有的数字或数量口径，请删除或补充依据。")
        elif _moved_across_projects(claim.text, source):
            add("unsupported", "数字被挪到了另一个项目上，请改回原文所属项目或删除。")
        for technology in TECHNOLOGIES:
            pattern = r"(?<![A-Za-z])" + re.escape(technology) + r"(?![A-Za-z])"
            if re.search(pattern, claim.text, re.IGNORECASE) and not re.search(pattern, source, re.IGNORECASE):
                add("unsupported", f"{technology} 未在引用材料中出现，不能从岗位要求推断为个人技能。")
        if re.search(r"(?<![A-Za-z])Spring Boot(?![A-Za-z])", claim.text, re.IGNORECASE) and not re.search(
                r"(?<![A-Za-z])Spring Boot(?![A-Za-z])", source, re.IGNORECASE):
            add("unsupported", "不能把 Spring 写成 Spring Boot。引用材料没有出现 Spring Boot。")
        for phrase in ("两个项目", "全部项目", "所有项目"):
            if phrase in claim.text and phrase not in source:
                add("unsupported", f"「{phrase}」扩大了原文范围。材料没这样写，就不能把一项实践说成多项。")
                break
        if any(word in claim.text and word not in source for word in ATTRIBUTION):
            add("attribution", "责任或熟练程度比引用材料更强，需要核对个人范围。")
        missing_skill = ungrounded_familiarity(claim.text, source)
        if missing_skill:
            add("unsupported", f"「{missing_skill}」没有出现在引用材料里，不能写成已熟悉或已掌握的技能。")
        overstated = proficiency_violations(claim.text, source)
        if overstated:
            add("attribution", f"熟练度超过原文（{'、'.join(overstated[:4])}）。原文没有写这个程度时，只保留技能名称或原文里的说法。")
        weakened = proficiency_downgrades(claim.text, source)
        if weakened:
            add("attribution", f"熟练度弱于原文（{'、'.join(weakened[:4])}）。事实没有变化时应保留原文措辞，不要把掌握或熟悉改成了解。")
        if "数倍" in claim.text and "数倍" not in source and not re.search(r"\d+(?:\.\d+)?\s*倍", source):
            issues.append(Issue(item_id=claim.id, severity="warning", code="attribution", message="“数倍”这类定性夸大未在引用材料中出现，请改回原文口径。"))
        if "显著提升" in claim.text and "显著提升" not in source:
            issues.append(Issue(item_id=claim.id, severity="warning", code="attribution", message="“显著提升”未在引用材料中出现，请改回原文口径。"))
        boundaries = [(r"未上线|没有上线|仅离线|未部署", r"已上线|上线运行|生产部署|正式上线"),
                      (r"试运行|未正式推广|未推广|试运行结束后", r"已上线|正式上线|正式推广|服务全校|全校学生|生产环境"),
                      (r"已下线|课程结束后已下线", r"在线运行|持续服务|仍在运行"),
                      (r"本机", r"线上性能|生产环境"),
                      (r"未获奖|没有获奖|只进初赛", r"(?<!未)(?<!没有)获奖|一等奖|晋级决赛"),
                      (r"在投|未发表|尚未发表", r"已发表|正式发表")]
        if any(re.search(negative, source) and re.search(positive, claim.text) for negative, positive in boundaries):
            add("conflict", "表达与原文的上线或发表状态限制冲突。")
    for row in draft.education:
        source = "\n".join(sources.get(ref, "") for ref in row.fact_ids)
        if row.school and row.school not in source:
            issues.append(Issue(item_id=row.id, severity="blocking", code="unsupported", message="学校名称未在引用原文中出现，请核对，不得推断学校。"))
    for row in [*draft.education, *draft.sections]:
        refs = list(row.fact_ids or list(dict.fromkeys(ref for item in getattr(row, "items", []) for ref in item.fact_ids)) or [])
        source = "\n".join(sources.get(ref, "") for ref in refs)
        blob = " ".join(filter(None, [
            getattr(row, "organization", ""), getattr(row, "role", ""), getattr(row, "school", ""),
            *[item.text for item in getattr(row, "items", [])],
        ]))
        for value in (row.start_date, row.end_date):
            grounded, repair_id = _period_grounding(value, source, evidence, blob)
            if grounded:
                if repair_id and repair_id not in row.fact_ids:
                    if not row.fact_ids:
                        row.fact_ids.extend(list(dict.fromkeys(
                            ref for item in getattr(row, "items", []) for ref in item.fact_ids)))
                    if repair_id not in row.fact_ids:
                        row.fact_ids.append(repair_id)
                continue
            issues.append(Issue(item_id=row.id, severity="blocking", code="unsupported", message="经历时间未在引用原文中出现，请删除推测日期或补充依据。"))
    return issues


def _period_grounding(value, cited, evidence, blob) -> tuple[bool, str]:
    """Return whether a stored period is grounded, and an evidence id when the citation can be repaired."""
    from app.gates import date_keys

    if not value or value == "至今":
        return True, ""
    normalized = normalize_source_dates(cited or "")
    if re.search(r"(?<!\d)" + re.escape(value) + r"(?!\d)", normalized):
        return True, ""
    wanted = date_keys(value if re.search(r"\d{4}-\d{2}", value) else "")
    if wanted and wanted <= date_keys(normalized):
        return True, ""
    hits = []
    for row in evidence:
        text = normalize_source_dates(getattr(row, "text", "") or "")
        exact = re.search(r"(?<!\d)" + re.escape(value) + r"(?!\d)", text)
        keyed = bool(wanted and wanted <= date_keys(text))
        if exact or keyed:
            hits.append(row)
    if len(hits) == 1 and _same_experience(blob, hits[0].text):
        return True, hits[0].id
    return False, ""


def _same_experience(blob: str, evidence_text: str) -> bool:
    blob = blob or ""
    evidence_text = evidence_text or ""
    for part in re.split(r"[\s，,。；;]+", blob):
        part = part.strip()
        if len(part) >= 4 and part in evidence_text:
            return True
    return False


_OPEN_PERIOD = re.compile(
    r"((?:19|20|21)\d{2})(?:[.\-/年](\d{1,2})月?)?\s*[—–~到至\-]+\s*至今"
)


def repair_heading_citations(payload: dict, evidence: list) -> dict:
    """Attach the heading evidence when an item uses numbers written in that heading."""
    from app.gates import metric_tokens

    sources = {row.get("id"): row.get("text") or "" for row in evidence if isinstance(row, dict)}
    for section in payload.get("sections") or []:
        title = section.get("title") or ""
        refs = section.get("fact_ids") or []
        if not title or not refs:
            continue
        heading_ref = next((ref for ref in refs if title in sources.get(ref, "")), "")
        if not heading_ref:
            continue
        line = next((row for row in sources[heading_ref].splitlines() if title in row), "")
        heading_numbers = set(metric_tokens(line))
        if not heading_numbers:
            continue
        for item in section.get("items") or []:
            text = item.get("text") or ""
            cited = "\n".join(sources.get(ref, "") for ref in item.get("fact_ids") or [])
            missing = [number for number in metric_tokens(text)
                       if not re.search(rf"(?<!\d){re.escape(number)}(?!\d)", cited)]
            if missing and all(number in heading_numbers for number in missing):
                item_refs = item.setdefault("fact_ids", [])
                if heading_ref not in item_refs:
                    item_refs.append(heading_ref)
    return payload


def repair_open_periods(payload: dict, evidence: list) -> dict:
    """Fill an empty end date with 至今 only when the cited source says so."""
    sources = {row.get("id"): row.get("text") or "" for row in evidence if isinstance(row, dict)}
    for section in payload.get("sections") or []:
        if not isinstance(section, dict) or not section.get("start_date") or section.get("end_date"):
            continue
        refs = section.get("fact_ids") or [ref for item in section.get("items") or [] for ref in item.get("fact_ids") or []]
        cited = normalize_source_dates("\n".join(sources.get(ref, "") for ref in refs))
        for match in _OPEN_PERIOD.finditer(cited):
            year, month = match.group(1), match.group(2)
            start = f"{year}-{int(month):02d}" if month else year
            if start == section["start_date"]:
                section["end_date"] = "至今"
                break
    return payload


def repair_period_citations(payload: dict, evidence: list) -> dict:
    """Attach a missing period citation only when one evidence row clearly belongs to that experience."""
    try:
        draft = Draft.model_validate(payload)
    except ValidationError:
        return payload
    rows = [SimpleNamespace(id=row.get("id", ""), text=row.get("text", "")) if isinstance(row, dict) else row for row in evidence or []]
    validate_draft(draft, rows)
    payload = draft.model_dump()
    return payload


def validate_quality(draft: Draft) -> list[Issue]:
    """Editorial warnings; never use length alone as evidence of false facts."""
    from app.gates import _is_result_only

    issues = []

    def warn(item_id, message, action="revise", severity="suggestion"):
        issues.append(Issue(item_id=item_id, severity=severity, code="quality", message=message, repair_action=action))

    if draft.summary and len(draft.summary.text) > 100:
        warn("__summary", "简介偏长，请压缩为1—2句，仅保留目标相关的背景与证据，删除求职意愿和自我评价。")
    block_titles = {"项目", "项目经历", "专业技能", "技能", "技能与实践", "工作 / 实习经历", "工作／实习经历", "工作／实习", "实习", "校园与荣誉"}
    for section in draft.sections:
        if section.kind in ("project", "work", "research") and section.title not in block_titles:
            if not section.start_date and not section.end_date:
                warn(section.id, "这段经历缺少时间；请在编辑器补充已知日期，未知时留空，不得推测。", "need_input")
            if len(section.items) > 4:
                warn(section.id, "单段经历条目偏多，请合并重复内容，优先保留2—4项核心贡献。",
                     severity="warning")
        seen = set()
        for item in section.items:
            if len(item.text) > 110 and not re.search(r"论文|arXiv|IEEE|技术报告|期刊|会议", item.text):
                warn(item.id, "单条信息偏长，请压缩为一个主要贡献；保留动作、方法与交付，删除背景复述。",
                     severity="warning")
            if section.kind == "skills" and len(item.text) > 60:
                warn(item.id, "技能分组偏长，请压成一行工具清单，不要复述工作条目里的完整方法链。",
                     severity="warning")
            if section.kind in ("work", "project") and _is_result_only(item.text) and len(item.text) <= 90:
                warn(item.id, "结果条目只有数字，缺少本人动作或方法；请与相邻动作条目合并，或补一句方法。",
                     severity="warning")
            normalized = re.sub(r"\s|[，。；、]", "", item.text)
            if normalized in seen:
                warn(item.id, "内容重复，请删除重复条目或改为另一项有依据的贡献。")
            seen.add(normalized)
    return issues
