"""Adapter boundary only; transport must be a trusted public projection service."""
from datetime import datetime
from lavlah.conversation import PublicRecord

FIELDS = frozenset(("name", "description", "source_url", "verified_at", "expires_at", "published"))

class PublicProjectionAdapter:
    def __init__(self, fetch_public):
        self._fetch = fetch_public

    def search(self, query, limit):
        if not isinstance(query, str) or not query.strip() or len(query) > 1000:
            raise ValueError("invalid query")
        if type(limit) is not int or not 1 <= limit <= 5:
            raise ValueError("invalid limit")
        rows = self._fetch(query, limit)
        if not isinstance(rows, (list, tuple)) or len(rows) > limit:
            raise ValueError("invalid projection")
        result = []
        for row in rows:
            if type(row) is not dict or set(row) != FIELDS:
                raise ValueError("unexpected projection fields")
            if row["published"] is not True:
                raise ValueError("not published")
            if not all(isinstance(row[k], str) for k in FIELDS - {"published"}):
                raise ValueError("invalid projection type")
            verified = datetime.fromisoformat(row["verified_at"])
            expiry = datetime.fromisoformat(row["expires_at"])
            if verified.utcoffset() is None or expiry.utcoffset() is None or expiry <= verified:
                raise ValueError("invalid timestamps")
            result.append(PublicRecord(row["name"], row["description"], row["source_url"], verified, expiry, True))
        return tuple(result)
