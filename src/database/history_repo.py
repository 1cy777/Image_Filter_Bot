from .core import DatabaseSession

class HistoryRepository:
    """
    Tracks which messages have already been seen and processed by the bot.
    Ensures idempotency when parsing the channel history over and over.
    """
    def __init__(self, session: DatabaseSession):
        self.session = session

    def mark_processed(self, chat_id: int, msg_id: int):
        """Records a message as processed."""
        with self.session.get_connection() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO processed (chat_id, msg_id) VALUES (?, ?)", 
                (chat_id, msg_id)
            )
            conn.commit()

    def is_processed(self, chat_id: int, msg_id: int) -> bool:
        """Checks if a message was already processed."""
        with self.session.get_connection() as conn:
            cur = conn.execute(
                "SELECT 1 FROM processed WHERE chat_id = ? AND msg_id = ?", 
                (chat_id, msg_id)
            )
            return cur.fetchone() is not None
    def get_total_processed(self) -> int:
        with self.session.get_connection() as conn:
            cur = conn.execute("SELECT COUNT(*) FROM processed")
            row = cur.fetchone()
            return row[0] if row else 0