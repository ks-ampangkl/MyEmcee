-- Phase 1 initial schema: events, documents, reference scripts, sections,
-- baseline snapshots and immutable audit ledger.

-- 1. Events (Isolated Project Workspaces)
CREATE TABLE events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL,
    event_type TEXT NOT NULL, -- 'Formal Government', 'Corporate', 'Awards', or custom text
    language TEXT NOT NULL CHECK (language IN ('BM', 'EN')),
    status TEXT NOT NULL DEFAULT 'Preparation' CHECK (status IN ('Preparation', 'Live', 'Ended')),
    vip_summary JSONB DEFAULT '[]'::jsonb, -- Extracted VIP names, titles, and seating order
    postmortem_summary TEXT, -- Generated when status transitions to 'Ended'
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- 2. Uploaded Event Source Documents
CREATE TABLE event_documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID REFERENCES events(id) ON DELETE CASCADE,
    file_name TEXT NOT NULL,
    doc_role TEXT NOT NULL CHECK (doc_role IN ('Running Order', 'VIP / Salutasi List', 'Draft Script')),
    extracted_text TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- 3. Reference Scripts (Manually seeded in Supabase for RAG grounding)
CREATE TABLE reference_scripts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL,
    language TEXT NOT NULL CHECK (language IN ('BM', 'EN')),
    event_type TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- 4. Atomic Script Sections (Timetable Rows)
CREATE TABLE script_sections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID REFERENCES events(id) ON DELETE CASCADE,
    order_index INTEGER NOT NULL,
    scheduled_time TEXT NOT NULL,
    title TEXT NOT NULL,
    script_body TEXT NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- 5. Immutable Baseline Snapshot (Cloned automatically when status -> 'Live')
CREATE TABLE section_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID REFERENCES events(id) ON DELETE CASCADE,
    section_id UUID,
    order_index INTEGER NOT NULL,
    scheduled_time TEXT NOT NULL,
    title TEXT NOT NULL,
    script_body TEXT NOT NULL,
    captured_at TIMESTAMPTZ DEFAULT now()
);

-- 6. Immutable Audit Ledger (Tracks edits across Preparation & Live states)
CREATE TABLE change_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID REFERENCES events(id) ON DELETE CASCADE,
    section_id UUID REFERENCES script_sections(id) ON DELETE SET NULL,
    section_title TEXT NOT NULL,
    lifecycle_state TEXT NOT NULL CHECK (lifecycle_state IN ('Preparation', 'Live')),
    initiator_role TEXT NOT NULL CHECK (initiator_role IN ('protocol', 'emcee')),
    input_modality TEXT NOT NULL CHECK (input_modality IN ('text', 'voice')),
    instruction_summary TEXT NOT NULL,
    before_text TEXT NOT NULL,
    after_text TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- Enable Realtime replication for live stage synchronization
ALTER PUBLICATION supabase_realtime ADD TABLE events, script_sections;
