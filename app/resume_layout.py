"""Shared, deterministic presentation; missing dates remain missing."""
import re

CANONICAL_KINDS = ("skills", "project", "work", "campus")
BLOCK_LABELS = {
    "education": "教育经历",
    "skills": "专业技能",
    "project": "项目",
    "work": "工作 / 实习经历",
    "campus": "校园与荣誉",
}
# Legacy resumes still name these kinds. New drafts are normalized before review.
KIND_LABELS = {
    "project": BLOCK_LABELS["project"],
    "work": BLOCK_LABELS["work"],
    "research": BLOCK_LABELS["project"],
    "skills": BLOCK_LABELS["skills"],
    "campus": BLOCK_LABELS["campus"],
    "other": "",
}
_AWARD = re.compile(r"优秀|铜奖|银奖|金奖|一等奖|二等奖|三等奖|奖学金|获评")
_NUMERIC = re.compile(r"\d+(?:[.,]\d+)?")
_METRIC_HIGHLIGHTS = (
    re.compile(r"[一-鿿A-Za-z]{2,12}(?:达到|提升至|提高至|降低至|减少至|缩短至)\s*\d+(?:\.\d+)?%"),
    re.compile(r"\d+(?:\.\d+)?\s*\+?\s*(?:类数据源|类实时链路|张表|个?任务|份(?:知识库)?文档|条(?:用例|规则)|人)"),
    re.compile(r"\d+(?:\.\d+)?\s*(?:秒|分钟|小时|天/周|天|周)(?:以内|以下)?"),
    re.compile(r"[一-鿿A-Za-z][一-鿿A-Za-z0-9 /-]{1,16}?(?:下降|降低|提升|提高|增长|减少|缩短|改善|上升)\s*\d+(?:\.\d+)?\s*(?:%|pp|个百分点)"),
    re.compile(r"(?<![A-Za-z])(?:总体|平均|最终|核心|睡眠分期|参数|分支选择|工具选择|预执行|召回|检索|排序|分类|检测|生成|训练数据规模|测试集)?\s*(?:准确率|召回率|覆盖率|命中率|F1|AUC|CER|WER|NDCG|得分|耗时|延迟|规模|数量|用户数|转化率)\s*[:：]?\s*\d+(?:\.\d+)?\s*(?:%|pp|个百分点)?"),
    re.compile(r"[一-鿿A-Za-z][一-鿿A-Za-z0-9 /-]{1,16}?\s*\d+(?:\.\d+)?%\s*(?:→|->|至|到)\s*\d+(?:\.\d+)?%"),
    re.compile(r"(?:分别)?(?:提升|下降|提高|降低|增长|减少)\s*\d+(?:\.\d+)?\s*(?:pp|%)(?:[、,，]\s*\d+(?:\.\d+)?\s*(?:pp|%))+"),
    re.compile(r"(?:团队\s*)?Top[- ]?\d+[（(]?\s*\d+\s*/\s*\d+[）)]?"),
    re.compile(r"\d+\+?\s*(?:类|项|条|个)(?:任务|数据|指令|样本|问题)?"),
    re.compile(r"\d+(?:\.\d+)?k\s*(?:条|项|个)"),
)


def _field(row, name):
    return row.get(name) if isinstance(row, dict) else getattr(row, name, "")


def display_date(value: str) -> str:
    """Stored dates stay YYYY-MM. Resumes show YYYY.MM."""
    if not value or value == "至今":
        return value or ""
    return re.sub(r"^((?:19|20|21)\d{2})-(0[1-9]|1[0-2])$", r"\1.\2", value)


def display_text(text: str) -> str:
    return re.sub(r"(?<!\d)((?:19|20|21)\d{2})-(0[1-9]|1[0-2])(?!\d)", r"\1.\2", text or "")


def period_text(row):
    """Canonical stored period, used when the date itself is evidence."""
    return " — ".join(filter(None, (_field(row, "start_date"), _field(row, "end_date"))))


def display_period(row):
    return " — ".join(filter(None, (display_date(_field(row, "start_date")), display_date(_field(row, "end_date")))))


def education_text(row):
    tags = " / ".join(_field(row, "tags") or [])
    return " · ".join(filter(None, (_field(row, "school"), tags, _field(row, "major"), _field(row, "degree"))))


def section_text(row):
    """Heading line under a block. The block name itself is not repeated."""
    labels = set(BLOCK_LABELS.values()) | {"教育经历", "工作／实习经历", "工作/实习经历", "荣誉", "在校经历与技能", "在校经历"}
    parts = []
    for value in (_field(row, "title"), _field(row, "organization"), _field(row, "role")):
        shown = (value or "").strip()
        if not shown or shown in labels or shown in parts or any(shown in part for part in parts):
            continue
        parts.append(shown)
    return " · ".join(parts)


def date_key(row):
    end = row.end_date if not isinstance(row, dict) else row.get("end_date")
    start = row.start_date if not isinstance(row, dict) else row.get("start_date")
    if end == "至今":
        return "9999-99"
    return end or start or ""


def presentation_kind(section) -> str:
    """Map a stored section onto a skeleton block. Unknown titles stay readable."""
    kind = section.get("kind") if isinstance(section, dict) else section.kind
    title = (section.get("title") if isinstance(section, dict) else section.title) or ""
    if kind in CANONICAL_KINDS:
        return kind
    if "技能" in title:
        return "skills"
    if "实习" in title or "工作" in title:
        return "work"
    if any(token in title for token in ("荣誉", "竞赛", "奖学金", "集训")) or "ACM" in title.upper():
        return "campus"
    if "教育" in title:
        return "education"
    if kind == "research" or any(token in title for token in ("项目", "课题", "课程")):
        return "project"
    return "legacy"


def normalize_kind(kind: str, title: str) -> str:
    """Fold obvious headings into the skeleton. Leave genuine ad-hoc titles alone."""
    if kind in CANONICAL_KINDS:
        return kind
    folded = presentation_kind({"kind": kind or "other", "title": title or ""})
    return folded if folded in CANONICAL_KINDS else (kind or "other")


def section_blob(section) -> str:
    if isinstance(section, dict):
        parts = [section.get("title"), section.get("organization"), section.get("role")]
        parts.extend(item.get("text") if isinstance(item, dict) else item.text for item in section.get("items") or [])
    else:
        parts = [section.title, section.organization, section.role]
        parts.extend(item.text for item in section.items)
    return "\n".join(part for part in parts if part)


def evidence_strength(section, jd: str = "") -> int:
    """JD overlap and concrete results outrank a later end date."""
    blob = section_blob(section)
    score = 0
    if _AWARD.search(blob):
        score += 10
    score += min(len(_NUMERIC.findall(blob)), 6)
    for word in ("测试", "校验", "实现", "接口", "行锁"):
        if word in blob:
            score += 1
    if not jd:
        return score
    for word in ("MySQL", "SQL", "Java", "Python", "Redis", "Spring", "稳定", "竞赛", "获奖"):
        if word.lower() in jd.lower() and word.lower() in blob.lower():
            score += 3
    return score


def _strength_sort(rows, jd: str):
    indexed = list(enumerate(rows))
    indexed.sort(key=lambda pair: (date_key(pair[1]), -pair[0]), reverse=True)
    indexed.sort(key=lambda pair: evidence_strength(pair[1], jd), reverse=True)
    return [row for _, row in indexed]


def work_is_substantive(rows) -> bool:
    """A real internship or job keeps its place. A title-only stub does not."""
    texts = []
    for row in rows:
        items = row.get("items") if isinstance(row, dict) else row.items
        for item in items or []:
            texts.append((item.get("text") if isinstance(item, dict) else item.text) or "")
    compact = re.sub(r"\s+", "", "".join(texts))
    return len(compact) >= 24


def skeleton_kinds(sections) -> tuple[str, ...]:
    work = [row for row in sections if presentation_kind(row) == "work"]
    if work_is_substantive(work):
        return ("work", "project", "skills", "campus")
    return ("project", "skills", "work", "campus")


def _title_match_score(section, answer: str) -> int:
    items = section.get("items") or []
    blob = " ".join(filter(None, (
        _field(section, "title"), _field(section, "organization"), _field(section, "role"),
        *(item.get("text") if isinstance(item, dict) else "" for item in items),
    )))
    for size in range(min(len(blob), 24), 1, -1):
        for start in range(len(blob) - size + 1):
            if blob[start:start + size] in answer:
                return size
    return 0


def apply_editorial_order(sections: list[dict], answers) -> list[dict]:
    """Honor an explicit "put this experience first" answer after skeleton sorting."""
    ordered = [dict(row) for row in sections]
    for answer in answers or []:
        if not isinstance(answer, dict):
            continue
        refs = set(answer.get("fact_ids") or [])
        text = answer.get("answer") or ""
        if not refs or not any(word in text for word in ("在前", "先", "优先", "排在前", "篇幅偏好")):
            continue
        candidates = []
        for section in ordered:
            item_refs = {ref for item in section.get("items") or [] if isinstance(item, dict)
                         for ref in item.get("fact_ids") or []}
            if item_refs & refs:
                candidates.append(section)
        ranked = sorted(candidates, key=lambda row: _title_match_score(row, text), reverse=True)
        best = ranked[0] if ranked else None
        if best is None or (len(ranked) > 1 and _title_match_score(best, text) < 2):
            continue
        kind = best.get("kind")
        if kind not in ("work", "project"):
            continue
        org = best.get("organization") or ""
        moving = [row for row in ordered if row.get("kind") == kind and ((row.get("organization") == org) if org else row is best)]
        if not moving:
            moving = [best]
        moving_ids = {id(row) for row in moving}
        remaining = [row for row in ordered if id(row) not in moving_ids]
        indexes = [index for index, row in enumerate(remaining) if row.get("kind") == kind]
        insert_at = indexes[0] if indexes else len(remaining)
        ordered = remaining[:insert_at] + moving + remaining[insert_at:]
    return ordered


def order_work_by_focus(sections: list[dict], focus) -> list[dict]:
    """Within one company, follow the plan's focus order across split business lines."""
    hints = [row for row in focus or [] if isinstance(row, str) and row.strip()]
    if len(hints) < 2:
        return sections
    groups = {}
    for index, section in enumerate(sections):
        if section.get("kind") != "work":
            continue
        key = section.get("organization") or section.get("title") or ""
        if key:
            groups.setdefault(key, []).append(index)
    for indices in groups.values():
        if len(indices) < 2:
            continue

        def score(section):
            blob = " ".join([section.get("title") or "",
                             *[item.get("text") or "" for item in section.get("items") or []]])
            for order, hint in enumerate(hints):
                matched = 0
                for size in range(min(len(blob), 24), 3, -1):
                    if any(blob[start:start + size] in hint for start in range(len(blob) - size + 1)):
                        matched = size
                        break
                if matched >= 4:
                    return order
            return len(hints)

        ordered = sorted([sections[index] for index in indices], key=score)
        for index, section in zip(indices, ordered):
            sections[index] = section
    return sections


def arrange_draft_sections(sections: list[dict], jd: str = "") -> list[dict]:
    """Normalize kinds and put stronger projects and jobs ahead of a later weak one."""
    normalized = []
    for row in sections:
        item = dict(row)
        item["kind"] = normalize_kind(item.get("kind") or "other", item.get("title") or "")
        if item["kind"] == "campus" and item.get("title") in {"荣誉", "校园与荣誉", "在校经历与技能", "在校经历"}:
            item["title"] = "校园与荣誉"
        normalized.append(item)
    grouped = {kind: [] for kind in (*CANONICAL_KINDS, "rest")}
    for row in normalized:
        grouped[row["kind"] if row["kind"] in CANONICAL_KINDS else "rest"].append(row)
    ordered = []
    for kind in skeleton_kinds(normalized):
        rows = grouped[kind]
        if kind in ("project", "work"):
            rows = _strength_sort(rows, jd)
        ordered.extend(rows)
    ordered.extend(grouped["rest"])
    return ordered


def ordered_sections(sections):
    """Group into the skeleton, preserving the order already chosen within a block."""
    buckets = {kind: [] for kind in CANONICAL_KINDS}
    rest = []
    for section in sections:
        kind = presentation_kind(section)
        if kind in buckets:
            buckets[kind].append(section)
        else:
            rest.append(section)
    return [*(section for kind in skeleton_kinds(sections) for section in buckets[kind]), *rest]


def grouped_blocks(sections):
    """Visible blocks only. An empty block is omitted for every reader."""
    buckets = {kind: [] for kind in ("education", *CANONICAL_KINDS)}
    legacy = []
    visible = []
    for section in sections:
        if not section.items:
            continue
        visible.append(section)
        kind = presentation_kind(section)
        if kind in buckets:
            buckets[kind].append(section)
        else:
            legacy.append(section)
    order = ("education", *skeleton_kinds(visible))
    blocks = [(BLOCK_LABELS[kind], buckets[kind]) for kind in order if buckets[kind]]
    blocks.extend((section.title, [section]) for section in legacy)
    return blocks


def arrange_sections(sections, jd: str = ""):
    """Same order as generated drafts, for callers that still hold Section objects."""
    payloads = []
    by_id = {}
    for section in sections:
        payloads.append({"id": section.id, "kind": section.kind, "title": section.title,
                         "organization": section.organization, "role": section.role,
                         "start_date": section.start_date, "end_date": section.end_date,
                         "items": [{"text": item.text} for item in section.items]})
        by_id[section.id] = section
    return [by_id[row["id"]] for row in arrange_draft_sections(payloads, jd)]


def _overlaps(value: str, existing: list[str]) -> bool:
    return any(value in row or row in value or any(value[start:start + 4] in row for start in range(max(0, len(value) - 3)))
               for row in existing)


def presentation_highlights(text: str, explicit: list[str] | None = None) -> list[str]:
    """Return at most two literal scan anchors without changing the source text."""
    highlights = [value for value in dict.fromkeys(explicit or []) if value and value in text]
    heading = re.match(r"^([^：:\n]{2,20})[：:]", text)
    raw = [(match.start(), match.group(0).strip()) for pattern in _METRIC_HIGHLIGHTS for match in pattern.finditer(text)]
    selected = []
    for start, value in sorted(set(raw), key=lambda row: len(row[1]), reverse=True):
        if any(start < other_start + len(other) and other_start < start + len(value)
               for other_start, other in selected):
            continue
        selected.append((start, value))
    def priority(value):
        return 0 if re.search(r"Top|第\s*\d+\s*名|准确率|召回率|覆盖率|命中率|F1|AUC|CER|WER|NDCG|%|pp", value) else 1

    metrics = [value for _, value in sorted(selected, key=lambda row: (priority(row[1]), row[0]))]
    candidates = ([heading.group(1).strip()] if heading and not highlights else []) + metrics
    if highlights:
        candidates.extend([heading.group(1).strip()] if heading else [])
    for value in candidates:
        if value in highlights or len(value) > 30 or _overlaps(value, highlights):
            continue
        proposed = [*highlights, value]
        covered = sum(len(phrase) * text.count(phrase) for phrase in proposed)
        if covered <= min(50, len(text) * 0.6):
            highlights.append(value)
        if len(highlights) == 2:
            break
    return highlights[:2]


def text_runs(text, highlights):
    if not highlights:
        return [(text, False)]
    pattern = re.compile("|".join(re.escape(h) for h in sorted(set(highlights), key=len, reverse=True) if h and h in text))
    if not pattern.pattern:
        return [(text, False)]
    result, cursor = [], 0
    for match in pattern.finditer(text):
        result.extend(((text[cursor:match.start()], False), (match.group(), True)))
        cursor = match.end()
    result.append((text[cursor:], False))
    return [(value, bold) for value, bold in result if value]
