# MyEmcee — Adaptive Live Event Emcee & Protocol Script System

Real-time event script generation and live adaptation for Malaysian **Emcees** and **Protocol Leads**, built on FastAPI + Supabase + the ILMU API.

## Tech Stack

- **Backend:** Python 3.11+, FastAPI, Uvicorn (`main:app` entrypoint; Railway-ready via `railway.toml`)
- **Database & Realtime:** Supabase (PostgreSQL, versioned CLI migrations in `supabase/migrations/`, Realtime WebSocket sync)
- **Frontend:** HTML5 + Tailwind CSS (Stitch design system), vanilla JS, Supabase JS client
- **AI:** ILMU API — `ilmu-v3.1` (script generation, rewrites, VIP intent & global sync), `ilmu-asr-v4.2` (ephemeral voice transcription)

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

### Deployment (Railway)

- Root entrypoint `main.py` exposes the ASGI app; `railway.toml` sets the start command `uvicorn main:app --host 0.0.0.0 --port $PORT`.
- Configure the 4 environment variables above in the Railway service dashboard — never commit them.
- All uploads/exports use in-memory streams; no writable filesystem is required.

## Workflow (Quick Start)

1. On `/login`, register an account (Full Name, Username, Password, Matric Number, Course, Email, Role: Emcee / Protocol Lead / Both) or sign in with a seeded account. Accounts with role `Both` can sign into either portal slide with the same credentials.
2. Protocol Lead (`/protocol/dashboard` → `Create New Event`): fill the event form, use the live emcee search (name / matric number, top-5 results, max 5 slots per event), then **Initialize Event** — you land directly in the workspace.
3. In the workspace (`/event/[id]`), upload `.pdf`/`.docx` documents tagged as `Running Order`, `VIP / Salutasi List`, or `Draft Script`.
4. Click **Generate Emcee Script** — `ilmu-v3.1` produces a timetable of sections plus a VIP/Salutasi cheat-sheet (missing VIPs become `[VERIFY VIP: …]` placeholders).
5. Select a section, then use the Co-Pilot panel (text or 🎤 voice) to propose rewrites; review the diff and **Confirm & Apply**. Every commit is logged to the audit ledger.
6. **Go Live** (Protocol Lead only, requires ≥1 accepted emcee) switches to Live rules: Protocol Lead edits commit instantly, Emcee edits route to the Protocol Lead for approval with instant Realtime sync. **End Event** locks everything and unlocks the Postmortem & Analytics tab with `.docx`/`.pdf` export.

## Available Pages & Capabilities by Role

### Shared & Authentication Pages

**Login Portal (`/login`)**
- Sliding 2-slide role switcher — **Emcee Portal** vs. **Protocol Lead Portal** — with animated panel and gold pill toggle.
- Username/password sign-in validated against the selected portal slide; clear portal-mismatch error messages.
- Dual-role (`Both`) accounts authenticate into either slide with the same credentials; `active_role` drives the redirect (`/protocol/dashboard` or `/emcee/dashboard`).
- Google / Apple OAuth buttons (informational toast in demo; no live provider configured).
- Inline **Create an Account** registration form: Full Name, Username, Password, Matric Number, Course, Email, and Role (`Emcee`, `Protocol Lead`, or `Both`). On success: green confirmation banner, username pre-filled for sign-in.
- Zero demo credentials shown on-page (seeded accounts documented in this README only).
- Legacy `/hod/dashboard` auto-redirects to `/protocol/dashboard`.

**Event Workspace (`/event/{id}`) — shared by both roles (rendering differs by role; see below)**
- Sticky header: event title, locked language pill, live status pill with pulse dot, Idle → Live → Ended stage stepper, role badge, Back to Dashboard, Export dropdown.
- Supabase Realtime synchronization of sections, VIP blocks, and approvals across every open screen.
- Role-specific capabilities are detailed in the Protocol Lead and Emcee sections below.

### Protocol Lead Pages & Capabilities

**Protocol Dashboard (`/protocol/dashboard`)**
- 3 KPI cards: Planning (Idle), Ongoing (Live, with pulse dot), Ended — across all events the Protocol Lead created.
- **Top 3 Priority Events** list ranked Live-first (earliest start), then upcoming Idle events by nearest date: rank `#1–#3`, ONGOING/UPCOMING pill, staffing badge, one-click **Open Workspace**.
- Realtime + 5s polling refresh.
- Sticky nav bar shared across all Protocol Lead pages: MyEmcee wordmark, sliding active pill (Dashboard | Create New Event | My Events), user badge, Sign out.

**Create New Event (`/protocol/create-event`)**
- Form: Event Name, Event Type, Start/End Date & Time, locked Script Language (BM/EN).
- **Live emcee search** (debounced 250 ms, top-5 results by name/username/matric number; searches `emcee` + `both` roles; excludes the sender): results show `Full Name • Matric Number` with Request buttons.
- **5-slot cap** (`Pending + Accepted ≤ 5`) with live `Requested Emcees: X / 5` counter, removable chips, and "Max 5 emcees reached" disable state.
- **Initialize Event** creates the event, inserts invitations, and redirects straight into the workspace.

**My Events (`/protocol/events`)**
- Full grid of all events created by the Protocol Lead: type label, language pill, mono date range, stage pill (Idle / Live with pulse / Ended), staffing badge (`Pending Confirmation of Emcee (n)` amber, `Emcee Required for Event` red, `Confirmed (n)` green), per-emcee response chips (Pending / Accepted / Declined), Open Event Workspace link.
- Realtime + 5s polling refresh.

**Event Workspace — Protocol Lead View (`/event/{id}`)**
- **Lifecycle Stage Controls (exclusive):** Go Live (`Idle → Live`, gated on ≥1 accepted emcee) and End Event (`Live → Ended`); emcees see a read-only stepper.
- **Document Upload & AI Script Generation:** attach `.pdf`/`.docx` tagged Running Order / VIP & Salutasi List / Draft Script; **Generate Emcee Script** parses them with `ilmu-v3.1` grounded in seeded protocol references, producing timetable sections with `[CUE: …]` badges and seeding the VIP sheet (unconfirmed VIPs appear as pending-name blocks).
- **Real-Time Emcee Staffing (5-slot cap):** Search & Request panel during Idle — same top-5 search with per-emcee button states (`Request` → `Requested` → locked `Accepted` ✓, `Previously declined` caption for rejected slots), live slot counter, and **Confirmed Emcees** panel (`Name • Matric — Accepted`). Hidden at Live/Ended (backend also rejects requests with 400).
- **VIP & Salutasi Cheat-Sheet Block Container:** precedence-ordered blocks (`#1, #2, …`) showing role, honorific + full name, designation, and confirmation state; pending blocks show `[Pending Name — Click & Prompt Co-Pilot]`. Clicking the card targets the Co-Pilot for **Global Script Sync**: a single prompt (e.g., *"Director Name is Prof. Dr. Ahmad Zaki"*) updates the VIP block **and rewrites every affected script section** at once, with a structured diff summary card (updated block, affected-section list, before/after samples) and **Confirm & Apply All**. Each block also has a `×` removal button (confirmation prompt) that re-ranks precedence and strips the absent VIP's salutations script-wide via AI cleanup.
- **Section editing & reorder:** select any section card; reorder with ↑/↓ (Idle only), delete sections (Idle only), `[CUE: …]` stage directions rendered as blue badges.
- **Immediate commit authority:** Co-Pilot edits (text or 🎤 voice) commit directly in both Idle and Live stages after diff review.
- **Approval queue:** Live Emcee Edit Request cards show the emcee's name, section, and Before/Proposed text with **Approve & Commit** / **Reject** — including batch **global VIP sync** proposals (`Approve` applies the VIP + all sections in one click) and VIP removal proposals. Recent decisions list included.
- **Stage View:** full-screen podium teleprompter mode (emcee-only; see Emcee section).
- **Postmortem & Analytics (Ended):** unlocks a modal with 4 KPI metric cards (Total Edits, Idle Edits, Live Edits, % Script Modified), Chapter 1/2 audit tables (timestamped, role-attributed, before→after), Chapter 3 AI Operational Review in a gold callout, and executive-formatted **.pdf / .docx** export (midnight-navy header, 5-column KPI grid, zebra audit tables, gold callout, Asia/Kuala_Lumpur timestamps). Final script also exportable as `.docx`/`.pdf` from the header at any stage.

### Emcee Pages & Capabilities

**Emcee Dashboard (`/emcee/dashboard`)**
- **Section 1 — Event Requests ("Accept Page"):** pending invitations with Event Name, type, language, conducted date/time range, requesting Protocol Lead's name, and **Accept** / **Reject** buttons. Realtime + 5s polling guarantees invitations appear without refresh; rejecting the last pending request flips the event's staffing to `Emcee Required`.
- **Section 2 — Confirmed Events:** grid of accepted events with stage pills (Idle / Live / Ended) and Open Event Workspace links.

**Event Workspace — Emcee View (`/event/{id}`)**
- **Synchronized Stage Script:** live timetable with cue badges, updated in real time via Supabase Realtime whenever the Protocol Lead commits changes; no stage-transition controls (read-only stepper).
- **VIP & Salutasi Cheat-Sheet:** the same precedence-ordered block container for on-stage reference — confirmed honorifics and names (no unconfirmed-pending clutter on stage).
- **Approval-Gated AI Co-Pilot:** target any section and submit text or 🎤 voice revision prompts; review the Before/Proposed diff. During **Idle**, Confirm & Apply commits directly; during **Live**, submissions route to the Protocol Lead's approval queue ("Awaiting Protocol Lead decision…" with a Recent Decisions outcome list). Global VIP updates and VIP removals from the Emcee side follow the same approval-gated flow.
- **Stage View (exclusive):** one-click full-screen teleprompter mode — hides header/chat, large-font cue cards, dark pinned exit bar with live status so exit is always one click away.
- **Postmortem Report Access (Ended):** script read-only; opens the same Postmortem & Analytics modal and downloads the executive `.pdf`/`.docx` reports.

## Safety & Guardrails

- Secrets are referenced only via environment variables; the frontend receives public-safe keys only (`GET /api/config`). `.env` is gitignored and never committed.
- Raw voice audio is transcribed ephemerally (`ilmu-asr-v4.2`) and discarded — never written to disk or storage.
- Lifecycle guardrails: `Idle → Live → Ended` (no skipping; only the Protocol Lead transitions; `Ended` is read-only for everyone).
- Staffing gate: an event requires ≥1 accepted emcee (`Confirmed`) before going Live; active emcee slots capped at 5.
- Every committed script change is recorded in the immutable `change_logs` ledger (`scope` distinguishes single-section edits vs. `global_vip_sync`), powering the Postmortem analytics.

### Seeded Test Accounts

| Role Access | Full Name | Username | Password | Matric No. | Course |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Protocol Lead** | Encik Amirul Hakim | `amirul_hakim` | `pass123` | A21EC0012 | Software Engineering |
| **Protocol Lead** | Puan Sarah Lim | `sarah_lim` | `pass123` | A21EC0045 | Communication & Media |
| **Emcee** | Farah Nabila | `emcee_farah` | `pass123` | A22EC0108 | Mass Communication |
| **Emcee** | Daniel Tan | `emcee_daniel` | `pass123` | A22EC0119 | Software Engineering |
| **Emcee** | Aisyah Zulkifli | `emcee_aisyah` | `pass123` | A22EC0134 | Public Relations |
| **Both (Emcee & Protocol Lead)** | Muhammad Haziq | `haziq_zain` | `pass123` | A21EC0088 | Data Engineering |
