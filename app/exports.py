import hashlib
import json
import os
import sys
import uuid
from pathlib import Path

from app.models import ExportRequest, ResumeRecord
from app.processes import run_worker
from app.store import Conflict, ResumeStore


class IncompleteResume(Exception):
    pass


def render_in_worker(payload: dict) -> bytes:
    command = [sys.executable, "--export-worker"] if getattr(sys, "frozen", False) else [sys.executable, "-m", "app.export_worker"]
    return run_worker(command, json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def check_export(record: ResumeRecord, request: ExportRequest):
    if record.revision != request.expected_revision:
        raise Conflict("内容版本已变化，请重新保存后导出")
    if not request.draft and record.ai and record.ai.has_blockers():
        raise IncompleteResume("还有未处理的强阻断，正式导出已拦截。请先修改或逐项标记“这是真实的”；也可以先下载草稿。")
    content = record.content
    has_content = bool(content.name or content.contact or content.location or content.profile_note or content.summary or content.education
                       or any(section.items for section in content.sections))
    if not has_content:
        raise IncompleteResume("当前简历还是空白内容，请先填写或生成简历再导出")


def export_resume(store: ResumeStore, data_dir: Path, resume_id: str, request: ExportRequest) -> Path:
    snapshot = store.get(resume_id)
    check_export(snapshot, request)
    data = render_in_worker({"format": request.format, "content": snapshot.content.model_dump(),
                             "demo": snapshot.origin == "demo", "draft": request.draft})
    exports = data_dir / "exports"
    exports.mkdir(parents=True, exist_ok=True)
    artifact_id = uuid.uuid4().hex
    name = f"resume-{resume_id[:8]}-r{snapshot.revision}-{'draft' if request.draft else 'current'}-{artifact_id}.{request.format}"
    path = exports / name
    temporary = exports / (uuid.uuid4().hex + ".tmp")
    temporary.write_bytes(data)
    try:
        # Serialize the final validity check and publication against user edits.
        with store.engine.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            check_export(store._read(connection, resume_id), request)
            os.replace(temporary, path)
            unresolved = 0
            if snapshot.ai:
                unresolved = sum(1 for issue in snapshot.ai.issues
                                 if issue.get("severity") == "blocking"
                                 and issue.get("resolution", {}).get("action") not in ("deleted", "source_reviewed"))
            manifest = {"resume_id": resume_id, "revision": snapshot.revision, "format": request.format,
                        "draft": request.draft, "origin": snapshot.origin,
                        "review": snapshot.ai.review_status if snapshot.ai else "manual_unreviewed",
                        "unresolved_blocking": unresolved,
                        "sha256": hashlib.sha256(data).hexdigest()}
            manifest_tmp = exports / (uuid.uuid4().hex + ".tmp")
            manifest_tmp.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            os.replace(manifest_tmp, path.with_suffix(path.suffix + ".json"))
    finally:
        temporary.unlink(missing_ok=True)
    return path
