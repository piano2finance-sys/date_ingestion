import argparse
import sys
import os
import json
import subprocess
from datetime import datetime
from dateutil import parser
from typing import List, Dict, Any

from src.core.db import db
from src.jobs.x_collect import XCollectJob

class BackfillTweetsJob(XCollectJob):
    """
    Job to backfill historical tweets deterministically.
    Re-uses XCollectJob's normalize and load logic.
    """
    def __init__(self, query: str, since: str, until: str):
        super().__init__(db)
        self.job_name = f"X Backfill ({query} {since} to {until})"
        self.query = query
        self.since = since
        self.until = until

    def plan(self) -> None:
        print(f"[{self.job_name}] Planning backfill for query '{self.query}' from {self.since} to {self.until}")

    def pull_raw(self) -> List[Dict[str, Any]]:
        print(f"[{self.job_name}] Pulling historical tweets via bird CLI...")
        
        env = os.environ.copy()
        try:
            with open("/Users/trade/.openclaw/workspace/.env", "r") as f:
                for line in f:
                    if line.startswith("AUTH_TOKEN="):
                        env["AUTH_TOKEN"] = line.strip().split("=")[1]
                    elif line.startswith("CT0="):
                        env["CT0"] = line.strip().split("=")[1]
        except Exception as e:
            print(f"[{self.job_name}] Warning: Could not read credentials: {e}")
        
        # Build bird CLI query
        # Example format: "$AAPL since:2023-01-01 until:2023-01-31"
        full_query = f"{self.query} since:{self.since} until:{self.until}"
        
        try:
            print(f"[{self.job_name}] Running: bird search '{full_query}' --json")
            # Note: For large backfills, might want to stream or paginate
            # The bird CLI handles this if we just ask for a large limit or if it auto-paginates
            result = subprocess.run(
                ["bird", "search", full_query, "--json"], 
                capture_output=True, 
                text=True, 
                env=env,
                check=True
            )
            
            cli_output = json.loads(result.stdout)
            print(f"[{self.job_name}] Pulled {len(cli_output)} raw tweets.")
            
            raw_data = []
            for item in cli_output:
                dt = parser.parse(item["createdAt"])
                
                raw_data.append({
                    "id": f"x_{item['id']}",
                    "text": item["text"],
                    "author": item["author"]["username"] if "author" in item else "Unknown",
                    "created_at": dt.isoformat()
                })
            return raw_data
            
        except subprocess.CalledProcessError as e:
            print(f"[{self.job_name}] Subprocess error calling bird CLI: {e.stderr}")
            return []
        except Exception as e:
            print(f"[{self.job_name}] Error parsing bird CLI: {e}")
            return []

def main():
    arg_parser = argparse.ArgumentParser(description="Backfill historical tweets.")
    arg_parser.add_argument("--query", required=True, help="Search query (e.g., '$AAPL')")
    arg_parser.add_argument("--since", required=True, help="Start date (YYYY-MM-DD)")
    arg_parser.add_argument("--until", required=True, help="End date (YYYY-MM-DD)")
    
    args = arg_parser.parse_args()
    
    job = BackfillTweetsJob(args.query, args.since, args.until)
    job.execute()

if __name__ == "__main__":
    main()
