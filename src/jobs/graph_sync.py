import json
from datetime import datetime, timezone
from typing import Any, Dict, List
from src.core.job_base import JobBase
from src.core.db import Database
from src.core.graph import graph

class GraphSyncJob(JobBase):
    def __init__(self, db_instance: Database):
        super().__init__("Neo4j Entity/Pricing Graph Sync", db_instance)

    def plan(self) -> None:
        print("Starting full Entity, Sequence, and Pricing sync from Postgres to Neo4j...")

    def pull_raw(self) -> List[Dict[str, Any]]:
        """Graph sync pulls from Postgres, not external APIs. Return a non-empty
        marker so JobBase.execute() proceeds to normalize→load."""
        return [{"source": "postgres"}]

    def normalize(self, raw_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return raw_data  # Pass-through; real work happens in load()

    def load(self, normalized_data: List[Dict[str, Any]]) -> None:
        """Dispatch all graph sync operations."""
        self._create_trading_day_index()
        self._sync_companies()
        self._sync_pricing()
        self._sync_social_and_entities()
        self._sync_macro_events()
        print("Synced chronological entity/price ontology complete.")
        
    def _create_trading_day_index(self):
        """Creates a continuous linked list of all trading days known to the database."""
        print("Initializing timeline nodes...")
        dates = self.db.fetch_all("SELECT DISTINCT date FROM daily_prices ORDER BY date ASC")
        
        if not dates:
            return
            
        for i, dt in enumerate(dates):
            date_str = dt['date'].strftime('%Y-%m-%d')
            # Ensure node exists
            graph.execute_write("""
                MERGE (t:TradingDay {date: $date})
            """, {"date": date_str})
            
            # Link to previous
            if i > 0:
                prev_str = dates[i-1]['date'].strftime('%Y-%m-%d')
                graph.execute_write("""
                    MATCH (prev:TradingDay {date: $prev_date})
                    MATCH (curr:TradingDay {date: $curr_date})
                    MERGE (prev)-[:NEXT_DAY]->(curr)
                """, {"prev_date": prev_str, "curr_date": date_str})

    def _sync_companies(self):
        """Syncs base company master data."""
        print("Syncing Companies...")
        companies = self.db.fetch_all("""
            SELECT l.figi, lsh.ticker, i.name, i.cik
            FROM listings l
            JOIN issuers i ON l.cik = i.cik
            JOIN listing_symbol_history lsh ON l.figi = lsh.figi
            WHERE lsh.end_date IS NULL
        """)
        for c in companies:
            graph.execute_write("""
                MERGE (co:Company {ticker: $ticker})
                SET co.name = $name, co.cik = $cik, co.figi = $figi
            """, c)

    def _sync_pricing(self):
        """Maps quantitative pricing rows onto the timeline as events attached to a Company."""
        print("Syncing Historical Pricing Activity...")
        prices = self.db.fetch_all("""
            SELECT dp.figi, dp.date, dp.open, dp.close, dp.high, dp.low, dp.volume, lsh.ticker
            FROM daily_prices dp
            JOIN listing_symbol_history lsh ON dp.figi = lsh.figi AND lsh.end_date IS NULL
        """)
        for p in prices:
            p_clean = {
                'ticker': p['ticker'],
                'date_str': p['date'].strftime('%Y-%m-%d'),
                'open': float(p['open']),
                'close': float(p['close']),
                'high': float(p['high']),
                'low': float(p['low']),
                'volume': int(p['volume']),
                'return_pct': round(((float(p['close']) - float(p['open'])) / float(p['open'])) * 100, 2) if float(p['open']) > 0 else 0.0
            }

            graph.execute_write("""
                MATCH (co:Company {ticker: $ticker})
                MATCH (td:TradingDay {date: $date_str})
                MERGE (pa:PriceAction {ticker: $ticker, date: $date_str})
                SET pa.open = $open, pa.close = $close, pa.volume = $volume, pa.return_pct = $return_pct
                MERGE (pa)-[:PRICES]->(co)
                MERGE (pa)-[:RECORDED_ON]->(td)
            """, p_clean)
            
    def _sync_social_and_entities(self):
        """
        The core logic: Extracts discrete Concept, Person, and Product nodes,
        and creates Semantic Chunks for Vector Embedding lookups.
        """
        print("Syncing Social Signals, Vectors, and Discrete Entities...")
        
        # Ensure Vector Index exists for text similarity lookups
        try:
            graph.execute_write("""
                CREATE VECTOR INDEX chunk_embeddings IF NOT EXISTS
                FOR (c:Chunk)
                ON (c.embedding)
                OPTIONS {indexConfig: {
                  `vector.dimensions`: 1536,
                  `vector.similarity_function`: 'cosine'
                }}
            """)
        except Exception as e:
            print("Vector index may already exist or error:", e)

        signals = self.db.fetch_all("""
            SELECT 
                rp.id as post_id, rp.author, rp.content, rp.source_time_utc, rp.embedding,
                ps.mention_symbol as ticker, ps.sentiment, ps.price_target, 
                ps.catalyst_event, ps.catalyst_urgency,
                ps.concepts, ps.people, ps.products
            FROM post_signals ps
            JOIN raw_posts rp ON ps.post_id = rp.id
            ORDER BY rp.source_time_utc ASC
        """)

        for sig in signals:
            td_str = sig['source_time_utc'].strftime('%Y-%m-%d')
            ticker = sig['ticker'].replace('$', '')
            sig['sentiment'] = float(sig['sentiment']) if sig['sentiment'] is not None else None
            sig['price_target'] = float(sig['price_target']) if sig['price_target'] is not None else None
            
            # 1. Base Post Node
            graph.execute_write("""
                MERGE (post:SocialPost {id: $post_id})
                SET post.author = $author, post.sentiment = $sentiment, post.price_target = $price_target, post.urgency = $catalyst_urgency
            """, sig)
            
            # Link to Timeline and Target Company
            graph.execute_write("""
                MATCH (post:SocialPost {id: $post_id})
                MERGE (td:TradingDay {date: $td_str})
                MERGE (post)-[:OCCURRED_ON]->(td)
            """, {"post_id": sig['post_id'], "td_str": td_str})
            
            graph.execute_write("""
                MATCH (post:SocialPost {id: $post_id})
                MATCH (co:Company {ticker: $ticker})
                MERGE (post)-[:MENTIONS_COMPANY {sentiment: $sentiment}]->(co)
            """, {"post_id": sig["post_id"], "ticker": ticker, "sentiment": sig["sentiment"]})

            # 2. Extract Discrete Entities from JSONArrays
            def _merge_entities(json_array, label, relation):
                if not json_array: return
                items = json.loads(json_array) if isinstance(json_array, str) else json_array
                for item in items:
                    name = str(item).strip().title()
                    if len(name) > 2:
                        graph.execute_write(f"""
                            MATCH (post:SocialPost {{id: $post_id}})
                            MERGE (e:{label} {{name: $name}})
                            MERGE (post)-[:{relation}]->(e)
                        """, {"post_id": sig["post_id"], "name": name})

            _merge_entities(sig["concepts"], "Concept", "DISCUSSES_CONCEPT")
            _merge_entities(sig["people"], "Person", "MENTIONS_PERSON")
            _merge_entities(sig["products"], "Product", "MENTIONS_PRODUCT")
            
            # 3. Handle Events
            if sig.get("catalyst_event"):
                event_name = str(sig["catalyst_event"]).strip()
                if len(event_name) > 2:
                    graph.execute_write("""
                        MATCH (post:SocialPost {id: $post_id})
                        MERGE (evt:CatalystEvent {name: $name})
                        SET evt.urgency = $urgency
                        MERGE (post)-[:ANTICIPATES_EVENT]->(evt)
                    """, {"post_id": sig["post_id"], "name": event_name, "urgency": sig["catalyst_urgency"]})

            # 4. Insert Semantic Text Chunks as Vector Nodes
            embedding_json = sig.get('embedding')
            if embedding_json:
                embedding = json.loads(embedding_json) if isinstance(embedding_json, str) else embedding_json
                if len(embedding) == 1536:
                    graph.execute_write("""
                        MATCH (post:SocialPost {id: $post_id})
                        MERGE (c:Chunk {source_id: $post_id})
                        SET c.text = $content, c.embedding = $embedding
                        MERGE (post)-[:HAS_CHUNK]->(c)
                    """, {"post_id": sig['post_id'], "content": sig['content'], "embedding": embedding})

    def _sync_macro_events(self):
        """Sync macro_events from Postgres → Neo4j as MacroEvent nodes.
        Links to Sector nodes, Company nodes (via affected_tickers), and TradingDay."""
        print("Syncing Macro Events to Neo4j...")

        events = self.db.fetch_all("""
            SELECT id, title, source, published_at, macro_category,
                   impact_direction, affected_tickers, affected_sectors,
                   key_figures, summary
            FROM macro_events
            ORDER BY published_at DESC
        """)

        for evt in events:
            pub_date = evt['published_at'].strftime('%Y-%m-%d') if evt['published_at'] else None

            # 1. MacroEvent node
            graph.execute_write("""
                MERGE (me:MacroEvent {id: $id})
                SET me.title = $title,
                    me.source = $source,
                    me.category = $category,
                    me.impact = $impact,
                    me.summary = $summary,
                    me.published = $pub_date
            """, {
                "id": evt["id"], "title": evt["title"], "source": evt["source"],
                "category": evt["macro_category"], "impact": evt["impact_direction"],
                "summary": evt["summary"], "pub_date": pub_date
            })

            # 2. Link to TradingDay timeline
            if pub_date:
                graph.execute_write("""
                    MATCH (me:MacroEvent {id: $id})
                    MERGE (td:TradingDay {date: $date})
                    MERGE (me)-[:OCCURRED_ON]->(td)
                """, {"id": evt["id"], "date": pub_date})

            # 3. Link to Sector nodes
            sectors = evt["affected_sectors"] if isinstance(evt["affected_sectors"], list) else json.loads(evt["affected_sectors"]) if evt["affected_sectors"] else []
            for sector in sectors:
                sector = str(sector).strip()
                if len(sector) > 1:
                    graph.execute_write("""
                        MATCH (me:MacroEvent {id: $id})
                        MERGE (s:Sector {name: $sector})
                        MERGE (me)-[:IMPACTS_SECTOR {direction: $impact}]->(s)
                    """, {"id": evt["id"], "sector": sector, "impact": evt["impact_direction"]})

            # 4. Link to Company nodes via affected_tickers
            tickers = evt["affected_tickers"] if isinstance(evt["affected_tickers"], list) else json.loads(evt["affected_tickers"]) if evt["affected_tickers"] else []
            for ticker in tickers:
                ticker = str(ticker).strip()
                if ticker and ticker != "*" and len(ticker) <= 6:
                    graph.execute_write("""
                        MATCH (me:MacroEvent {id: $id})
                        MATCH (co:Company {ticker: $ticker})
                        MERGE (me)-[:IMPACTS_COMPANY {direction: $impact}]->(co)
                    """, {"id": evt["id"], "ticker": ticker, "impact": evt["impact_direction"]})

            # 5. Link to key figures as Person nodes
            figures = evt["key_figures"] if isinstance(evt["key_figures"], list) else json.loads(evt["key_figures"]) if evt["key_figures"] else []
            for person in figures:
                person = str(person).strip().title()
                if len(person) > 2:
                    graph.execute_write("""
                        MATCH (me:MacroEvent {id: $id})
                        MERGE (p:Person {name: $name})
                        MERGE (me)-[:INVOLVES_PERSON]->(p)
                    """, {"id": evt["id"], "name": person})

            self.records_processed += 1

        print(f"Synced {len(events)} macro events to Neo4j.")

    def render_evidence(self) -> None:
        pass

if __name__ == "__main__":
    db = Database()
    job = GraphSyncJob(db)
    job.execute()
