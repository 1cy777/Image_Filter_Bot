import sqlite3
from loguru import logger
from pathlib import Path

# logger is imported from loguru

class DatabaseSession:
    """
    Manages SQLite connection and schema migrations.
    Acts as the base provider for all repositories, ensuring thread-safe/WAL access.
    """
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self._ensure_dir()
        self._migrate()

    def _ensure_dir(self):
        """Ensure the directory for the database exists."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def get_connection(self) -> sqlite3.Connection:
        """
        Returns a new connection.
        In SQLite, multi-threading is best handled by creating a connection per thread
        and enabling WAL (Write-Ahead Logging).
        """
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _migrate(self):
        """
        Ensures all tables exist and performs zero-downtime schema migrations
        if the legacy database structure is detected.
        """
        with self.get_connection() as conn:
            # 1. Processed table (history of scanned messages)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS processed (
                    chat_id INTEGER,
                    msg_id INTEGER,
                    PRIMARY KEY(chat_id, msg_id)
                )
            """)

            # 2. Meta table (key-value for settings/cursors/quotas)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS meta (
                    k TEXT PRIMARY KEY,
                    v TEXT
                )
            """)

            # 3. Legacy Queue table creation (if completely new db)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT,
                    added_ts INTEGER
                )
            """)

            # 4. Smooth Migration (ALTER TABLE for existing queues)
            cursor = conn.cursor()
            cursor.execute("PRAGMA table_info(queue)")
            existing_columns = [info['name'] for info in cursor.fetchall()]

            alterations = [
                ("status", "TEXT DEFAULT 'pending'"), # pending, sending, sent, failed, dead_letter
                ("attempts", "INTEGER DEFAULT 0"),
                ("retry_at", "INTEGER DEFAULT 0"),
                ("last_error", "TEXT")
            ]

            for col_name, col_def in alterations:
                if col_name not in existing_columns:
                    logger.info(f"Database Migration: Adding missing column '{col_name}' to 'queue' table.")
                    conn.execute(f"ALTER TABLE queue ADD COLUMN {col_name} {col_def}")
            
            conn.commit()
