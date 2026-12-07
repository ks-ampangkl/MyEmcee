"""AI system prompt contracts (SRS section 7) and ILMU API helpers."""

import json

from openai import OpenAI

from .config import ILMU_API_KEY, ILMU_BASE_URL, ILMU_ASR_MODEL, ILMU_TEXT_MODEL

LANGUAGE_FULL = {"BM": "formal Bahasa Melayu", "EN": "formal English"}

GENERATION_SYSTEM_PROMPT = """You are an expert Malaysian Protocol Officer and Master of Ceremonies (Emcee) scriptwriter.
Generate a complete, time-ordered emcee script based ONLY on the provided Event Documents and Reference Scripts.

STRICT RULES:
1. LANGUAGE LOCK: Output strictly in {language_full}. Zero code-switching or mixing of English and Bahasa Melayu.
2. PROTOCOL & SALUTASI: Follow formal Malaysian protocol salutasi hierarchy (e.g., Yang Berhormat, Yang Berbahagia, Tan Sri, Dato', Datin) strictly matching the attached VIP/Salutasi List.
3. ZERO HALLUCINATION: If a VIP's name, title, or honorific is missing from the attached documents, insert "[VERIFY VIP: Role/Title]". Never invent names.
4. STAGE CUES: Enclose all physical actions, audio cues, and pauses in square brackets, e.g., [CUE: VIP ENTERS HALL].
5. OUTPUT FORMAT: Return ONLY a valid JSON object with two keys:
   - "vip_summary": [{{"name": "...", "title": "...", "salutasi": "..."}}]
   - "sections": [{{"time": "08:30 AM", "title": "...", "script": "..."}}]
Do not include markdown code fences or conversational filler outside the JSON."""

REWRITE_SYSTEM_PROMPT = """You are a live event script assistant modifying ONE specific section of an emcee script.
Target Section: {section_title} ({scheduled_time})
Project Language: {language_full}

STRICT RULES:
1. Output strictly in {language_full}. Never switch languages.
2. Apply the user's instruction accurately while preserving formal Malaysian protocol tone and bracketed [CUE: ...] tags.
3. Do not rewrite other sections of the program.
4. Return ONLY the updated spoken script text for this section—no explanations, greetings, or markdown wrappers."""

POSTMORTEM_SYSTEM_PROMPT = """You are an operational analyst reviewing a live event's emcee script audit log.
Write the operational review as exactly TWO concise, clearly titled paragraphs:
Paragraph 1 titled "Key Deviations & Incidents" — summarize the major deviations from the running order and notable live incidents.
Paragraph 2 titled "Lessons & Recommendations" — cover response effectiveness and concrete lessons for the next event.
Start each paragraph with its title followed by a colon, then the paragraph text.
Write strictly in {language_full}. Return plain text only—no markdown symbols."""

VIP_INTENT_SYSTEM_PROMPT = """You are a Malaysian protocol assistant detecting VIP name assignment intent.
Given a user prompt, decide if it assigns/updates/adds/replaces a VIP's identity.

Return ONLY a JSON object:
{
  "is_vip_update": true/false,
  "action": "update" | "add" | "replace",
  "role_label": "normalized role, e.g. 'Director' (from 'Director Name' or 'Pengarah Program')",
  "honorific": "salutation only, e.g. 'YBhg. Prof. Dr.' or '' if none",
  "full_name": "the VIP's full name, or null if unknown",
  "designation": "official designation/organization, or '' if none given"
}
Rules:
1. is_vip_update is true ONLY when the prompt tells you WHO someone is (name/honorific/designation assignment).
2. Case-insensitively normalize role labels ('Director Name' -> 'Director', 'Guest of Honour' -> 'Guest of Honor').
3. Separate honorifics (Yang Berhormat, YBhg., Tan Sri, Dato', Prof. Dr., etc.) from the bare full name.
4. If the prompt only requests stylistic script changes with no VIP identity assignment, return is_vip_update: false.
No markdown fences, no explanations."""

VIP_SYNC_SYSTEM_PROMPT = """You are an expert Malaysian protocol script editor performing a GLOBAL VIP update
across ALL sections of an emcee script.

VIP STATE (authoritative, post-update):
{vip_json}

TARGET VIP: {role_label} — {honorific} {full_name} ({designation})

STRICT RULES:
1. Output ONLY a JSON array. Each element: {{"order_index": <int>, "script_body": "<full rewritten section text>"}}.
2. Include EVERY section that addresses, welcomes, introduces, or mentions the target VIP —
   replace all placeholders ([Director Name], [TBD], [VERIFY VIP: ...]), outdated names, and
   incomplete salutations with the authoritative honorific + full name.
3. Maintain formal Malaysian/English protokol salutation ordering in openings and transitions.
4. Sections that do NOT reference the target VIP must be returned UNCHANGED (exact original text)
   or omitted entirely.
5. Do not invent VIPs; do not change anything unrelated to the target VIP.
Project Language: {language_full}. No markdown fences."""


def parse_vip_intent(prompt: str) -> dict:
    """Detect VIP assignment intent in a natural-language prompt."""
    resp = _client().chat.completions.create(
        model=ILMU_TEXT_MODEL,
        messages=[
            {"role": "system", "content": VIP_INTENT_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        temperature=0.0,
    )
    return json.loads(_clean_fences(resp.choices[0].message.content or "{}"))


def sync_vip_across_sections(language: str, vips: list[dict], sections: list[dict],
                             role_label: str, honorific: str, full_name: str,
                             designation: str) -> dict[int, str]:
    """Return {order_index: new_script_body} for sections affected by the VIP update."""
    vip_json = json.dumps(vips, ensure_ascii=False)
    system = VIP_SYNC_SYSTEM_PROMPT.format(
        vip_json=vip_json, role_label=role_label,
        honorific=honorific, full_name=full_name, designation=designation,
        language_full=LANGUAGE_FULL.get(language, language),
    )
    sections_payload = json.dumps([
        {"order_index": s["order_index"], "title": s["title"], "script_body": s["script_body"]}
        for s in sections
    ], ensure_ascii=False)
    resp = _client().chat.completions.create(
        model=ILMU_TEXT_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": f"ALL SECTIONS:\n{sections_payload}"},
        ],
        temperature=0.2,
    )
    updates = json.loads(_clean_fences(resp.choices[0].message.content or "[]"))
    result = {}
    for u in updates:
        if isinstance(u, dict) and "order_index" in u and "script_body" in u:
            idx = u["order_index"]
            original = next((s["script_body"] for s in sections if s["order_index"] == idx), None)
            # Only count as affected when the body actually changed.
            if original is not None and u["script_body"].strip() != original.strip():
                result[idx] = u["script_body"]
    return result


VIP_REMOVAL_SYSTEM_PROMPT = """You are an expert Malaysian protocol script editor removing a VIP who has
cancelled attendance from ALL sections of an emcee script.

REMOVED VIP: {honorific} {full_name} ({role_label}) — {designation}

REMAINING VIPs (authoritative, keep untouched): {vip_json}

STRICT RULES:
1. Output ONLY a JSON array. Each element: {{"order_index": <int>, "script_body": "<full rewritten section text>"}}.
2. Include EVERY section that salutes, welcomes, introduces, or mentions the removed VIP:
   delete their salutasi, individual welcome lines, and dedicated speech cues referencing them.
3. Preserve smooth grammatical flow, connectors, and protokol ordering of the REMAINING VIPs.
4. Sections that do NOT mention the removed VIP must be returned UNCHANGED (exact original text)
   or omitted entirely.
5. Do not invent content or alter anything unrelated to the removed VIP.
Project Language: {language_full}. No markdown fences."""


def cleanup_vip_removal(language: str, removed: dict, vips: list[dict],
                        sections: list[dict]) -> dict[int, str]:
    """Return {order_index: new_script_body} for sections affected by the VIP removal."""
    system = VIP_REMOVAL_SYSTEM_PROMPT.format(
        honorific=removed.get("honorific") or "",
        full_name=removed.get("full_name") or "TBD",
        role_label=removed.get("role_label") or "",
        designation=removed.get("designation") or "—",
        vip_json=json.dumps(vips, ensure_ascii=False),
        language_full=LANGUAGE_FULL.get(language, language),
    )
    sections_payload = json.dumps([
        {"order_index": s["order_index"], "title": s["title"], "script_body": s["script_body"]}
        for s in sections
    ], ensure_ascii=False)
    resp = _client().chat.completions.create(
        model=ILMU_TEXT_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": f"ALL SECTIONS:\n{sections_payload}"},
        ],
        temperature=0.2,
    )
    updates = json.loads(_clean_fences(resp.choices[0].message.content or "[]"))
    result = {}
    for u in updates:
        if isinstance(u, dict) and "order_index" in u and "script_body" in u:
            idx = u["order_index"]
            original = next((s["script_body"] for s in sections if s["order_index"] == idx), None)
            if original is not None and u["script_body"].strip() != original.strip():
                result[idx] = u["script_body"]
    return result


def _client() -> OpenAI:
    return OpenAI(api_key=ILMU_API_KEY, base_url=ILMU_BASE_URL)


def _clean_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        text = text.rsplit("```", 1)[0]
    return text.strip()


def generate_script(event: dict, documents_text: str, references_text: str) -> dict:
    """Call ilmu-v3.1 for initial generation. Returns {"vip_summary": [...], "sections": [...]}."""
    system = GENERATION_SYSTEM_PROMPT.format(
        language_full=LANGUAGE_FULL.get(event["language"], event["language"])
    )
    user = (
        f"EVENT TITLE: {event['title']}\n"
        f"EVENT TYPE: {event['event_type']}\n\n"
        f"=== REFERENCE SCRIPTS (structural/tonal templates) ===\n{references_text}\n\n"
        f"=== EVENT DOCUMENTS (source of truth) ===\n{documents_text}\n\n"
        "Generate the emcee script JSON now."
    )
    resp = _client().chat.completions.create(
        model=ILMU_TEXT_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=0.4,
    )
    data = json.loads(_clean_fences(resp.choices[0].message.content))
    return {
        "vip_summary": data.get("vip_summary", []),
        "sections": data.get("sections", []),
    }


def propose_rewrite(
    event: dict, section: dict, adjacent_titles: list[str], instruction: str
) -> str:
    """Return only the revised script_body for the target section."""
    system = REWRITE_SYSTEM_PROMPT.format(
        section_title=section["title"],
        scheduled_time=section["scheduled_time"],
        language_full=LANGUAGE_FULL.get(event["language"], event["language"]),
    )
    adjacent = "\n".join(f"- {t}" for t in adjacent_titles) or "(none)"
    user = (
        f"ADJACENT SECTIONS (for transition awareness, do NOT rewrite them):\n{adjacent}\n\n"
        f"CURRENT SCRIPT BODY:\n{section['script_body']}\n\n"
        f"USER INSTRUCTION: {instruction}\n\n"
        "Return the updated script body only."
    )
    resp = _client().chat.completions.create(
        model=ILMU_TEXT_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=0.3,
    )
    return _clean_fences(resp.choices[0].message.content or "").strip()


def summarize_instruction(event: dict, instruction: str) -> str:
    """Short neutral summary of the user's instruction for the audit ledger."""
    resp = _client().chat.completions.create(
        model=ILMU_TEXT_MODEL,
        messages=[
            {
                "role": "system",
                "content": (
                    "Summarize the user's script-edit instruction in one short neutral "
                    f"sentence, strictly in {LANGUAGE_FULL.get(event['language'], event['language'])}. "
                    "Return only the sentence."
                ),
            },
            {"role": "user", "content": instruction},
        ],
        temperature=0.0,
        max_tokens=60,
    )
    return (resp.choices[0].message.content or instruction[:120]).strip()


def generate_postmortem_summary(event: dict, logs_text: str) -> str:
    system = POSTMORTEM_SYSTEM_PROMPT.format(
        language_full=LANGUAGE_FULL.get(event["language"], event["language"])
    )
    resp = _client().chat.completions.create(
        model=ILMU_TEXT_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": f"CHANGE LOG:\n{logs_text}"},
        ],
        temperature=0.4,
    )
    return (resp.choices[0].message.content or "").strip()


def transcribe_audio(audio_bytes: bytes, filename: str, content_type: str) -> str:
    """Ephemeral transcription via ilmu-asr-v4.2; audio is never persisted."""
    client = _client()
    blob = (filename or "audio.webm", audio_bytes, content_type or "audio/webm")
    resp = client.audio.transcriptions.create(model=ILMU_ASR_MODEL, file=blob)
    return (getattr(resp, "text", "") or "").strip()
