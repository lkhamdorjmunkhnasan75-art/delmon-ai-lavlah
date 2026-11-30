"""Actual restricted logins and worker code, offline provider, disposable CI only."""
import os
import secrets
import unittest
import uuid
from unittest.mock import Mock

from lavlah import email_worker as worker

DB = "lavlah_email_e2e_test"
PRODUCER = "lavlah_email_e2e_producer"
WORKER = "lavlah_email_e2e_worker"
ENABLED = os.environ.get("LAVLAH_EMAIL_E2E_TEST") == "1"

@unittest.skipUnless(ENABLED, "disposable email worker E2E CI only")
class EmailE2ETests(unittest.TestCase):
    def connect(self, user, password, autocommit=False):
        import psycopg
        if os.environ.get("GITHUB_ACTIONS") != "true":
            raise RuntimeError("refusing non-CI database")
        conn = psycopg.connect(host="127.0.0.1", hostaddr="127.0.0.1",
            port=5432, dbname=DB, user=user, password=password,
            connect_timeout=5, autocommit=autocommit,
            options="-c statement_timeout=5000 -c lock_timeout=2000")
        try:
            identity=conn.execute("SELECT current_database(),session_user,current_user").fetchone()
            if identity != (DB,user,user):
                raise RuntimeError("unexpected database identity")
            if not autocommit:
                conn.commit()
            return conn
        except BaseException:
            conn.close()
            raise

    def test_restricted_worker_lifecycle(self):
        from psycopg import sql, errors
        admin_password=os.environ["PGPASSWORD"]
        producer_password=secrets.token_urlsafe(32)
        worker_password=secrets.token_urlsafe(32)
        def admin():
            return self.connect("postgres",admin_password,True)
        def produce():
            return self.connect(PRODUCER,producer_password)
        def consume():
            return self.connect(WORKER,worker_password)
        with admin() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM lavlah_email.queue").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM lavlah_email.audit").fetchone()[0],0)
        created=[]
        try:
            with admin() as db:
                for name,password,group in [(PRODUCER,producer_password,"lavlah_email_enqueue"),(WORKER,worker_password,"lavlah_email_worker")]:
                    db.execute(sql.SQL("CREATE ROLE {} LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 1 PASSWORD {}").format(sql.Identifier(name),sql.Literal(password)))
                    created.append(name)
                    db.execute(sql.SQL("GRANT {} TO {} WITH INHERIT TRUE, SET FALSE").format(sql.Identifier(group),sql.Identifier(name)))
            def denied(connect, statement, args=None):
                with self.assertRaises(errors.InsufficientPrivilege):
                    with connect() as db:
                        db.execute(statement,args)
            denied(consume,"SELECT lavlah_email.enqueue(%s)",(uuid.uuid4(),))
            denied(produce,"SELECT * FROM lavlah_email.claim()")
            denied(consume,"SELECT * FROM lavlah_email.queue")
            denied(produce,"SELECT * FROM lavlah_email.audit")
            denied(consume,"SET ROLE lavlah_email_owner")
            denied(produce,"SET ROLE lavlah_email_worker")
            def enqueue():
                event=uuid.uuid4()
                with produce() as db:
                    job=db.execute("SELECT lavlah_email.enqueue(%s)",(event,)).fetchone()[0]
                    self.assertEqual(db.execute("SELECT lavlah_email.enqueue(%s)",(event,)).fetchone()[0],job)
                return job
            def state(job):
                with admin() as db:
                    return db.execute("SELECT status,provider_id,claim_token FROM lavlah_email.queue WHERE id=%s",(job,)).fetchone()
            for outcome in ("accepted","rejected","uncertain"):
                job=enqueue()
                provider=uuid.uuid4() if outcome=="accepted" else None
                transport=Mock()
                observed=[]
                def send(job_id):
                    observed.append((job_id,state(job_id)))
                    return (outcome,provider)
                transport.send.side_effect=send
                with self.assertRaises(ValueError):
                    worker.run_once(consume,transport,approved_job=uuid.uuid4())
                self.assertEqual(state(job),("pending",None,None))
                transport.send.assert_not_called()
                self.assertEqual(worker.run_once(consume,transport,approved_job=job),outcome)
                transport.send.assert_called_once_with(job)
                self.assertEqual(observed[0][0],job)
                self.assertEqual(observed[0][1][:2],("sending",None))
                self.assertIsNotNone(observed[0][1][2])
                self.assertEqual(state(job),(outcome,provider,None))
                self.assertEqual(worker.run_once(consume,transport),"empty")
                transport.send.assert_called_once_with(job)
            # Simulate provider acceptance followed by a lost DB finish connection.
            job=enqueue()
            transport=Mock()
            transport.send.return_value=("accepted",uuid.uuid4())
            connect=Mock(side_effect=[consume(),ConnectionError("synthetic finish outage")])
            with self.assertRaises(ConnectionError):
                worker.run_once(connect,transport)
            self.assertEqual(state(job)[0],"sending")
            self.assertEqual(worker.run_once(consume,transport),"empty")
            with admin() as db:
                db.execute("UPDATE lavlah_email.queue SET claimed_at=clock_timestamp()-interval '3 minutes' WHERE id=%s",(job,))
            self.assertEqual(worker.run_once(consume,transport),"empty")
            transport.send.assert_called_once_with(job)
            self.assertEqual(state(job),("uncertain",None,None))
            with admin() as db:
                self.assertEqual(dict(db.execute("SELECT status,count(*) FROM lavlah_email.queue GROUP BY status").fetchall()),{"accepted":1,"rejected":1,"uncertain":2})
                self.assertEqual(dict(db.execute("SELECT transition,count(*) FROM lavlah_email.audit GROUP BY transition").fetchall()),{"pending":4,"sending":4,"accepted":1,"rejected":1,"uncertain":2})
                self.assertEqual(db.execute("SELECT reason FROM lavlah_email.audit WHERE job_id=%s ORDER BY seq DESC LIMIT 1",(job,)).fetchone()[0],"claim_expired")
        finally:
            with admin() as db:
                for name in reversed(created):
                    db.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(name)))

if __name__ == "__main__":
    unittest.main()
