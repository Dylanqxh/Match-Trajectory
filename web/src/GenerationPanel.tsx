import { useEffect, useRef, useState } from "react";
import { api, GenerationJob, Resume } from "./api";
import { ResumeText } from "./ResumeText";
import { QualityReport } from "./QualityReport";
import { AgentExecutionTrace } from "./executionTrace";
import { isEditingOutside, nextProgressFocus } from "./progressPlacement";

const stages: Record<string, string> = { plan: "正在材料分析", draft: "正在简历写作", review: "正在事实审阅", revise: "正在修正", supervise: "正在主管判断" };

export function stageActivity(state: string, stage: string): string {
  if (state === "waiting_input") return "正在等待补充";
  if (state === "queued") return "排队中";
  if (state === "ready") return "已完成";
  if (state === "failed" || state === "interrupted") return `停在${stages[stage] || "当前步骤"}`;
  return stages[stage] || "整理材料";
}
const states: Record<string, string> = { queued: "排队中", running: "正在生成", waiting_input: "想再问你一句", ready: "初稿好了", failed: "还没有生成完", interrupted: "中途停了", cancelled: "已取消" };

export function recoveryCopy(job: { draft: unknown; stage: string }): string {
  if (job.draft) return "可以回到材料区改一改再生成，也可以再试一次。已经写进正文的内容不会凭空补上缺口。";
  if (job.stage === "plan" || job.stage === "queued") {
    return "计划这一步没有通过。材料都还在，简历正文还没有写入。可以修改材料后再生成，或再试一次。";
  }
  return "这一步没有完成。材料都还在，已有简历版本也不会被覆盖。可以再试一次。";
}

function calmError(job: GenerationJob): string {
  const raw = job.error || "";
  if (/\/[A-Za-z0-9_<>]+|结构不匹配|脱敏|脱散|JSON|schema/i.test(raw)) {
    return "这次没能把草稿整理成一份完整简历。材料都还在，没有把缺口写进正文。";
  }
  return raw;
}
function resumeDate(value?: string) {
  return (value || "").replace(/((?:19|20|21)\d{2})-(0[1-9]|1[0-2])/g, "$1.$2");
}

export function FollowupQuestions({ questions, choices, notes, busy, onChoice, onNote, onSubmit, onSkip }: {
  questions: { id: string; text: string; kind?: "choice" | "note"; options?: { id: string; label: string; recommended?: boolean }[] }[];
  choices: Record<string, string>; notes: Record<string, string>; busy: boolean;
  onChoice: (questionId: string, optionId: string) => void; onNote: (questionId: string, value: string) => void;
  onSubmit: () => void; onSkip: () => void;
}) {
  return <div className="questions"><p>最多再问这一轮。选项都来自已有材料，推荐只表示先写哪一段。可以不选，跳过也不会被当成事实确认。</p>
    {questions.map(question => {
      const options = question.kind === "choice" ? question.options || [] : [];
      return <fieldset key={question.id} className="followup-question">
        <legend>{question.text}</legend>
        {options.length > 0 ? options.map(option => <label className="checkbox-label" key={option.id}>
          <input type="radio" name={`followup-${question.id}`} checked={choices[question.id] === option.id}
            onChange={() => onChoice(question.id, option.id)}/>
          <span>{option.label}{option.recommended ? "（推荐）" : ""}</span>
        </label>) : <textarea aria-label={question.text} rows={2} maxLength={4000} value={notes[question.id] || ""}
          onChange={event => onNote(question.id, event.target.value)}/>}
        {options.length > 0 && <label>补充一句，可选<input value={notes[question.id] || ""} maxLength={300}
          onChange={event => onNote(question.id, event.target.value)} placeholder="不写也可以"/></label>}
      </fieldset>;
    })}
    <div className="button-row"><button className="primary" type="button" disabled={busy} onClick={onSubmit}>提交并继续</button>
      <button className="secondary" type="button" disabled={busy} onClick={onSkip}>跳过，先看初稿</button></div></div>;
}

export function GenerationPanel({ jobId, onClose, onAdopt, beforeAdopt, onFinished }: {
  jobId: string; onClose: () => void; onAdopt: (row: Resume) => void; beforeAdopt: () => boolean;
  onFinished: (job: GenerationJob) => void;
}) {
  const [job, setJob] = useState<GenerationJob | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [choices, setChoices] = useState<Record<string, string>>({});
  const [refresh, setRefresh] = useState(0);
  const callbacks = useRef({ onFinished }); callbacks.current = { onFinished };
  const panelRef = useRef<HTMLElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const draftRef = useRef<HTMLDivElement>(null);
  const retryRef = useRef<HTMLButtonElement>(null);
  const seenJob = useRef("");
  const followupUsed = useRef(false);
  const outcomeFocused = useRef<"" | "draft" | "retry">("");
  function editingNow() {
    const active = document.activeElement;
    const panel = panelRef.current;
    return isEditingOutside(active instanceof HTMLElement ? active : null, Boolean(panel && active && panel.contains(active)));
  }
  function inView() {
    const panel = panelRef.current;
    if (!panel) return true;
    const rect = panel.getBoundingClientRect();
    const height = window.innerHeight || document.documentElement.clientHeight;
    const width = window.innerWidth || document.documentElement.clientWidth;
    return rect.bottom > 0 && rect.right > 0 && rect.top < height && rect.left < width;
  }
  function place(reason: "appear" | "followup" | "ready" | "failed") {
    const decision = nextProgressFocus({
      reason, inView: inView(), editing: editingNow(), followupUsed: followupUsed.current, outcomeFocused: outcomeFocused.current,
    });
    followupUsed.current = decision.followupUsed;
    outcomeFocused.current = decision.outcomeFocused;
    if (decision.scroll) panelRef.current?.scrollIntoView({ block: "start" });
    if (decision.focus === "progress-title") titleRef.current?.focus({ preventScroll: true });
    if (decision.focus === "draft") draftRef.current?.focus({ preventScroll: true });
    if (decision.focus === "retry") retryRef.current?.focus({ preventScroll: true });
  }
  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    setJob(null); setError(""); setAnswers({}); setChoices({});
    async function poll() {
      try {
        const row = await api<GenerationJob>(`/api/generation-jobs/${jobId}`);
        if (stopped) return;
        setJob(row); setError("");
        callbacks.current.onFinished(row);
        if (["queued", "running"].includes(row.state)) timer = setTimeout(() => void poll(), 800);
      } catch (error) { if (!stopped) setError((error as Error).message); }
    }
    void poll();
    return () => { stopped = true; clearTimeout(timer); };
  }, [jobId, refresh]);
  useEffect(() => {
    if (!job) return;
    if (seenJob.current !== job.id) {
      seenJob.current = job.id;
      followupUsed.current = false;
      outcomeFocused.current = "";
      place("appear");
    }
    if (job.state === "ready" && job.draft) place("ready");
    else if (job.state === "failed" || job.state === "interrupted") place("failed");
  }, [job]);
  async function act(work: () => Promise<void>) {
    setBusy(true); setError("");
    try { await work(); } catch (error) { setError((error as Error).message); }
    finally { setBusy(false); }
  }
  async function command(action: string, body = {}) {
    await api(`/api/generation-jobs/${jobId}/${action}`, body); setRefresh(x => x + 1);
  }
  const canRecoverDraft = job?.mode === "generate" && ["failed", "interrupted"].includes(job.state) && (job.draft || job.framework);
  const gaps = job ? [...(job.coverage_notes || []), ...(job.plan?.gaps || [])].filter((note, index, all) => note && all.indexOf(note) === index) : [];
  const failure = job && ["failed", "interrupted"].includes(job.state) ? calmError(job) : "";
  return <section className="generation-panel" id="generation-progress" aria-label="AI 生成任务" ref={panelRef}>
    <div className="panel-title"><div><span className="eyebrow">初稿</span><h2 id="generation-progress-title" tabIndex={-1} ref={titleRef}>{job?.state === "waiting_input" ? "等你补充一项" : job?.draft ? "看看这版简历" : job?.state === "failed" ? "还没生成完" : "正在生成"}</h2></div>
      <button className="text-button" onClick={onClose}>收起</button></div>
    {error && <p className="error" role="alert">{error}<button onClick={() => setRefresh(x => x + 1)}>刷新</button></p>}
    {!job && !error && <p className="chat-empty">正在打开这次生成…</p>}
    {job && <>
      <div className="generation-state"><strong>{job.state === "waiting_input" ? "正在等待补充" : states[job.state] || "处理中"}</strong><span>{job.input.target_role} · {stageActivity(job.state, job.stage)}</span></div>
      <AgentExecutionTrace receipts={job.step_receipts} currentStage={job.stage} jobState={job.state}/>
      {failure && job && <div className="generation-recover"><strong>{failure}</strong><p>{recoveryCopy(job)}</p></div>}
      {job.stop_reason && !failure && <p className="notice">{job.stop_reason}</p>}
      {job.service_warning && <p className="notice">{job.service_warning}</p>}
      {job.framework && <p>目前只有目标岗位，还没有可以写进简历的经历。可以先进入编辑器自己写，或补充一段真实材料后再生成。</p>}
      {job.state === "waiting_input" && job.plan?.questions && <FollowupQuestions questions={job.plan.questions}
        choices={choices} notes={answers} busy={busy}
        onChoice={(questionId, optionId) => setChoices(current => ({ ...current, [questionId]: optionId }))}
        onNote={(questionId, value) => setAnswers(current => ({ ...current, [questionId]: value }))}
        onSubmit={() => void act(async () => { place("followup"); await command("answer", { question_group: job.question_group, answers, choices, skip: false }); })}
        onSkip={() => void act(async () => { place("followup"); await command("answer", { question_group: job.question_group, answers: {}, choices: {}, skip: true }); })}/>}
      {gaps.length > 0 && <div className="gap-notes"><h3>这些先别写进简历</h3><p>材料里还没写清的地方，只放在这里提醒你。不会自动补进正文。</p>
        {gaps.map(note => <p key={note}>{note}</p>)}</div>}
      {job.draft && <div className="candidate-content" id="generation-draft" tabIndex={-1} ref={draftRef}>
        <p className="fine">{job.review?.verdict === "pass" && !job.issues.some(i => i.severity === "blocking") ? "事实审阅通过；写作质量见单独报告，仍需核对个人事实。" : "当前候选尚未通过完整审阅，可先作为草稿使用。"}</p>
        {job.draft.education?.map(row => <p key={row.id}><strong>{[row.school, row.degree, row.major].filter(Boolean).join(" · ")}</strong> {[resumeDate(row.start_date), resumeDate(row.end_date)].filter(Boolean).join(" — ")}</p>)}
        {job.draft.summary && <p>{resumeDate(job.draft.summary.text)}</p>}
        {job.draft.sections.map(section => <section key={section.id}><h3>{section.title}</h3><p className="fine">{[section.organization, section.role, [resumeDate(section.start_date), resumeDate(section.end_date)].filter(Boolean).join(" — ")].filter(Boolean).join(" · ")}</p><ul>{section.items.map(item => <li key={item.id}><ResumeText text={resumeDate(item.text)} highlights={(item.highlights || []).map(resumeDate)}/></li>)}</ul></section>)}
      </div>}
      {job.draft && <QualityReport report={job.review?.quality} sections={job.draft.sections} education={job.draft.education}/>}
      {job.skill?.role === "general" && <p className="notice">当前使用通用岗位规则，此方向尚未专项验证。</p>}
      {job.issues.length > 0 && <div className="generation-issues"><h3>需要核对的地方</h3>{job.issues.map((issue, index) => <p key={index}>
        <strong>{issue.severity === "blocking" ? "强阻断" : issue.severity === "warning" ? "提示" : "建议"}：</strong>{issue.message}{issue.suggestion && <small>{issue.suggestion}</small>}</p>)}</div>}
      <div className="button-row generation-actions">
        {canRecoverDraft && <button className="primary" disabled={busy} onClick={() => { if (beforeAdopt()) void act(async () => onAdopt(await api<Resume>(`/api/generation-jobs/${jobId}/adopt`, {}))); }}>
          把未完成草稿放入编辑器</button>}
        {["failed", "interrupted"].includes(job.state) && job.continuation?.allowed !== false && <button className="secondary" id="generation-retry" ref={retryRef} disabled={busy} onClick={() => void act(() => command("resume"))}>再试一次</button>}
        {["queued", "running", "waiting_input"].includes(job.state) && <button className="text-button" disabled={busy} onClick={() => void act(() => command("cancel"))}>取消任务</button>}
      </div>
      {["failed", "interrupted"].includes(job.state) && job.continuation && <p className="fine">{job.continuation.reason}</p>}
      <details className="generation-details"><summary>查看用到的原文</summary>
        <p>已请求模型 {job.calls} 次。费用以你选择的模型服务商账单为准。</p>
        <p>这里的引用只说明用了你提供的哪句话，并不表示已经核实过。</p>
        {job.evidence.map(item => <p className="source-evidence" key={item.id}>{item.text}</p>)}
      </details>
    </>}
  </section>;
}
