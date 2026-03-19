import time
from typing import List, Dict, Any
from .core import DatabaseSession

class QueueRepository:
    """
    Manages the task queue for Discord uploading.
    Includes state machine logic (pending -> sending -> sent/failed).
    """
    def __init__(self, session: DatabaseSession):
        self.session = session

    def enqueue(self, file_path: str) -> int:
        """Adds a new image to the queue."""
        with self.session.get_connection() as conn:
            cur = conn.execute(
                "INSERT INTO queue (file_path, added_ts, status) VALUES (?, ?, 'pending')",
                (file_path, int(time.time()))
            )
            conn.commit()
            return cur.lastrowid or 0

    def get_pending_batch(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Pulls a batch of items ready to be sent.
        Automatically marks them as 'sending' to avoid duplicates during concurrent runs.
        """
        now = int(time.time())
        with self.session.get_connection() as conn:
            cur = conn.execute("""
                SELECT id, file_path, status, attempts 
                FROM queue 
                WHERE status IN ('pending', 'failed') 
                  AND retry_at <= ?
                ORDER BY added_ts ASC
                LIMIT ?
            """, (now, limit))
            
            rows = [dict(row) for row in cur.fetchall()]
            
            if rows:
                ids = [str(r['id']) for r in rows]
                placeholders = ",".join("?" * len(ids))
                conn.execute(
                    f"UPDATE queue SET status = 'sending' WHERE id IN ({placeholders})",
                    ids
                )
                conn.commit()
            
            return rows

    def mark_sent(self, item_id: int):
        """Marks an item as completely sent."""
        with self.session.get_connection() as conn:
            conn.execute("UPDATE queue SET status = 'sent' WHERE id = ?", (item_id,))
            conn.commit()

    def mark_failed(self, item_id: int, error_msg: str, max_attempts: int = 5):
        """
        Marks an item as failed.
        Implements exponential backoff for `retry_at` based on attempts.
        If attempts exceed max_attempts, marks as 'dead_letter'.
        """
        with self.session.get_connection() as conn:
            cur = conn.execute("SELECT attempts FROM queue WHERE id = ?", (item_id,))
            row = cur.fetchone()
            
            if not row:
                return # Item doesn't exist
            
            attempts = row['attempts'] + 1
            
            # Exponential backoff: 2 min, 4 min, 8 min, 16 min...
            backoff_sec = (2 ** attempts) * 60 
            retry_at = int(time.time()) + backoff_sec
            
            status = 'failed'
            if attempts >= max_attempts:
                status = 'dead_letter'  # Unrecoverable error

            conn.execute("""
                UPDATE queue 
                SET status = ?, attempts = ?, retry_at = ?, last_error = ?
                WHERE id = ?
            """, (status, attempts, retry_at, str(error_msg), item_id))
            
            conn.commit()
    def get_stats(self) -> Dict[str, int]:
        with self.session.get_connection() as conn:
            cursor = conn.execute("""
                SELECT status, COUNT(*) as count 
                FROM queue 
                GROUP BY status
            """)
            return {row["status"]: row["count"] for row in cursor.fetchall()}