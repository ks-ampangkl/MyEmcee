"""ILMU Emcee — Adaptive Live Event Emcee & Protocol Script System (FastAPI backend)."""

import difflib
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pathlib import Path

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

_STATIC_DIR = Path(__file__).resolve().parent / "static"


# ---------------------------------------------------------------- schemas

class EventCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    event_type: str = Field(min_length=1, max_length=100)
    language: str = Field(pattern="^(BM|EN)$")
    created_by: str | None = None
    start_datetime: str | None = None
    end_datetime: str | None = None
    emcee_ids: list[str] = []


class LoginRequest(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)
    role: str = Field(pattern="^(protocol_lead|emcee)$")


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=4, max_length=100)
    matric_num: str = Field(min_length=1, max_length=30)
    course: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=120)
    role: str = Field(pattern="^(emcee|protocol_lead|both)$")


class RequestEmcee(BaseModel):
    emcee_id: str


class RespondRequest(BaseModel):
    action: str = Field(pattern="^(accept|reject)$")


class StatusUpdate(BaseModel):
    status: str = Field(pattern="^(Idle|Live|Ended)$")
    user_id: str | None = None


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
    proposed_by_id: str | None = None
    proposed_by_name: str | None = None


class ResolveProposal(BaseModel):
    action: str = Field(pattern="^(approve|reject)$")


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


# ------------------------------------------------- auth (Phase 2)

@app.post("/api/auth/login")
def login(body: LoginRequest):
    db = _db()
    resp = (
        db.table("users")
        .select("id,username,full_name,role,password")
        .eq("username", body.username)
        .execute()
    )
    if not resp.data:
        raise HTTPException(status_code=401, detail="Invalid username or password.")
    user = resp.data[0]
    if user["password"] != body.password:
        raise HTTPException(status_code=401, detail="Invalid username or password.")
    # 'both' users may sign into either portal slide.
    if user["role"] != body.role and user["role"] != "both":
        pretty = "Protocol Lead" if body.role == "protocol_lead" else "Emcee"
        raise HTTPException(
            status_code=403,
            detail=f"These credentials belong to a different portal. Switch to the {pretty} slide.",
        )
    return {
        "user_id": user["id"],
        "username": user["username"],
        "full_name": user["full_name"],
        "role": body.role,  # active_role for this session
        "account_role": user["role"],
    }


@app.post("/api/auth/register")
def register(body: RegisterRequest):
    db = _db()
    existing = (
        db.table("users").select("id").eq("username", body.username).execute().data
    )
    if existing:
        raise HTTPException(status_code=409, detail="Username already taken.")
    dup_email = (
        db.table("users").select("id").eq("email", body.email).execute().data
    )
    if dup_email:
        raise HTTPException(status_code=409, detail="Email is already registered.")
    resp = db.table("users").insert(body.model_dump()).execute()
    user = resp.data[0]
    return {"registered": True, "username": user["username"], "role": user["role"]}


@app.get("/api/users/emcees/search")
def search_emcees(q: str = "", exclude_user_id: str = ""):
    """Top-5 live search over emcee/both users by name, username, or matric number."""
    db = _db()
    resp = (
        db.table("users")
        .select("id,full_name,username,matric_num")
        .in_("role", ["emcee", "both"])
        .limit(1000)
        .execute()
    )
    users = resp.data or []
    needle = q.strip().lower()
    results = []
    for u in users:
        if exclude_user_id and u["id"] == exclude_user_id:
            continue  # self-exclusion
        hay = " ".join([u.get("full_name") or "", u.get("username") or "", u.get("matric_num") or ""]).lower()
        if needle and needle not in hay:
            continue
        results.append(u)
    results.sort(key=lambda u: (u.get("full_name") or "").lower())
    return results[:5]


@app.get("/api/protocol/{user_id}/events")
def protocol_events(user_id: str):
    db = _db()
    events = (
        db.table("events")
        .select("*, event_emcees(status, emcee_id, users(full_name))")
        .eq("created_by", user_id)
        .order("created_at", desc=True)
        .execute()
        .data
        or []
    )
    return events


@app.get("/api/protocol/{user_id}/dashboard")
def protocol_dashboard(user_id: str):
    db = _db()
    events = (
        db.table("events")
        .select("id,title,event_type,language,status,staffing_status,start_datetime,end_datetime")
        .eq("created_by", user_id)
        .execute()
        .data
        or []
    )
    now = datetime.now(timezone.utc)
    counts = {
        "planning": sum(1 for e in events if e["status"] == "Idle"),
        "ongoing": sum(1 for e in events if e["status"] == "Live"),
        "ended": sum(1 for e in events if e["status"] == "Ended"),
    }

    def start_key(e):
        return e.get("start_datetime") or "9999-12-31T23:59:59+00:00"

    live = sorted([e for e in events if e["status"] == "Live"], key=start_key)
    upcoming = sorted(
        [e for e in events if e["status"] == "Idle" and (e.get("start_datetime") or "") >= now.isoformat()],
        key=start_key,
    )
    past_idle = sorted(
        [e for e in events if e["status"] == "Idle" and (e.get("start_datetime") or "") < now.isoformat()],
        key=start_key,
    )
    top = (live + upcoming + past_idle)[:3]
    ranked = [{"rank": i + 1, **e} for i, e in enumerate(top)]
    return {"counts": counts, "top_priority_events": ranked}


@app.get("/api/emcee/{emcee_id}/dashboard")
def emcee_dashboard(emcee_id: str):
    db = _db()
    rows = (
        db.table("event_emcees")
        .select("*, events(*, users(full_name)), users!event_emcees_emcee_id_fkey(full_name)")
        .eq("emcee_id", emcee_id)
        .execute()
        .data
        or []
    )
    pending = [r for r in rows if r["status"] == "Pending"]
    confirmed = [r for r in rows if r["status"] == "Accepted"]
    return {"pending_requests": pending, "confirmed_events": confirmed}


# ------------------------------------------------- events

@app.post("/api/events")
def create_event(body: EventCreate):
    db = _db()
    payload = {
        "title": body.title,
        "event_type": body.event_type,
        "language": body.language,
    }
    if body.created_by:
        payload["created_by"] = body.created_by
    if body.start_datetime:
        payload["start_datetime"] = body.start_datetime
    if body.end_datetime:
        payload["end_datetime"] = body.end_datetime
    resp = db.table("events").insert(payload).execute()
    event = resp.data[0]
    if body.emcee_ids:
        db.table("event_emcees").insert(
            [{"event_id": event["id"], "emcee_id": mid} for mid in body.emcee_ids]
        ).execute()
    return event


@app.post("/api/events/{event_id}/request-emcee")
def request_emcee(event_id: str, body: RequestEmcee):
    db = _db()
    event = _get_event(db, event_id)
    # Staffing lock: no additions once the event leaves Planning.
    if event["status"] != "Idle":
        raise HTTPException(status_code=400, detail="Cannot add or request emcees once an event is Live or Ended.")
    existing = (
        db.table("event_emcees")
        .select("id,status")
        .eq("event_id", event_id)
        .eq("emcee_id", body.emcee_id)
        .execute()
        .data
    )
    if existing and existing[0]["status"] in ("Pending", "Accepted"):
        raise HTTPException(status_code=400, detail="Emcee already requested for this event.")
    # 5-slot cap on active (Pending + Accepted) invitations; Rejected frees a slot.
    active = (
        db.table("event_emcees")
        .select("id")
        .eq("event_id", event_id)
        .in_("status", ["Pending", "Accepted"])
        .execute()
        .data
        or []
    )
    if len(active) >= 5:
        raise HTTPException(status_code=409, detail="Max 5 emcees reached for this event.")
    if existing:  # previously rejected -> replacement request
        db.table("event_emcees").update({
            "status": "Pending", "requested_at": datetime.now(timezone.utc).isoformat(),
            "responded_at": None,
        }).eq("id", existing[0]["id"]).execute()
    else:
        db.table("event_emcees").insert({
            "event_id": event_id,
            "emcee_id": body.emcee_id,
        }).execute()
    _recalc_staffing(db, event_id)
    return {"requested": True, "active_slots": len(active) + 1}


def _recalc_staffing(db, event_id: str) -> str:
    rows = (
        db.table("event_emcees")
        .select("status")
        .eq("event_id", event_id)
        .execute()
        .data
        or []
    )
    statuses = [r["status"] for r in rows]
    if "Accepted" in statuses:
        new_status = "Confirmed"
    elif "Pending" in statuses:
        new_status = "Pending Confirmation"
    elif statuses:  # all rejected
        new_status = "Emcee Required"
    else:
        new_status = "Pending Confirmation"
    db.table("events").update({"staffing_status": new_status}).eq("id", event_id).execute()
    return new_status


@app.post("/api/emcee/requests/{request_id}/respond")
def respond_request(request_id: str, body: RespondRequest):
    db = _db()
    resp = db.table("event_emcees").select("*").eq("id", request_id).single().execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Request not found")
    request = resp.data
    if request["status"] != "Pending":
        raise HTTPException(status_code=409, detail="Request already answered.")
    db.table("event_emcees").update({
        "status": "Accepted" if body.action == "accept" else "Rejected",
        "responded_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", request_id).execute()
    staffing = _recalc_staffing(db, request["event_id"])
    return {"status": "Accepted" if body.action == "accept" else "Rejected",
            "staffing_status": staffing}


@app.get("/api/events/{event_id}")
def get_event(event_id: str):
    db = _db()
    event = _get_event(db, event_id)
    reqs = (
        db.table("event_emcees")
        .select("id,emcee_id,status,users(full_name,matric_num)")
        .eq("event_id", event_id)
        .execute()
        .data
        or []
    )
    event["event_emcees"] = reqs
    return event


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
    if event["status"] != "Idle":
        raise HTTPException(status_code=409, detail="Generation is allowed only during Idle.")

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
    # Only Protocol Lead may advance the lifecycle.
    if body.user_id:
        u = db.table("users").select("role").eq("id", body.user_id).single().execute().data
        if not u or u["role"] not in ("protocol_lead", "both"):
            raise HTTPException(status_code=403, detail="Only the Protocol Lead can change the event stage.")
    current, new = event["status"], body.status
    allowed = {"Idle": "Live", "Live": "Ended"}
    if current != new and allowed.get(current) != new:
        raise HTTPException(
            status_code=409,
            detail=f"Invalid transition {current} -> {new}. Allowed: Idle -> Live -> Ended.",
        )
    if new == "Live" and event.get("staffing_status") != "Confirmed":
        raise HTTPException(
            status_code=409,
            detail="At least one requested Emcee must accept (staffing Confirmed) before going Live.",
        )

    if new == "Ended":
        updates: dict = {"status": new}
        if not event.get("postmortem_summary"):
            updates["postmortem_summary"] = _build_postmortem_summary(db, event)
        db.table("events").update(updates).eq("id", event_id).execute()
    else:
        db.table("events").update({"status": new}).eq("id", event_id).execute()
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

    # Emcee edits during Live route to the HOD approval queue (edit_proposals).
    if event["status"] == "Live" and body.initiator_role == "emcee":
        proposal = (
            db.table("edit_proposals")
            .insert({
                "event_id": event["id"],
                "section_id": section_id,
                "section_title": section["title"],
                "proposed_by": body.proposed_by_id,
                "proposed_by_name": body.proposed_by_name or "Emcee",
                "input_modality": body.input_modality,
                "instruction_summary": body.instruction_summary,
                "before_text": body.before_text,
                "proposed_text": body.proposed_text,
            })
            .execute()
            .data[0]
        )
        return {"applied": False, "queued_for_approval": True, "proposal_id": proposal["id"]}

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


@app.post("/api/proposals/{proposal_id}/resolve")
def resolve_proposal(proposal_id: str, body: ResolveProposal):
    db = _db()
    resp = db.table("edit_proposals").select("*").eq("id", proposal_id).single().execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail="Proposal not found")
    proposal = resp.data
    if proposal["status"] != "Pending":
        raise HTTPException(status_code=409, detail=f"Proposal already {proposal['status']}.")

    status = "Approved" if body.action == "approve" else "Rejected"
    if status == "Approved":
        section = (
            db.table("script_sections").select("*, events(*)")
            .eq("id", proposal["section_id"]).single().execute().data
        )
        _apply_committed_edit(
            db, section["events"], section, proposal["proposed_text"],
            proposal["instruction_summary"], proposal["input_modality"],
            proposal["before_text"], initiator_role="emcee",
        )
    db.table("edit_proposals").update({"status": status}).eq("id", proposal_id).execute()
    return {"status": status}


@app.get("/api/events/{event_id}/proposals")
def list_proposals(event_id: str):
    db = _db()
    _get_event(db, event_id)
    resp = (
        db.table("edit_proposals")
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
    if resp.data["events"]["status"] != "Idle":
        raise HTTPException(status_code=403, detail="Section deletion is allowed only during Idle.")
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
    prep = [l for l in logs if l["lifecycle_state"] == "Idle"]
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
        "idle_edits": len(prep),
        "live_edits": len(live),
        "percentage_modified": pct,
        "most_edited_section": most,
        "idle_logs": prep,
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
            event, analytics, analytics["idle_logs"], analytics["live_logs"], summary
        )
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        data = exporters.build_postmortem_pdf(
            event, analytics, analytics["idle_logs"], analytics["live_logs"], summary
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
    with open(_STATIC_DIR / "workspace.html", encoding="utf-8") as f:
        return f.read()


@app.get("/login", response_class=HTMLResponse)
def login_page():
    with open(_STATIC_DIR / "login.html", encoding="utf-8") as f:
        return f.read()


@app.get("/hod/dashboard")  # legacy route compatibility -> /protocol/dashboard
def legacy_hod_dashboard(response_class=None):
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url="/protocol/dashboard", status_code=307)


@app.get("/protocol/dashboard", response_class=HTMLResponse)
def protocol_dashboard_page():
    with open(_STATIC_DIR / "protocol_dashboard.html", encoding="utf-8") as f:
        return f.read()


@app.get("/protocol/create-event", response_class=HTMLResponse)
def protocol_create_event_page():
    with open(_STATIC_DIR / "protocol_create_event.html", encoding="utf-8") as f:
        return f.read()


@app.get("/protocol/events", response_class=HTMLResponse)
def protocol_events_page():
    with open(_STATIC_DIR / "protocol_events.html", encoding="utf-8") as f:
        return f.read()


@app.get("/emcee/dashboard", response_class=HTMLResponse)
def emcee_dashboard_page():
    with open(_STATIC_DIR / "emcee_dashboard.html", encoding="utf-8") as f:
        return f.read()


@app.exception_handler(Exception)
async def unhandled(request, exc):  # keep secret values out of responses
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


app.mount("/", StaticFiles(directory=_STATIC_DIR, html=True), name="static")
