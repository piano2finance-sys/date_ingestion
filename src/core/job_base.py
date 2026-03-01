import hashlib
import json
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Dict, List
import uuid

from .db import Database

class JobBase(ABC):
    """
    Abstract base class for all ingestion jobs in the Sovereign Financial
    Intelligence Layer 1 system. Enforces the standard lifecycle:
    plan() -> pull_raw() -> normalize() -> load() -> render_evidence() -> emit()
    """
    def __init__(self, job_name: str, db: Database):
        self.job_name = job_name
        self.db = db
        self.run_id = None
        self.trace_id = str(uuid.uuid4())
        self.records_processed = 0

    def start_run(self) -> None:
        """Initialize a job run in the database."""
        result = self.db.fetch_one(
            "INSERT INTO job_runs (job_name, status) VALUES (%s, %s) RETURNING id",
            (self.job_name, "RUNNING")
        )
        self.run_id = result["id"]
        print(f"[{self.job_name}] Started run {self.run_id} with trace_id {self.trace_id}")

    def complete_run(self, error: Exception = None) -> None:
        """Mark job run as completed or failed."""
        status = "FAILED" if error else "COMPLETED"
        error_msg = str(error) if error else None
        
        self.db.execute(
            """UPDATE job_runs 
               SET status = %s, completed_at = %s, records_processed = %s, error_message = %s 
               WHERE id = %s""",
            (status, datetime.now(timezone.utc), self.records_processed, error_msg, self.run_id)
        )
        print(f"[{self.job_name}] Finished run {self.run_id}: {status}. Processed {self.records_processed}")

    def generate_hash(self, payload: Dict[str, Any]) -> str:
        """Generate a deterministic SHA256 hash of the payload."""
        payload_str = json.dumps(payload, sort_keys=True)
        return hashlib.sha256(payload_str.encode('utf-8')).hexdigest()

    def record_dead_letter(self, payload: Dict[str, Any], reason: str) -> None:
        """Record a failed payload to the dead_letters table."""
        self.db.execute(
            "INSERT INTO dead_letters (trace_id, payload, reason) VALUES (%s, %s, %s)",
            (self.trace_id, json.dumps(payload), reason)
        )

    @abstractmethod
    def plan(self) -> None:
        """Determine what needs to be pulled/processed."""
        pass

    @abstractmethod
    def pull_raw(self) -> List[Dict[str, Any]]:
        """Pull raw data from external APIs or storage."""
        pass

    @abstractmethod
    def normalize(self, raw_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Clean and normalize the raw data into canonical forms."""
        pass

    @abstractmethod
    def load(self, normalized_data: List[Dict[str, Any]]) -> None:
        """Idempotently load the normalized data into Postgres tables."""
        pass

    @abstractmethod
    def render_evidence(self) -> None:
        """Render resulting facts to the Obsidian Vault."""
        pass

    def emit(self) -> None:
        """Optional hook to trigger downstream events or systems."""
        pass

    def execute(self) -> None:
        """Run the full deterministic job lifecycle."""
        try:
            self.start_run()
            
            self.plan()
            
            raw_data = self.pull_raw()
            if not raw_data:
                print(f"[{self.job_name}] No new data to process.")
                self.complete_run()
                return

            normalized_data = self.normalize(raw_data)
            self.load(normalized_data)
            self.render_evidence()
            self.emit()
            
            self.complete_run()
        except Exception as e:
            print(f"[{self.job_name}] Error executing job: {e}")
            self.complete_run(error=e)
            raise
