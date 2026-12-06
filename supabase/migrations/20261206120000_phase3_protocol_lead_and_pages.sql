-- Phase 3: Protocol Lead rename, academic profiles, dual-role support.

-- 1. Extend `users` table with academic profile fields
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS matric_num TEXT,
    ADD COLUMN IF NOT EXISTS course TEXT,
    ADD COLUMN IF NOT EXISTS email TEXT;

-- 2. Drop existing role check constraint on `users`
DO $$
DECLARE
    r RECORD;
BEGIN
    FOR r IN (
        SELECT conname FROM pg_constraint
        WHERE conrelid = 'users'::regclass AND contype = 'c'
        AND pg_get_constraintdef(oid) LIKE '%role%'
    ) LOOP
        EXECUTE 'ALTER TABLE users DROP CONSTRAINT ' || quote_ident(r.conname);
    END LOOP;
END $$;

-- 3. Migrate legacy 'hod' role values to 'protocol_lead'
UPDATE users SET role = 'protocol_lead' WHERE role = 'hod';

-- 4. Enforce updated role values
ALTER TABLE users
    ADD CONSTRAINT users_role_check CHECK (role IN ('emcee', 'protocol_lead', 'both'));

-- 5. Update seeded accounts with profiles & clean usernames
UPDATE users SET
    username = 'amirul_hakim',
    full_name = 'Encik Amirul Hakim',
    matric_num = 'A21EC0012',
    course = 'Bachelor of Computer Science (Software Engineering)',
    email = 'amirul.hakim@myemcee.edu.my'
WHERE username = 'hod_amirul';

UPDATE users SET
    username = 'sarah_lim',
    full_name = 'Puan Sarah Lim',
    matric_num = 'A21EC0045',
    course = 'Bachelor of Communication & Media',
    email = 'sarah.lim@myemcee.edu.my'
WHERE username = 'hod_sarah';

UPDATE users SET
    matric_num = 'A22EC0108',
    course = 'Bachelor of Mass Communication',
    email = 'farah.nabila@myemcee.edu.my'
WHERE username = 'emcee_farah';

UPDATE users SET
    matric_num = 'A22EC0119',
    course = 'Bachelor of Software Engineering',
    email = 'daniel.tan@myemcee.edu.my'
WHERE username = 'emcee_daniel';

UPDATE users SET
    matric_num = 'A22EC0134',
    course = 'Bachelor of Public Relations',
    email = 'aisyah.zulkifli@myemcee.edu.my'
WHERE username = 'emcee_aisyah';

-- 6. Seed a dual-role ('both') test account
INSERT INTO users (username, password, full_name, matric_num, course, email, role)
VALUES (
    'haziq_zain',
    'pass123',
    'Muhammad Haziq',
    'A21EC0088',
    'Bachelor of Data Engineering',
    'haziq.zain@myemcee.edu.my',
    'both'
)
ON CONFLICT (username) DO NOTHING;

-- 7. Email uniqueness when provided
CREATE UNIQUE INDEX IF NOT EXISTS users_email_unique_idx ON users (email) WHERE email IS NOT NULL;
