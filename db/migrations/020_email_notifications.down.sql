BEGIN;
DO $$ BEGIN
 IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname=current_user) THEN
  IF current_user <> 'postgres' THEN RAISE EXCEPTION 'unsupported rollback administrator'; END IF;
  EXECUTE 'GRANT lavlah_email_owner TO postgres WITH SET TRUE, INHERIT FALSE';
 END IF;
END $$;
SET LOCAL ROLE lavlah_email_owner;
LOCK TABLE lavlah_email.queue,lavlah_email.audit IN ACCESS EXCLUSIVE MODE;
DO $$ BEGIN
 IF EXISTS(SELECT FROM lavlah_email.queue) OR EXISTS(SELECT FROM lavlah_email.audit) THEN RAISE EXCEPTION 'refusing to remove nonempty notification history'; END IF;
END $$;
DROP FUNCTION lavlah_email.enqueue(uuid);
DROP FUNCTION lavlah_email.claim();
DROP FUNCTION lavlah_email.finish(uuid,uuid,text,uuid);
DROP FUNCTION lavlah_email.expire_claims();
DROP TABLE lavlah_email.audit;
DROP FUNCTION lavlah_email.audit_immutable();
DROP TABLE lavlah_email.queue;
DROP SCHEMA lavlah_email;
ALTER DEFAULT PRIVILEGES GRANT EXECUTE ON FUNCTIONS TO PUBLIC;
RESET ROLE;
DO $$ BEGIN
 IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname=current_user) THEN
  EXECUTE 'REVOKE lavlah_email_owner FROM postgres GRANTED BY postgres';
 END IF;
END $$;
DROP ROLE lavlah_email_enqueue,lavlah_email_worker,lavlah_email_owner;
COMMIT;
