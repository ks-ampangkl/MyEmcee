-- Phase 4: dynamic VIP & Salutasi blocks + global VIP propagation audit.

-- 1. Ordered VIP & Salutasi blocks per event
CREATE TABLE IF NOT EXISTS event_vips (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    precedence_order INTEGER NOT NULL DEFAULT 1,
    role_label TEXT NOT NULL,              -- e.g., "Guest of Honor", "Director", "Dean"
    honorific TEXT DEFAULT '',             -- e.g., "Yang Berbahagia Dato' Sri", "Prof. Dr."
    full_name TEXT NOT NULL DEFAULT 'TBD', -- e.g., "Ahmad Zaki bin Hassan" or "TBD"
    designation TEXT DEFAULT '',           -- e.g., "Pengarah Jabatan Kejuruteraan"
    is_confirmed BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS event_vips_event_order_idx
    ON event_vips (event_id, precedence_order ASC);

-- 2. Tag global VIP propagation audits in change_logs
ALTER TABLE change_logs
    ADD COLUMN IF NOT EXISTS scope TEXT NOT NULL DEFAULT 'single_section';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'change_logs_scope_check'
    ) THEN
        ALTER TABLE change_logs
            ADD CONSTRAINT change_logs_scope_check
            CHECK (scope IN ('single_section', 'global_vip_sync'));
    END IF;
END $$;

-- 3. Realtime for live Protocol Lead <-> Emcee sync
ALTER PUBLICATION supabase_realtime ADD TABLE event_vips;

-- 4. Grants (match existing policy)
GRANT ALL ON event_vips TO service_role;
GRANT SELECT ON event_vips TO anon;
