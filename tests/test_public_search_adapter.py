import unittest
from datetime import datetime, timedelta, timezone
from lavlah.public_search_adapter import PublicProjectionAdapter
from lavlah.conversation import respond

class ProjectionTests(unittest.TestCase):
    def setUp(self):
        now = datetime.now(timezone.utc)
        self.row = dict(name="Төв", description="Нээлттэй", source_url="https://example.test",
                        verified_at=(now-timedelta(days=1)).isoformat(),
                        expires_at=(now+timedelta(days=1)).isoformat(), published=True)
    def reply(self, **changes):
        return respond("Төв", PublicProjectionAdapter(lambda q, n: [dict(self.row, **changes)]))
    def test_valid(self):
        self.assertEqual(self.reply().status, "answer")
    def test_private_field(self):
        self.assertEqual(self.reply(authorization_reference="private").status, "unavailable")
    def test_unpublished(self):
        self.assertEqual(self.reply(published=False).status, "unavailable")
    def test_invalid_date(self):
        self.assertEqual(self.reply(verified_at="invalid").status, "unavailable")
    def test_naive_date(self):
        self.assertEqual(self.reply(verified_at="2020-01-01T00:00:00").status, "unavailable")
    def test_expired(self):
        self.assertEqual(self.reply(expires_at=datetime.now(timezone.utc).isoformat()).status, "unavailable")
    def test_limit(self):
        with self.assertRaises(ValueError):
            PublicProjectionAdapter(lambda q,n: []).search("Төв", 6)
    def test_overflow(self):
        self.assertEqual(respond("Төв", PublicProjectionAdapter(lambda q,n: [self.row]*6)).status, "unavailable")
