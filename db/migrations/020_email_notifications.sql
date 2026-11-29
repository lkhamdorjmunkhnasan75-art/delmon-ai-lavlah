BEGIN;
CREATE ROLE lavlah_email_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
CREATE ROLE lavlah_email_enqueue NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
CREATE ROLE lavlah_email_worker NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
-- Managed PostgreSQL 17: temporary migration administrator SET access only.
DO $$ BEGIN
 IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname=current_user) THEN
  IF current_user <> 'postgres' OR current_setting('server_version_num')::int < 160000 THEN RAISE EXCEPTION 'unsupported migration administrator'; END IF;
  EXECUTE 'GRANT lavlah_email_owner TO postgres WITH SET TRUE, INHERIT FALSE';
 END IF;
END $$;
CREATE SCHEMA lavlah_email AUTHORIZATION lavlah_email_owner;
SET LOCAL ROLE lavlah_email_owner;
REVOKE ALL ON SCHEMA lavlah_email FROM PUBLIC;
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
CREATE TABLE lavlah_email.queue (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 event_id uuid NOT NULL UNIQUE,
 status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','sending','accepted','rejected','uncertain')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 claimed_at timestamptz,
 claim_token uuid UNIQUE,
 finished_at timestamptz,
 provider_id uuid UNIQUE,
 reason text CHECK(reason IN ('provider_rejected','provider_uncertain','claim_expired')),
 CHECK ((status='pending' AND claimed_at IS NULL AND claim_token IS NULL AND finished_at IS NULL AND provider_id IS NULL AND reason IS NULL)
 OR (status='sending' AND claimed_at IS NOT NULL AND claim_token IS NOT NULL AND finished_at IS NULL AND provider_id IS NULL AND reason IS NULL)
 OR (status='accepted' AND claimed_at IS NOT NULL AND claim_token IS NULL AND finished_at IS NOT NULL AND provider_id IS NOT NULL AND reason IS NULL)
 OR (status='rejected' AND claimed_at IS NOT NULL AND claim_token IS NULL AND finished_at IS NOT NULL AND provider_id IS NULL AND reason IS NOT NULL AND reason='provider_rejected')
 OR (status='uncertain' AND claimed_at IS NOT NULL AND claim_token IS NULL AND finished_at IS NOT NULL AND provider_id IS NULL AND reason IS NOT NULL AND reason IN ('provider_uncertain','claim_expired')))
);
CREATE INDEX queue_pending_idx ON lavlah_email.queue(created_at,id) WHERE status='pending';
CREATE TABLE lavlah_email.audit (
 seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 job_id uuid NOT NULL REFERENCES lavlah_email.queue(id),
 transition text NOT NULL CHECK(transition IN ('pending','sending','accepted','rejected','uncertain')),
 occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 reason text CHECK(reason IN ('provider_rejected','provider_uncertain','claim_expired'))
);
ALTER TABLE lavlah_email.queue ENABLE ROW LEVEL SECURITY;
ALTER TABLE lavlah_email.queue FORCE ROW LEVEL SECURITY;
ALTER TABLE lavlah_email.audit ENABLE ROW LEVEL SECURITY;
ALTER TABLE lavlah_email.audit FORCE ROW LEVEL SECURITY;
CREATE POLICY queue_owner ON lavlah_email.queue TO lavlah_email_owner USING (true) WITH CHECK (true);
CREATE POLICY audit_owner ON lavlah_email.audit TO lavlah_email_owner USING (true) WITH CHECK (true);
CREATE FUNCTION lavlah_email.audit_immutable() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN RAISE EXCEPTION 'append-only audit' USING ERRCODE='42501'; END $$;
CREATE TRIGGER audit_no_change BEFORE UPDATE OR DELETE OR TRUNCATE ON lavlah_email.audit FOR EACH STATEMENT EXECUTE FUNCTION lavlah_email.audit_immutable();

-- One synthetic staging template and recipient slot, resolved by trusted worker config.
-- No caller-supplied recipient, subject, body or provider identifier at enqueue.
CREATE FUNCTION lavlah_email.enqueue(p_event uuid) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE jid uuid;
BEGIN
 IF current_setting('transaction_isolation') <> 'read committed' THEN RAISE EXCEPTION 'enqueue requires READ COMMITTED' USING ERRCODE='42501'; END IF;
 IF p_event IS NULL THEN RAISE EXCEPTION 'event required' USING ERRCODE='22004'; END IF;
 PERFORM pg_advisory_xact_lock(718239041,1);
 SELECT q.id INTO jid FROM lavlah_email.queue q WHERE q.event_id=p_event;
 IF FOUND THEN RETURN jid; END IF;
 IF (SELECT count(*) FROM lavlah_email.queue WHERE created_at>clock_timestamp()-interval '24 hours')>=10 THEN
  RAISE EXCEPTION 'staging daily quota reached' USING ERRCODE='42501';
 END IF;
 INSERT INTO lavlah_email.queue(event_id) VALUES(p_event) RETURNING id INTO jid;
 INSERT INTO lavlah_email.audit(job_id,transition) VALUES(jid,'pending');
 RETURN jid;
END $$;
CREATE FUNCTION lavlah_email.claim() RETURNS TABLE(job_id uuid,claim_token uuid) LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE jid uuid; tok uuid;
BEGIN
 SELECT q.id INTO jid FROM lavlah_email.queue q WHERE q.status='pending' ORDER BY q.created_at,q.id LIMIT 1 FOR UPDATE SKIP LOCKED;
 IF NOT FOUND THEN RETURN; END IF;
 tok:=gen_random_uuid();
 UPDATE lavlah_email.queue SET status='sending',claimed_at=clock_timestamp(),claim_token=tok WHERE id=jid;
 INSERT INTO lavlah_email.audit(job_id,transition) VALUES(jid,'sending');
 RETURN QUERY SELECT jid,tok;
END $$;
CREATE FUNCTION lavlah_email.finish(p_id uuid,p_token uuid,p_outcome text,p_provider uuid DEFAULT NULL) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE why text;
BEGIN
 IF p_id IS NULL OR p_token IS NULL OR p_outcome IS NULL OR p_outcome NOT IN ('accepted','rejected','uncertain') OR ((p_outcome='accepted') IS DISTINCT FROM (p_provider IS NOT NULL)) THEN
  RAISE EXCEPTION 'invalid result' USING ERRCODE='22023';
 END IF;
 why:=CASE p_outcome WHEN 'rejected' THEN 'provider_rejected' WHEN 'uncertain' THEN 'provider_uncertain' ELSE NULL END;
 UPDATE lavlah_email.queue SET status=p_outcome,claim_token=NULL,finished_at=clock_timestamp(),provider_id=p_provider,reason=why WHERE id=p_id AND status='sending' AND claim_token=p_token;
 IF NOT FOUND THEN RAISE EXCEPTION 'claim invalid or closed' USING ERRCODE='42501'; END IF;
 INSERT INTO lavlah_email.audit(job_id,transition,reason) VALUES(p_id,p_outcome,why);
END $$;
-- Never requeue uncertain sends; reconciliation requires separately reviewed operator procedure.
CREATE FUNCTION lavlah_email.expire_claims() RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE n integer;
BEGIN
 WITH expired AS (UPDATE lavlah_email.queue SET status='uncertain',claim_token=NULL,finished_at=clock_timestamp(),reason='claim_expired' WHERE status='sending' AND claimed_at<clock_timestamp()-interval '2 minutes' RETURNING id)
 INSERT INTO lavlah_email.audit(job_id,transition,reason) SELECT id,'uncertain','claim_expired' FROM expired;
 GET DIAGNOSTICS n=ROW_COUNT;
 RETURN n;
END $$;
REVOKE ALL ON ALL TABLES IN SCHEMA lavlah_email FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA lavlah_email FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA lavlah_email FROM PUBLIC;
GRANT USAGE ON SCHEMA lavlah_email TO lavlah_email_enqueue,lavlah_email_worker;
GRANT EXECUTE ON FUNCTION lavlah_email.enqueue(uuid) TO lavlah_email_enqueue;
GRANT EXECUTE ON FUNCTION lavlah_email.claim(),lavlah_email.finish(uuid,uuid,text,uuid),lavlah_email.expire_claims() TO lavlah_email_worker;
RESET ROLE;
DO $$ BEGIN
 IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname=current_user) THEN
  EXECUTE 'REVOKE lavlah_email_owner FROM postgres GRANTED BY postgres';
  IF pg_has_role('postgres','lavlah_email_owner','USAGE') OR pg_has_role('postgres','lavlah_email_owner','SET') THEN RAISE EXCEPTION 'residual owner access'; END IF;
 END IF;
END $$;
COMMIT;
