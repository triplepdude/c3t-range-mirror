-- Move what is left of j.dooe onto j.doe and retire the empty row.
--
--   sudo docker exec -i c3t-c3t-db-1 psql -U postgres -d c3t -v ON_ERROR_STOP=1 \
--       < ~/ay27-practical-lessons/deploy/host/finish-rename.sql
--
-- The rename already worked everywhere else: the identity ledger, her Unix account and home,
-- her authorized_keys, her workspace, her Gitea login and roster.yml all say j.doe, and
-- she keeps permanent index 18. The database is the one place both names still exist, because
-- cadets.roster_index is UNIQUE and the old row was holding 18 when the new one arrived.
--
-- WHY IT IS WORTH RUNNING TONIGHT rather than tomorrow. Her login evidence from this practice
-- is attached to the old name. Until it moves, `c3t roster` shows j.doe as not seen, and
-- a Section Leader confirming attendance would mark her absent for a night she attended.
--
-- WHAT IT DOES NOT TOUCH. Nothing belonging to anybody else, and no graded work: she has no
-- submissions, no confirmed attendance, no notes and no HTB or THM rows. If that stops being
-- true, do not run this - move those rows deliberately instead, or leave both names and
-- accept the split record.
BEGIN;

-- Hers, and they follow the name.
UPDATE attendance_events SET uid = 'j.doe' WHERE uid = 'j.dooe';
UPDATE section_history   SET uid = 'j.doe' WHERE uid = 'j.dooe';

-- Dead: the account they authenticated no longer exists and its auth_version has moved on,
-- so nothing would accept them anyway.
DELETE FROM api_tokens WHERE uid = 'j.dooe';
DELETE FROM web_tokens WHERE uid = 'j.dooe';

-- Refuses to run if anything graded is still attached, rather than deleting it quietly.
DO $$
DECLARE remaining integer;
BEGIN
    SELECT (SELECT count(*) FROM submissions  WHERE uid = 'j.dooe' OR reviewed_by  = 'j.dooe')
         + (SELECT count(*) FROM attendance   WHERE uid = 'j.dooe' OR confirmed_by = 'j.dooe')
         + (SELECT count(*) FROM notes        WHERE uid = 'j.dooe' OR reviewed_by  = 'j.dooe')
         + (SELECT count(*) FROM attestations WHERE uid = 'j.dooe')
         + (SELECT count(*) FROM htb_progress WHERE uid = 'j.dooe' OR confirmed_by = 'j.dooe')
         + (SELECT count(*) FROM thm_progress WHERE uid = 'j.dooe' OR set_by       = 'j.dooe')
         + (SELECT count(*) FROM instances    WHERE uid = 'j.dooe')
    INTO remaining;
    IF remaining > 0 THEN
        RAISE EXCEPTION 'j.dooe still has % graded row(s); move them deliberately', remaining;
    END IF;
END $$;

DELETE FROM cadets WHERE uid = 'j.dooe';

COMMIT;

\echo 'Leila under one name:'
SELECT uid, full_name, section, roster_index, active FROM cadets WHERE uid LIKE 'l.gar%';
SELECT 'attendance_events' AS table, count(*) FROM attendance_events WHERE uid = 'j.doe'
UNION ALL
SELECT 'section_history', count(*) FROM section_history WHERE uid = 'j.doe';
