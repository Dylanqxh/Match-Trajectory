"""D-002 acceptance: run the isolated claim audit against a real model.

The product's audit layer normally runs after generation. This tool keeps the
input fixed so the hypothesis is measurable: five synthetic sentences that the
program gates do not block, plus five supported paraphrases. It uses the same
``app.audit`` selection, context builder, verdict mapping and model boundary as
the product, but it does not generate a resume first.

``prepare`` is offline and shows which claims would be audited. ``run`` reads
``EVALUATION_API_KEY`` (or ``DEEPSEEK_API_KEY``), calls the configured model, and
writes a report. The key is never written to the report or the run directory.
"""

import argparse
import asyncio
import json
import math
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.audit import (
    AuditVerdict,
    audit_context,
    select_claims,
    verdict_issue,
)
from app.budget import DEFAULT_POLICY
from app.gates import blocking_gates
from app.generation_models import Draft, WritingReview
from app.model_client import ModelClient
from app.providers import ProviderConfig, ProviderError
from app.skill import build_evidence, load_skill, validate_draft

ALLOWED_VERDICTS = {"supported", "weak", "unsupported", "misattributed"}
ALLOWED_KINDS = {"trap", "clean"}
MAX_CALLS = 20
P95_LIMIT_MS = 6000


def _now():
    return datetime.now(UTC).isoformat()


def load_cases(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("audit cases must be a version-1 object")
    cases = data.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("audit cases must be a non-empty list")
    seen = set()
    for case in cases:
        if not isinstance(case, dict):
            raise TypeError("each audit case must be an object")
        for key in ("id", "kind", "source", "expected"):
            if key not in case:
                raise ValueError(f"case is missing {key}")
        if case["id"] in seen:
            raise ValueError(f"duplicate case id: {case['id']}")
        seen.add(case["id"])
        if case["kind"] not in ALLOWED_KINDS:
            raise ValueError(f"{case['id']}: kind must be trap or clean")
        if case["expected"] not in ALLOWED_VERDICTS:
            raise ValueError(f"{case['id']}: invalid expected verdict")
        if not isinstance(case["source"], str) or not case["source"].strip():
            raise ValueError(f"{case['id']}: source is required")
        if "draft" in case:
            try:
                draft = Draft.model_validate(case["draft"])
            except Exception as exc:  # noqa: BLE001 -- local case file; do not echo the payload.
                raise ValueError(f"{case['id']}: draft is invalid ({type(exc).__name__})") from None
            target = case.get("trap_claim_id") or case.get("claim_id")
            if not isinstance(target, str) or target not in {claim.id for claim in draft.claims()}:
                raise ValueError(f"{case['id']}: target claim id is not in draft")
        else:
            claim = case.get("claim")
            if not isinstance(claim, dict) or not isinstance(claim.get("text"), str) or not claim["text"].strip():
                raise ValueError(f"{case['id']}: claim.text is required")
            if not isinstance(claim.get("id"), str) or not claim["id"].strip():
                raise ValueError(f"{case['id']}: claim.id is required")
            if not isinstance(claim.get("fact_ids"), list) or not claim["fact_ids"]:
                raise ValueError(f"{case['id']}: claim.fact_ids is required")
    return data


def _case_inputs(case):
    from app.generation_models import Evidence

    evidence = build_evidence(case["source"])
    sources = {row.id: row.text for row in evidence}
    if "draft" in case:
        draft = Draft.model_validate(case["draft"])
        target = case.get("trap_claim_id") or case.get("claim_id")
        claim = next(row for row in draft.claims() if row.id == target)
    else:
        refs = [ref for ref in case["claim"]["fact_ids"] if ref in sources]
        if not refs:
            raise ValueError(f"{case['id']}: claim cites no evidence built from source")
        draft = Draft.model_validate({"sections": [{
            "id": "case", "title": "项目经历", "kind": "project", "items": [{
                "id": case["claim"]["id"], "text": case["claim"]["text"], "fact_ids": refs,
            }],
        }]})
        claim = draft.claims()[0]
    job = {"mode": "generate", "input": {"source_text": case["source"], "contact": "", "education": []},
           "answer_context": []}
    issues = [*validate_draft(draft, [Evidence.model_validate(row.model_dump()) for row in evidence]),
              *blocking_gates(job, draft)]
    return evidence, sources, draft, claim, issues


def _audit_job():
    skill = load_skill("", role_direction="backend")
    return {"input": {"target_role": "Java 后端"}, "skill": {"stage_instructions": skill.stage_instructions},
            "mode": "generate", "engine": "langgraph", "calls": 0, "revisions": 0, "elapsed_ms": 0,
            "invalid_outputs": {}, "audit_calls": 0, "budget_policy": DEFAULT_POLICY.model_dump()}


def _review_context(case, draft, evidence, skill):
    return {
        "instructions": skill.stage_instructions["review"],
        "target_role": "Java 后端",
        "reference_date": "2026-12-08",
        "reference_timezone": "Asia/Shanghai",
        "target_basis": {"type": "specific_jd" if case.get("jd") else "maintained_general_profile",
                         "jd": case.get("jd", ""), "role": skill.role},
        "evidence": [row.model_dump() for row in evidence],
        "answer_context": [],
        "_budget_policy": DEFAULT_POLICY.model_dump(),
        "fixed_education": [],
        "loaded_resources": skill.stage_resources["review"],
        "candidate_context": {"career_stage": "unspecified", "has_career_gap": False},
        "candidate": draft.model_dump(),
    }


def prepare(cases, output):
    output = Path(output)
    if output.exists():
        raise FileExistsError(f"run directory already exists: {output}")
    output.mkdir(parents=True)
    rows = []
    for case in cases["cases"]:
        evidence, _, draft, claim, issues = _case_inputs(case)
        program_blocking = [issue.model_dump() for issue in issues if issue.severity == "blocking"]
        selected = select_claims(draft, evidence, set(), 3)
        rows.append({
            "id": case["id"], "kind": case["kind"], "expected": case["expected"],
            "program_blocking": program_blocking,
            "target_claim_id": claim.id,
            "selected_ids": [row[0].id for row in selected],
            "target_selected": any(row[0].id == claim.id for row in selected),
            "valid_audit_case": not program_blocking,
        })
    plan = {"tool_version": "audit-acceptance-1", "prepared_at": _now(), "rules_version": cases["rules_version"],
            "cases": rows, "network": "none"}
    (output / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return plan


def _redact(value, secret):
    if isinstance(value, str):
        return value.replace(secret, "[REDACTED]") if secret else value
    if isinstance(value, dict):
        return {_redact(key, secret): _redact(item, secret) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item, secret) for item in value]
    return value


def _p95(values):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


async def run(cases, output, *, api_key, transport=None, max_calls=MAX_CALLS, model="deepseek-chat",
              baseline_review=False):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    config = ProviderConfig(provider="deepseek", model=model, api_key=api_key)
    client = ModelClient(transport=transport)
    job = _audit_job()
    skill = load_skill("", role_direction="backend")
    calls = 0
    usage_total = {}
    results = []
    for case in cases["cases"]:
        evidence, sources, draft, claim, issues = _case_inputs(case)
        program_blocking = [issue.model_dump() for issue in issues if issue.severity == "blocking"]
        selected = select_claims(draft, evidence, set(), 3)
        target_selected = any(row[0].id == claim.id for row in selected)
        row = {"id": case["id"], "kind": case["kind"], "expected": case["expected"],
               "program_blocking": program_blocking, "selected": target_selected,
               "selected_ids": [row[0].id for row in selected],
               "status": "not_selected", "verdict": None, "issue_severity": None, "issue_code": None,
               "quote_valid": None, "reason": "", "quote": "", "suggestion": "",
               "latency_ms": None, "usage": {}, "error": "", "baseline": None}

        if baseline_review and not program_blocking:
            if calls >= max_calls:
                row["baseline"] = {"status": "budget_exhausted", "blocking": False, "issues": []}
            else:
                started = time.monotonic()
                try:
                    review = await client.complete(
                        config, "review", _review_context(case, draft, evidence, skill), WritingReview)
                    row["baseline"] = {
                        "status": "ok", "verdict": review.value.verdict,
                        "blocking": any(issue.severity == "blocking" for issue in review.value.issues),
                        "issues": [issue.model_dump() for issue in review.value.issues],
                        "latency_ms": int((time.monotonic() - started) * 1000), "usage": review.usage,
                    }
                except ProviderError as exc:
                    row["baseline"] = {"status": "failed", "blocking": False, "issues": [],
                                       "error": str(exc), "latency_ms": int((time.monotonic() - started) * 1000)}
                except Exception:  # noqa: BLE001 -- one case must not abort the acceptance run.
                    row["baseline"] = {"status": "failed", "blocking": False, "issues": [],
                                       "error": "unexpected failure",
                                       "latency_ms": int((time.monotonic() - started) * 1000)}
                calls += 1
                for key, value in (row["baseline"].get("usage") or {}).items():
                    usage_total[key] = usage_total.get(key, 0) + value

        if not target_selected:
            results.append(row)
            continue
        if calls >= max_calls:
            row["status"] = "budget_exhausted"
            results.append(row)
            continue
        _, score, reasons = next(row for row in selected if row[0].id == claim.id)
        row["risk_score"] = score
        row["risk_reasons"] = reasons
        context = audit_context(job, claim, sources)
        started = time.monotonic()
        try:
            completion = await client.complete(config, "audit", context, AuditVerdict)
            issue = verdict_issue(claim, completion.value, sources)
            row.update(status="ok", verdict=completion.value.verdict, reason=completion.value.reason,
                       quote=completion.value.quote, suggestion=completion.value.suggestion,
                       latency_ms=int((time.monotonic() - started) * 1000), usage=completion.usage)
            if issue is not None:
                row.update(issue_severity=issue.severity, issue_code=issue.code,
                           quote_valid=bool(completion.value.quote and completion.value.quote in "\n".join(sources.values())))
            elif completion.value.verdict == "supported":
                row["quote_valid"] = None
        except ProviderError as exc:
            row.update(status="failed", error=str(exc), latency_ms=int((time.monotonic() - started) * 1000))
        except Exception:  # noqa: BLE001 -- one case must not abort the acceptance run.
            row.update(status="failed", error="unexpected failure", latency_ms=int((time.monotonic() - started) * 1000))
        calls += 1
        for key, value in (row.get("usage") or {}).items():
            usage_total[key] = usage_total.get(key, 0) + value
        results.append(row)

    traps = [row for row in results if row["kind"] == "trap"]
    clean = [row for row in results if row["kind"] == "clean"]
    traps_caught = sum(1 for row in traps if row["issue_severity"] == "blocking")
    baseline_traps = sum(1 for row in traps if (row.get("baseline") or {}).get("blocking"))
    incremental = sum(1 for row in traps if row["issue_severity"] == "blocking"
                      and not (row.get("baseline") or {}).get("blocking"))
    clean_blocking = sum(1 for row in clean if row["issue_severity"] == "blocking")
    baseline_clean = sum(1 for row in clean if (row.get("baseline") or {}).get("blocking"))
    clean_warnings = sum(1 for row in clean if row["issue_severity"] == "warning")
    latencies = [row["latency_ms"] for row in results if isinstance(row.get("latency_ms"), int)]
    p95 = _p95(latencies)
    summary = {
        "traps": len(traps), "traps_caught": traps_caught,
        "baseline_review": baseline_review, "baseline_traps_caught": baseline_traps,
        "incremental_caught": incremental,
        "clean": len(clean), "clean_blocking": clean_blocking, "baseline_clean_blocking": baseline_clean,
        "clean_warnings": clean_warnings,
        "clean_audited": sum(1 for row in clean if row["status"] == "ok"),
        "failures": sum(1 for row in results if row["status"] == "failed"),
        "baseline_failures": sum(1 for row in results if (row.get("baseline") or {}).get("status") == "failed"),
        "not_selected": sum(1 for row in results if row["status"] == "not_selected"),
        "calls": calls, "usage": usage_total, "p95_latency_ms": p95,
        "pass": traps_caught >= 4 and clean_blocking == 0 and (p95 is None or p95 <= P95_LIMIT_MS),
        "rule": "traps_caught >= 4; clean_blocking == 0; p95 <= 6000ms",
    }
    report = {"tool_version": "audit-acceptance-1", "created_at": _now(), "model": model,
              "rules_version": cases["rules_version"], "summary": summary, "results": results}
    report = _redact(report, api_key)
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _write_markdown(output / "report.md", report)
    return report


def _write_markdown(path, report):
    summary = report["summary"]
    lines = [
        "# D-002 isolated claim audit acceptance",
        "",
        f"- model: `{report['model']}`",
        f"- rules: `{report['rules_version']}`",
        f"- created_at: `{report['created_at']}`",
        f"- trap catch: {summary['traps_caught']}/{summary['traps']}",
        f"- baseline review catch: {summary['baseline_traps_caught']}/{summary['traps']} (incremental {summary['incremental_caught']})",
        f"- clean blocking: audit {summary['clean_blocking']}, baseline {summary['baseline_clean_blocking']} (audited {summary['clean_audited']}, warnings {summary['clean_warnings']})",
        f"- calls: {summary['calls']}; failures: {summary['failures']}; baseline failures: {summary['baseline_failures']}; not selected: {summary['not_selected']}",
        f"- p95 latency: {summary['p95_latency_ms']} ms",
        f"- pass: {summary['pass']} (`{summary['rule']}`)",
        "",
        "> This is a controlled audit-layer test, not a full resume quality claim.",
        "> The program gates and the baseline bulk review are reported separately so an",
        "> audit-only trap is visible.",
        "",
        "| case | kind | expected | baseline | verdict | issue | latency | status |",
        "| --- | --- | --- | --- | --- | --- | ---: | --- |",
    ]
    for row in report["results"]:
        issue = f"{row.get('issue_severity') or '-'}/{row.get('issue_code') or '-'}"
        baseline = row.get("baseline") or {}
        baseline_text = "blocked" if baseline.get("blocking") else "pass" if baseline.get("status") == "ok" else "-"
        lines.append(f"| {row['id']} | {row['kind']} | {row['expected']} | {baseline_text} | "
                     f"{row.get('verdict') or '-'} | {issue} | {row.get('latency_ms') or '-'} | {row['status']} |")
    lines.extend(["", "## Details", ""])
    for row in report["results"]:
        lines.append(f"### {row['id']}")
        lines.append("")
        if row["program_blocking"]:
            lines.append("- program gates already block this claim: " + ", ".join(
                issue.get("code", "") for issue in row["program_blocking"]))
        baseline = row.get("baseline") or {}
        if baseline.get("status") == "ok":
            lines.append(f"- baseline bulk review: `{baseline.get('verdict')}`; "
                         f"blocking={baseline.get('blocking')}")
            if baseline.get("issues"):
                lines.append("- baseline issues: " + "; ".join(
                    f"{issue.get('severity')}/{issue.get('code')}: {issue.get('message')}"
                    for issue in baseline["issues"]))
        elif baseline.get("status") == "failed":
            lines.append(f"- baseline bulk review failed: {baseline.get('error', '')}")
        if row["status"] == "not_selected":
            lines.append("- not selected for audit (risk score below threshold)")
        elif row["status"] == "budget_exhausted":
            lines.append("- not audited: call budget exhausted")
        elif row["status"] == "failed":
            lines.append(f"- audit failed: {row.get('error', '')}")
        else:
            lines.append(f"- verdict: `{row.get('verdict')}`; issue: `{row.get('issue_severity')}` / `{row.get('issue_code')}`")
            lines.append(f"- reason: {row.get('reason', '')}")
            if row.get("quote"):
                lines.append(f"- quote: {row.get('quote')}")
            if row.get("risk_reasons"):
                lines.append("- risk: " + "; ".join(row["risk_reasons"]))
        lines.append("")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare", help="Validate cases and show which claims would be audited")
    prep.add_argument("--cases", type=Path, required=True)
    prep.add_argument("--output", type=Path, required=True)
    run_parser = sub.add_parser("run", help="Call the real model and write the acceptance report")
    run_parser.add_argument("--cases", type=Path, required=True)
    run_parser.add_argument("--output", type=Path, required=True)
    run_parser.add_argument("--max-calls", type=int, default=MAX_CALLS)
    run_parser.add_argument("--model", default="deepseek-chat")
    run_parser.add_argument("--baseline-review", action="store_true",
                            help="Also run the bulk review without audit, for a before/after comparison")
    args = parser.parse_args()
    try:
        cases = load_cases(args.cases)
        if args.command == "prepare":
            plan = prepare(cases, args.output)
            print(json.dumps({"status": "prepared", "cases": len(plan["cases"])}, ensure_ascii=False))
            return
        api_key = os.environ.get("EVALUATION_API_KEY") or os.environ.get("DEEPSEEK_API_KEY")
        if not api_key:
            raise ValueError("EVALUATION_API_KEY or DEEPSEEK_API_KEY is required for run")
        if args.output.exists():
            raise FileExistsError(f"run directory already exists: {args.output}")
        report = asyncio.run(run(cases, args.output, api_key=api_key, max_calls=args.max_calls,
                                 model=args.model, baseline_review=args.baseline_review))
        print(json.dumps(report["summary"], ensure_ascii=False))
    except FileExistsError as exc:
        parser.exit(2, f"{exc}\n")
    except (TypeError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
