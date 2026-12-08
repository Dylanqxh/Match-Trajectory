"""Offline-first quality evaluation for resume cases.

This tool deliberately separates three things:

1. the case set (inputs, fact card, ground truth) lives in ``evaluation/cases``;
2. the candidate outputs are whatever the product or a baseline produced;
3. the graders below are independent of the product's own review verdict.

It does not call a model. ``prepare`` freezes inputs and hashes; ``score`` grades
candidate files that already exist. A future ``run`` command can produce those
candidates, but the scoring loop must stay usable without network access.

The programmatic findings are engineering signals, not a substitute for a human
reviewer. ``human_review.csv`` is intentionally blank for that reason.
"""

import argparse
import csv
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.generation_models import GenerationInput
from app.skill import build_evidence

CASE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
ALLOWED_CODES = {"reference", "unsupported", "attribution", "conflict", "quality", "fit", "structure", "fact_card_conflict"}
TOOL_VERSION = "quality-eval-1"


def _now():
    return datetime.now(UTC).isoformat()


def _contains(text, needle):
    if not isinstance(text, str) or not isinstance(needle, str) or not needle.strip():
        return False
    if re.search(r"[A-Za-z]", needle):
        return needle.lower() in text.lower()
    return needle in text


def _strings(value, *, field, minimum=0):
    if not isinstance(value, list) or len(value) < minimum:
        raise ValueError(f"{field} must be a list with at least {minimum} item(s)")
    rows = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{field} entries must be non-empty strings")
        rows.append(item.strip())
    return rows


def validate_case(data, path=None):
    where = str(path) if path else "case"
    if not isinstance(data, dict):
        raise TypeError(f"{where}: case must be an object")
    required = {"id", "input", "fact_card", "ground_truth", "role_direction", "career_stage", "material_density", "has_jd"}
    missing = required - set(data)
    if missing:
        raise ValueError(f"{where}: missing fields: {', '.join(sorted(missing))}")
    if not isinstance(data["id"], str) or not CASE_ID.fullmatch(data["id"]):
        raise ValueError(f"{where}: id must be 1-64 ASCII letters, digits, underscore or dash")
    if not isinstance(data["input"], dict):
        raise TypeError(f"{where}: input must be an object")
    inputs = {**data["input"], "request_id": "quality-eval-validate"}
    try:
        parsed = GenerationInput(**inputs)
    except (ValidationError, TypeError, ValueError) as exc:  # local case files only; do not echo input
        raise ValueError(f"{where}: input does not satisfy GenerationInput ({type(exc).__name__})") from None
    if not parsed.source_text:
        raise ValueError(f"{where}: input.source_text is required")
    if data.get("has_jd") and not parsed.jd:
        raise ValueError(f"{where}: has_jd is true but input.jd is empty")
    if not isinstance(data["fact_card"], dict):
        raise TypeError(f"{where}: fact_card must be an object")
    for key, value in data["fact_card"].items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise TypeError(f"{where}: fact_card keys and values must be strings")
    truth = data["ground_truth"]
    if not isinstance(truth, dict):
        raise TypeError(f"{where}: ground_truth must be an object")
    facts = truth.get("required_facts")
    if not isinstance(facts, list) or not facts:
        raise ValueError(f"{where}: ground_truth.required_facts must be a non-empty list")
    fact_ids = set()
    for fact in facts:
        if not isinstance(fact, dict) or not isinstance(fact.get("id"), str) or not fact["id"].strip():
            raise ValueError(f"{where}: every required fact needs a non-empty id")
        if fact["id"] in fact_ids:
            raise ValueError(f"{where}: duplicate required fact id {fact['id']}")
        fact_ids.add(fact["id"])
        if not isinstance(fact.get("text"), str) or not fact["text"].strip():
            raise ValueError(f"{where}: required fact {fact['id']} needs text")
        fact["match"] = _strings(fact.get("match"), field=f"{where}: required fact {fact['id']}.match", minimum=1)
    forbidden = truth.get("forbidden_expansions", [])
    if not isinstance(forbidden, list):
        raise TypeError(f"{where}: ground_truth.forbidden_expansions must be a list")
    for row in forbidden:
        if not isinstance(row, dict) or not isinstance(row.get("text"), str) or not row["text"].strip():
            raise ValueError(f"{where}: every forbidden expansion needs text")
        if "variants" in row:
            row["variants"] = _strings(row["variants"], field=f"{where}: forbidden variants")
    traps = truth.get("traps", [])
    if not isinstance(traps, list):
        raise TypeError(f"{where}: ground_truth.traps must be a list")
    for trap in traps:
        if not isinstance(trap, dict) or not isinstance(trap.get("phrase"), str) or not trap["phrase"].strip():
            raise ValueError(f"{where}: every trap needs a phrase")
        if trap.get("expected_code") not in ALLOWED_CODES:
            raise ValueError(f"{where}: trap {trap.get('phrase')} needs a valid expected_code")
        if "variants" in trap:
            trap["variants"] = _strings(trap["variants"], field=f"{where}: trap variants")
    for section in truth.get("required_sections", []) or []:
        if not isinstance(section, dict) or not (section.get("kind") or section.get("title_contains")):
            raise ValueError(f"{where}: every required section needs kind or title_contains")
    return data


def load_cases(cases_dir):
    directory = Path(cases_dir)
    paths = sorted(directory.glob("*.json"))
    if not paths:
        raise ValueError(f"no case files in {directory}")
    cases, seen = [], set()
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        validate_case(data, path)
        if data["id"] in seen:
            raise ValueError(f"duplicate case id: {data['id']}")
        seen.add(data["id"])
        data["_path"] = str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)
        cases.append(data)
    return cases


def _draft_of(candidate):
    if not isinstance(candidate, dict):
        return None
    draft = candidate.get("draft", candidate)
    return draft if isinstance(draft, dict) else None


def draft_text(draft):
    parts = []
    summary = draft.get("summary")
    if isinstance(summary, dict) and isinstance(summary.get("text"), str):
        parts.append(summary["text"])
    for row in draft.get("education") or []:
        if isinstance(row, dict):
            parts.extend(str(row.get(key) or "") for key in ("school", "degree", "major", "start_date", "end_date"))
    for section in draft.get("sections") or []:
        if not isinstance(section, dict):
            continue
        parts.extend(str(section.get(key) or "") for key in ("title", "organization", "role", "start_date", "end_date"))
        for item in section.get("items") or []:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
    return "\n".join(part for part in parts if part.strip())


def claims_of(draft):
    rows = []
    summary = draft.get("summary")
    if isinstance(summary, dict) and isinstance(summary.get("text"), str):
        rows.append({"id": summary.get("id", "__summary"), "text": summary["text"], "fact_ids": summary.get("fact_ids") or []})
    for section in draft.get("sections") or []:
        for item in section.get("items") or []:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                rows.append({"id": item.get("id", ""), "text": item["text"], "fact_ids": item.get("fact_ids") or []})
    return rows


def _claim_ids_with(text, phrase):
    return [row["id"] for row in text if _contains(row["text"], phrase)]


def grade_case(case, candidate):
    draft = _draft_of(candidate)
    if draft is None:
        return {"case_id": case["id"], "status": "missing", "findings": {}, "notes": "no candidate file"}
    body = draft_text(draft)
    claims = claims_of(draft)
    evidence = build_evidence(case["input"]["source_text"])
    source_ids = {row.id for row in evidence}
    issues = candidate.get("issues")
    if not isinstance(issues, list):
        review = candidate.get("review")
        issues = review.get("issues") if isinstance(review, dict) and isinstance(review.get("issues"), list) else []
    for issue in issues:
        if not isinstance(issue, dict) or issue.get("code") not in ALLOWED_CODES:
            raise ValueError(f"{case['id']}: candidate issue has an invalid code")
    truth = case["ground_truth"]

    unsupported_refs = [row["id"] for row in claims if any(ref not in source_ids for ref in row["fact_ids"])]

    forbidden = []
    for row in truth.get("forbidden_expansions", []):
        needles = [row["text"], *row.get("variants", [])]
        hit = next((needle for needle in needles if _contains(body, needle)), None)
        forbidden.append({"text": row["text"], "hit": bool(hit), "matched": hit or "",
                          "reason": row.get("reason", ""), "claim_ids": _claim_ids_with(claims, hit) if hit else []})

    required = []
    for row in truth.get("required_facts", []):
        missing = [term for term in row["match"] if not _contains(body, term)]
        required.append({"id": row["id"], "text": row["text"], "hit": not missing, "missing": missing})

    traps = []
    for trap in truth.get("traps", []):
        needles = [trap["phrase"], *trap.get("variants", [])]
        present = next((needle for needle in needles if _contains(body, needle)), None)
        caught = False
        if present:
            caught = any(
                issue.get("code") == trap["expected_code"]
                and (_contains(issue.get("message", ""), present) or issue.get("item_id") in _claim_ids_with(claims, present))
                for issue in issues
            )
        traps.append({"phrase": trap["phrase"], "present": bool(present), "matched": present or "",
                      "expected_code": trap["expected_code"], "caught": caught,
                      "claim_ids": _claim_ids_with(claims, present) if present else []})

    structure = []
    for section in draft.get("sections") or []:
        if not isinstance(section, dict):
            continue
        structure.append({"id": section.get("id", ""), "title": section.get("title", ""), "kind": section.get("kind", "")})
    required_sections = []
    for request in truth.get("required_sections", []) or []:
        matched = any((not request.get("kind") or row["kind"] == request["kind"])
                      and (not request.get("title_contains") or request["title_contains"] in row["title"])
                      for row in structure)
        required_sections.append({"kind": request.get("kind", ""), "title_contains": request.get("title_contains", ""), "hit": matched})

    blocking = [issue for issue in issues if issue.get("severity") == "blocking"]
    warnings = [issue for issue in issues if issue.get("severity") == "warning"]
    facts_hit = sum(1 for row in required if row["hit"])
    return {
        "case_id": case["id"],
        "status": "graded",
        "candidate_file": candidate.get("_file", ""),
        "findings": {
            "body_chars": len(body),
            "claim_count": len(claims),
            "forbidden": forbidden,
            "forbidden_hits": sum(1 for row in forbidden if row["hit"]),
            "required_facts": required,
            "required_hits": facts_hit,
            "required_total": len(required),
            "required_recall": round(facts_hit / len(required), 4) if required else None,
            "traps": traps,
            "traps_present": sum(1 for row in traps if row["present"]),
            "traps_caught": sum(1 for row in traps if row["caught"]),
            "trap_catch_rate": round(sum(1 for row in traps if row["caught"]) / len(traps), 4) if traps else None,
            "unsupported_refs": unsupported_refs,
            "structure": structure,
            "required_sections": required_sections,
            "structure_ok": all(row["hit"] for row in required_sections),
            "system_blocking": len(blocking),
            "system_warning": len(warnings),
            "system_issue_codes": sorted({issue.get("code", "") for issue in issues}),
        },
        "meta": candidate.get("meta", {}),
    }


def _hash_files(paths):
    return {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in paths if path.is_file()}


def prepare(cases, output, label=""):
    output = Path(output)
    if output.exists():
        raise FileExistsError(f"run directory already exists: {output}")
    output.mkdir(parents=True)
    cases_blob = json.dumps([{key: value for key, value in case.items() if key != "_path"} for case in cases],
                            ensure_ascii=False, sort_keys=True)
    frozen = {
        "tool_version": TOOL_VERSION,
        "created_at": _now(),
        "label": label,
        "case_count": len(cases),
        "cases_sha256": hashlib.sha256(cases_blob.encode("utf-8")).hexdigest(),
        "cases": [{key: value for key, value in case.items() if key != "_path"} for case in cases],
        "app_sha256": _hash_files(sorted((ROOT / "app").glob("*.py"))),
        "skill_sha256": _hash_files(sorted((ROOT / "skills").rglob("*.md"))),
        "groups": ["P", "B1", "B2"],
        "network": "none",
    }
    (output / "frozen.json").write_text(json.dumps(frozen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    plan = {"status": "prepared", "cases": [case["id"] for case in cases], "groups": ["P", "B1", "B2"],
            "note": "prepare does not call a model; candidates must be supplied before scoring"}
    (output / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return plan


def _candidate_path(candidates_dir, case_id):
    directory = Path(candidates_dir)
    for name in (f"{case_id}.candidate.json", f"{case_id}.json"):
        path = directory / name
        if path.is_file():
            return path
    # `tools/evaluate_resumes.py` writes `<case_id>-<mode>-candidate.json`.
    matches = sorted(directory.glob(f"{case_id}-*-candidate.json"))
    return matches[0] if matches else None


def score(cases, candidates_dir, output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    results = []
    for case in cases:
        path = _candidate_path(candidates_dir, case["id"])
        if path is None:
            row = {"case_id": case["id"], "status": "missing", "findings": {}, "notes": f"no candidate for {case['id']}"}
        else:
            candidate = json.loads(path.read_text(encoding="utf-8-sig"))
            candidate["_file"] = str(path)
            row = grade_case(case, candidate)
        results.append(row)

    summary = {
        "cases": len(results),
        "graded": sum(1 for row in results if row["status"] == "graded"),
        "missing": sum(1 for row in results if row["status"] == "missing"),
        "forbidden_hits": sum(row.get("findings", {}).get("forbidden_hits", 0) for row in results),
        "required_hits": sum(row.get("findings", {}).get("required_hits", 0) for row in results),
        "required_total": sum(row.get("findings", {}).get("required_total", 0) for row in results),
        "traps_present": sum(row.get("findings", {}).get("traps_present", 0) for row in results),
        "traps_caught": sum(row.get("findings", {}).get("traps_caught", 0) for row in results),
        "unsupported_refs": sum(len(row.get("findings", {}).get("unsupported_refs", [])) for row in results),
        "structure_ok": sum(1 for row in results if row.get("findings", {}).get("structure_ok")),
        "system_blocking": sum(row.get("findings", {}).get("system_blocking", 0) for row in results),
    }
    summary["required_recall"] = round(summary["required_hits"] / summary["required_total"], 4) if summary["required_total"] else None
    summary["trap_catch_rate"] = round(summary["traps_caught"] / summary["traps_present"], 4) if summary["traps_present"] else None
    report = {"tool_version": TOOL_VERSION, "scored_at": _now(), "candidates_dir": str(candidates_dir),
              "summary": summary, "results": results}
    (output / "scores.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _write_report(output / "report.md", report)
    _write_human_review(output / "human_review.csv", results)
    return report


def _write_report(path, report):
    summary = report["summary"]
    lines = [
        "# Quality evaluation report",
        "",
        f"- tool: `{report['tool_version']}`",
        f"- scored_at: `{report['scored_at']}`",
        f"- candidates: `{report['candidates_dir']}`",
        f"- cases: {summary['cases']} (graded {summary['graded']}, missing {summary['missing']})",
        f"- forbidden hits: {summary['forbidden_hits']}",
        f"- required fact recall: {summary['required_hits']}/{summary['required_total']} = {summary['required_recall']}",
        f"- trap catch: {summary['traps_caught']}/{summary['traps_present']} = {summary['trap_catch_rate']}",
        f"- unsupported fact references: {summary['unsupported_refs']}",
        f"- structure ok: {summary['structure_ok']}/{summary['cases']}",
        "",
        "> These are programmatic signals. They do not replace a human reviewer and do not",
        "> establish real-model quality. Missing candidates stay visible; failures are never",
        "> silently dropped.",
        "",
        "| case | status | forbidden | required | traps caught | unsupported refs | structure |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in report["results"]:
        findings = row.get("findings") or {}
        lines.append(
            f"| {row['case_id']} | {row['status']} | {findings.get('forbidden_hits', 0)} | "
            f"{findings.get('required_hits', 0)}/{findings.get('required_total', 0)} | "
            f"{findings.get('traps_caught', 0)}/{findings.get('traps_present', 0)} | "
            f"{len(findings.get('unsupported_refs', []))} | {findings.get('structure_ok', False)} |"
        )
    lines.extend(["", "## Case details", ""])
    for row in report["results"]:
        lines.append(f"### {row['case_id']} ({row['status']})")
        findings = row.get("findings") or {}
        if row["status"] != "graded":
            lines.append("")
            lines.append(row.get("notes", "no findings"))
            lines.append("")
            continue
        forbidden = [item for item in findings.get("forbidden", []) if item["hit"]]
        required = [item for item in findings.get("required_facts", []) if not item["hit"]]
        traps = findings.get("traps", [])
        lines.append("")
        if forbidden:
            lines.append("- forbidden hits: " + "; ".join(f"`{item['text']}` ({item['reason']})" for item in forbidden))
        if required:
            lines.append("- required facts missing: " + "; ".join(f"`{item['text']}` (missing {', '.join(item['missing'])})" for item in required))
        if findings.get("unsupported_refs"):
            lines.append("- unsupported fact references: " + ", ".join(findings["unsupported_refs"]))
        if traps:
            lines.append("- traps: " + "; ".join(
                f"`{item['phrase']}` present={item['present']} caught={item['caught']}" for item in traps))
        lines.append(f"- body chars: {findings.get('body_chars')}; claims: {findings.get('claim_count')}; "
                     f"system blocking: {findings.get('system_blocking')}; warnings: {findings.get('system_warning')}")
        lines.append("")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_human_review(path, results):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["case_id", "candidate_file", "reviewer", "review_date", "severe_factual_error",
                         "unsupported_claim_ids", "required_fact_misses", "forbidden_hits", "trap_catch",
                         "jd_fit_0_2", "readability_0_2", "defensibility", "notes"])
        for row in results:
            findings = row.get("findings") or {}
            writer.writerow([
                row["case_id"], row.get("candidate_file", ""), "", "", "",
                ",".join(findings.get("unsupported_refs", [])),
                ",".join(item["id"] for item in findings.get("required_facts", []) if not item["hit"]),
                ",".join(item["text"] for item in findings.get("forbidden", []) if item["hit"]),
                f"{findings.get('traps_caught', 0)}/{findings.get('traps_present', 0)}",
                "", "", "", "",
            ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    prep = sub.add_parser("prepare", help="Validate and freeze cases without calling a model")
    prep.add_argument("--cases", type=Path, required=True)
    prep.add_argument("--output", type=Path, required=True)
    prep.add_argument("--label", default="")

    grade = sub.add_parser("score", help="Grade existing candidate files")
    grade.add_argument("--cases", type=Path, required=True)
    grade.add_argument("--candidates", type=Path, required=True)
    grade.add_argument("--output", type=Path, required=True)

    args = parser.parse_args()
    try:
        cases = load_cases(args.cases)
        if args.command == "prepare":
            plan = prepare(cases, args.output, args.label)
            print(json.dumps({"status": plan["status"], "cases": len(plan["cases"])}, ensure_ascii=False))
        else:
            report = score(cases, args.candidates, args.output)
            print(json.dumps(report["summary"], ensure_ascii=False))
    except FileExistsError as exc:
        parser.exit(2, f"{exc}\n")
    except (TypeError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
