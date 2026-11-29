BEGIN;
-- For the managed administrator only, temporary test memberships disappear on rollback.
DO $$ BEGIN
 IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname=current_user) THEN
  EXECUTE 'GRANT lavlah_email_enqueue,lavlah_email_worker TO postgres WITH SET TRUE, INHERIT FALSE';
  EXECUTE 'GRANT lavlah_email_owner TO postgres WITH SET TRUE, INHERIT FALSE';
 END IF;
END $$;
SET LOCAL ROLE lavlah_email_enqueue;
DO $$ DECLARE a uuid; b uuid; BEGIN
 a:=lavlah_email.enqueue('00000000-0000-0000-0000-000000000201');
 b:=lavlah_email.enqueue('00000000-0000-0000-0000-000000000201');
 IF a IS DISTINCT FROM b THEN RAISE EXCEPTION 'dedup failed'; END IF;
 BEGIN PERFORM lavlah_email.claim(); RAISE EXCEPTION 'producer claim allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
 BEGIN DELETE FROM lavlah_email.queue; RAISE EXCEPTION 'direct delete allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
RESET ROLE;
SET LOCAL ROLE lavlah_email_worker;
DO $$ DECLARE j uuid; t uuid; BEGIN
 SELECT job_id,claim_token INTO STRICT j,t FROM lavlah_email.claim();
 IF EXISTS(SELECT FROM lavlah_email.claim()) THEN RAISE EXCEPTION 'duplicate claim'; END IF;
 BEGIN PERFORM lavlah_email.finish(j,gen_random_uuid(),'accepted',gen_random_uuid()); RAISE EXCEPTION 'wrong token accepted'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
 PERFORM lavlah_email.finish(j,t,'uncertain');
 BEGIN PERFORM lavlah_email.finish(j,t,'accepted',gen_random_uuid()); RAISE EXCEPTION 'replay accepted'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
 IF EXISTS(SELECT FROM lavlah_email.claim()) THEN RAISE EXCEPTION 'uncertain requeued'; END IF;
 BEGIN PERFORM lavlah_email.enqueue(gen_random_uuid()); RAISE EXCEPTION 'worker enqueue allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
 BEGIN UPDATE lavlah_email.audit SET reason=NULL; RAISE EXCEPTION 'audit write allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
RESET ROLE;
SET LOCAL ROLE lavlah_email_owner;
DO $$ BEGIN
 IF (SELECT count(*) FROM lavlah_email.queue)<>1 OR (SELECT count(*) FROM lavlah_email.audit)<>3 THEN RAISE EXCEPTION 'unexpected audit or queue count'; END IF;
 IF (SELECT status FROM lavlah_email.queue)<>'uncertain' THEN RAISE EXCEPTION 'wrong status'; END IF;
 BEGIN DELETE FROM lavlah_email.audit; RAISE EXCEPTION 'audit mutation allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
RESET ROLE;
DO $$ BEGIN
 IF EXISTS(SELECT FROM pg_roles WHERE rolname IN ('anon','authenticated','service_role','lavlah_ingestion','lavlah_ingestion_reviewer') AND (has_schema_privilege(oid,'lavlah_email','USAGE') OR has_function_privilege(oid,'lavlah_email.claim()','EXECUTE'))) THEN RAISE EXCEPTION 'untrusted role access'; END IF;
 IF EXISTS(SELECT FROM pg_roles WHERE rolname IN ('lavlah_email_owner','lavlah_email_enqueue','lavlah_email_worker') AND (rolcanlogin OR rolsuper OR rolbypassrls)) THEN RAISE EXCEPTION 'unsafe role'; END IF;
END $$;
SET LOCAL ROLE lavlah_email_enqueue;
DO $$ BEGIN
 FOR i IN 1..9 LOOP PERFORM lavlah_email.enqueue(gen_random_uuid()); END LOOP;
 BEGIN PERFORM lavlah_email.enqueue(gen_random_uuid()); RAISE EXCEPTION 'quota bypassed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
 PERFORM lavlah_email.enqueue('00000000-0000-0000-0000-000000000201');
END $$;
RESET ROLE;
SET LOCAL ROLE lavlah_email_worker;
DO $$ DECLARE j uuid; t uuid; BEGIN
 SELECT job_id,claim_token INTO STRICT j,t FROM lavlah_email.claim();
 PERFORM lavlah_email.finish(j,t,'accepted','00000000-0000-0000-0000-000000000202');
 SELECT job_id,claim_token INTO STRICT j,t FROM lavlah_email.claim();
 PERFORM lavlah_email.finish(j,t,'rejected');
 SELECT job_id,claim_token INTO STRICT j,t FROM lavlah_email.claim();
END $$;
RESET ROLE;
SET LOCAL ROLE lavlah_email_owner;
UPDATE lavlah_email.queue SET claimed_at=clock_timestamp()-interval '3 minutes' WHERE status='sending';
RESET ROLE;
SET LOCAL ROLE lavlah_email_worker;
DO $$ BEGIN
 IF lavlah_email.expire_claims()<>1 OR lavlah_email.expire_claims()<>0 THEN RAISE EXCEPTION 'expire failed'; END IF;
END $$;
RESET ROLE;
SET LOCAL ROLE lavlah_email_owner;
DO $$ BEGIN
 IF (SELECT count(*) FROM lavlah_email.queue WHERE status='accepted')<>1 OR (SELECT count(*) FROM lavlah_email.queue WHERE status='rejected')<>1 OR (SELECT count(*) FROM lavlah_email.queue WHERE status='uncertain')<>2 OR (SELECT count(*) FROM lavlah_email.audit)<>18 THEN RAISE EXCEPTION 'terminal audit mismatch'; END IF;
END $$;
RESET ROLE;
SELECT 'email_v1_queue_acl_and_audit_pass' AS result;
ROLLBACK;
