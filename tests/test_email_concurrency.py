"""Real PostgreSQL concurrency regression; disposable loopback CI database only."""
import concurrent.futures
import os
import queue
import time
import unittest
import uuid

ENABLED = os.environ.get("LAVLAH_EMAIL_CONCURRENCY_TEST") == "1"

@unittest.skipUnless(ENABLED, "disposable email concurrency CI only")
class EmailConcurrencyTests(unittest.TestCase):
    def connect(self, autocommit=False):
        import psycopg
        if os.environ.get("GITHUB_ACTIONS") != "true":
            raise RuntimeError("refusing non-CI database")
        db = psycopg.connect(host="127.0.0.1",hostaddr="127.0.0.1",port=5432,
            dbname="lavlah_email_concurrency_test",user="postgres",
            password=os.environ["PGPASSWORD"],connect_timeout=5,
            options="-c statement_timeout=10000 -c lock_timeout=8000",
            autocommit=autocommit)
        try:
            identity=db.execute("SELECT current_database(),session_user,current_setting('transaction_isolation')").fetchone()
            if identity != ("lavlah_email_concurrency_test","postgres","read committed"):
                raise RuntimeError("unexpected test identity")
            if not autocommit:
                db.commit()
            return db
        except BaseException:
            db.close()
            raise

    def wait_for_block(self, observer, waiter_pid, blocker_pid):
        deadline=time.monotonic()+4
        while time.monotonic()<deadline:
            row=observer.execute("SELECT %s = ANY(pg_blocking_pids(%s))",(blocker_pid,waiter_pid)).fetchone()
            if row[0]:
                return
            time.sleep(0.02)
        self.fail("second session did not block on first session")

    def enqueue_race(self, first_event, second_event):
        import psycopg
        pid_queue=queue.Queue()
        def second():
            try:
                with self.connect() as conn:
                    conn.execute("SET ROLE lavlah_email_enqueue")
                    pid_queue.put(conn.execute("SELECT pg_backend_pid()").fetchone()[0])
                    value=conn.execute("SELECT lavlah_email.enqueue(%s)",(second_event,)).fetchone()[0]
                return ("ok",value)
            except psycopg.errors.InsufficientPrivilege:
                return ("quota",None)
        with self.connect(autocommit=True) as observer:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                with self.connect() as first:
                    first.execute("SET ROLE lavlah_email_enqueue")
                    first_pid=first.execute("SELECT pg_backend_pid()").fetchone()[0]
                    value=first.execute("SELECT lavlah_email.enqueue(%s)",(first_event,)).fetchone()[0]
                    future=pool.submit(second)
                    self.wait_for_block(observer,pid_queue.get(timeout=5),first_pid)
                return value,future.result(timeout=10)

    def test_two_session_dedup_claim_and_quota(self):
        with self.connect(autocommit=True) as observer:
            self.assertEqual(observer.execute("SELECT count(*) FROM lavlah_email.queue").fetchone()[0],0)
            self.assertEqual(observer.execute("SELECT count(*) FROM lavlah_email.audit").fetchone()[0],0)
            event=uuid.uuid4()
            first,second=self.enqueue_race(event,event)
            self.assertEqual(second,("ok",first))
            self.assertEqual(observer.execute("SELECT count(*) FROM lavlah_email.queue").fetchone()[0],1)
            self.assertEqual(observer.execute("SELECT count(*) FROM lavlah_email.audit").fetchone()[0],1)

            # Two live transactions: locked pending row must not be claimed twice.
            with self.connect() as a, self.connect() as b:
                a.execute("SET ROLE lavlah_email_worker")
                b.execute("SET ROLE lavlah_email_worker")
                self.assertNotEqual(a.execute("SELECT pg_backend_pid()").fetchone(),b.execute("SELECT pg_backend_pid()").fetchone())
                job=a.execute("SELECT job_id,claim_token FROM lavlah_email.claim()").fetchone()
                self.assertEqual(job[0],first)
                self.assertIsNone(b.execute("SELECT job_id,claim_token FROM lavlah_email.claim()").fetchone())
            with self.connect() as conn:
                conn.execute("SET ROLE lavlah_email_worker")
                conn.execute("SELECT lavlah_email.finish(%s,%s,'uncertain')",job)
                self.assertIsNone(conn.execute("SELECT job_id FROM lavlah_email.claim()").fetchone())

            # With two jobs ready, each concurrent worker gets a different one.
            with self.connect() as conn:
                conn.execute("SET ROLE lavlah_email_enqueue")
                pending={conn.execute("SELECT lavlah_email.enqueue(%s)",(uuid.uuid4(),)).fetchone()[0] for _ in range(2)}
            with self.connect() as a, self.connect() as b:
                a.execute("SET ROLE lavlah_email_worker")
                b.execute("SET ROLE lavlah_email_worker")
                jobs=[conn.execute("SELECT job_id,claim_token FROM lavlah_email.claim()").fetchone() for conn in (a,b)]
                self.assertEqual({j[0] for j in jobs},pending)
                self.assertNotEqual(jobs[0][1],jobs[1][1])
            with self.connect() as conn:
                conn.execute("SET ROLE lavlah_email_worker")
                for job in jobs:
                    conn.execute("SELECT lavlah_email.finish(%s,%s,'uncertain')",job)

            # Nine jobs already exist; two distinct concurrent events must not exceed ten.
            with self.connect() as conn:
                conn.execute("SET ROLE lavlah_email_enqueue")
                for _ in range(6):
                    conn.execute("SELECT lavlah_email.enqueue(%s)",(uuid.uuid4(),))
            self.assertEqual(observer.execute("SELECT count(*) FROM lavlah_email.queue").fetchone()[0],9)
            _,second=self.enqueue_race(uuid.uuid4(),uuid.uuid4())
            self.assertEqual(second,("quota",None))
            self.assertEqual(observer.execute("SELECT count(*) FROM lavlah_email.queue").fetchone()[0],10)
            counts=dict(observer.execute("SELECT transition,count(*) FROM lavlah_email.audit GROUP BY transition").fetchall())
            self.assertEqual(counts,{"pending":10,"sending":3,"uncertain":3})
            self.assertEqual(observer.execute("SELECT count(*) FROM lavlah_email.queue WHERE status='uncertain' AND claim_token IS NOT NULL").fetchone()[0],0)

if __name__ == "__main__":
    unittest.main()
