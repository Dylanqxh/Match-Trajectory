# 决策与验证记录

用途：每次对产品行为、质量门禁或架构做实质改动时，先写假设，后填结果。
本文只记录**可以被证据推翻的判断**，不记录任务清单、bug 列表、版本发布说明，也不记录"打算做什么"。

## 使用规则

1. **写在前。** 动手前先写条目，状态为 `proposed`。写不出可验证的假设，说明还没想清，先别改。
2. **一条一个判断。** 一次提交对应一个可测的因果主张。同时改了三件事就拆三条，靠"依赖"字段关联。
3. **结果必须来自证据。** 测试名、命令输出、对照实验数字，或一次真实模型运行的观察记录。不接受"感觉更稳了""代码更清晰了"这类结论。
4. **四种结案。**
   - `confirmed`：按假设改善，且没有引入新失败。
   - `refuted`：没有改善，或引入回归。回归要写清被破坏的用例。
   - `inconclusive`：证据不足。必须写明缺什么证据、为什么现在拿不到。
   - `superseded`：被后来的条目取代。写明取代它的编号。
5. **不删条目。** 结案后保留原文，只在末尾补"结果"。结论错了也要留着，那是最有价值的记录。
6. **只追加。** 新条目写在文末编号最大处，摘要表同步加一行。

### 条目模板

```
## D-00N 标题

- 状态：proposed
- 日期：YYYY-MM-DD
- 触发：什么现象或证据让你要改
- 决定：一句话说明改什么
- 假设：如果做 X，那么 Y 会变成 Z，因为……（必须可被推翻）
- 代价与风险：显式列出，包括"不改会怎样"
- 怎么验证：具体命令、对照实验、观测指标、通过标准
- 依赖：无 / D-00M
- 结果：（结案时填，含证据出处）
- 代码：path:function
```

## 摘要

| # | 日期 | 状态 | 一句话 |
| --- | --- | --- | --- |
| D-001 | 2026-12-08 | proposed | 透传缓存 token 并计算成本，让预算从"次数/时长"变成"钱" |
| D-002 | 2026-12-08 | refuted | 对高风险句子做上下文隔离的逐条审计，补 bulk 审阅的放水 |
| D-003 | 2026-12-08 | proposed | 削减整篇审阅的职责，只判岗位适配与易读性 |
| D-004 | 2026-12-08 | confirmed | 正式导出拦截未处理强阻断，草稿放行 |
| D-005 | 2026-12-08 | confirmed | 审阅问题分强阻断/提示/建议三级，建议不再自动触发修正 |
| D-006 | 2026-12-08 | confirmed | 教育标签、排序选择、至今、长条目与标题引用在成稿链路中修复 |
| D-007 | 2026-12-08 | confirmed | 条目改为 60—100 字并合并纯结果/续句，关键指标优先加粗 |

## 未决问题

问题不是决定，不进摘要表。有结论时改写成 D 条目并在此处标注编号。

### Q-001 强阻断是否应该阻止导出

- 事实：`app/exports.py:check_export` 只校验版本号与"内容非空"，`AIInfo.has_blockers()` 与 `gates.gaps_need_resolution()` 都没有进入导出路径。有 blocking 问题或【待补充】标记的简历仍可下载 PDF/Word。
- 与承诺的落差：README 写的是"逐项核对事实后再导出"。
- 待定选项：① 实现硬拦截；② 不拦截，但在导出确认与文件内明确标注"未核对"；③ 仅对 blocking 拦截、对 warning 放行。
- 决定前需要：至少一次真实使用记录，说明硬拦截是否会让用户卡住；以及导出物是否允许带"未核对"标记（涉及交付观感）。
- 结论：采用③的变体——正式导出仅拦截未处理 blocking，草稿始终放行，manifest 记录未处理数量；见 D-004。真实用户是否会被卡住仍待试用记录。

### Q-002 门禁规则是否去样例化

- 事实：`app/gates.py` 843 行，`SKILL_NAMES` 含 `MySQL Binlog`、`OceanBase OMS`、`分库分表`，`GENERIC_BLOCK_TITLES` 含 8 种"工作 / 实习经历"空格变体，另有"校 ACM 集训队"等具体样例痕迹。对示例简历准，换一份材料大概率失准。
- 待定选项：① 把技能词典、板块别名、奖项词外置为数据文件，正则逻辑参数化；② 保持现状，只在新增案例时追加；③ 用 D-002 的审计层吸收语义判断，让正则回归纯字面比对（D-002 已 refuted，整篇审阅本身已能拦住这些样例，故选项目前缺少依据）。
- 决定前需要：至少 3 份来源不同的真实材料跑一遍，统计误报与漏报。

---

## D-001 透传缓存 token 并计算成本

- 状态：proposed
- 日期：2026-12-08
- 触发：预算只有 `calls` 与 `elapsed_ms` 两个代理量，用户无法知道一次生成花了多少钱；同时 `app/provider_protocols.py` 在归一化 usage 时丢弃了缓存字段，成本无法拆成"缓存输入 / 未缓存输入 / 输出"三段。
- 决定：在 `safe_usage` 保留 `cached_tokens`，在 job 上累计分阶段 usage，按供货商价格表折算金额，暴露到任务接口与前端。
- 假设：累计 usage 并按公开价格折算后，页面显示的金额与该供货商账单的偏差在 ±10% 以内；且用户看到金额后，会更愿意调整"允许追问/启用主管"这类加价选项。
- 代价与风险：价格表需要随供货商调整而维护，过期价格会给出错误的确定性；DeepSeek 等按缓存命中分段计价时口径需单独确认。不改则继续用"次数"代替成本，无法解释为什么同样的 8 次调用有人花 0.2 元有人花 3 元。
- 怎么验证：
  1. 单测：给定 usage 与价格表，成本计算覆盖缓存命中、命中为 0、模型未知三种情形。
  2. 对照：一次真实生成后，把页面金额与供货商控制台账单比对，记录偏差百分比。
  3. 回归：`tests/test_budget.py` 与 `tests/test_api.py` 全绿。
  4. 观测：第二次同一简历生成时 `cached_tokens > 0`，且成本低于首次。
- 依赖：无
- 结果：（待填）
- 代码：`app/provider_protocols.py:decode_response`、`app/model_client.py:safe_usage`、`app/workflow.py:_request`、`app/pricing.py`（新增）

## D-002 对高风险句子做上下文隔离的逐条审计

- 状态：refuted
- 日期：2026-12-08
- 触发：`app/workflow.py:review_stage` 在程序门禁通过后，用**一次**模型调用、一份包含全部证据与整篇正文的上下文，同时判"岗位适配 / 个人贡献 / 亮点证据 / 易读性"。这类单点同构判断容易因为整篇通顺而放宽"证据"维度，而"把组员工作写成自己的""把参与写成主导"恰好只能靠语义判断，正则判不了。
- 决定：在程序门禁之后、整篇审阅之前，新增一层审计：只对按风险打分选出的至多 3 条句子，各自发一个只含"该句 + 它所引用的原文"的独立请求，输出结构化裁决。
- 假设：对 5 条"整篇通顺但单句越界"的合成样例，隔离审计能拦住至少 4 条，而现有管线（门禁 + 整篇审阅）拦不住；同时不引入新的误报，现有测试夹具新增 blocking 为 0。
- 代价与风险：每次审计是一次新增模型调用，需要独立预算；延迟增加约 3—5 秒；审计模型可能把小问题升级成 blocking，制造"审阅地狱"。约束：`weak` 只能产出 warning，只有 `unsupported` / `misattributed` 才升 blocking；审计结论必须带原文引文，引文不是原文子串则结论不受理；审计失败降级为一条 warning，绝不阻塞交付。
- 怎么验证：
  1. 对照实验：5 条合成样例分别跑"现有管线"与"现有管线 + 审计"，记录各自拦下的条数与新增误报数。通过标准：拦截 ≥4/5，误报新增 0。
  2. 回归：`pytest tests -q` 全绿，重点看 `test_writing_gates.py` 与 `test_resume_agent.py`。
  3. 预算：一次 `recheck` 的 `calls` 不超过 8，p95 延迟增加不超过 6 秒。
  4. 降级：mock 一个审计请求超时，任务仍能到达 `ready`，且 issues 中有一条"未完成核查"的 warning。
- 依赖：无（建议先做 D-001，便于观察审计的真实增量成本）
- 结果：refuted（2026-12-08，`deepseek-chat`）。两次真实运行：
  1. 单句集 `evaluation/audit-cases.json`：程序门禁对 5 条越界均未 blocking；隔离审计 5/5 blocking，clean 新增 blocking 0、警告 0，7 次审计调用，p95 2593ms。同一批固定候选跑整篇审阅（`--baseline-review`）也 5/5 blocking，审计增量为 0。
  2. 整篇草稿集 `evaluation/audit-cases-full.json`（5 条越界混在 5—7 条正常表述中）：程序门禁 5 条均未 blocking；隔离审计 5/5，clean blocking 0；整篇审阅同样 5/5，审计增量 0；13 次调用，p95 1375ms，0 失败。
  报告：`evaluation/runs/audit-acceptance-d002-20261208-baseline/report.md` 与 `evaluation/runs/audit-full-d002-20261208/report.md`（本地，未提交）。
  结论：现有整篇审阅已加载 `claim-audit.md` / `review-boundaries.md`，在这两组合成样例上能独立拦住全部越界；隔离审计没有带来增量拦截。审计层保留为 opt-in（`GenerationInput.audit=False` 默认关闭），不作为默认质量改进；若要验证其价值，需换更弱/更便宜的整篇审阅、更长更密集的草稿，或先按 D-003 削减审阅职责后重跑。
- 代码：`app/audit.py`（新增）、`app/workflow.py:review_stage`、`app/budget.py:BudgetPolicy.can_audit`、`app/generation_models.py:GenerationInput.audit`、`tools/audit_acceptance.py`（新增）、`evaluation/audit-cases.json` 与 `evaluation/audit-cases-full.json`（新增）

## D-003 削减整篇审阅的职责

- 状态：proposed
- 日期：2026-12-08
- 触发：若保留整篇审阅对"证据 / 贡献"两维的判定，会出现两套口径：审计层判 blocking、整篇审阅判 pass，结论互相抵消，用户看到自相矛盾的报告。
- 决定：整篇审阅只保留岗位适配、易读性与结构判断，`evidence` 与 `contribution` 两维交给审计层，聚合由确定性的规则完成，不做模型投票。
- 假设：削减职责后，整篇审阅对"易读性 / 适配度"的判断质量不下降（以现有 `QualityReview` 四维评分的分布变化为观测），同时不再出现"审计 blocking 而审阅 pass"的冲突报告。
- 代价与风险：整篇审阅失去对个别句子的证据判断能力，若审计层漏选某句，该句可能无人过问。缓解：`weak` 类审计结论仍以 warning 进入同一 issues 列表。不改则两套口径并存。
- 怎么验证：
  1. 冲突统计：连续 20 次生成中，`audit blocking 且 review verdict == pass` 的记录数应为 0。
  2. 质量分布：削减前后各 20 次生成的 `QualityReview` 四维评分分布无显著偏移（记录均值与分布形状）。
  3. 回归：`tests/test_graph_workflow.py`、`tests/test_writing_gates.py` 全绿。
- 依赖：D-002（已 refuted；削减整篇审阅职责的前提不成立，需先证明目标场景下整篇审阅确实漏报，再另立假设）
- 结果：（待填）
- 代码：`app/workflow.py:review_stage`、`app/skill.py:validate_quality`、`app/writing_quality.py:editorial_quality`

## D-004 正式导出拦截未处理强阻断，草稿放行

- 状态：confirmed
- 日期：2026-12-08
- 触发：Q-001；`app/exports.py:check_export` 原来只校验 revision 与内容非空，有 blocking 问题的简历仍能下载正式文件；PRD F6.2 要求"无未处理强阻断即可正式导出"。
- 决定：正式导出（`draft=False`）遇到未处理 blocking 时返回 422，提示修改、标记"这是真实的"或下载草稿；草稿导出（`draft=True`）始终允许；manifest 记录 `draft`、`review`、`unresolved_blocking`。
- 假设：正式导出不再可能带未处理 blocking；草稿仍可下载；手工简历、示例简历、已解除 blocking 的版本和只有 warning/suggestion 的版本不受影响。
- 代价与风险：用户可能被卡住，所以保留草稿逃生；`source_reviewed` / `deleted` 解除阻断；不拦截 warning、suggestion 和 gaps，避免把提示当成事实错误。不改则"逐项核对后再导出"只是文案。
- 怎么验证：
  1. `tests/test_exports.py::test_unresolved_blocking_blocks_formal_export_but_allows_draft`：正式 422，草稿 200，草稿带"草稿"标记，manifest `unresolved_blocking=1`。
  2. `test_resolved_blocking_allows_formal_export`：`source_reviewed` 后正式导出 200，manifest `unresolved_blocking=0`。
  3. 回归：`pytest tests -q` 全绿。
- 依赖：无
- 结果：confirmed（工程验证，2026-12-08）：上述两个测试通过；后端 418 passed，2 个 PDF 测试因当前沙箱 Playwright `EPERM` 失败，与导出逻辑无关。真实用户是否因拦截卡住、草稿观感是否可接受，仍待试用记录；因此 UI 同时保留草稿按钮和明确文案。
- 代码：`app/exports.py:check_export`、`app/main.py:IncompleteResume` handler、`web/src/App.tsx:download`、`tests/test_exports.py`

## D-005 审阅问题分强阻断/提示/建议三级

- 状态：confirmed
- 日期：2026-12-08
- 触发：PRD F5.1 要求三级；当前 `Issue.severity` 只有 blocking/warning，长度、结构、版面类建议和事实提示混在一起，长草稿会自动触发修正调用，用户无法区分"必须处理"和"可以忽略"。
- 决定：`Issue.severity` 增加 `suggestion`；`validate_quality` 的长度/重复/条目数问题、结构类 `gate_warnings`、`QualityReview.readability` 归为 suggestion；只有 blocking 影响正式导出；建议不触发自动 revise，提示和强阻断仍可触发。
- 假设：三级文案能让用户区分必须处理与可忽略；建议不再消耗 revise 调用；blocking 判定和事实门禁不变。
- 代价与风险：长草稿不再自动修正，用户可能忽略建议；supervisor 的可选问题集合收窄，只保留 warning/blocking；UI 需要新标签。不改则所有非阻断问题都叫"warning/建议"，用户无法判断优先级。
- 怎么验证：
  1. `tests/test_workflow.py::test_long_draft_surfaces_a_suggestion_without_spending_a_revision`：长草稿 `calls` 仍为 plan/draft/review，issues 中出现 suggestion。
  2. `tests/test_resume_structure.py::test_readability_warnings_are_actionable_and_do_not_claim_factual_errors`：`validate_quality` 全部为 suggestion。
  3. `web/src/reviewIssues.test.tsx`：suggestion 分组显示"写作建议"，不出现阻断处理按钮；`exportFlow.test.ts` 只统计未处理 blocking。
  4. 回归：后端 418 passed、前端 54 passed、typecheck/ruff 通过。
- 依赖：D-004
- 结果：confirmed（工程验证，2026-12-08）：上述测试通过。真实用户对"强阻断/提示/建议"文案的理解和采纳率尚未验证；若误判率高，下一轮按类型调整分级。
- 代码：`app/generation_models.py:Issue`、`app/skill.py:validate_quality`、`app/gates.py:gate_warnings`、`app/writing_quality.py:quality_issues`、`app/phases.py:transition`、`app/supervisor.py:eligible_issues`、`web/src/api.ts`、`web/src/reviewIssues.tsx`

## D-006 教育标签、排序选择、至今、长条目与标题引用

- 状态：confirmed
- 日期：2026-12-08
- 触发：一份真实算法简历生成后出现五类可见问题：教育专业被“双一流”占用；用户明确选择某个项目在前，成稿却把另一个项目排前；原文写明“至今”的项目被留空；同一公司的两条业务线合并成一组长 bullet，单条超过 110 字；项目标题里的团队名次（如 3/20）因证据切片落在另一段引用中，被程序误判为 blocking。
- 决定：
  1. `Education` 新增 `tags`；上传解析把 985/211/双一流 放进 tags，专业选择排除标签和“研究生”等噪声，不再让标签占专业字段。
  2. `apply_editorial_order` 按 plan 的“哪项在前”回答移动整个公司/项目组；`order_work_by_focus` 在同一公司内按 plan focus 排列拆分后的业务线。
  3. `repair_open_periods` 只在引用原文明确写“至今”时补 `end_date`。
  4. `polish_draft` 对超过 110 字且含分号的 work/project 条目拆成两条，保留 fact_ids 和 highlights；论文/引用行豁免；长条目和过长技能行改为 warning，触发一次有界修订。
  5. `repair_heading_citations` 只在标题证据属于该 section、且条目缺失的数字全部出现在标题行时，补上标题证据引用。
- 假设：重新生成后，教育专业与标签正确，项目顺序符合用户选择，明确“至今”的经历保留，长条目变短，标题数字不再误阻断；不新增无依据事实。
- 代价与风险：tags 改变内容哈希，但空 tags 被排除，旧版本哈希不变；拆分可能改变条目数量和 ID；标题引用修复只补同 section 已引用的标题证据，不跨项目补证据。Skill 规则仍需模型遵守，host 只能修复可确定的部分。
- 怎么验证：
  1. `tests/test_intake.py::test_school_tags_do_not_replace_the_major`；`tests/test_editorial_layout.py` 的 6 个测试覆盖 tags、排序、至今、拆分、续句合并、focus 排序。
  2. `tests/test_workflow.py::test_long_draft_triggers_a_bounded_revision`；后端 424 passed（2 个 PDF 测试因沙箱 Playwright `EPERM` 失败），前端 54 passed、typecheck/build/ruff 通过。
  3. 真实 DeepSeek 重跑同一份上传材料：模型输出已按业务线拆成两个 work section；用当前 host 代码重放同一 draft 后，教育专业/标签正确，用户选择的项目在前，项目保留“至今”，Soccer 标题引用补齐，`validate_draft` 无 blocking。材料与输出只留在本地 `.tmp-test/realgen/`，未提交。
- 依赖：D-005
- 代码：`app/models.py:Education`、`app/intake.py:_education_from_line`、`app/resume_layout.py:education_text/apply_editorial_order/order_work_by_focus`、`app/skill.py:repair_heading_citations/repair_open_periods/validate_quality`、`app/gates.py:polish_draft/_split_long_item`、`app/phases.py:prepare_draft`、`skills/resume-writing/SKILL.md`、`references/editorial.md`、`references/roles/algorithm.md`

## D-007 重设条目密度与重点标记

- 状态：confirmed
- 日期：2026-12-08
- 触发：D-006 后模型把一条经历拆成很多条 30—60 字的短句，页面出现大量横向留白；纯结果条与动作条分开，重点指标没有加粗，读者看不出每条贡献。
- 决定：
  1. Skill 改为每段核心经历 2—3 条、每条 60—100 字（硬上限 110）；结果和方法放在同一条，结果在前半句，不把纯结果单独成条；只在超过 110 字且含两个独立贡献时拆。
  2. `polish_draft` 在生成后把“纯结果 + 下一条动作”合并（仅当结果以独立评测集/团队/FDB/准确率等开头、且合并后 ≤110 字），把以“在/并/同时/以及/通过/开展”开头的短续句并入上一条；不合并普通短条目，避免改写 supervisor 未选中的独立条目。
  3. `presentation_highlights` 扩展指标识别（下降/提升/准确率/覆盖率/pp/CER/Top-3/3/20/14 项/7k 条等），按“准确率/Top/百分比优先、文本顺序次之”选最多 2 处，并去掉重叠片段；渲染和 DOCX 继续保持粗体。
  4. 校园块的标题统一为「校园与荣誉」，避免块标题与子标题重复。
  5. `validate_quality` 把“单段超过 4 条”“纯结果条”“技能行超过 60 字”变为 warning，触发一次有界修订。
- 假设：重新生成或重放后，每条能看出本人动作/结果，页面单页更满，关键指标有粗体；不新增事实；supervisor 未选中的独立短条目不会被合并改写。
- 代价与风险：合并会改变 item id，只对“纯结果 + 动作”和明确的续句做；不会合并普通独立短条目。Highlight 仍受最多 2 处和覆盖率上限约束，不能保证每个数字都加粗。
- 怎么验证：
  1. `tests/test_editorial_layout.py::test_short_continuation_merges_but_a_distinct_short_item_stays`、`tests/test_writing_gates.py::test_small_headings_and_quantitative_results_receive_literal_emphasis`。
  2. `tests/test_supervisor.py::test_supervisor_revision_cannot_rewrite_an_unselected_item` 与 `tests/test_workflow.py::test_removed_problem_item_can_be_manually_resolved_without_model` 仍通过，确认未选/独立短条目没有被合并。
  3. 真实材料重放后导出 PDF：单页、教育标签/顺序正确、关键指标加粗、页面底部留白明显减少。本地 `.tmp-test/final.pdf`，未提交。
  4. 回归：后端 424 passed（2 个 PDF 测试因沙箱 Playwright `EPERM` 失败），前端 54 passed、typecheck/build/ruff 通过。
- 依赖：D-006
- 结果：confirmed（工程验证，2026-12-08）。真实用户对“加粗密度/页面饱满度”的最终观感仍待确认；如果仍觉得空，下一步应提高基础字号或减少块间距，而不是继续拆/合并条目。
- 代码：`skills/resume-writing/SKILL.md`、`references/editorial.md`、`app/gates.py:polish_draft/_merge_result_with_next/_merge_short_items`、`app/resume_layout.py:presentation_highlights`、`app/skill.py:validate_quality`

---

## 维护

- 已结案的条目里，仍然成立的设计约束，季度性地提炼进 `docs/简历Agent架构设计方案.md`；本文件不删条目。
- 一条条目连续两个季度停在 `inconclusive`，要么补证据，要么改写成 Q 条目重新排队。
- 新条目只追加，不改旧条目的日期与假设。
