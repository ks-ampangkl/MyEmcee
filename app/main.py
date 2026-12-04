"""ILMU Emcee — Adaptive Live Event Emcee & Protocol Script System (FastAPI backend)."""

import difflib
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ai, exporters, parsing
from .config import (
    SUPABASE_ANON_KEY,
    SUPABASE_URL,
    config_error,
    service_client,
)

app = FastAPI(title="ILMU Emcee Protocol Script System", version="0.1.0")

_STATIC_DIR = "app/static"


# ---------------------------------------------------------------- schemas

class EventCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    event_type: str = Field(min_length=1, max_length=100)
    language: str = Field(pattern="^(BM|EN)$")


class StatusUpdate(BaseModel):
    status: str = Field(pattern="^(Preparation|Live|Ended)$")


class ProposeEdit(BaseModel):
    instruction: str = Field(min_length=1)
    initiator_role: str = Field(pattern="^(protocol|emcee)$")
    input_modality: str = Field(pattern="^(text|voice)$")


class CommitEdit(BaseModel):
    proposed_text: str = Field(min_length=1)
    instruction_summary: str = Field(min_length=1)
    before_text: str
    initiator_role: str = Field(pattern="^(protocol|emcee)$")
    input_modality: str = Field(pattern="^(text|voice)$")


class ReorderRequest(BaseModel):
    ordered_section_ids: list[str]


# ---------------------------------------------------------------- helpers

def _db():
    err = config_error()
    if err:
        raise HTTPException(status_code=503, detail=f"Backend not configured: {err}")
    return service_client()


def _get_event(db, event_id: str) -> dict:
    resp = db.table("events").select("*").eq("id", event_id).single().execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Event not found")
    return resp.data


def _sections(db, event_id: str) -> list[dict]:
    resp = (
        db.table("script_sections")
        .select("*")
        .eq("event_id", event_id)
        .order("order_index")
        .execute()
    )
    return resp.data or []


def _guard_edit(event: dict, section_id: str) -> tuple[dict, Any]:
    """Lifecycle guardrails: Ended = read-only; section must belong to the event."""
    if event["status"] == "Ended":
        raise HTTPException(status_code=403, detail="Event has Ended; script is read-only.")
    db = _db()
    resp = (
        db.table("script_sections")
        .select("*")
        .eq("id", section_id)
        .eq("event_id", event["id"])
        .single()
        .execute()
    )
    if not resp.data:
        raise HTTPException(status_code=404, detail="Section not found")
    return db, resp.data


# ---------------------------------------------------------------- routes

@app.get("/api/config")
def get_config():
    return {"supabase_url": SUPABASE_URL, "supabase_anon_key": SUPABASE_ANON_KEY}


@app.post("/api/events")
def create_event(body: EventCreate):
    db = _db()
    resp = db.table("events").insert(body.model_dump()).execute()
    return resp.data[0]


@app.get("/api/events/{event_id}")
def get_event(event_id: str):
    return _get_event(_db(), event_id)


@app.get("/api/events/{event_id}/sections")
def list_sections(event_id: str):
    return _sections(_db(), event_id)


@app.get("/api/events/{event_id}/documents")
def list_documents(event_id: str):
    db = _db()
    _get_event(db, event_id)
    resp = (
        db.table("event_documents")
        .select("id,file_name,doc_role,created_at")
        .eq("event_id", event_id)
        .execute()
    )
    return resp.data or []


@app.get("/api/events-list")
def list_events():
    return (
        _db()
        .table("events")
        .select("id,title,event_type,language,status,updated_at")
        .order("updated_at", desc=True)
        .execute()
        .data
        or []
    )


@app.post("/api/events/{event_id}/documents")
async def upload_document(event_id: str, file: UploadFile, doc_role: str):
    db = _db()
    _get_event(db, event_id)
    ext = parsing.validate_upload(file, doc_role)
    text = parsing.extract_text(file, ext)
    resp = (
        db.table("event_documents")
        .insert({
            "event_id": event_id,
            "file_name": file.filename,
            "doc_role": doc_role,
            "extracted_text": text,
        })
        .execute()
    )
    return {
        "id": resp.data[0]["id"],
        "file_name": file.filename,
        "doc_role": doc_role,
        "chars": len(text),
    }


@app.post("/api/events/{event_id}/generate")
def generate_script(event_id: str):
    db = _db()
    event = _get_event(db, event_id)
    if event["status"] != "Preparation":
        raise HTTPException(status_code=409, detail="Generation is allowed only during Preparation.")

    docs = (
        db.table("event_documents")
        .select("file_name,doc_role,extracted_text")
        .eq("event_id", event_id)
        .execute()
        .data
        or []
    )
    if not docs:
        raise HTTPException(status_code=400, detail="Upload at least one document first.")

    references = (
        db.table("reference_scripts")
        .select("title,content")
        .eq("language", event["language"])
        .eq("event_type", event["event_type"])
        .limit(2)
        .execute()
        .data
        or []
    )
    if not references:
        references = (
            db.table("reference_scripts")
            .select("title,content")
            .eq("language", event["language"])
            .limit(2)
            .execute()
            .data
            or []
        )

    documents_text = "\n\n".join(
        f"--- [{d['doc_role']}] {d['file_name']} ---\n{d['extracted_text']}" for d in docs
    )
    references_text = "\n\n".join(
        f"--- Reference: {r['title']} ---\n{r['content']}" for r in references
    )
    if not references_text:
        references_text = "(No reference scripts seeded; rely strictly on documents.)"

    result = ai.generate_script(event, documents_text, references_text)

    db.table("script_sections").delete().eq("event_id", event_id).execute()
    rows = [
        {
            "event_id": event_id,
            "order_index": i,
            "scheduled_time": s.get("time", "TBC"),
            "title": s.get("title", "Untitled"),
            "script_body": s.get("script", ""),
        }
        for i, s in enumerate(result.get("sections", []))
    ]
    if rows:
        db.table("script_sections").insert(rows).execute()
        # v1_baseline = the ORIGINAL generated script; % Script Modified in the
        # postmortem compares against this, not the Go-Live state.
        _snapshot_sections(db, event_id, rows)
    db.table("events").update({"vip_summary": result.get("vip_summary", [])}).eq("id", event_id).execute()

    return {"sections_created": len(rows), "vip_summary": result.get("vip_summary", [])}


def _snapshot_sections(db, event_id: str, rows: list[dict]) -> None:
    db.table("section_snapshots").delete().eq("event_id", event_id).execute()
    if rows:
        db.table("section_snapshots").insert([
            {
                "event_id": event_id,
                "section_id": r.get("section_id"),
                "order_index": r["order_index"],
                "scheduled_time": r["scheduled_time"],
                "title": r["title"],
                "script_body": r["script_body"],
            }
            for r in rows
        ]).execute()


@app.patch("/api/events/{event_id}/status")
def update_status(event_id: str, body: StatusUpdate):
    db = _db()
    event = _get_event(db, event_id)
    current, new = event["status"], body.status
    allowed = {"Preparation": "Live", "Live": "Ended"}
    if current != new and allowed.get(current) != new:
        raise HTTPException(
            status_code=409,
            detail=f"Invalid transition {current} -> {new}. Allowed: Preparation -> Live -> Ended.",
        )

    if new == "Live":
        # Baseline already holds the original generated script (captured at
        # generate time); Go-Live does not overwrite it.
        pass

    updates: dict = {"status": new}
    if new == "Ended":
        if not event.get("postmortem_summary"):
            updates["postmortem_summary"] = _build_postmortem_summary(db, event)
    db.table("events").update(updates).eq("id", event_id).execute()
    return {"status": new}


def _build_postmortem_summary(db, event: dict) -> str:
    logs = (
        db.table("change_logs")
        .select("*")
        .eq("event_id", event["id"])
        .order("created_at")
        .execute()
        .data
        or []
    )
    if not logs:
        return "No script modifications were recorded for this event."
    logs_text = "\n".join(
        f"- ({log['lifecycle_state']}/{log['input_modality']}) {log['section_title']}: "
        f"{log['instruction_summary']}"
        for log in logs
    )
    try:
        return ai.generate_postmortem_summary(event, logs_text)
    except Exception:
        return "AI summary unavailable; review the change log manually."


@app.post("/api/transcribe")
async def transcribe(file: UploadFile):
    _ = _db()  # ensure configured
    audio = await file.read()
    if not audio:
        raise HTTPException(status_code=400, detail="Empty audio payload.")
    transcript = ai.transcribe_audio(audio, file.filename or "audio.webm", file.content_type or "")
    # Audio bytes live only in this request scope — never written to disk or storage.
    return {"transcript": transcript}


@app.post("/api/sections/{section_id}/propose-edit")
def propose_edit(section_id: str, body: ProposeEdit):
    db = _db()
    resp = db.table("script_sections").select("*, events(*)").eq("id", section_id).single().execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Section not found")
    section = resp.data
    event = section["events"]
    db, section = _guard_edit(event, section_id)

    siblings = _sections(db, event["id"])
    idx = next(i for i, s in enumerate(siblings) if s["id"] == section_id)
    adjacent_titles = [
        f"{siblings[i]['scheduled_time']} {siblings[i]['title']}"
        for i in (idx - 1, idx + 1)
        if 0 <= i < len(siblings)
    ]

    proposed = ai.propose_rewrite(event, section, adjacent_titles, body.instruction)
    try:
        summary = ai.summarize_instruction(event, body.instruction)
    except Exception:
        summary = body.instruction[:120]
    return {
        "before_text": section["script_body"],
        "proposed_text": proposed,
        "instruction_summary": summary,
    }


@app.post("/api/sections/{section_id}/commit-edit")
def commit_edit(section_id: str, body: CommitEdit):
    db = _db()
    resp = db.table("script_sections").select("*, events(*)").eq("id", section_id).single().execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Section not found")
    section = resp.data
    event = section["events"]
    if event["status"] == "Ended":
        raise HTTPException(status_code=403, detail="Event has Ended; script is read-only.")

    # Emcee proposals during Live are queued for Protocol Team approval.
    if event["status"] == "Live" and body.initiator_role == "emcee":
        pending = (
            db.table("pending_edits")
            .insert({
                "event_id": event["id"],
                "section_id": section_id,
                "section_title": section["title"],
                "proposed_text": body.proposed_text,
                "before_text": body.before_text,
                "instruction_summary": body.instruction_summary,
                "input_modality": body.input_modality,
                "proposed_by": "emcee",
            })
            .execute()
            .data[0]
        )
        return {"applied": False, "queued_for_approval": True, "pending_edit_id": pending["id"]}

    _apply_committed_edit(db, event, section, body.proposed_text, body.instruction_summary,
                          body.input_modality, body.before_text)
    return {"applied": True}


def _apply_committed_edit(db, event: dict, section: dict, proposed_text: str,
                          instruction_summary: str, input_modality: str, before_text: str,
                          initiator_role: str = "protocol") -> None:
    db.table("script_sections").update(
        {"script_body": proposed_text, "updated_at": datetime.now(timezone.utc).isoformat()}
    ).eq("id", section["id"]).execute()
    db.table("change_logs").insert({
        "event_id": event["id"],
        "section_id": section["id"],
        "section_title": section["title"],
        "lifecycle_state": event["status"],
        "initiator_role": initiator_role,
        "input_modality": input_modality,
        "instruction_summary": instruction_summary,
        "before_text": before_text,
        "after_text": proposed_text,
    }).execute()


class DecisionRequest(BaseModel):
    initiator_role: str = Field(pattern="^(protocol|emcee)$")


def _decide_pending(db, event_id: str, pending_id: str, decision: str):
    resp = (
        db.table("pending_edits")
        .select("*")
        .eq("id", pending_id)
        .eq("event_id", event_id)
        .single()
        .execute()
    )
    if not resp.data:
        raise HTTPException(status_code=404, detail="Pending edit not found")
    pending = resp.data
    if pending["status"] != "pending":
        raise HTTPException(status_code=409, detail=f"Pending edit already {pending['status']}.")

    section_resp = (
        db.table("script_sections").select("*, events(*)").eq("id", pending["section_id"]).single().execute()
    )
    section = section_resp.data
    event = section["events"]

    if decision == "approved":
        _apply_committed_edit(
            db, event, section, pending["proposed_text"], pending["instruction_summary"],
            pending["input_modality"], pending["before_text"], initiator_role="emcee",
        )
    db.table("pending_edits").update(
        {"status": decision, "decided_at": datetime.now(timezone.utc).isoformat()}
    ).eq("id", pending_id).execute()
    return {"status": decision}


@app.post("/api/events/{event_id}/pending-edits/{pending_id}/approve")
def approve_pending(event_id: str, pending_id: str, body: DecisionRequest):
    if body.initiator_role != "protocol":
        raise HTTPException(status_code=403, detail="Only the Protocol Team can approve edits.")
    return _decide_pending(_db(), event_id, pending_id, "approved")


@app.post("/api/events/{event_id}/pending-edits/{pending_id}/reject")
def reject_pending(event_id: str, pending_id: str, body: DecisionRequest):
    if body.initiator_role != "protocol":
        raise HTTPException(status_code=403, detail="Only the Protocol Team can reject edits.")
    return _decide_pending(_db(), event_id, pending_id, "rejected")


@app.get("/api/events/{event_id}/pending-edits")
def list_pending(event_id: str):
    db = _db()
    _get_event(db, event_id)
    resp = (
        db.table("pending_edits")
        .select("*")
        .eq("event_id", event_id)
        .order("created_at", desc=True)
        .execute()
    )
    return resp.data or []


@app.patch("/api/events/{event_id}/sections/reorder")
def reorder_sections(event_id: str, body: ReorderRequest):
    db = _db()
    event = _get_event(db, event_id)
    if event["status"] == "Ended":
        raise HTTPException(status_code=403, detail="Event has Ended; reordering is disabled.")
    for i, sid in enumerate(body.ordered_section_ids):
        db.table("script_sections").update({"order_index": i}).eq("id", sid).eq("event_id", event_id).execute()
    return {"reordered": len(body.ordered_section_ids)}


@app.delete("/api/sections/{section_id}")
def delete_section(section_id: str):
    db = _db()
    resp = db.table("script_sections").select("*, events(status)").eq("id", section_id).single().execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Section not found")
    if resp.data["events"]["status"] != "Preparation":
        raise HTTPException(status_code=403, detail="Section deletion is allowed only during Preparation.")
    db.table("script_sections").delete().eq("id", section_id).execute()
    return {"deleted": True}


# ------------------------------------------------- export (script)

@app.get("/api/events/{event_id}/export/script")
def export_script(event_id: str, format: str = Query(pattern="^(docx|pdf)$")):
    db = _db()
    event = _get_event(db, event_id)
    sections = _sections(db, event_id)
    if format == "docx":
        data = exporters.build_script_docx(event, sections)
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        name = f"script_{event['title'][:30]}.docx"
    else:
        data = exporters.build_script_pdf(event, sections)
        media = "application/pdf"
        name = f"script_{event['title'][:30]}.pdf"
    return StreamingResponse(
        iter([data]),
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


# ------------------------------------------------- analytics + postmortem (Phase 3)

def _compute_analytics(db, event: dict) -> dict:
    event_id = event["id"]
    logs = (
        db.table("change_logs")
        .select("*")
        .eq("event_id", event_id)
        .order("created_at")
        .execute()
        .data
        or []
    )
    prep = [l for l in logs if l["lifecycle_state"] == "Preparation"]
    live = [l for l in logs if l["lifecycle_state"] == "Live"]

    snapshots = (
        db.table("section_snapshots").select("*").eq("event_id", event_id).execute().data or []
    )
    final_sections = _sections(db, event_id)

    def body_map(rows: list[dict]) -> dict[int, str]:
        return {r["order_index"]: r["script_body"] for r in rows}

    base = body_map(snapshots)
    final = body_map(final_sections)
    # Per-section comparison against the ORIGINAL generated script:
    # each baseline row matched by order_index, plus SequenceMatcher for
    # character-level precision on rows that exist in both.
    ratios = [difflib.SequenceMatcher(a=base[k], b=final[k]).ratio()
              for k in base.keys() & final.keys()]
    avg_ratio = sum(ratios) / len(ratios) if ratios else 1.0
    if len(base) != len(final):
        avg_ratio *= len(base) / max(len(base), len(final))
    pct = round((1 - avg_ratio) * 100, 1)

    counts: dict[str, int] = {}
    for log in logs:
        counts[log["section_title"]] = counts.get(log["section_title"], 0) + 1
    most = max(counts, key=counts.get) if counts else None

    return {
        "total_edits": len(logs),
        "preparation_edits": len(prep),
        "live_edits": len(live),
        "percentage_modified": pct,
        "most_edited_section": most,
        "preparation_logs": prep,
        "live_logs": live,
    }


@app.get("/api/events/{event_id}/analytics")
def get_analytics(event_id: str):
    db = _db()
    event = _get_event(db, event_id)
    if event["status"] != "Ended":
        raise HTTPException(status_code=403, detail="Postmortem unlocks only when the event is Ended.")
    return _compute_analytics(db, event)


@app.get("/api/events/{event_id}/export/postmortem")
def export_postmortem(event_id: str, format: str = Query(pattern="^(docx|pdf)$")):
    db = _db()
    event = _get_event(db, event_id)
    if event["status"] != "Ended":
        raise HTTPException(status_code=403, detail="Postmortem unlocks only when the event is Ended.")

    analytics = _compute_analytics(db, event)
    summary = event.get("postmortem_summary") or _build_postmortem_summary(db, event)

    if format == "docx":
        data = exporters.build_postmortem_docx(
            event, analytics, analytics["preparation_logs"], analytics["live_logs"], summary
        )
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        data = exporters.build_postmortem_pdf(
            event, analytics, analytics["preparation_logs"], analytics["live_logs"], summary
        )
        media = "application/pdf"
    name = f"postmortem_{event['title'][:30]}.{format}"
    return StreamingResponse(
        iter([data]), media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


# ------------------------------------------------- static frontend

@app.get("/event/{event_id}", response_class=HTMLResponse)
def workspace_page(event_id: str):
    _get_event(_db(), event_id)  # validate id; 404 for unknown events
    with open("app/static/workspace.html", encoding="utf-8") as f:
        return f.read()


@app.exception_handler(Exception)
async def unhandled(request, exc):  # keep secret values out of responses
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


app.mount("/", StaticFiles(directory=_STATIC_DIR, html=True), name="static")
