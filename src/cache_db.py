import sqlite3, json, time, os
from typing import Optional

DBFN = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "cache.db")
DEFAULT_TTL = 24 * 3600

class SimpleCache:
    def __init__(self, dbfn: str = DBFN):
        self.dbfn = dbfn
        self._init_db()
    def _init_db(self):
        os.makedirs(os.path.dirname(self.dbfn), exist_ok=True)
        with sqlite3.connect(self.dbfn) as con:
            con.execute("""
              CREATE TABLE IF NOT EXISTS cache(
                key TEXT PRIMARY KEY,
                value TEXT,
                ts INTEGER
              )
            """)
            con.commit()
    def get(self, key: str, max_age: int = DEFAULT_TTL) -> Optional[dict]:
        with sqlite3.connect(self.dbfn) as con:
            row = con.execute("SELECT value, ts FROM cache WHERE key=?", (key,)).fetchone()
            if not row: return None
            value, ts = row
            if int(time.time()) - ts > max_age:
                con.execute("DELETE FROM cache WHERE key=?", (key,)); con.commit()
                return None
            return json.loads(value)
    def set(self, key: str, value: dict):
        with sqlite3.connect(self.dbfn) as con:
            con.execute("REPLACE INTO cache(key,value,ts) VALUES(?,?,?)", (key, json.dumps(value), int(time.time())))
            con.commit()
