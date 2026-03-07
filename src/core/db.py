import os
import psycopg2
from psycopg2.extras import RealDictCursor
from typing import List, Dict, Any, Optional

class Database:
    def __init__(self):
        # Allow default fallback to local brew-installed postgres if not specified
        self.dbname = os.environ.get("POSTGRES_DB", "date_ingestion")
        self.user = os.environ.get("POSTGRES_USER", os.environ.get("USER"))
        self.password = os.environ.get("POSTGRES_PASSWORD", "")
        self.host = os.environ.get("POSTGRES_HOST", "localhost")
        self.port = os.environ.get("POSTGRES_PORT", "5432")
        self.conn = None

    def connect(self):
        if not self.conn or self.conn.closed:
            self.conn = psycopg2.connect(
                dbname=self.dbname,
                user=self.user,
                password=self.password,
                host=self.host,
                port=self.port
            )
            self.conn.autocommit = False # Assume manual transactions for safety
        return self.conn

    def close(self):
        if self.conn and not self.conn.closed:
            self.conn.close()

    def get_cursor(self):
        self.connect()
        return self.conn.cursor(cursor_factory=RealDictCursor)

    def fetch_all(self, query: str, params: Optional[tuple] = None) -> List[Dict[str, Any]]:
        with self.get_cursor() as cursor:
            cursor.execute(query, params)
            result = cursor.fetchall()
            self.conn.commit()  # Release implicit read transaction lock
            return result
            
    def fetch_one(self, query: str, params: Optional[tuple] = None) -> Optional[Dict[str, Any]]:
        with self.get_cursor() as cursor:
            cursor.execute(query, params)
            result = cursor.fetchone()
            self.conn.commit()  # Release implicit read transaction lock
            return result

    def execute(self, query: str, params: Optional[tuple] = None) -> None:
        try:
            with self.get_cursor() as cursor:
                cursor.execute(query, params)
                self.conn.commit()
        except Exception as e:
            if self.conn:
                self.conn.rollback()
            raise e
            
    def execute_many(self, query: str, params_list: List[tuple]) -> None:
        try:
            with self.get_cursor() as cursor:
                cursor.executemany(query, params_list)
                self.conn.commit()
        except Exception as e:
            if self.conn:
                self.conn.rollback()
            raise e

# Singleton instance
db = Database()
