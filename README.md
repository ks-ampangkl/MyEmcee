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

1. On `/login`, register an account (Full Name, Username, Password, Matric Number, Course, Email, Role: Emcee / Protocol Lead / Both) or sign in with a seeded account. Accounts with role `Both` can sign into either portal slide with the same credentials.
2. Protocol Lead (`/protocol/dashboard` → `Create New Event`): fill the event form, use the live emcee search (name / matric number, top-5 results, max 5 slots per event), then **Initialize Event** — you land directly in the workspace.
3. In the workspace (`/event/[id]`), upload `.pdf`/`.docx` documents tagged as `Running Order`, `VIP / Salutasi List`, or `Draft Script`.
4. Click **Generate Emcee Script** — `ilmu-v3.1` produces a timetable of sections plus a VIP/Salutasi cheat-sheet (missing VIPs become `[VERIFY VIP: …]` placeholders).
5. Select a section, then use the Co-Pilot panel (text or 🎤 voice) to propose rewrites; review the diff and **Confirm & Apply**. Every commit is logged to the audit ledger.
6. **Go Live** (Protocol Lead only, requires ≥1 accepted emcee) switches to Live rules: Protocol Lead edits commit instantly, Emcee edits route to the Protocol Lead for approval with instant Realtime sync. **End Event** locks everything and unlocks the Postmortem & Analytics tab with `.docx`/`.pdf` export.

### Seeded Test Accounts

| Role Access | Full Name | Username | Password | Matric No. | Course |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Protocol Lead** | Encik Amirul Hakim | `amirul_hakim` | `pass123` | A21EC0012 | Software Engineering |
| **Protocol Lead** | Puan Sarah Lim | `sarah_lim` | `pass123` | A21EC0045 | Communication & Media |
| **Emcee** | Farah Nabila | `emcee_farah` | `pass123` | A22EC0108 | Mass Communication |
| **Emcee** | Daniel Tan | `emcee_daniel` | `pass123` | A22EC0119 | Software Engineering |
| **Emcee** | Aisyah Zulkifli | `emcee_aisyah` | `pass123` | A22EC0134 | Public Relations |
| **Both (Emcee & Protocol Lead)** | Muhammad Haziq | `haziq_zain` | `pass123` | A21EC0088 | Data Engineering |

## Safety

- Secrets are referenced only via environment variables; frontend receives public-safe keys only (`GET /api/config`).
- Raw voice audio is transcribed ephemerally (`ilmu-asr-v4.2`) and discarded — never stored.
- Lifecycle guardrails: `Preparation` → `Live` → `Ended` (no skipping; `Ended` is read-only).
