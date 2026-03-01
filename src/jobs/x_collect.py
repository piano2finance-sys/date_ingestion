from typing import Dict, Any, List
from datetime import datetime, timezone
import json
import uuid

from src.core.job_base import JobBase
from src.core.obsidian import ObsidianVault

class XCollectJob(JobBase):
    def __init__(self, db_instance):
        super().__init__("X Collect Sync", db_instance)
        self.vault = ObsidianVault()

    def plan(self) -> None:
        print(f"[{self.job_name}] Planning 5-minute heartbeat for social posts...")

    def _hash_text(self, text: str) -> str:
        return f"x_{uuid.uuid5(uuid.NAMESPACE_DNS, text).hex[:10]}"

    def pull_raw(self) -> List[Dict[str, Any]]:
        import subprocess
        import json
        import os
        from datetime import datetime
        from dateutil import parser
        
        print(f"[{self.job_name}] Pulling latest tweets from X via bird CLI...")
        
        query = "$AAPL OR $MSFT OR $TSLA"
        
        env = os.environ.copy()
        # Read from the specified credentials location
        with open("/Users/trade/.openclaw/workspace/.env", "r") as f:
            for line in f:
                if line.startswith("AUTH_TOKEN="):
                    env["AUTH_TOKEN"] = line.strip().split("=")[1]
                elif line.startswith("CT0="):
                    env["CT0"] = line.strip().split("=")[1]
        
        try:
            result = subprocess.run(
                ["bird", "search", query, "--json"], 
                capture_output=True, 
                text=True, 
                env=env,
                check=True
            )
            
            cli_output = json.loads(result.stdout)
            
            raw_data = []
            for item in cli_output:
                # Convert twitter date format to ISO string for consistency
                # Twitter format example: "Sun Feb 22 22:25:51 +0000 2026"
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

    def normalize(self, raw_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        normalized = []
        for post in raw_data:
            # Simplistic Mock Normalization / Entity Extraction
            is_finance = "$" in post["text"] or "earnings" in post["text"].lower() or "market" in post["text"].lower()
            mentions = []
            
            if is_finance:
                words = post["text"].split()
                mentions = [w.strip(".,!$") for w in words if w.startswith("$")]
            
            # Simple mock sentiment
            sentiment = 1.0 if "bullish" in post["text"].lower() or "bought" in post["text"].lower() else -1.0
            if "weak" in post["text"].lower():
                sentiment = -0.5
                
            normalized.append({
                "id": post["id"],
                "author": post["author"],
                "text": post["text"],
                "source_time_utc": post["created_at"],
                "is_finance_related": is_finance,
                "mentions": mentions,
                "sentiment": sentiment
            })
        return normalized

    def load(self, normalized_data: List[Dict[str, Any]]) -> None:
        now = datetime.now(timezone.utc)
        
        for data in normalized_data:
            payload_hash = self.generate_hash(data)
            
            # 1. raw_posts
            self.db.execute("""
                INSERT INTO raw_posts (id, source_time_utc, author, content, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
            """, (data["id"], data["source_time_utc"], data["author"], data["text"], self.trace_id, now, payload_hash))
            
            # 2. post_candidates
            self.db.execute("""
                INSERT INTO post_candidates (id, is_finance_related, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
            """, (data["id"], data["is_finance_related"], self.trace_id, now, payload_hash))
            
            # 3. Features & Signals (if finance related)
            if data["is_finance_related"]:
                for symbol in data["mentions"]:
                    # Create Mention
                    self.db.execute("""
                        INSERT INTO post_mentions (post_id, mention_symbol, trace_id, first_seen_utc, payload_sha256)
                        VALUES (%s, %s, %s, %s, %s)
                    """, (data["id"], symbol, self.trace_id, now, payload_hash))
                    
                    # Create Signal (Sentiment)
                    self.db.execute("""
                        INSERT INTO post_signals (post_id, mention_symbol, sentiment, trace_id, first_seen_utc, payload_sha256)
                        VALUES (%s, %s, %s, %s, %s, %s)
                    """, (data["id"], symbol, data["sentiment"], self.trace_id, now, payload_hash))
            
            self.records_processed += 1

    def render_evidence(self) -> None:
        """Render to Obsidian if we found signals."""
        print(f"[{self.job_name}] Rendering evidence to obsidian...")
        
        # Get all signals from this run
        signals = self.db.fetch_all("""
            SELECT p.id, p.author, p.content, s.mention_symbol, s.sentiment 
            FROM post_signals s
            JOIN raw_posts p ON p.id = s.post_id
            WHERE s.trace_id = %s
        """, (self.trace_id,))
        
        for sig in signals:
            filename = f"social_signal_{sig['id']}.md"
            frontmatter = {
                "type": "social_signal",
                "source": "X",
                "author": sig["author"],
                "symbol": sig["mention_symbol"],
                "sentiment_score": float(sig["sentiment"]) if sig["sentiment"] else 0.0,
                "trace_id": self.trace_id
            }
            
            content = f"### Signal Evidence\n\n"
            content += f"**Content:** {sig['content']}\n\n"
            content += f"**Extracted Sentiment:** {frontmatter['sentiment_score']}\n"
            
            self.vault.write_evidence(filename, frontmatter, content)
