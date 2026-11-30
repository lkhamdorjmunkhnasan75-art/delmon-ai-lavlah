"""Staging-only, single-attempt notification worker; no import-time side effects."""
import argparse
import http.client
import json
import os
import re
import ssl
import uuid

HOST = "db.ggaddhffmgwpgsskfksx.supabase.co"
LOGIN = "lavlah_email_staging_worker"
SENDER = "Delmon Lavlah <noreply@mail.delmon.mn>"
SUBJECT = "Delmon Lavlah — Email Test"
BODY = "Delmon Lavlah Staging email integration test."
UNCERTAIN = ("uncertain", None)

class ResendTransport:
    def __init__(self, api_key, recipient, connection_factory=None):
        if not api_key or not re.fullmatch(r"[A-Za-z0-9_-]{16,256}", api_key):
            raise ValueError("invalid provider configuration")
        if not recipient or not re.fullmatch(r"[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+", recipient) or len(recipient)>254:
            raise ValueError("invalid staging recipient")
        self._key, self._recipient = api_key, recipient
        self._connect = connection_factory or http.client.HTTPSConnection

    def send(self, job_id):
        # No automatic retry or redirect; fixed provider host and fixed message.
        job_id = str(uuid.UUID(str(job_id)))
        conn = None
        try:
            ctx = ssl.create_default_context()
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            conn = self._connect("api.resend.com", 443, timeout=10, context=ctx)
            payload = json.dumps({"from": SENDER, "to": [self._recipient], "subject": SUBJECT, "text": BODY})
            conn.request("POST", "/emails", body=payload.encode("utf-8"), headers={
                "Authorization": "Bearer " + self._key,
                "Content-Type": "application/json",
                "Idempotency-Key": "lavlah-email-v1-" + job_id,
            })
            response = conn.getresponse()
            if response.status in (400, 401, 403, 404, 422):
                return ("rejected", None)
            if not 200 <= response.status < 300:
                return UNCERTAIN
            raw = response.read(4097)
            if len(raw)>4096:
                return UNCERTAIN
            data = json.loads(raw)
            provider = uuid.UUID(data["id"])
            return ("accepted", provider)
        except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError):
            return UNCERTAIN
        finally:
            if conn is not None:
                try:
                    conn.close()
                except OSError:
                    pass

def run_once(connect, transport, approved_job=None):
    """Commit the claim before external I/O; unknown outcome is terminal."""
    with connect() as db:
        db.execute("SELECT lavlah_email.expire_claims()")
        job = db.execute("SELECT job_id,claim_token FROM lavlah_email.claim()").fetchone()
        # Mismatch aborts the transaction before any claim can be committed.
        if approved_job is not None and job is not None and job[0] != approved_job:
            raise ValueError("head job is not explicitly approved")
    if job is None:
        return "empty"
    job_id, token = job
    try:
        outcome, provider_id = transport.send(job_id)
        if outcome not in ("accepted", "rejected", "uncertain") or ((outcome=="accepted") != (isinstance(provider_id,uuid.UUID))) or (outcome!="accepted" and provider_id is not None):
            outcome, provider_id = UNCERTAIN
    except Exception:
        outcome, provider_id = UNCERTAIN
    # Failure to persist leaves sending for expiry/reconciliation; never resend.
    with connect() as db:
        db.execute("SELECT lavlah_email.finish(%s,%s,%s,%s)", (job_id,token,outcome,provider_id))
    return outcome

# Verify actual role and effective permissions, not merely configured credentials.
# The worker must not have direct access to queue/audit or the main schema.
def verify_staging_connection(db):
    identity = db.execute(
        "SELECT session_user,current_user,current_database(),"
        "current_setting('server_version_num')::int/10000"
    ).fetchone()
    if identity != (LOGIN, LOGIN, "postgres", 17):
        raise ValueError("incorrect database identity")
    role = db.execute(
        "SELECT rolcanlogin AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR "
        "rolreplication OR rolbypassrls) AND rolconnlimit=1 "
        "FROM pg_roles WHERE rolname=current_user"
    ).fetchone()
    if role != (True,):
        raise ValueError("unsafe login attributes")
    permissions = db.execute(
        "SELECT pg_has_role(current_user,'lavlah_email_worker','USAGE'),"
        "pg_has_role(current_user,'lavlah_email_worker','SET'),"
        "pg_has_role(current_user,'lavlah_email_owner','MEMBER'),"
        "pg_has_role(current_user,'lavlah_email_enqueue','MEMBER'),"
        "has_schema_privilege(current_user,'lavlah','USAGE'),"
        "has_schema_privilege(current_user,'lavlah_email','CREATE'),"
        "has_table_privilege(current_user,'lavlah_email.queue','SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'),"
        "has_table_privilege(current_user,'lavlah_email.audit','SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'),"
        "has_function_privilege(current_user,'lavlah_email.enqueue(uuid)','EXECUTE'),"
        "has_function_privilege(current_user,'lavlah_email.claim()','EXECUTE'),"
        "has_function_privilege(current_user,'lavlah_email.finish(uuid,uuid,text,uuid)','EXECUTE'),"
        "has_function_privilege(current_user,'lavlah_email.expire_claims()','EXECUTE')"
    ).fetchone()
    if permissions != (True,False,False,False,False,False,False,False,False,True,True,True):
        raise ValueError("unexpected worker permissions")
    tls = db.execute(
        "SELECT ssl,version FROM pg_stat_ssl WHERE pid=pg_backend_pid()"
    ).fetchone()
    if tls not in ((True,"TLSv1.2"),(True,"TLSv1.3")):
        raise ValueError("TLS not verified")
    settings = dict(db.execute(
        "SELECT name,setting FROM pg_settings WHERE name IN "
        "('statement_timeout','lock_timeout','idle_in_transaction_session_timeout',"
        "'transaction_timeout','max_prepared_transactions')"
    ).fetchall())
    expected = {"statement_timeout":"5000","lock_timeout":"2000",
        "idle_in_transaction_session_timeout":"5000","transaction_timeout":"15000",
        "max_prepared_transactions":"0"}
    if settings != expected:
        raise ValueError("unexpected database limits")

def staging_connector():
    import psycopg
    password = os.environ["LAVLAH_EMAIL_DB_PASSWORD"]
    ca = os.environ["LAVLAH_EMAIL_DB_CA"]
    if not password or not os.path.isabs(ca) or not os.path.isfile(ca):
        raise ValueError("invalid database configuration")
    # Do not accept libpq routing/service overrides from the worker environment.
    if any(os.environ.get(name) for name in ("PGSERVICE","PGSERVICEFILE","PGHOSTADDR")):
        raise ValueError("unexpected database routing configuration")
    def connect():
        db = psycopg.connect(host=HOST,port=5432,dbname="postgres",user=LOGIN,
            password=password,sslmode="verify-full",sslrootcert=ca,connect_timeout=5,
            options="-c statement_timeout=5000 -c lock_timeout=2000")
        try:
            verify_staging_connection(db)
            return db
        except BaseException:
            db.close()
            raise
    return connect

def main(argv=None):
    parser = argparse.ArgumentParser(description="Staging email worker; manual single-job operation")
    parser.add_argument("--check",action="store_true",help="Check database identity, TLS, ACL and limits only")
    parser.add_argument("--job",type=uuid.UUID,help="Exactly one approved queue job UUID")
    args = parser.parse_args(argv)
    if args.check and args.job is not None:
        parser.error("--check and --job are mutually exclusive")
    if not args.check and (os.environ.get("LAVLAH_EMAIL_STAGING_SEND") != "approved" or args.job is None):
        print("disabled")
        return 1
    try:
        connect = staging_connector()
        if args.check:
            with connect() as db:
                # No queue mutations or provider key access in preflight.
                db.rollback()
            print("preflight_pass")
            return 0
        transport = ResendTransport(os.environ["LAVLAH_EMAIL_RESEND_KEY"],os.environ["LAVLAH_EMAIL_STAGING_RECIPIENT"])
        print(run_once(connect,transport,approved_job=args.job))
        return 0
    except Exception:
        # Never log credentials, provider response, recipient or DSN.
        print("worker_failed")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
