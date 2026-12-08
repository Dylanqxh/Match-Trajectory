import asyncio

from test_workflow import DRAFT, PASS, PLAN, request, setup

from app.audit import (
    AuditVerdict,
    audit_enabled,
    claim_key,
    merge_review,
    select_claims,
    verdict_issue,
)
from app.generation_models import Draft, Issue, Review
from app.providers import ProviderError
from app.skill import build_evidence

SOURCE = "参与订单需求评审，负责优惠券查询接口，未上线。"
RISKY = {"sections": [{"id": "projects", "title": "项目经历", "items": [
    {"id": "item1", "text": "负责整个课程预约查询接口。", "fact_ids": ["e1"]},
]}]}
AUDIT_BLOCK = {
    "verdict": "misattributed",
    "reason": "原文只写完成查询接口，没有写负责整个项目。",
    "quote": "完成课程预约查询接口",
    "suggestion": "改回完成查询接口。",
}


def make_draft(texts, fact_ids=("e1",)):
    return Draft.model_validate({"sections": [{"id": "p", "title": "项目经历", "items": [
        {"id": f"i{index}", "text": text, "fact_ids": list(fact_ids)} for index, text in enumerate(texts)
    ]}]})


def test_risk_selection_flags_scope_and_role_but_not_supported_or_negated_claims():
    evidence = build_evidence(SOURCE)
    selected = select_claims(
        make_draft(["主导订单需求评审。", "负责优惠券查询接口。", "服务未上线。"]), evidence, set(), 3,
    )
    assert [claim.id for claim, _, _ in selected] == ["i0"]
    assert "责任表述「主导」" in selected[0][2]


def test_audited_claim_is_not_selected_again_until_its_text_changes():
    evidence = build_evidence(SOURCE)
    draft = make_draft(["主导订单需求评审。"])
    claim = draft.claims()[0]
    assert select_claims(draft, evidence, {claim_key(claim)}, 3) == []
    changed = make_draft(["牵头订单需求评审。"])
    assert [row[0].id for row in select_claims(changed, evidence, {claim_key(claim)}, 3)] == ["i0"]


def test_verdict_must_quote_the_cited_evidence_and_maps_to_issue_severity():
    claim = make_draft(["负责整个订单服务。"], fact_ids=("e1",)).claims()[0]
    sources = {"e1": "参与订单服务需求评审，负责优惠券查询接口。"}
    bad_quote = AuditVerdict(verdict="misattributed", reason="范围被扩大。", quote="原文没有这句话")
    assert verdict_issue(claim, bad_quote, sources).severity == "warning"

    weak = AuditVerdict(verdict="weak", reason="证据只能支持一部分。", quote="负责优惠券查询接口")
    issue = verdict_issue(claim, weak, sources)
    assert issue.severity == "warning" and issue.code == "quality"

    blocking = AuditVerdict(verdict="misattributed", reason="原文只负责优惠券查询接口。", quote="参与订单服务需求评审")
    issue = verdict_issue(claim, blocking, sources)
    assert issue.severity == "blocking" and issue.code == "attribution"

    unsupported = AuditVerdict(verdict="unsupported", reason="原文没有整个订单服务。", quote="负责优惠券查询接口")
    issue = verdict_issue(claim, unsupported, sources)
    assert issue.severity == "blocking" and issue.code == "unsupported"

    supported = AuditVerdict(verdict="supported", reason="原文支持。", quote="负责优惠券查询接口")
    assert verdict_issue(claim, supported, sources) is None


def test_merge_review_flips_pass_to_blocked_without_dropping_quality():
    review = Review.model_validate({"verdict": "pass", "issues": [], "strengths": ["动作明确"]})
    merged = merge_review(review, [Issue(item_id="item1", severity="blocking", code="attribution", message="范围扩大")])
    assert merged.verdict == "blocked"
    assert merged.issues[0].code == "attribution"
    assert merged.strengths == ["动作明确"]


def test_audit_is_opt_in_and_old_skill_snapshots_stay_unchanged():
    assert audit_enabled({"skill": {"stage_instructions": {}}, "input": {"audit": True}}) is False
    assert audit_enabled({"skill": {"stage_instructions": {"audit": "核对原文"}}, "input": {}}) is False
    assert audit_enabled({"skill": {"stage_instructions": {"audit": "核对原文"}}, "input": {"audit": True}}) is True


def test_workflow_audit_blocks_scope_expansion_before_full_review(tmp_path):
    runner, jobs, _, _, model = setup(tmp_path, [PLAN, RISKY, AUDIT_BLOCK, PASS, ProviderError("模型限流")])
    job = runner.submit(request(audit=True))
    asyncio.run(runner.run_one())
    result = jobs.get(job["id"])
    assert result["state"] == "failed" and result["stage"] == "revise"
    assert result["review"]["verdict"] == "blocked"
    assert any(issue["severity"] == "blocking" and issue["code"] == "attribution"
               and issue["item_id"] == "item1" for issue in result["issues"])
    assert [call[0] for call in model.calls] == ["plan", "draft", "audit", "review", "revise"]
    assert result["calls"] == 5 and result["audit_calls"] == 1
    assert any(row["stage"] == "audit" and row["outcome"] == "ok" for row in result["call_log"])


def test_unchanged_sentence_keeps_its_audit_blocking_across_a_revision(tmp_path):
    runner, jobs, _, _, model = setup(
        tmp_path, [PLAN, RISKY, AUDIT_BLOCK, PASS, RISKY, PASS, ProviderError("模型限流")])
    job = runner.submit(request(audit=True))
    asyncio.run(runner.run_one())
    result = jobs.get(job["id"])
    assert result["state"] == "failed"
    assert result["review"]["verdict"] == "blocked"
    assert any(issue["severity"] == "blocking" and issue["code"] == "attribution"
               for issue in result["issues"])
    assert result["audit_calls"] == 1
    assert [call[0] for call in model.calls] == [
        "plan", "draft", "audit", "review", "revise", "review", "revise",
    ]


def test_audit_failure_becomes_warning_and_review_still_finishes(tmp_path):
    runner, jobs, _, _, model = setup(tmp_path, [PLAN, RISKY, ProviderError("模型超时"), PASS])
    job = runner.submit(request(audit=True))
    asyncio.run(runner.run_one())
    result = jobs.get(job["id"])
    assert result["state"] == "ready" and result["review"]["verdict"] == "pass"
    assert any(issue["severity"] == "warning" and "逐条核查未完成" in issue["message"]
               for issue in result["issues"])
    assert [call[0] for call in model.calls] == ["plan", "draft", "audit", "review"]
    assert result["calls"] == 4 and result["audit_round"] == 0


def test_low_risk_claim_skips_audit_without_extra_calls(tmp_path):
    runner, jobs, _, _, model = setup(tmp_path, [PLAN, DRAFT, PASS])
    job = runner.submit(request(audit=True))
    asyncio.run(runner.run_one())
    result = jobs.get(job["id"])
    assert result["state"] == "ready"
    assert [call[0] for call in model.calls] == ["plan", "draft", "review"]
    assert result["calls"] == 3 and result["audit_calls"] == 0 and result["audit_round"] == 0
