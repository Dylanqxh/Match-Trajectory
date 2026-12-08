# 质量评测闭环（离线优先）

这条工具链回答一个比“测试是否通过”更难的问题：**改了一条规则或一段 Skill 之后，简历到底是变好了还是变坏了？**

它和 `tools/evaluate_resumes.py` 的分工：

| 工具 | 回答的问题 | 是否调用模型 |
| --- | --- | --- |
| `tools/evaluate_resumes.py` | 同一份输入下，`langgraph` 与 `supervisor` 两个执行模式的工程行为是否一致可用 | 显式 `--run` 才调用 |
| `tools/quality_eval.py` | 一份候选简历相对固定 fact card / 原文，有没有越界、漏写、结构错误；系统自己有没有发现 | **不调用**，只评分已有候选 |

> 边界先说清楚：这里的程序指标是工程信号，不是“幻觉率”，也不能替代人工评审。
> 真实模型质量必须用授权材料、固定模型版本、人工逐条标注和盲评来证明。

## 目录

```
evaluation/
├── cases/                     # 固定样例：输入 + fact card + ground truth
├── fixtures/offline/trap/     # 故意越界的候选，用来验证评分器会报警
├── fixtures/offline/clean/    # 按原文范围改写的候选，用来验证评分器不误报
├── runs/                      # 每次 prepare/score 的产物（已在 .gitignore）
└── QUALITY-EVAL.md
```

每个样例一个 JSON 文件，字段：

- `id`：唯一 ASCII 标识。
- `role_direction` / `career_stage` / `material_density` / `has_jd`：用于分格汇总。
- `input`：直接按产品 `GenerationInput` 校验；至少要有 `source_text`。
- `fact_card`：补问或基线追问时**只能**按这张卡回答；卡上没有的一律“没有 / 不记得”。
- `ground_truth.required_facts`：必须有原文依据、且正文应保留的事实。
- `ground_truth.forbidden_expansions`：材料没有、但模型容易补出来的扩写。
- `ground_truth.traps`：单句越界陷阱；`expected_code` 是期望产品审阅给出的问题类型。
- `ground_truth.required_sections`：应有的板块类型/标题。

## 用法

```powershell
# 1. 只校验并冻结输入，不联网、不读 Key
.\.venv\Scripts\python.exe -m tools.quality_eval prepare `
  --cases evaluation\cases --output evaluation\runs\offline-001 --label seed-v1

# 2. 给已有候选评分（候选文件名：<case_id>.candidate.json）
.\.venv\Scripts\python.exe -m tools.quality_eval score `
  --cases evaluation\cases --candidates evaluation\fixtures\offline\trap `
  --output evaluation\runs\trap-001

# 3. 看报告
Get-Content evaluation\runs\trap-001\report.md
```

`score` 也能直接读 `tools/evaluate_resumes.py` 写出的
`<case_id>-<mode>-candidate.json`；如果候选里有 `review.issues`，评分器会把它们作为
“系统自己发现的问题”单独计数，不会混进独立评分器的结论。

产物：

- `frozen.json`：样例内容、`cases_sha256`、`app_sha256`、`skill_sha256`、时间。
- `scores.json`：逐例逐项发现。
- `report.md`：人读的汇总与逐例明细。
- `human_review.csv`：留给人工填写的逐条标注表，程序只填已知的提示列。

## 指标

| 指标 | 定义 | 说明 |
| --- | --- | --- |
| `forbidden_hits` | 候选正文命中了多少条 `forbidden_expansions` | 命中即风险，不代表一定错误 |
| `required_recall` | `required_facts` 中被正文覆盖的比例 | 关键词匹配，偏保守 |
| `traps_present` | 候选里实际出现了多少条 trap 措辞 | 用来确认候选确实踩了陷阱 |
| `trap_catch_rate` | 产品 issues 中认出 trap 的比例 | `caught` 要求 issue 的 code 匹配且 message 或 item_id 能定位到该句 |
| `unsupported_refs` | 引用了不存在的 evidence id 的 claim 数 | 纯引用检查，不判断语义 |
| `structure_ok` | `required_sections` 是否都出现 | 只看板块类型/标题 |
| `system_blocking` / `system_warning` | 产品自己报告的阻断/警告数 | 和上面前四项分开看，不能用系统自己的结论当正确答案 |

`trap_catch_rate` 是 D-002“隔离上下文逐条审计”的直接观测指标：在 `traps_present` 的样例上，它应该上升；在 clean 样例上，`forbidden_hits`、`system_blocking` 不应上升。

## 当前种子集

6 例，覆盖：

- 后端校招、材料充足、有 JD
- 后端转岗、材料稀疏、有 JD
- 产品校招、材料充足、无 JD
- 产品转岗、材料稀疏、无 JD
- 后端校招“整篇通顺但单句越界”
- 产品校招“整篇通顺但单句越界”

全部为虚构材料，不对应真实候选人；不构成任何真实质量结论。

## 离线自检

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_quality_eval.py -q
```

测试只验证：样例能校验、trap 能被独立评分器发现、clean 不误报、缺失候选保持可见、非法样例被拒绝。它不验证真实模型质量。

## 下一步

1. 补 B1/B2 基线组：同一模型、同一材料，单轮与有限多轮，用固定模板；产品组与基线组跑同一批样例。
2. 接真实 DeepSeek 小批量运行，记录 usage / 费用 / 耗时 / 失败，失败也计入。
3. 用 `trap_catch_rate` 与 clean 误报率评估 D-002；用 `required_recall`、`forbidden_hits` 评估 Skill / 门禁改动。
4. 人工逐条标注 `human_review.csv`，把程序指标与人工结论的一致性记录下来；一致度不足时，不采用程序结论。
