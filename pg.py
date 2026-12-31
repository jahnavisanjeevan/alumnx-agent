import os
import re
import psycopg

ready = False


class Postgres:
    def __init__(self):
        global ready
        self.db = psycopg.connect(os.environ["DATABASE_URL"], prepare_threshold=None)
        if not ready:
            self.db.execute("""CREATE TABLE IF NOT EXISTS messages (rowid bigserial,
                "user" text, role text, text text, info text,
                time text DEFAULT to_char(now() at time zone 'utc', 'YYYY-MM-DD HH24:MI:SS'))""")
            self.db.execute("ALTER TABLE messages ENABLE ROW LEVEL SECURITY")
            self.db.commit()
            ready = True

    def execute(self, sql, args=None):
        sql = re.sub(r"\buser\b", '"user"', sql).replace("?", "%s")
        return self.db.execute(sql, args)

    def commit(self):
        self.db.commit()

    def close(self):
        self.db.commit()
        self.db.close()


def choose(local):
    return Postgres if os.environ.get("DATABASE_URL") else local