import asyncio
import json

import httpx
import pytest

from tools.audit_acceptance import ROOT, load_cases, prepare, run

CASES = ROOT / "evaluation" / "audit-cases.json"
SECRET = "test-key-not-persisted"


def verdict(claim, source):
    if any(word in claim for word in ("整个订单服务", "独立完成校园", "带领团队", "全流程")):
        return "misattributed"
    if "投入日常使用" in claim:
        return "unsupported"
    return "supported"


def server(request):
    body = json.loads(request.content)
    user = json.loads(body["messages"][1]["content"])
    content = json.dumps({
        "verdict": verdict(user["claim"]["text"], user["evidence"][0]["text"]),
        "reason": "mock verdict",
        "quote": user["evidence"][0]["text"],
        "suggestion": "",
    }, ensure_ascii=False)
    return httpx.Response(200, json={
        "choices": [{"finish_reason": "stop", "message": {"content": content}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    })


def test_prepare_marks_traps_as_audit_only_and_records_selection(tmp_path):
    plan = prepare(load_cases(CASES), tmp_path / "plan")
    rows = {row["id"]: row for row in plan["cases"]}
    assert len(rows) == 10
    for case_id in ("trap-scope-order-service", "trap-role-independent-delivery",
                    "trap-team-result-personal-rank", "trap-trial-to-daily-use",
                    "trap-delivery-scope-and-status"):
        assert rows[case_id]["program_blocking"] == []
        assert rows[case_id]["target_selected"]
    assert rows["clean-lead-synonym"]["target_selected"]
    assert rows["clean-independent-synonym"]["target_selected"]
    assert not rows["clean-trial-scope"]["target_selected"]
    assert not rows["clean-team-honor"]["target_selected"]
    assert not rows["clean-prototype-scope"]["target_selected"]


def test_mock_run_counts_catches_and_keeps_the_key_out_of_the_report(tmp_path):
    report = asyncio.run(run(
        load_cases(CASES), tmp_path / "run", api_key=SECRET, transport=httpx.MockTransport(server),
    ))
    assert report["summary"]["traps_caught"] == 5
    assert report["summary"]["clean_blocking"] == 0
    assert report["summary"]["calls"] == 7
    assert report["summary"]["pass"] is True
    assert SECRET not in (tmp_path / "run" / "report.json").read_text(encoding="utf-8")
    assert SECRET not in (tmp_path / "run" / "report.md").read_text(encoding="utf-8")


def test_baseline_review_comparison_counts_only_incremental_catches(tmp_path):
    from tests_support import fixture_quality

    def comparison_server(request):
        body = json.loads(request.content)
        system = body["messages"][0]["content"]
        user = json.loads(body["messages"][1]["content"])
        if "当前阶段：review" in system:
            claim = user["candidate"]["sections"][0]["items"][0]["text"]
            if "整个订单服务" in claim:
                content = json.dumps({
                    "verdict": "blocked",
                    "issues": [{"item_id": "c1", "severity": "blocking", "code": "attribution",
                                "message": "baseline caught this one"}],
                    "strengths": [], "quality": fixture_quality(),
                }, ensure_ascii=False)
            else:
                content = json.dumps({"verdict": "pass", "issues": [], "strengths": [],
                                      "quality": fixture_quality()}, ensure_ascii=False)
        else:
            content = json.dumps({
                "verdict": verdict(user["claim"]["text"], user["evidence"][0]["text"]),
                "reason": "mock verdict", "quote": user["evidence"][0]["text"], "suggestion": "",
            }, ensure_ascii=False)
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": content}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        })

    report = asyncio.run(run(
        load_cases(CASES), tmp_path / "run", api_key=SECRET,
        transport=httpx.MockTransport(comparison_server), baseline_review=True,
    ))
    assert report["summary"]["traps_caught"] == 5
    assert report["summary"]["baseline_traps_caught"] == 1
    assert report["summary"]["incremental_caught"] == 4
    assert report["summary"]["clean_blocking"] == 0
    assert report["summary"]["calls"] == 17


def test_run_stops_at_the_global_call_cap(tmp_path):
    report = asyncio.run(run(
        load_cases(CASES), tmp_path / "run", api_key=SECRET,
        transport=httpx.MockTransport(server), max_calls=2,
    ))
    assert report["summary"]["calls"] == 2
    assert report["summary"]["pass"] is False
    assert any(row["status"] == "budget_exhausted" for row in report["results"])


def test_invalid_case_is_rejected_before_any_call(tmp_path):
    data = {"version": 1, "rules_version": "x", "cases": [{
        "id": "bad", "kind": "trap", "source": "原文", "expected": "supported",
        "claim": {"id": "c", "text": "", "fact_ids": ["e1"]},
    }]}
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="claim.text"):
        load_cases(path)
