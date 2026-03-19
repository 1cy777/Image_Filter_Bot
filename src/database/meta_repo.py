from typing import Optional
from .core import DatabaseSession

class MetaRepository:
    """
    Key-Value store for arbitrary metadata.
    Used for storing cursors (last_scanned_msg_id), quotas (SauceNAO daily limits),
    and backoff timers.
    """
    def __init__(self, session: DatabaseSession):
        self.session = session

    def set_value(self, key: str, value: str):
        """Sets or updates a metadata key."""
        with self.session.get_connection() as conn:
            conn.execute(
                "REPLACE INTO meta (k, v) VALUES (?, ?)", 
                (key, str(value))
            )
            conn.commit()

    def get_value(self, key: str) -> Optional[str]:
        """Retrieves a metadata key's value, or None if it doesn't exist."""
        with self.session.get_connection() as conn:
            cur = conn.execute("SELECT v FROM meta WHERE k = ?", (key,))
            row = cur.fetchone()
            return row['v'] if row else None
    
    def delete_value(self, key: str):
        """Deletes a key from metadata."""
        with self.session.get_connection() as conn:
            conn.execute("DELETE FROM meta WHERE k = ?", (key,))
            conn.commit()
