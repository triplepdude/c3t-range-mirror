-- Applied once by PostgreSQL initialization; subsequent runs are safe.
CREATE TABLE IF NOT EXISTS cadets (
 uid text PRIMARY KEY, full_name text NOT NULL, section text NOT NULL CHECK(section IN ('black','gold','grey','red')),
 roles text[] NOT NULL DEFAULT '{}', active boolean NOT NULL DEFAULT true,
 -- CURRENT_DATE is the database server's date, i.e. UTC; the platform's dates are local
 -- practice dates. api.sync_roster always writes joined explicitly for that reason, and
 -- this default is only a backstop for a row inserted by hand.
 joined date NOT NULL DEFAULT CURRENT_DATE, roster_index integer UNIQUE,
 unix_uid integer NOT NULL, unix_gid integer NOT NULL, auth_version integer NOT NULL DEFAULT 1,
 key_digest text NOT NULL DEFAULT '', CHECK(roster_index BETWEEN 1 AND 46)
);
CREATE TABLE IF NOT EXISTS section_history (
 id bigserial PRIMARY KEY, uid text NOT NULL REFERENCES cadets(uid), section text NOT NULL,
 effective timestamptz NOT NULL DEFAULT now(), reason text NOT NULL
);
CREATE TABLE IF NOT EXISTS practices (
 id text PRIMARY KEY, date date NOT NULL, lesson text NOT NULL, lead text,
 kind text NOT NULL, window_start timestamptz NOT NULL, window_end timestamptz NOT NULL,
 definition jsonb, deployed_at timestamptz, CHECK(window_end>window_start)
);
CREATE TABLE IF NOT EXISTS attendance_events (
 id bigserial PRIMARY KEY, practice_id text NOT NULL REFERENCES practices(id), uid text NOT NULL REFERENCES cadets(uid),
 seen_at timestamptz NOT NULL DEFAULT now(), source_ip inet, key_fp text, session_id text
);
CREATE INDEX IF NOT EXISTS attendance_events_lookup ON attendance_events(practice_id,uid);
CREATE TABLE IF NOT EXISTS attendance (
 practice_id text REFERENCES practices(id), uid text REFERENCES cadets(uid), section text NOT NULL,
 status text NOT NULL CHECK(status IN ('present','late','absent','excused')), reason text,
 confirmed_by text NOT NULL REFERENCES cadets(uid), confirmed_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(practice_id,uid), CHECK(status <> 'excused' OR coalesce(length(trim(reason)),0)>0)
);
-- True when roster confirm wrote this row from login evidence rather than from a decision
-- somebody made. Without it the command cannot tell its own default apart from a Section
-- Leader's judgement, and a cadet marked absent before they logged in stays absent for the
-- season. Separate statement so an existing database picks it up on a schema re-run.
ALTER TABLE attendance ADD COLUMN IF NOT EXISTS evidence_default boolean NOT NULL DEFAULT false;
-- 'late' arrived after the first databases were built, and a CHECK is fixed at CREATE TABLE
-- time, so an existing one still refuses it however the line above now reads. Dropped and
-- rewritten by name, which is idempotent: the second run finds no constraint to drop and
-- adds back the same one.
ALTER TABLE attendance DROP CONSTRAINT IF EXISTS attendance_status_check;
ALTER TABLE attendance ADD CONSTRAINT attendance_status_check
  CHECK(status IN ('present','late','absent','excused'));
-- A section training plan written at the shell rather than in git.
--
-- A Section Leader lives in a workspace container, and a workspace cannot reach Gitea:
-- the firewall drops every private destination from a cadet network, and 172.31.1.2 is one.
-- So `c3t plan` writes the plan here and the host opens the pull request, because the host
-- is where the Gitea credential already lives and the API is the last place it should be.
-- The XO still merges, so the gate is exactly the gate it was.
--
-- One row per date and section: writing the plan again replaces it and puts it back to
-- pending, and the publisher pushes to the same branch, so the open pull request updates
-- rather than a second one appearing beside it.
CREATE TABLE IF NOT EXISTS section_plans (
 practice_date date NOT NULL, section text NOT NULL CHECK(section IN ('black','gold','grey','red')),
 uid text NOT NULL REFERENCES cadets(uid), body text NOT NULL,
 state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','submitted','failed')),
 pull_number integer, pull_url text, detail text,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(practice_date, section)
);
CREATE INDEX IF NOT EXISTS section_plans_pending ON section_plans(state) WHERE state='pending';
CREATE TABLE IF NOT EXISTS tasks (
 practice_id text REFERENCES practices(id), task_id integer NOT NULL, tier text NOT NULL,
 text text NOT NULL, verify text NOT NULL CHECK(verify IN ('flag','answer','script','artifact','manual')),
 points integer NOT NULL DEFAULT 10 CHECK(points >= 0), definition jsonb NOT NULL,
 PRIMARY KEY(practice_id,task_id)
);
-- 'answer' arrived after the first databases were built, and a CHECK is fixed at CREATE
-- TABLE time, so an existing one still refuses it however the line above now reads.
ALTER TABLE tasks DROP CONSTRAINT IF EXISTS tasks_verify_check;
ALTER TABLE tasks ADD CONSTRAINT tasks_verify_check
  CHECK(verify IN ('flag','answer','script','artifact','manual'));

-- A box a Section Leader wanted and the catalogue did not have.
--
-- The catalogue is deliberately a short list somebody reviewed, which means a Section
-- Leader will regularly want something that is not on it. Without somewhere to say so the
-- only options are to write a drill that does not fit the box, or to give up quietly, and
-- neither of those reaches anybody who could fix it. This does: an open request is printed
-- in the CIC's login banner until it is closed.
CREATE TABLE IF NOT EXISTS target_requests (
 id bigserial PRIMARY KEY,
 uid text NOT NULL REFERENCES cadets(uid),
 section text NOT NULL CHECK(section IN ('black','gold','grey','red')),
 practice_date date, summary text NOT NULL, detail text,
 state text NOT NULL DEFAULT 'open' CHECK(state IN ('open','building','done','declined')),
 -- Free text, not a reference to cadets. Whoever closes a request is running c3tctl as
 -- root on the host, and that account is often the platform owner's own, which is
 -- deliberately not on the roster. A foreign key here refused the first real close.
 note text, decided_by text,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS target_requests_open ON target_requests(state) WHERE state IN ('open','building');
CREATE TABLE IF NOT EXISTS submissions (
 id bigserial PRIMARY KEY, practice_id text NOT NULL, task_id integer NOT NULL,
 uid text NOT NULL REFERENCES cadets(uid), submitted_at timestamptz NOT NULL DEFAULT now(),
 accepted boolean NOT NULL, evidence text NOT NULL DEFAULT '', verifier_error boolean NOT NULL DEFAULT false,
 artifact_hash text, reviewed_by text REFERENCES cadets(uid), score integer,
 FOREIGN KEY(practice_id,task_id) REFERENCES tasks(practice_id,task_id)
);
-- score is the points a Section Leader awarded by hand, and NULL means they did not say -
-- a task that passed is worth its full points and one that did not is worth none, which is
-- how every mark before this one was recorded. Stated as an ALTER as well as a column so a
-- range that was built before scoring existed gains it: db-init.sh only runs on an empty
-- database, so a CREATE TABLE line alone would never reach one that already has rows.
ALTER TABLE submissions ADD COLUMN IF NOT EXISTS score integer;
CREATE INDEX IF NOT EXISTS submissions_lookup ON submissions(practice_id,uid,task_id);
CREATE TABLE IF NOT EXISTS instances (
 id bigserial PRIMARY KEY, practice_id text REFERENCES practices(id), uid text REFERENCES cadets(uid),
 profile text NOT NULL, target_ip inet, runner_id text, started_at timestamptz NOT NULL DEFAULT now(),
 expires_at timestamptz NOT NULL, destroyed_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS instances_live ON instances(practice_id,uid) WHERE destroyed_at IS NULL;
CREATE TABLE IF NOT EXISTS notes (
 practice_id text REFERENCES practices(id), uid text REFERENCES cadets(uid), body text NOT NULL,
 submitted_at timestamptz NOT NULL DEFAULT now(), reviewed_by text REFERENCES cadets(uid), PRIMARY KEY(practice_id,uid)
);
CREATE TABLE IF NOT EXISTS attestations (
 practice_id text REFERENCES practices(id), uid text REFERENCES cadets(uid),
 attested_at timestamptz NOT NULL DEFAULT now(), statement text NOT NULL, PRIMARY KEY(practice_id,uid)
);
CREATE TABLE IF NOT EXISTS api_tokens (
 digest text PRIMARY KEY, uid text REFERENCES cadets(uid), auth_version integer NOT NULL,
 expires_at timestamptz NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS web_tokens (
 digest text PRIMARY KEY, uid text REFERENCES cadets(uid), auth_version integer NOT NULL,
 expires_at timestamptz NOT NULL, used_at timestamptz
);
CREATE TABLE IF NOT EXISTS htb_windows (id text PRIMARY KEY, opens date NOT NULL, closes date NOT NULL CHECK(closes>=opens));
CREATE TABLE IF NOT EXISTS htb_assignments (
 window_id text REFERENCES htb_windows(id), section text NOT NULL, machine text NOT NULL,
 category text, difficulty text, ai_allowed boolean NOT NULL, PRIMARY KEY(window_id,section)
);
CREATE TABLE IF NOT EXISTS thm_targets (
 window_id text REFERENCES htb_windows(id), section text NOT NULL, path text NOT NULL,
 percent integer NOT NULL CHECK(percent BETWEEN 0 AND 100), PRIMARY KEY(window_id,section)
);
-- A section with no TryHackMe licences to hand out.
--
-- Deliberately not hung off htb_windows like thm_targets is. A licence shortage is a fact
-- about the semester, not about a fortnight, and a per-window row would have to be set again
-- for every window anybody adds later - which means the first one somebody forgets quietly
-- puts the section back on the stalled list.
--
-- The reason is NOT NULL because this is the kind of row that outlives the person who set
-- it, and "why is black exempt?" in November needs an answer that is not archaeology.
CREATE TABLE IF NOT EXISTS thm_exemptions (
 section text PRIMARY KEY, reason text NOT NULL,
 set_by text REFERENCES cadets(uid), set_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS htb_progress (
 window_id text REFERENCES htb_windows(id), uid text REFERENCES cadets(uid),
 state text NOT NULL CHECK(state IN ('not_started','in_progress','user','complete')),
 user_at timestamptz, root_at timestamptz, writeup text, evidence_path text,
 confirmed_by text REFERENCES cadets(uid), confirmed_at timestamptz, updated_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(window_id,uid), CHECK(state <> 'complete' OR coalesce(length(trim(writeup)),0) > 0)
);
CREATE TABLE IF NOT EXISTS thm_progress (
 id bigserial PRIMARY KEY, uid text REFERENCES cadets(uid), path text NOT NULL,
 percent integer NOT NULL CHECK(percent BETWEEN 0 AND 100), reported_at timestamptz NOT NULL DEFAULT now(),
 source text NOT NULL CHECK(source IN ('self','section_leader','admin')), set_by text REFERENCES cadets(uid), note text
);
CREATE TABLE IF NOT EXISTS audit_log (
 id bigserial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(), actor text NOT NULL, action text NOT NULL, data jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS health_state (
 name text PRIMARY KEY, data jsonb NOT NULL, checked_at timestamptz NOT NULL DEFAULT now()
);
