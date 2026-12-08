# D-002 隔离审计验收

`tools/audit_acceptance.py` 用真实模型回答一个很窄的问题：

> 对一条高风险句子，**只给该句 + 它引用的原文**做裁决，能不能拦住整篇审阅漏掉的越界？
> 同时对同一候选跑一次**整篇审阅**，把两者的拦截结果分开记录。

它不是整份简历的质量评测，也不替代人工评审。它的价值在于把“审计层有没有增量”变成可复现的数字。

## 两套样例

| 文件 | 结构 | 用途 |
| --- | --- | --- |
| `evaluation/audit-cases.json` | 每个 case 只有一个 claim | 验证审计层本身的选择、裁决、引文校验 |
| `evaluation/audit-cases-full.json` | 每个 case 是一份 5—7 条的完整草稿，其中 1 条是目标句 | 验证“整篇通顺时，整篇审阅会不会漏掉单句越界” |

每个 case 都先跑程序门禁；trap case 必须**不被程序门禁 blocking**，否则它不属于审计层的增量范围。

## 用法

```powershell
# 离线：看程序门禁、风险打分和目标句是否会被选中
.\.venv\Scripts\python.exe -m tools.audit_acceptance prepare `
  --cases evaluation\audit-cases-full.json --output evaluation\runs\audit-prep

# 真实运行；--baseline-review 同时跑整篇审阅，用于 before/after 对比
$env:EVALUATION_API_KEY = "<deepseek-key>"
.\.venv\Scripts\python.exe -m tools.audit_acceptance run `
  --cases evaluation\audit-cases-full.json --output evaluation\runs\audit-real-001 `
  --model deepseek-chat --baseline-review --max-calls 30
```

- Key 只从环境变量读取，不写入报告、样例或 run 目录。
- `run` 目录已存在时拒绝覆盖；失败按 case 记录，不中止整轮。
- 报告在 `evaluation/runs/<id>/report.json` 和 `report.md`，`evaluation/runs/` 已被 Git 忽略。

## 2026-12-08 的真实结果

模型：`deepseek-chat`。全部为虚构材料。

| 样例 | 审计拦截 | 整篇审阅拦截 | 增量 | clean blocking | p95 | 调用 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 单句集（5 trap + 5 clean） | 5/5 | 5/5 | 0 | 0 | 2593ms | 17 |
| 整篇草稿集（5 trap + 3 clean） | 5/5 | 5/5 | 0 | 0 | 1375ms | 13 |

结论：在这两组合成样例上，**整篇审阅已经能独立拦住全部越界**；隔离审计没有带来增量拦截。因此 `docs/decisions.md` 的 D-002 标记为 `refuted`，审计层改为 opt-in（`GenerationInput.audit=False` 默认关闭），保留代码和验收工具用于后续实验。

这不是说审计永远不会有用。可能改变结论的条件：

1. 整篇审阅换成更弱或更便宜的模型，单句判断力下降；
2. 草稿更长、更密集，多个越界句分散在大量正常表述中；
3. 先按 D-003 削减整篇审阅的职责，再用同一套样例重跑，确认审计能否补上。

重跑时不要改样例的 `expected` 或评分规则；只改一个变量，否则无法归因。
