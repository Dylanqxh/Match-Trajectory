from app.gates import polish_draft
from app.models import Education
from app.resume_layout import apply_editorial_order, education_text, order_work_by_focus
from app.skill import repair_open_periods


def test_education_text_keeps_school_tags_separate_from_the_major():
    row = Education(id="edu", school="华南理工大学", degree="硕士", major="控制科学与工程", tags=["985", "双一流"])
    assert education_text(row) == "华南理工大学 · 985 / 双一流 · 控制科学与工程 · 硕士"


def test_editorial_answer_moves_the_chosen_project_to_the_front():
    sections = [
        {"id": "work", "kind": "work", "title": "蚂蚁国际", "items": [{"id": "w", "text": "工作", "fact_ids": ["e1"]}]},
        {"id": "soccer", "kind": "project", "title": "CVPR 2026 SoccerNet Challenge",
         "items": [{"id": "s", "text": "竞赛", "fact_ids": ["e3"]}]},
        {"id": "sleep", "kind": "project", "title": "基于自监督睡眠语言模型的睡眠诊断系统",
         "items": [{"id": "sl", "text": "项目", "fact_ids": ["e2"]}]},
        {"id": "skills", "kind": "skills", "title": "专业技能", "items": [{"id": "k", "text": "技能", "fact_ids": ["e1"]}]},
    ]
    answers = [{"fact_ids": ["e2"], "answer": "篇幅偏好：睡眠诊断系统在前（Graph Transformer、SleepGPT）"}]
    ordered = apply_editorial_order(sections, answers)
    assert [row["id"] for row in ordered] == ["work", "sleep", "soccer", "skills"]
    assert [row["id"] for row in apply_editorial_order(sections, [])] == ["work", "soccer", "sleep", "skills"]


def test_focus_order_orders_split_business_lines_within_one_company():
    sections = [
        {"id": "heartbeat", "kind": "work", "organization": "蚂蚁国际", "title": "蚂蚁国际｜LLM算法实习生｜Heartbeat",
         "items": [{"id": "h", "text": "Heartbeat 流式 Voice Agent 工具决策训练", "fact_ids": ["e1"]}]},
        {"id": "speech", "kind": "work", "organization": "蚂蚁国际", "title": "蚂蚁国际｜LLM算法实习生｜端到端语音",
         "items": [{"id": "s", "text": "端到端语音模型后训练与合成数据闭环", "fact_ids": ["e1"]}]},
        {"id": "mx", "kind": "work", "organization": "马上消费金融科技", "title": "马上消费金融科技",
         "items": [{"id": "m", "text": "线上错误分析与微调", "fact_ids": ["e1"]}]},
    ]
    focus = ["端到端语音模型后训练与合成数据闭环", "流式Voice Agent工具决策训练"]
    ordered = order_work_by_focus(sections, focus)
    assert [row["id"] for row in ordered] == ["speech", "heartbeat", "mx"]


def test_open_period_is_filled_only_when_the_cited_source_says_until_now():
    payload = {"sections": [{"id": "p", "start_date": "2025-04", "end_date": "",
                             "items": [{"text": "项目", "fact_ids": ["e1"]}]}]}
    evidence = [{"id": "e1", "text": "基于自监督睡眠语言模型的睡眠诊断系统 2025.04 - 至今"}]
    assert repair_open_periods(payload, evidence)["sections"][0]["end_date"] == "至今"

    closed = {"sections": [{"id": "p", "start_date": "2024-01", "end_date": "",
                            "items": [{"text": "项目", "fact_ids": ["e1"]}]}]}
    assert repair_open_periods(closed, [{"id": "e1", "text": "项目 2024.01 - 2024.06"}])["sections"][0]["end_date"] == ""


def test_short_continuation_merges_but_a_distinct_short_item_stays():
    first = "负责订单查询接口的开发与联调，使用 Java 和 MySQL 完成查询、取消和库存校验，并在测试环境完成验证。"
    payload = {"summary": None, "sections": [{"id": "work", "title": "工作 / 实习经历", "kind": "work", "items": [
        {"id": "w1", "text": first, "fact_ids": ["e1"]},
        {"id": "w2", "text": "在 FDB-v3 评估整体决策质量与预执行效果。", "fact_ids": ["e1"]},
        {"id": "w3", "text": "编写测试记录。", "fact_ids": ["e1"]},
    ]}]}
    polished = polish_draft(payload, {"input": {"source_text": first + "在 FDB-v3 评估整体决策质量与预执行效果。编写测试记录。", "jd": ""}})
    items = polished["sections"][0]["items"]
    assert [item["id"] for item in items] == ["w1", "w3"]
    assert "在 FDB-v3 评估" in items[0]["text"]


def test_overlong_work_bullet_is_split_at_the_first_semicolon_with_citations():
    first = ("负责订单查询接口的开发与联调，使用 Java 和 MySQL 完成查询、取消、库存校验与异常分支处理，"
             "并在测试环境完成接口验证和问题记录，保留测试数据与对照结果。")
    second = "同时编写接口文档、测试记录和联调说明，覆盖正常流程与异常流程，供后续维护和复现。"
    payload = {"summary": None, "sections": [{"id": "work", "title": "工作 / 实习经历", "kind": "work", "items": [
        {"id": "w1", "text": first + "；" + second, "fact_ids": ["e1"],
         "highlights": ["Java 和 MySQL", "接口文档"]},
    ]}]}
    polished = polish_draft(payload, {"input": {"source_text": first + second, "jd": ""}})
    items = polished["sections"][0]["items"]
    assert [item["id"] for item in items] == ["w1_a", "w1_b"]
    assert all(item["fact_ids"] == ["e1"] for item in items)
    assert items[0]["text"].startswith("负责订单查询接口")
    assert items[1]["text"].startswith("同时编写接口文档")
    assert items[0]["highlights"] == ["Java 和 MySQL"]
    assert items[1]["highlights"] == ["接口文档"]
