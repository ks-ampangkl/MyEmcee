-- Live-mode approval workflow: edits proposed by the Emcee during a Live event
-- are queued for Protocol Team approval before they reach script_sections.

CREATE TABLE pending_edits (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id UUID NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    section_id UUID NOT NULL,
    section_title TEXT NOT NULL,
    proposed_text TEXT NOT NULL,
    before_text TEXT NOT NULL,
    instruction_summary TEXT NOT NULL,
    input_modality TEXT NOT NULL CHECK (input_modality IN ('text', 'voice')),
    proposed_by TEXT NOT NULL CHECK (proposed_by IN ('protocol', 'emcee')),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at TIMESTAMPTZ DEFAULT now(),
    decided_at TIMESTAMPTZ
);

-- Protocol Team approves/rejects through the same Realtime channel.
ALTER PUBLICATION supabase_realtime ADD TABLE pending_edits;

GRANT ALL ON pending_edits TO service_role;
GRANT SELECT ON pending_edits TO anon;
