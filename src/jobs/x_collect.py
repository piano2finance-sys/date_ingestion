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


    def pull_raw(self) -> List[Dict[str, Any]]:
        import subprocess
        import os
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
        import json
        from pydantic import BaseModel, Field
        from typing import Optional

        from src.core.llm import llm

        class PostAnalysis(BaseModel):
            is_finance_related: bool = Field(description="Whether the post is discussing financial markets, stocks, earnings, or trading.")
            mentions: List[str] = Field(description="List of stock tickers mentioned in the post, formatted with a leading $, e.g., $AAPL.")
            sentiment: float = Field(description="Sentiment score between -1.0 (extremely bearish/negative) and 1.0 (extremely bullish/positive). 0.0 is neutral.")
            price_target: Optional[float] = Field(description="Any specific stock price target mentioned by the author. Null if none.")
            catalyst_event: Optional[str] = Field(description="Specific upcoming event mentioned that could move the stock, e.g. 'Earnings', 'FDA Approval'. Null if none.")
            catalyst_urgency: Optional[str] = Field(description="Urgency of the catalyst. Must be one of: IMMEDIATE, SHORT_TERM, LONG_TERM, or Null if no catalyst.")
            concepts: List[str] = Field(default_factory=list, description="General concepts or macro themes discussed, e.g., 'AI', 'Inflation', 'Supply Chain'.")
            people: List[str] = Field(default_factory=list, description="Specific people explicitly named, e.g., 'Tim Cook', 'Elon Musk'.")
            products: List[str] = Field(default_factory=list, description="Specific company products mentioned, e.g., 'iPhone 15', 'Model 3'.")

        normalized = []
        for post in raw_data:
            mentions = []
            sentiment = 0.0
            is_finance = False
            price_target = None
            catalyst_event = None
            catalyst_urgency = None
            concepts = []
            people = []
            products = []
            embedding_json = None
            
            if llm.available:
                try:
                    # 1. Structured extraction via centralized connector
                    analysis = llm.extract(
                        response_model=PostAnalysis,
                        text=post["text"],
                        system_prompt="You are a financial NLP extraction tool. Extract features exactly as requested.",
                    )
                    is_finance = analysis.is_finance_related
                    mentions = analysis.mentions
                    sentiment = analysis.sentiment
                    price_target = analysis.price_target
                    catalyst_event = analysis.catalyst_event
                    catalyst_urgency = analysis.catalyst_urgency
                    concepts = analysis.concepts
                    people = analysis.people
                    products = analysis.products
                    
                    # 2. Embedding via centralized connector
                    embedding_json = llm.embed_json(post["text"])
                    
                except Exception as e:
                    print(f"[{self.job_name}] LLM Extraction Error for post {post['id']}: {e}")
                    is_finance = "$" in post["text"] or "earnings" in post["text"].lower() or "market" in post["text"].lower()
                    if is_finance:
                        words = post["text"].split()
                        mentions = [w.strip(".,!$") for w in words if w.startswith("$")]
            else:
                # Naive fallback
                is_finance = "$" in post["text"] or "earnings" in post["text"].lower() or "market" in post["text"].lower()
                if is_finance:
                    words = post["text"].split()
                    mentions = [w.strip(".,!$") for w in words if w.startswith("$")]
                
            normalized.append({
                "id": post["id"],
                "author": post["author"],
                "text": post["text"],
                "source_time_utc": post["created_at"],
                "is_finance_related": is_finance,
                "mentions": mentions,
                "sentiment": sentiment,
                "price_target": price_target,
                "catalyst_event": catalyst_event,
                "catalyst_urgency": catalyst_urgency,
                "concepts": json.dumps(concepts),
                "people": json.dumps(people),
                "products": json.dumps(products),
                "embedding": embedding_json
            })
        return normalized

    def load(self, normalized_data: List[Dict[str, Any]]) -> None:
        now = datetime.now(timezone.utc)
        
        for data in normalized_data:
            payload_hash = self.generate_hash(data)
            
            # 1. raw_posts
            self.db.execute("""
                INSERT INTO raw_posts (id, source_time_utc, author, content, embedding, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    embedding = EXCLUDED.embedding,
                    payload_sha256 = CASE 
                        WHEN raw_posts.content != EXCLUDED.content THEN EXCLUDED.payload_sha256 
                        ELSE raw_posts.payload_sha256 
                    END
            """, (data["id"], data["source_time_utc"], data["author"], data["text"], data["embedding"], self.trace_id, now, payload_hash))
            
            # 2. post_candidates
            self.db.execute("""
                INSERT INTO post_candidates (id, is_finance_related, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
            """, (data["id"], data["is_finance_related"], self.trace_id, now, payload_hash))
            
            # 3. Features & Signals (if finance related)
            if data["is_finance_related"]:
                for symbol in data["mentions"]:
                    # Create Mention (idempotent per post+symbol)
                    self.db.execute("""
                        INSERT INTO post_mentions (post_id, mention_symbol, trace_id, first_seen_utc, payload_sha256)
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT ON CONSTRAINT uq_post_mention DO NOTHING
                    """, (data["id"], symbol, self.trace_id, now, payload_hash))
                    
                    # Create Signal — upsert so latest sentiment wins
                    self.db.execute("""
                        INSERT INTO post_signals (post_id, mention_symbol, sentiment, price_target, catalyst_event, catalyst_urgency, concepts, people, products, trace_id, first_seen_utc, payload_sha256)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT ON CONSTRAINT uq_post_signal DO UPDATE SET
                            sentiment = EXCLUDED.sentiment,
                            price_target = EXCLUDED.price_target,
                            catalyst_event = EXCLUDED.catalyst_event,
                            catalyst_urgency = EXCLUDED.catalyst_urgency,
                            concepts = EXCLUDED.concepts,
                            people = EXCLUDED.people,
                            products = EXCLUDED.products,
                            payload_sha256 = EXCLUDED.payload_sha256
                    """, (data["id"], symbol, data["sentiment"], data["price_target"], data["catalyst_event"], data["catalyst_urgency"], data["concepts"], data["people"], data["products"], self.trace_id, now, payload_hash))
            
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
            
            content = "### Signal Evidence\n\n"
            content += f"**Content:** {sig['content']}\n\n"
            content += f"**Extracted Sentiment:** {frontmatter['sentiment_score']}\n"
            
            self.vault.write_evidence(filename, frontmatter, content)
