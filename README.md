# MyEmcee — Adaptive Live Event Emcee & Protocol Script System

Real-time event script generation and live adaptation for Malaysian **Emcees** and **Protocol Teams**, built on FastAPI + Supabase + the ILMU API.

## Setup

1. Python 3.11+, then:
   ```bash
   python -m venv .venv && .venv\Scripts\activate   # Windows
   pip install -r requirements.txt
   ```
2. Copy `.env.example` → `.env` and paste your real credentials
   (`SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `ILMU_API_KEY`). `.env` is gitignored — never commit it.
3. Link Supabase CLI and push the schema:
   ```bash
   supabase link --project-ref <your-project-ref>
   supabase db push --remote
   ```
   Migrations live in `supabase/migrations/`.
4. Seed the protocol reference scripts used for RAG grounding:
   ```bash
   python seeds/seed_references.py
   ```
5. Run:
   ```bash
   python run.py          # http://localhost:8000
   ```

## Workflow

1. On `/`, create an event (title, type, locked language `BM`/`EN`).
2. In the workspace, upload `.pdf`/`.docx` documents tagged as `Running Order`, `VIP / Salutasi List`, or `Draft Script`.
3. Click **Generate Emcee Script** — `ilmu-v3.1` produces a timetable of sections plus a VIP/Salutasi cheat-sheet (missing VIPs become `[VERIFY VIP: …]` placeholders).
4. Select a section, then use the Co-Pilot panel (text or 🎤 voice) to propose rewrites; review the diff and **Confirm & Apply**. Every commit is logged to the audit ledger.
5. **Go Live** snapshots a `v1_baseline` and switches to protocol-only editing with instant Realtime sync to the Emcee read-only view. **End Event** locks everything and unlocks the Postmortem & Analytics tab with `.docx`/`.pdf` export.

## Safety

- Secrets are referenced only via environment variables; frontend receives public-safe keys only (`GET /api/config`).
- Raw voice audio is transcribed ephemerally (`ilmu-asr-v4.2`) and discarded — never stored.
- Lifecycle guardrails: `Preparation` → `Live` → `Ended` (no skipping; `Ended` is read-only).
