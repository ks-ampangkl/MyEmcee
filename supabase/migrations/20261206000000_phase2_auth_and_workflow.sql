-- Phase 2: multi-role auth, event staffing workflow, and the Idle stage rename.
-- Incremental: never drops Phase 1 tables.

-- 1. Users Table (Emcee & HOD Protocol portals + seeded test accounts)
CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    username TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL, -- Stored for hackathon testing; replace with Supabase Auth hash post-MVP
    full_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('hod', 'emcee')),
    auth_provider TEXT NOT NULL DEFAULT 'credentials' CHECK (auth_provider IN ('credentials', 'google', 'apple')),
    created_at TIMESTAMPTZ DEFAULT now()
);

-- 2. Extend existing `events` table for scheduling, creator ownership, staffing state
ALTER TABLE events
    ADD COLUMN IF NOT EXISTS created_by UUID REFERENCES users(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS start_datetime TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS end_datetime TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS staffing_status TEXT NOT NULL DEFAULT 'Pending Confirmation'
        CHECK (staffing_status IN ('Pending Confirmation', 'Confirmed', 'Emcee Required'));

-- Drop the Phase 1 status constraint FIRST, then migrate rows to 'Idle'
-- (updating to 'Idle' would violate the old check if it were still in place).
DO $$
DECLARE
    r RECORD;
BEGIN
    FOR r IN (
        SELECT conname FROM pg_constraint
        WHERE conrelid = 'events'::regclass AND contype = 'c'
        AND pg_get_constraintdef(oid) LIKE '%status%'
        AND pg_get_constraintdef(oid) NOT LIKE '%staffing_status%'
    ) LOOP
        EXECUTE 'ALTER TABLE events DROP CONSTRAINT ' || quote_ident(r.conname);
    END LOOP;
END $$;

-- Migrate any Phase 1 'Preparation' rows to 'Idle'
UPDATE events SET status = 'Idle' WHERE status = 'Preparation';

ALTER TABLE events
    ALTER COLUMN status SET DEFAULT 'Idle',
    ADD CONSTRAINT events_status_check CHECK (status IN ('Idle', 'Live', 'Ended'));

-- 3. Event-Emcee Staffing Requests (Many-to-Many Invitation & Approval Table)
CREATE TABLE IF NOT EXISTS event_emcees (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    emcee_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending', 'Accepted', 'Rejected')),
    requested_at TIMESTAMPTZ DEFAULT now(),
    responded_at TIMESTAMPTZ,
    UNIQUE(event_id, emcee_id)
);

-- 4. Live Edit Proposals Queue (Emcee -> HOD Approval during `Live` stage)
CREATE TABLE IF NOT EXISTS edit_proposals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    section_id UUID NOT NULL REFERENCES script_sections(id) ON DELETE CASCADE,
    section_title TEXT NOT NULL,
    proposed_by UUID REFERENCES users(id) ON DELETE SET NULL,
    proposed_by_name TEXT NOT NULL,
    input_modality TEXT NOT NULL CHECK (input_modality IN ('text', 'voice')),
    instruction_summary TEXT NOT NULL,
    before_text TEXT NOT NULL,
    proposed_text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending', 'Approved', 'Rejected')),
    created_at TIMESTAMPTZ DEFAULT now()
);

-- 5. Update `change_logs` lifecycle_state constraint to accept 'Idle' and 'Live'
DO $$
DECLARE
    r RECORD;
BEGIN
    FOR r IN (
        SELECT conname FROM pg_constraint
        WHERE conrelid = 'change_logs'::regclass AND contype = 'c'
        AND pg_get_constraintdef(oid) LIKE '%lifecycle_state%'
    ) LOOP
        EXECUTE 'ALTER TABLE change_logs DROP CONSTRAINT ' || quote_ident(r.conname);
    END LOOP;
END $$;

UPDATE change_logs SET lifecycle_state = 'Idle' WHERE lifecycle_state = 'Preparation';

ALTER TABLE change_logs
    ADD CONSTRAINT change_logs_lifecycle_state_check CHECK (lifecycle_state IN ('Idle', 'Live'));

-- 6. Enable Realtime on new tables for live request & approval sync
ALTER PUBLICATION supabase_realtime ADD TABLE event_emcees, edit_proposals;

-- 7. Role grants (match Phase 1 grant migration policy)
GRANT ALL ON users, event_emcees, edit_proposals TO service_role;
GRANT SELECT ON users, event_emcees, edit_proposals TO anon;

-- 8. Seed Test Accounts (2 HODs of Protocol + 3 Emcees)
INSERT INTO users (username, password, full_name, role) VALUES
    ('hod_amirul', 'pass123', 'Encik Amirul Hakim (HOD Protocol)', 'hod'),
    ('hod_sarah', 'pass123', 'Puan Sarah Lim (Protocol Lead)', 'hod'),
    ('emcee_farah', 'pass123', 'Farah Nabila', 'emcee'),
    ('emcee_daniel', 'pass123', 'Daniel Tan', 'emcee'),
    ('emcee_aisyah', 'pass123', 'Aisyah Zulkifli', 'emcee')
ON CONFLICT (username) DO NOTHING;
