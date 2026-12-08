import { useEffect, useRef, useState } from "react";
import { AgentTarget, api, clean, Content, emptyContent, GenerationJob, GenerationSummary, IntakeFields, request, Resume, Summary, unresolvedBlocking } from "./api";
import { ModelSettings } from "./ModelSettings";
import { GenerationPanel } from "./GenerationPanel";
import { ManualReview } from "./ManualReview";
import { EducationFields } from "./EducationFields";
import { QualityReport } from "./QualityReport";
import { AgentPanel } from "./AgentPanel";
import { MaterialPath, MaterialSourcePanel } from "./MaterialSourcePanel";
import { RoleDirectionPicker } from "./RoleDirectionPicker";
import { RoleDirection } from "./roleDirections";
import { ResumeEditor } from "./ResumeEditor";
import { EditorSectionKey } from "./editorSections";
import { VersionHistory } from "./VersionHistory";
import { WorkspaceSidebar } from "./WorkspaceSidebar";
import { ReviewIssues } from "./reviewIssues";
import { modelPreflight } from "./progressPlacement";
import { buildGenerationSource } from "./materialSource";
import { resolveWorkspaceView } from "./workspaceView";
import { completionFocusId, DocumentView } from "./DocumentViewToolbar";
import { DocumentWorkspaceControls } from "./DocumentWorkspaceControls";

const roles = ["后端研发", "Agent／RAG 应用开发实习", "推荐算法", "NLP 算法", "数据分析", "产品经理", "内容／用户运营"];

export function preferredAgentCollapsed(_hasResume: boolean, pinnedCollapsed: boolean | null): boolean {
  if (pinnedCollapsed !== null) return pinnedCollapsed;
  return true;
}

export function activeAgentTarget(selectedJob: GenerationSummary | undefined, record: Resume | null,
  resumes: Summary[], dirty: boolean): AgentTarget | null {
  if (selectedJob) {
    const adopted = selectedJob.adopted_resume_id
      ? resumes.find(row => row.id === selectedJob.adopted_resume_id)
      : undefined;
    if (adopted) return {
      type: "resume", id: adopted.id, label: adopted.name || adopted.target_role || "未命名简历", revision: adopted.revision,
    };
    return { type: "job", id: selectedJob.id, label: selectedJob.target_role || "生成任务", revision: 0, state: selectedJob.state };
  }
  return record ? {
    type: "resume", id: record.id, label: record.content.name || record.content.target_role || "未命名简历",
    revision: record.revision, blockedReason: dirty ? "当前页面还有未保存的手工修改。请先保存，再让 Agent 基于最新版本工作。" : undefined,
  } : null;
}

export default function App() {
  const [list, setList] = useState<Summary[]>([]);
  const [record, setRecord] = useState<Resume | null>(null);
  const [content, setContent] = useState<Content>(emptyContent);
  const [source, setSource] = useState("");
  const [jd, setJd] = useState("");
  const [materialPath, setMaterialPath] = useState<MaterialPath>("upload");
  const [sendMaterials, setSendMaterials] = useState(false);
  const [allowQuestions, setAllowQuestions] = useState(true);
  const [roleDirection, setRoleDirection] = useState<RoleDirection | "">("");
  const [careerStage, setCareerStage] = useState("unspecified");
  const [careerGap, setCareerGap] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [jobs, setJobs] = useState<GenerationSummary[]>([]);
  const [modelStatus, setModelStatus] = useState("尚未连接模型");
  const [useSupervisor, setUseSupervisor] = useState(false);
  const generationRequest = useRef<{ key: string; id: string } | null>(null);
  const retryLineage = useRef<string | null>(null);
  const [actionNotice, setActionNotice] = useState("");
  const savedInput = useRef("");
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [deleting, setDeleting] = useState<string | null>(null);
  const deletionInFlight = useRef(false);
  const selectedRecordId = useRef<string | null>(null);
  const selectedJobId = useRef<string | null>(null);
  selectedRecordId.current = record?.id ?? null;
  selectedJobId.current = jobId;
  const interactionLocked = busy || Boolean(deleting);
  const [recognized, setRecognized] = useState("");
  const [status, setStatus] = useState("正在连接本地工作台…");
  const [error, setError] = useState("");
  const [settings, setSettings] = useState(false);
  const [resolution, setResolution] = useState<{ record: Resume; issueIndex: number } | null>(null);
  const [history, setHistory] = useState<Resume[] | null>(null);
  const [preview, setPreview] = useState("");
  const [editorSection, setEditorSection] = useState<EditorSectionKey>("basics");
  const [documentView, setDocumentView] = useState<DocumentView>("preview");
  const [agentCollapsed, setAgentCollapsed] = useState(true);
  const agentPinned = useRef<boolean | null>(null);
  const [histories, setHistories] = useState<Record<string, { revision: number; origin: string; updated_at: string }[]>>({});
  const [selectedVersion, setSelectedVersion] = useState<{ resumeId: string; revision: number } | null>(null);
  const previewBox = useRef<HTMLDivElement>(null);
  const previewFrame = useRef<HTMLIFrameElement>(null);
  const [reviewModal, setReviewModal] = useState(false);
  const formKey = JSON.stringify({ content, source, jd, careerStage, careerGap });
  const generationSource = buildGenerationSource(source, content);
  const hasUnsavedChanges = dirty || (!record && Boolean(generationSource.trim() || jd.trim() || content.name.trim() || content.target_role.trim() || content.contact.trim() || (content.location || "").trim() || (content.profile_note || "").trim()
    || careerStage !== "unspecified" || careerGap) && formKey !== savedInput.current);

  useEffect(() => {
    let stopped = false;
    if (!list.length) { setHistories({}); return; }
    void Promise.all(list.map(async row => {
      const history = await api<Resume[]>(`/api/resumes/${row.id}/history`);
      return [row.id, history.map(item => ({ revision: item.revision, origin: item.origin, updated_at: item.updated_at }))] as const;
    })).then(pairs => { if (!stopped) setHistories(Object.fromEntries(pairs)); }).catch(() => {});
    return () => { stopped = true; };
  }, [list]);
  function adopt(row: Resume) {
    setRecord(row); setContent(row.content); setDirty(false); setError("");
    localStorage.setItem("mt_resume_id", row.id);
    setStatus(`已载入版本 ${row.revision}`);
  }
  async function refreshList() { setList(await api<Summary[]>("/api/resumes")); }
  async function refreshJobs() { setJobs(await api<GenerationSummary[]>("/api/generation-jobs")); }
  async function refreshModel() {
    const value = await api<{ configured: boolean; model?: string }>("/api/model-settings");
    setModelStatus(value.configured ? `已连接 ${value.model}` : "尚未连接模型");
  }
  function showJob(id: string | null) {
    setJobId(id);
    if (id) localStorage.setItem("mt_job_id", id); else localStorage.removeItem("mt_job_id");
  }
  async function action(work: () => Promise<void>) {
    if (deletionInFlight.current) return;
    setBusy(true); setError("");
    try { await work(); } catch (error) { setError((error as Error).message); }
    finally { setBusy(false); }
  }
  useEffect(() => {
    void action(async () => {
      await api("/api/session");
      const rows = await api<Summary[]>("/api/resumes"); setList(rows);
      const previous = localStorage.getItem("mt_resume_id");
      if (previous && rows.some(row => row.id === previous)) adopt(await api<Resume>(`/api/resumes/${previous}`));
      else { localStorage.removeItem("mt_resume_id"); setStatus("本地工作台已就绪"); }
      const recentJobs = await api<GenerationSummary[]>("/api/generation-jobs"); setJobs(recentJobs);
      const previousJob = localStorage.getItem("mt_job_id");
      if (previousJob && recentJobs.some(row => row.id === previousJob)) setJobId(previousJob);
      else localStorage.removeItem("mt_job_id");
      await refreshModel();
    });
  }, []);
  useEffect(() => {
    if (!record) { setPreview(""); return; }
    const abort = new AbortController();
    const timer = setTimeout(() => {
      void request(`/api/preview?demo=${record.origin === "demo"}`, {
        method: "POST", body: JSON.stringify(clean(content)), signal: abort.signal,
      }).then(r => r.text()).then(html => setPreview(html)).catch(() => {});
    }, 250);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [content, record?.id, record?.origin]);
  useEffect(() => {
    const sheet = previewBox.current;
    const frame = previewFrame.current;
    if (!sheet || !frame) return;
    const fit = () => {
      const panel = sheet.parentElement;
      const scrolling = Boolean(panel && ["auto", "scroll"].includes(getComputedStyle(panel).overflowY));
      if (panel && scrolling && panel.clientWidth > 0 && panel.clientHeight > 0) {
        const ratio = 210 / 297;
        let width = panel.clientWidth;
        let height = width / ratio;
        if (height > panel.clientHeight) {
          height = panel.clientHeight;
          width = height * ratio;
        }
        sheet.style.width = `${width}px`;
        sheet.style.height = `${height}px`;
      } else {
        sheet.style.width = "";
        sheet.style.height = "";
      }
      const doc = frame.contentDocument;
      const contentHeight = Math.max(1123, doc?.documentElement?.scrollHeight || doc?.body?.scrollHeight || 1123);
      const next = Math.min(sheet.clientWidth / 794, sheet.clientHeight / contentHeight);
      const scale = Number.isFinite(next) && next > 0 ? next : 1;
      frame.style.width = "794px";
      frame.style.height = `${contentHeight}px`;
      frame.style.transform = `scale(${scale})`;
    };
    frame.addEventListener("load", fit);
    const observer = new ResizeObserver(fit);
    observer.observe(sheet);
    if (sheet.parentElement) observer.observe(sheet.parentElement);
    const timer = window.setTimeout(fit, 60);
    return () => { frame.removeEventListener("load", fit); observer.disconnect(); window.clearTimeout(timer); };
  }, [preview, record?.id]);
  useEffect(() => {
    function guard(event: BeforeUnloadEvent) { if (hasUnsavedChanges) event.preventDefault(); }
    window.addEventListener("beforeunload", guard); return () => window.removeEventListener("beforeunload", guard);
  }, [hasUnsavedChanges]);
  useEffect(() => {
    setAgentCollapsed(preferredAgentCollapsed(Boolean(record), agentPinned.current));
  }, [record]);
  function toggleAgent() {
    setAgentCollapsed(current => {
      const next = !current;
      agentPinned.current = next;
      return next;
    });
  }
  const hasMaterials = Boolean(generationSource.trim() || jd.trim());
  const createStep = !roleDirection ? 1 : hasMaterials ? 3 : 2;

  function edit(next: Content) { if (deletionInFlight.current) return; setContent(next); setDirty(true); setStatus("有未保存的修改"); }
  function canSwitch() { return !deletionInFlight.current && (!hasUnsavedChanges || window.confirm("当前修改尚未保存，确定切换？")); }
  async function save(): Promise<Resume> {
    if (!record) throw new Error("请先创建简历");
    if (!dirty) return record;
    const row = await api<Resume>(`/api/resumes/${record.id}`, { expected_revision: record.revision, content: clean(content) }, "PUT");
    adopt(row); await refreshList(); setStatus(`已保存版本 ${row.revision}`); return row;
  }
  function hasEducation(rows: Content["education"]) {
    return (rows || []).some(row => row.school.trim() || row.degree.trim() || row.major.trim());
  }
  async function useResume(text: string) {
    const fields = await api<IntakeFields>("/api/intake/parse", { text, purpose: "resume" });
    setSource(current => current.trim() && !text.includes(current.trim()) && !current.includes(text) ? `${text.trim()}\n${current.trim()}` : text.trim() || current);
    setContent(current => ({ ...current,
      name: current.name.trim() ? current.name : fields.name,
      contact: current.contact.trim() ? current.contact : fields.contact,
      target_role: current.target_role.trim() ? current.target_role : fields.target_role,
      education: hasEducation(current.education) ? current.education : fields.education,
    }));
    const noted = [fields.name && `姓名 ${fields.name}`, fields.contact && "联系方式", fields.education[0]?.school, fields.target_role && `岗位 ${fields.target_role}`].filter(Boolean);
    setRecognized(noted.length ? `已从简历带上：${noted.join("、")}。留空的项不用再填；你改过的以你填的为准。` : "简历已作为材料。下面的栏目都是选填。");
    setStatus("简历材料已放进中间画布");
  }
  async function useJd(text: string) {
    const fields = await api<IntakeFields>("/api/intake/parse", { text, purpose: "jd" });
    setJd(current => current.trim() ? current : text.trim());
    setContent(current => ({ ...current, target_role: current.target_role.trim() ? current.target_role : fields.target_role }));
    setRecognized(fields.target_role ? `已从 JD 带上岗位「${fields.target_role}」。你填过的岗位不会被覆盖。` : "JD 已保存。没有写明岗位也可以直接生成。");
    setStatus("JD 已放进中间画布");
  }
  function revealAction() {
    const target = document.getElementById("generation-progress") || document.getElementById("generate-action");
    target?.scrollIntoView({ block: "start" });
  }
  async function generate() {
    const preflight = modelPreflight(modelStatus.startsWith("已连接"));
    if (!preflight.createJob) { setActionNotice(preflight.notice); revealAction(); return; }
    if (!roleDirection) { setActionNotice("请先选择这份简历的求职方向"); revealAction(); return; }
    const covered = Boolean(generationSource.trim());
    if (!covered) { setActionNotice("请先上传或粘贴经历，或使用空白表单填写教育、工作、项目等真实材料"); revealAction(); return; }
    if (generationSource.length > 20000) { setActionNotice(`合并后的材料有 ${generationSource.length.toLocaleString()} 字，超过 20,000 字上限。请精简上传文字或表单条目后再生成。`); revealAction(); return; }
    if ((generationSource.trim() || jd.trim()) && !sendMaterials) { setActionNotice("请先确认将材料和 JD 发送给所选模型服务"); revealAction(); return; }
    setBusy(true); setError(""); setActionNotice("");
    try {
      const payload = { name: content.name, contact: content.contact, location: content.location || "", profile_note: content.profile_note || "", target_role: content.target_role,
        role_direction: roleDirection,
        education: clean(content).education, source_text: generationSource, jd, career_stage: careerStage, has_career_gap: careerGap,
        execution_mode: useSupervisor ? "supervisor" : "langgraph", allow_questions: allowQuestions, send_materials: sendMaterials };
      const key = JSON.stringify(payload);
      if (generationRequest.current?.key !== key) generationRequest.current = { key, id: crypto.randomUUID() };
      const job = await api<GenerationJob>("/api/generation-jobs", { ...payload, request_id: generationRequest.current.id, lineage_id: retryLineage.current || "" });
      if (job.lineage_id) retryLineage.current = job.lineage_id;
      savedInput.current = formKey; showJob(job.id); await refreshJobs(); setStatus("材料已保存到生成任务，可以刷新后继续查看");
      revealAction();
    } catch (error) {
      const message = (error as Error).message;
      setError(message); setActionNotice(message); revealAction();
    } finally { setBusy(false); }
  }
  async function recheck() {
    await action(async () => {
      const row = await save();
      const job = await api<GenerationJob>(`/api/resumes/${row.id}/review`, { expected_revision: row.revision, request_id: crypto.randomUUID() });
      showJob(job.id); await refreshJobs(); setStatus("已提交当前版本审阅，原文保留");
    });
  }
  async function takeover() {
    await action(async () => {
      const row = await save();
      const index = row.ai?.issues.findIndex(unresolvedBlocking) ?? -1;
      if (index >= 0) { setResolution({ record: row, issueIndex: index }); return; }
      await confirmTakeover(row);
    });
  }
  async function confirmTakeover(row: Resume) {
    if (!window.confirm("全部阻断问题已处理。我已自行核对当前正文中的全部个人事实。接管后保留 AI 来源和旧报告，标记为用户自行核对。确定继续？")) {
      setStatus("人工核对结果已保存；准备好后可点击“逐项核对并修正”确认"); return;
    }
    adopt(await api<Resume>(`/api/resumes/${row.id}/takeover`, { expected_revision: row.revision, acknowledged: true }));
    await refreshList();
    setStatus("已标记为用户自行核对，可确认并导出当前版本");
  }
  function editIssue(itemId: string) {
    setResolution(null);
    setStatus("请修改或删除问题条目，然后保存并重新审阅。逐项核对不会一次跳过事实问题");
    requestAnimationFrame(() => {
      const section = content.sections.find(s => s.id === itemId || s.items.some(i => i.id === itemId));
      const itemIndex = section?.items.findIndex(i => i.id === itemId) ?? -1;
      const educationIndex = content.education.findIndex(e => e.id === itemId);
      const sectionElement = section ? document.querySelectorAll(".editor-panel .section-heading")[content.sections.indexOf(section)]?.parentElement : null;
      const field = sectionElement ? itemIndex >= 0 ? sectionElement.querySelectorAll<HTMLElement>(".bullet-editor textarea")[itemIndex] : sectionElement.querySelector<HTMLElement>(".section-heading input")
        : educationIndex >= 0 ? document.querySelector<HTMLElement>(`[aria-label="教育${educationIndex + 1}学校"]`) : document.querySelector<HTMLElement>(".editor-panel textarea");
      field?.scrollIntoView({ block: "center", behavior: "smooth" }); field?.focus();
    });
  }
  async function deleteRecord(row: Summary) {
    if (deletionInFlight.current || busy || !canSwitch()) return;
    if (!window.confirm(`确定删除简历“${row.name || "未命名简历"}”？将删除正文、全部版本、关联生成及重审任务和导出文件，此操作无法撤销。`)) return;
    deletionInFlight.current = true; setDeleting(row.id); setError("");
    try {
      const current = record?.id === row.id ? record : await api<Resume>(`/api/resumes/${row.id}`);
      const result = await api<{ cleanup_pending: boolean }>(`/api/resumes/${row.id}`, { expected_revision: current.revision }, "DELETE");
      setResolution(null); setHistory(null);
      if (selectedRecordId.current === row.id) {
        setRecord(null); setContent(emptyContent); setDirty(false); setPreview(""); setSource(""); setJd("");
        setMaterialPath("upload"); setCareerStage("unspecified"); setCareerGap(false); setSendMaterials(false); savedInput.current = ""; generationRequest.current = null;
        localStorage.removeItem("mt_resume_id");
      }
      const remainingJobs = await api<GenerationSummary[]>("/api/generation-jobs"); setJobs(remainingJobs);
      if (selectedJobId.current && !remainingJobs.some(job => job.id === selectedJobId.current)) showJob(null);
      await refreshList();
      setStatus(result.cleanup_pending ? "简历已删除，部分关联文件等待清理" : "简历及关联记录已删除");
    } catch (error) { setError((error as Error).message); }
    finally { deletionInFlight.current = false; setDeleting(null); }
  }
  async function deleteJob(id: string) {
    if (deletionInFlight.current || busy || !canSwitch()) return;
    if (!window.confirm("确定删除此生成任务？执行中的任务会取消，任务记录与检查点将移除。已采用简历仍保留必要的原文来源，直到删除对应简历。此操作无法撤销。")) return;
    deletionInFlight.current = true; setDeleting(id); setError("");
    try {
      const result = await api<{ retained_for_resume: boolean; cleanup_pending: boolean }>(`/api/generation-jobs/${id}`, {}, "DELETE");
      if (selectedJobId.current === id) showJob(null);
      generationRequest.current = null;
      await refreshJobs();
      setStatus(`任务已删除${result.retained_for_resume ? "；已采用简历所需的原文来源仍保留" : ""}${result.cleanup_pending ? "；部分文件等待清理" : ""}`);
    } catch (error) { setError((error as Error).message); }
    finally { deletionInFlight.current = false; setDeleting(null); }
  }
  async function resolveIssue(index: number) {
    await action(async () => {
      const row = await save();
      const issue = row.ai?.issues[index];
      if (!issue || !unresolvedBlocking(issue)) { setStatus("这项问题已处理，请查看当前版本"); return; }
      setResolution({ record: row, issueIndex: index });
    });
  }
  function jobUpdated(job: GenerationJob) {
    if (deletionInFlight.current) return;
    if (job.lineage_id && ["failed", "interrupted"].includes(job.state)) retryLineage.current = job.lineage_id;
    if (job.state === "ready") retryLineage.current = null;
    if (["ready", "failed", "interrupted", "cancelled", "waiting_input"].includes(job.state)) void refreshJobs().catch(() => {});
    if (job.mode === "generate" && job.state === "ready" && job.adopted_resume_id && selectedJobId.current === job.id) {
      void api<Resume>(`/api/resumes/${job.adopted_resume_id}`).then(row => {
        if (!deletionInFlight.current && selectedJobId.current === job.id) {
          adopt(row); showJob(null); void refreshList(); void refreshJobs();
          setStatus("简历已生成并自动进入编辑器，请直接修改或导出");
          requestAnimationFrame(() => document.getElementById(completionFocusId(documentView))?.focus());
        }
      }).catch(error => setError((error as Error).message));
    }
    if (job.mode === "recheck" && job.state === "ready" && record && !dirty) {
      void api<Resume>(`/api/resumes/${record.id}`).then(row => {
        if (!deletionInFlight.current && selectedRecordId.current === row.id) { setRecord(row); setStatus("当前版本审阅已完成，请查看结果"); }
      }).catch(() => {});
    }
  }
  async function download(format: "pdf" | "docx", draft = false) {
    await action(async () => {
      const row = await save();
      setRecord(row);
      const blocking = row.ai ? row.ai.issues.filter(unresolvedBlocking).length : 0;
      if (!draft && blocking > 0) {
        setError(`还有 ${blocking} 处未处理的强阻断，正式导出已被拦截。请先修改或逐项标记“这是真实的”；也可以先下载草稿。`);
        return;
      }
      const response = await request(`/api/resumes/${row.id}/exports`, {
        method: "POST", body: JSON.stringify({ format, expected_revision: row.revision, draft }),
      });
      const blob = await response.blob(); const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a"); anchor.href = url;
      anchor.download = `resume-r${row.revision}${draft ? "-draft" : ""}.${format}`;
      anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
      setStatus(`${format.toUpperCase()} 已导出 · 版本 ${row.revision}`);
    });
  }
  const selectedJob = jobId ? jobs.find(row => row.id === jobId) : undefined;
  const workspaceView = resolveWorkspaceView(Boolean(record), selectedJob, jobId);
  const agentTarget = activeAgentTarget(selectedJob, record, list, dirty);
  const blockingCount = record?.ai ? record.ai.issues.filter(unresolvedBlocking).length : 0;
  const documentReviewStatus = !record?.ai ? undefined
    : dirty ? "内容已修改，需要重新审阅"
      : record.ai.manual_takeover ? "用户已逐项核对，保留 AI 原报告"
        : record.ai.review_status === "passed" ? "当前版本事实审阅通过"
          : record.ai.review_status === "blocked"
            ? (record.ai.issues.some(unresolvedBlocking) ? `当前有 ${record.ai.issues.filter(unresolvedBlocking).length} 处待逐项处理` : "阻断已逐项处理，确认后才标记为自行核对")
            : "当前版本尚未审阅";
  return <div className={`app-shell${workspaceView === "document" ? " workbench-open" : ""}`}>
    <aside className="sidebar" inert={resolution ? true : undefined}>
      <div className="brand"><span className="brand-icon">M</span><div>Match-Trajectory<small>求职简历工作台</small></div></div>
      <button className="new-button" disabled={interactionLocked} onClick={() => {
        if (canSwitch()) { setRecord(null); setContent(emptyContent); setSource(""); setJd(""); setMaterialPath("upload"); setRoleDirection(""); setCareerStage("unspecified"); setCareerGap(false); setSendMaterials(false); setDirty(false); savedInput.current = ""; generationRequest.current = null; retryLineage.current = null; setActionNotice(""); showJob(null); localStorage.removeItem("mt_resume_id"); }
      }}>＋ 新建简历</button>
      <WorkspaceSidebar resumes={list} jobs={jobs} versions={histories} selectedResumeId={record?.id || null} selectedJobId={jobId}
        selectedVersion={selectedVersion} disabled={interactionLocked}
        onSelectResume={row => { setSelectedVersion(null); if (canSwitch()) void action(async () => adopt(await api<Resume>(`/api/resumes/${row.id}`))); }}
        onDeleteResume={row => void deleteRecord(row)} onSelectJob={job => { setSelectedVersion(null); showJob(job.id); }} onDeleteJob={job => void deleteJob(job.id)}
        onSelectVersion={(resumeId, revision) => {
          setSelectedVersion({ resumeId, revision });
          void api<Resume[]>(`/api/resumes/${resumeId}/history`).then(rows => {
            setHistory(rows);
            setStatus(`正在查看版本 v${revision}。正文仍是当前版本，版本记录保留在左侧。`);
          }).catch(reason => setError((reason as Error).message));
        }}/>
      <div className="sidebar-bottom"><button disabled={interactionLocked} onClick={() => setSettings(true)}>⚙ 模型连接</button>
        <div className="local-note"><span className="status-dot"/>资料保存在本机<small>M1.7 · 分阶段生成与可信交付</small></div></div>
    </aside>
    <main className="main-area" inert={resolution ? true : undefined}>
      <header className="topbar"><div><span className="eyebrow">MATCH · TRAJECTORY</span><h1>简历工作台</h1></div>
        <span className="stage-chip">证据驱动 · 版本可回退</span></header>
      <div className="feedback" role="status">{interactionLocked ? "正在处理，请稍候…" : status}</div>
      {error && <div className="error" role="alert">{error}<button onClick={() => setError("")} aria-label="关闭错误">×</button></div>}
      {!modelStatus.startsWith("已连接") && !record && <section className="empty-state" aria-label="模型尚未连接">
        <span className="empty-mark" aria-hidden="true">○</span>
        <div><strong>模型尚未连接</strong><p>不连接也可以先看虚构示例，或手工编辑、保存和导出。要生成简历或让 Agent 修改，再选择供应商并测试 Key。</p></div>
        <button className="primary" type="button" onClick={() => setSettings(true)}>配置模型</button>
      </section>}
      {!modelStatus.startsWith("已连接") && record && <p className="model-chip">模型未连接，编辑和导出仍可用。<button type="button" className="text-button" onClick={() => setSettings(true)}>去连接</button></p>}
      <div className="canvas">
      {workspaceView === "generation" && jobId ? <section className="generation-workspace">
        <header className="generation-workspace-head">
          <button type="button" className="text-button back-to-input" onClick={() => showJob(null)}>← {record ? "返回当前简历" : "返回材料填写"}</button>
          <div><span className="eyebrow">AI RESUME RUN</span><h2>正在把材料整理成可核对的简历</h2>
            <p>这个页面只显示本次任务。你可以等待、回答补问或处理失败；材料与已有简历都不会在这里被清空。</p></div>
          <span className="privacy-badge">任务已保存，可刷新恢复</span>
        </header>
        <fieldset disabled={interactionLocked}><GenerationPanel jobId={jobId} onClose={() => showJob(null)} beforeAdopt={canSwitch}
          onAdopt={row => { adopt(row); showJob(null); void refreshList(); }} onFinished={jobUpdated}/></fieldset>
      </section> : workspaceView === "intake" ? <section className="start-layout">
        <div className="welcome"><span className="eyebrow">还没有打开简历</span><h2>选择方向，放入材料，确认后生成。</h2>
          <p>主路径只有三步。姓名和联系方式单独留在本机；补充信息、求职背景和生成选项放在下面，不挡住这一步。</p>
          <ol className="flow-steps"><li className={createStep === 1 ? "active" : "done"}><span>1</span>选择方向</li><li className={createStep === 2 ? "active" : createStep > 2 ? "done" : ""}><span>2</span>放入材料</li><li className={createStep === 3 ? "active" : ""}><span>3</span>确认并生成</li></ol>
          <button className="secondary" disabled={interactionLocked} onClick={() => { if (canSwitch()) void action(async () => {
            adopt(await api<Resume>("/api/demo", {})); await refreshList();
          }); }}>先用虚构示例体验 →</button>
        </div>
        <form id="materials-form" onSubmit={event => { event.preventDefault(); void generate(); }}><fieldset disabled={interactionLocked}>
          <section className="identity-strip" aria-label="姓名与联系方式">
            <p>姓名、联系方式、城市和档案补充都由你单独填写。留空的不会从材料里自动抄到页眉。</p>
            <label>姓名<input value={content.name} maxLength={80} onChange={e => setContent({ ...content, name: e.target.value })} placeholder="可留空，沿用材料中的姓名"/></label>
            <label>联系方式<input value={content.contact} maxLength={300} onChange={e => setContent({ ...content, contact: e.target.value })} placeholder="可留空，沿用材料中的手机或邮箱"/></label>
            <label>所在城市（可选）<input aria-label="所在城市" value={content.location || ""} maxLength={80} onChange={e => setContent({ ...content, location: e.target.value })} placeholder="留空则不出现在简历上"/></label>
            <label>档案补充（可选）<input aria-label="档案补充" value={content.profile_note || ""} maxLength={80} onChange={e => setContent({ ...content, profile_note: e.target.value })} placeholder="例如政治面貌；留空则不写入"/></label>
          </section>
          <div className="material-card">
            <div className="material-card-head"><div><span className="eyebrow">新建简历</span><h3>确定方向，再放入材料</h3></div><span className="privacy-badge">仅在本机整理</span></div>
            <section className="flow-section"><span className="step-label">步骤 1 · 求职方向</span>
              <RoleDirectionPicker value={roleDirection} onChange={setRoleDirection}/>
              <label className="target-role-field">目标岗位<input list="roles" value={content.target_role} maxLength={80} onChange={e => setContent({ ...content, target_role: e.target.value })} placeholder="例如：推荐算法工程师（可稍后补）"/><datalist id="roles">{roles.map(role => <option value={role} key={role}/>)}</datalist></label>
            </section>
            <section className="flow-section material-source-section">
              <MaterialSourcePanel path={materialPath} busy={interactionLocked} content={content} source={source} jd={jd}
                recognized={recognized} editorSection={editorSection} onPathChange={setMaterialPath}
                onContentChange={setContent} onSourceChange={setSource} onJdChange={setJd}
                onEditorSectionChange={setEditorSection}
                onResume={text => void useResume(text).catch(reason => setError((reason as Error).message))}
                onJd={text => void useJd(text).catch(reason => setError((reason as Error).message))}/>
              {(generationSource.trim() || jd.trim()) && <div className="material-status" aria-label="已添加材料">
                <span>{generationSource.trim() ? `生成材料 ${generationSource.trim().length.toLocaleString()} 字` : "尚未添加经历材料"}</span>
                <span>{jd.trim() ? `岗位 JD ${jd.trim().length.toLocaleString()} 字` : "未添加 JD（可选）"}</span>
              </div>}
            </section>
            <section className="flow-section consent-section" id="generate-action"><span className="step-label">步骤 3 · 确认并生成</span>
              <label className="checkbox-label consent-check"><input type="checkbox" checked={sendMaterials} onChange={e => setSendMaterials(e.target.checked)}/><span><strong>允许将材料和可选 JD 发给所选模型服务</strong><small>姓名和联系方式留在本机字段；正文中的隐私会随材料发送。{modelStatus}，调用可能计费。</small></span></label>
              {actionNotice && <div className="action-notice" role="alert"><strong>{actionNotice}</strong>{!modelStatus.startsWith("已连接") && <button type="button" className="text-button" onClick={() => setSettings(true)}>打开模型连接</button>}</div>}
              <button className="primary full generate-button" type="submit" disabled={!roleDirection}>{roleDirection ? "开始生成并核对事实" : "请先选择求职方向"}</button>
            </section>
          </div>
          <section className="secondary-panel" aria-label="补充信息">
            <p>下面三项都不影响主路径，需要时再打开。</p>
            <details><summary>补充信息</summary>
              <EducationFields rows={content.education || []} onChange={education => setContent({ ...content, education })}/>
            </details>
            <details><summary>求职背景</summary>
              <label>求职阶段<select aria-label="求职阶段" value={careerStage} onChange={e => setCareerStage(e.target.value)}><option value="unspecified">不确定／通用</option><option value="entry">校招／初次求职</option><option value="experienced">社招／已有经验</option><option value="transition">转岗</option></select></label>
              <label className="checkbox-label"><input type="checkbox" checked={careerGap} onChange={e => setCareerGap(e.target.checked)}/>有职业空窗（可选，不必说明私人原因）</label>
            </details>
            <details><summary>生成选项</summary>
              <label className="checkbox-label"><input type="checkbox" checked={allowQuestions} onChange={e => setAllowQuestions(e.target.checked)}/>允许最多一轮补问（可跳过）</label>
              <label className="checkbox-label"><input type="checkbox" checked={useSupervisor} onChange={e => setUseSupervisor(e.target.checked)}/>启用智能修正策略（试用）</label>
              <p className="fine">多项问题需要取舍时，由模型安排修正重点。可能增加调用，仍计入8次上限；请先在“模型连接”中测试工具调用能力。</p>
            </details>
            <button className="text-button" type="button" onClick={() => void action(async () => {
              adopt(await api<Resume>("/api/resumes", { name: content.name, contact: content.contact, location: content.location || "", profile_note: content.profile_note || "", target_role: content.target_role, education: clean(content).education, source_text: generationSource })); await refreshList();
            })}>先不生成，进入编辑器 →</button>
          </section>
        </fieldset></form>
      </section> : record ? <>
        {jobId && selectedJob?.mode === "recheck" && <fieldset disabled={interactionLocked}><GenerationPanel jobId={jobId} onClose={() => showJob(null)} beforeAdopt={canSwitch}
          onAdopt={row => { adopt(row); showJob(null); void refreshList(); }} onFinished={jobUpdated}/></fieldset>}
        <div className={`document-banner ${record.origin === "demo" ? "demo-banner" : ""}`}>
          {record.origin === "demo" ? "虚构演示材料，不属于你的经历，不可直接投递。" : record.ai ? "AI 整理版本 · 请对照个人经历核对，审阅通过也不能代替事实确认。" : "手工整理版本 · 请核对个人事实，当前未经过 AI 审阅。"}
          <button disabled={interactionLocked} onClick={() => void action(async () => setHistory(await api<Resume[]>(`/api/resumes/${record.id}/history`)))}>版本记录</button>
        </div>
        <div className={`editor-grid document-view-${documentView}`}><section className="document-left-pane">
          <DocumentWorkspaceControls title={content.name || content.target_role || "未命名简历"}
            saveStatus={`v${record.revision}${dirty ? " · 未保存" : " · 已保存"}`}
            view={documentView} onViewChange={setDocumentView}
            review={documentReviewStatus ? { status: documentReviewStatus, onOpen: () => setReviewModal(true) } : undefined}/>
          <section className="editor-panel"><div className="panel-title"><h2 id="resume-draft-title" tabIndex={-1}>编辑内容</h2><span>v{record.revision}{dirty ? " · 未保存" : " · 已保存"}</span></div>
          <ResumeEditor content={content} activeSection={editorSection} disabled={interactionLocked}
            onActiveSectionChange={setEditorSection} onChange={edit}/>
          <div className="save-bar"><button className="primary" disabled={interactionLocked || !dirty} onClick={() => void action(async () => { await save(); })}>保存修改</button>
            <button className="text-button" disabled={interactionLocked} onClick={() => { if (canSwitch()) void action(async () => adopt(await api<Resume>(`/api/resumes/${record.id}`))); }}>重新载入</button></div>
          </section>
        </section>
        <section className="preview-panel" id="resume-preview" tabIndex={-1}>
          <div className="preview-sheet" ref={previewBox} aria-label="一页 A4 预览">
            <iframe title="简历预览" ref={previewFrame} sandbox="allow-same-origin allow-scripts" srcDoc={preview}/>
          </div>
          <div className="preview-downloads">
            <div className="panel-title"><h2>下载这一页</h2><span>看完上方整页后再导出</span></div>
            <div className="export-actions" aria-label="导出当前版本">
              <button className="primary" disabled={interactionLocked} onClick={() => void download("pdf")}>下载 PDF</button>
              <button className="secondary" disabled={interactionLocked} onClick={() => void download("docx")}>下载 Word</button>
            </div>
            <p className="fine preview-export-note">导出前会先保存左侧修改。强阻断会阻止正式导出；提示和建议不会。</p>
            {blockingCount > 0 && <button className="text-button" disabled={interactionLocked}
              onClick={() => void download("docx", true)}>还有 {blockingCount} 处强阻断，下载 Word 草稿</button>}
          </div>
        </section></div>
      </> : null}
      </div>
    </main>
    <AgentPanel target={agentTarget} collapsed={agentCollapsed} onToggle={toggleAgent} modelReady={modelStatus.startsWith("已连接")} onOpenSettings={() => setSettings(true)} onApplied={row => {
      adopt(row); showJob(null); void refreshList(); void refreshJobs(); setStatus(`Agent 修改已自动保存为版本 ${row.revision}，需要时可在对话中撤销`);
    }}/>
    {settings && <ModelSettings onClose={() => setSettings(false)} onSaved={() => void refreshModel()}/>}
    {resolution && <ManualReview key={`${resolution.record.id}-${resolution.issueIndex}-${resolution.record.revision}`} record={resolution.record} issueIndex={resolution.issueIndex} onClose={() => setResolution(null)} onEdit={editIssue} onDraft={() => { setResolution(null); void download("docx", true); }} onSaved={row => {
      adopt(row);
      const index = row.ai?.issues.findIndex(unresolvedBlocking) ?? -1;
      if (index >= 0) { setResolution({ record: row, issueIndex: index }); setStatus("人工核对已保存，请继续处理下一项问题"); }
      else { setResolution(null); void action(() => confirmTakeover(row)); }
    }}/>}
    {reviewModal && record?.ai && <div className="modal-backdrop" role="presentation" onClick={() => setReviewModal(false)}>
      <div className="review-modal" role="dialog" aria-modal="true" aria-labelledby="review-modal-title" onClick={event => event.stopPropagation()}>
        <header><h2 id="review-modal-title">逐项核对与修正</h2><button type="button" className="text-button" onClick={() => setReviewModal(false)}>关闭</button></header>
        <p>事实问题要逐项处理，不能一次忽略。关闭后回到左侧表单和右侧整页预览。</p>
        <ReviewIssues issues={record.ai.issues} sections={content.sections} education={content.education} disabled={interactionLocked} onResolve={index => void resolveIssue(index)}/>
        <div className="button-row"><button className="secondary" disabled={interactionLocked} onClick={() => void recheck()}>保存并重新审阅</button>
          <button className="text-button" disabled={interactionLocked} onClick={() => void takeover()}>逐项核对并修正</button></div>
        <QualityReport report={record.ai.quality} stale={dirty} sections={content.sections} education={content.education}/>
      </div>
    </div>}
    {history && <VersionHistory rows={history} onClose={() => setHistory(null)}/>}
  </div>;
}
