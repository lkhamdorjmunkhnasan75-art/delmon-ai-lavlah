import json
import unittest
import uuid
from unittest.mock import MagicMock, Mock, patch
from lavlah import email_worker as w

JOB=uuid.UUID(int=201)
TOKEN=uuid.UUID(int=202)
PROVIDER=uuid.UUID(int=203)

class WorkerTests(unittest.TestCase):
    def transport(self,status,body):
        conn=Mock()
        conn.getresponse.return_value.status=status
        conn.getresponse.return_value.read.return_value=body
        factory=Mock(return_value=conn)
        return w.ResendTransport("test-only-key-000000","test@example.invalid",factory),conn,factory

    def test_stable_provider_key_and_tls(self):
        sender,conn,factory=self.transport(200,json.dumps({"id":str(PROVIDER)}).encode())
        self.assertEqual(sender.send(JOB),("accepted",PROVIDER))
        self.assertEqual(sender.send(JOB),("accepted",PROVIDER))
        self.assertEqual(factory.call_args.args,("api.resend.com",443))
        for call in conn.request.call_args_list:
            self.assertEqual(call.args,("POST","/emails"))
            self.assertEqual(call.kwargs["headers"]["Idempotency-Key"],"lavlah-email-v1-"+str(JOB))
            self.assertEqual(json.loads(call.kwargs["body"])["to"],["test@example.invalid"])

    def test_definite_rejection(self):
        sender,conn,_=self.transport(403,b"")
        self.assertEqual(sender.send(JOB),("rejected",None))
        conn.request.assert_called_once()

    def test_ambiguous_no_retry(self):
        for status,body in [(429,b""),(500,b""),(302,b""),(200,b"{}"),(200,b"x"*4097)]:
            with self.subTest(status=status,body=body[:8]):
                sender,conn,_=self.transport(status,body)
                self.assertEqual(sender.send(JOB),w.UNCERTAIN)
                conn.request.assert_called_once()
        sender,conn,_=self.transport(200,b"")
        conn.request.side_effect=TimeoutError
        self.assertEqual(sender.send(JOB),w.UNCERTAIN)
        conn.request.assert_called_once()

    def test_reject_header_or_recipient_injection(self):
        for key,recipient in [("bad\nkey","test@example.invalid"),("test-only-key-000000","test@example.invalid\nBcc:x@example.invalid"),("test-only-key-000000","a@example.invalid,b@example.invalid")]:
            with self.assertRaises(ValueError):
                w.ResendTransport(key,recipient)

    def test_claim_commit_before_send_and_finish(self):
        claim,finish=MagicMock(),MagicMock()
        first,second=claim.__enter__.return_value,finish.__enter__.return_value
        first.execute.return_value.fetchone.return_value=(JOB,TOKEN)
        transport=Mock()
        def send(job):
            claim.__exit__.assert_called_once()
            self.assertEqual(job,JOB)
            finish.__enter__.assert_not_called()
            return ("accepted",PROVIDER)
        transport.send.side_effect=send
        self.assertEqual(w.run_once(Mock(side_effect=[claim,finish]),transport),"accepted")
        second.execute.assert_called_once_with("SELECT lavlah_email.finish(%s,%s,%s,%s)",(JOB,TOKEN,"accepted",PROVIDER))

    def test_failed_claim_commit_never_sends(self):
        claim=MagicMock()
        claim.__enter__.return_value.execute.return_value.fetchone.return_value=(JOB,TOKEN)
        claim.__exit__.side_effect=RuntimeError
        transport=Mock()
        with self.assertRaises(RuntimeError):
            w.run_once(Mock(return_value=claim),transport)
        transport.send.assert_not_called()

    def test_transport_exception_becomes_uncertain(self):
        claim,finish=MagicMock(),MagicMock()
        claim.__enter__.return_value.execute.return_value.fetchone.return_value=(JOB,TOKEN)
        transport=Mock()
        transport.send.side_effect=TimeoutError
        self.assertEqual(w.run_once(Mock(side_effect=[claim,finish]),transport),"uncertain")
        finish.__enter__.return_value.execute.assert_called_once_with("SELECT lavlah_email.finish(%s,%s,%s,%s)",(JOB,TOKEN,"uncertain",None))
        transport.send.assert_called_once()

    def test_empty_does_not_send(self):
        claim=MagicMock()
        claim.__enter__.return_value.execute.return_value.fetchone.return_value=None
        transport=Mock()
        self.assertEqual(w.run_once(Mock(return_value=claim),transport),"empty")
        transport.send.assert_not_called()

    @patch.dict(w.os.environ,{},clear=True)
    def test_main_disabled_by_default(self):
        self.assertEqual(w.main(),1)
