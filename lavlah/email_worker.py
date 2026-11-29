"""Staging-only, single-attempt notification worker; no import-time side effects."""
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

def run_once(connect, transport):
    """Commit the claim before external I/O; unknown outcome is terminal."""
    with connect() as db:
        db.execute("SELECT lavlah_email.expire_claims()")
        job = db.execute("SELECT job_id,claim_token FROM lavlah_email.claim()").fetchone()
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

def main():
    # No live transport or connection unless explicitly activated by staging operator.
    if os.environ.get("LAVLAH_EMAIL_STAGING_SEND") != "approved":
        print("disabled")
        return 1
    try:
        import psycopg
        password = os.environ["LAVLAH_EMAIL_DB_PASSWORD"]
        ca = os.environ["LAVLAH_EMAIL_DB_CA"]
        if not password or not os.path.isabs(ca) or not os.path.isfile(ca):
            raise ValueError("invalid database configuration")
        transport = ResendTransport(os.environ["LAVLAH_EMAIL_RESEND_KEY"],os.environ["LAVLAH_EMAIL_STAGING_RECIPIENT"])
        def connect():
            db = psycopg.connect(host=HOST,hostaddr="",port=5432,dbname="postgres",user=LOGIN,
                password=password,sslmode="verify-full",sslrootcert=ca,connect_timeout=5,
                options="-c statement_timeout=5000 -c lock_timeout=2000")
            try:
                row = db.execute("SELECT session_user,current_user,current_database()").fetchone()
                if row != (LOGIN,LOGIN,"postgres"):
                    raise ValueError("incorrect database identity")
                return db
            except BaseException:
                db.close()
                raise
        print(run_once(connect,transport))
        return 0
    except Exception:
        # Never log credentials, provider response, recipient or DSN.
        print("worker_failed")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
