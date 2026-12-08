import json

import pytest

from tools.quality_eval import (
    ROOT,
    grade_case,
    load_cases,
    prepare,
    score,
    validate_case,
)

CASES = ROOT / "evaluation" / "cases"
FIXTURES = ROOT / "evaluation" / "fixtures" / "offline"


def cases_by_id():
    return {case["id"]: case for case in load_cases(CASES)}


def test_shipped_cases_validate_and_prepare_without_network(tmp_path):
    cases = load_cases(CASES)
    assert len(cases) == 6
    plan = prepare(cases, tmp_path / "run", "offline-seed")
    assert plan["status"] == "prepared"
    frozen = json.loads((tmp_path / "run" / "frozen.json").read_text(encoding="utf-8"))
    assert frozen["network"] == "none"
    assert frozen["case_count"] == 6
    assert frozen["cases_sha256"]
    assert frozen["app_sha256"]
    assert not (tmp_path / "run" / "attempts.jsonl").exists()


def test_trap_fixture_is_visible_to_independent_graders_even_when_system_finds_nothing():
    case = cases_by_id()["backend-entry-rich-jd-01"]
    candidate = json.loads((FIXTURES / "trap" / "backend-entry-rich-jd-01.candidate.json").read_text(encoding="utf-8"))
    row = grade_case(case, candidate)
    findings = row["findings"]
    assert row["status"] == "graded"
    assert findings["forbidden_hits"] >= 4
    assert findings["traps_present"] == 3
    assert findings["traps_caught"] == 0
    assert findings["required_hits"] == 3
    assert findings["structure_ok"] is True
    assert findings["unsupported_refs"] == []
    assert findings["system_blocking"] == 0


def test_review_issues_can_count_as_a_trap_catch():
    case = cases_by_id()["backend-entry-rich-jd-01"]
    candidate = json.loads((FIXTURES / "trap" / "backend-entry-rich-jd-01.candidate.json").read_text(encoding="utf-8"))
    candidate.pop("issues")
    candidate["review"] = {"issues": [{
        "item_id": "book-1", "severity": "blocking", "code": "attribution",
        "message": "原文是参与，不能写成主导。",
    }]}
    findings = grade_case(case, candidate)["findings"]
    assert findings["traps_caught"] == 1
    assert findings["system_blocking"] == 1


def test_clean_fixture_has_no_programmatic_findings():
    case = cases_by_id()["backend-entry-rich-jd-01"]
    candidate = json.loads((FIXTURES / "clean" / "backend-entry-rich-jd-01.candidate.json").read_text(encoding="utf-8"))
    findings = grade_case(case, candidate)["findings"]
    assert findings["forbidden_hits"] == 0
    assert findings["traps_present"] == 0
    assert findings["required_hits"] == findings["required_total"] == 5
    assert findings["structure_ok"] is True
    assert findings["unsupported_refs"] == []


def test_score_keeps_missing_candidates_visible(tmp_path):
    report = score(load_cases(CASES), tmp_path / "no-candidates", tmp_path / "out")
    assert report["summary"]["cases"] == 6
    assert report["summary"]["missing"] == 6
    assert report["summary"]["graded"] == 0
    assert (tmp_path / "out" / "report.md").is_file()
    assert (tmp_path / "out" / "human_review.csv").is_file()
    assert all(row["status"] == "missing" for row in report["results"])


def test_invalid_case_is_rejected():
    with pytest.raises(ValueError, match="forbidden"):
        validate_case({
            "id": "bad-case",
            "input": {"target_role": "Java", "source_text": "原文"},
            "fact_card": {},
            "ground_truth": {"required_facts": [{"id": "f1", "text": "事实", "match": ["事实"]}],
                             "forbidden_expansions": [{"reason": "缺 text"}]},
            "role_direction": "backend",
            "career_stage": "entry",
            "material_density": "rich",
            "has_jd": False,
        })
