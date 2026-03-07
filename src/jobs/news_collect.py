import hashlib
import json
from typing import Dict, Any, List
from datetime import datetime, timezone
from dateutil import parser as dateparser

from src.core.job_base import JobBase
from src.core.obsidian import ObsidianVault
from src.core.llm import llm


MACRO_QUERIES = [
    "federal reserve interest rate decision",
    "CPI inflation report US",
    "GDP growth economic data",
    "US tariffs trade policy impact",
    "geopolitical risk stock market",
    "jobs report unemployment claims",
    "treasury yields bond market",
    "earnings season stock market outlook",
]

MACRO_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "macro_analysis",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "macro_category": {
                    "type": "string",
                    "enum": ["MONETARY_POLICY", "FISCAL", "TRADE", "GEOPOLITICAL",
                             "LABOR", "INFLATION", "EARNINGS", "OTHER"]
                },
                "impact_direction": {
                    "type": "string",
                    "enum": ["BULLISH", "BEARISH", "NEUTRAL"]
                },
                "affected_tickers": {"type": "array", "items": {"type": "string"}},
                "affected_sectors": {"type": "array", "items": {"type": "string"}},
                "key_figures": {"type": "array", "items": {"type": "string"}},
                "summary": {"type": "string"}
            },
            "required": ["macro_category", "impact_direction", "affected_tickers",
                         "affected_sectors", "key_figures", "summary"],
            "additionalProperties": False
        }
    }
}

SYSTEM_PROMPT = (
    "You are a macro-financial analyst. Extract structured market signals "
    "from this news article. Be precise about affected tickers and sectors. "
    'Use ["*"] for affected_tickers when the impact is broad market.'
)


class NewsCollectJob(JobBase):
    def __init__(self, db_instance):
        super().__init__("Macro News Collect", db_instance)
        self.vault = ObsidianVault()

    def plan(self) -> None:
        print(f"[{self.job_name}] Planning macro news collection across {len(MACRO_QUERIES)} query themes...")

    def pull_raw(self) -> List[Dict[str, Any]]:
        import os
        import requests
        from dotenv import load_dotenv

        load_dotenv("/Users/trade/Documents/date_ingestion/.env")

        api_key = os.environ.get("BRAVE_API_KEY")
        if not api_key:
            cred_path = "/Users/trade/.openclaw/credentials/web.env"
            if os.path.exists(cred_path):
                with open(cred_path) as f:
                    for line in f:
                        if line.startswith("BRAVE_API_KEY="):
                            api_key = line.strip().split("=", 1)[1]

        if not api_key:
            print(f"[{self.job_name}] WARNING: BRAVE_API_KEY not found. Skipping.")
            return []

        print(f"[{self.job_name}] Pulling macro news from Brave News API...")
        headers = {"Accept": "application/json", "X-Subscription-Token": api_key}

        seen_urls: set = set()
        raw_data: List[Dict[str, Any]] = []

        for query in MACRO_QUERIES:
            try:
                resp = requests.get(
                    "https://api.search.brave.com/res/v1/news/search",
                    headers=headers,
                    params={"q": query, "count": 5, "freshness": "pw"},
                    timeout=10,
                )
                resp.raise_for_status()
                for item in resp.json().get("results", []):
                    url = item.get("url", "")
                    if not url or url in seen_urls:
                        continue
                    seen_urls.add(url)

                    page_age = item.get("page_age")
                    published_at = dateparser.parse(page_age) if page_age else datetime.now(timezone.utc)
                    source = item.get("meta_url", {}).get("hostname", "unknown")
                    description = item.get("description", "")
                    extra = item.get("extra_snippets", [])
                    full_text = description + "\n\n" + "\n".join(extra) if extra else description

                    raw_data.append({
                        "id": hashlib.sha256(url.encode()).hexdigest()[:16],
                        "title": item.get("title", ""),
                        "url": url,
                        "source": source,
                        "published_at": published_at.isoformat() if published_at else datetime.now(timezone.utc).isoformat(),
                        "description": description,
                        "full_text": full_text,
                        "query_theme": query,
                    })
            except Exception as e:
                print(f"[{self.job_name}] Error fetching '{query}': {e}")

        print(f"[{self.job_name}] Pulled {len(raw_data)} unique articles across {len(MACRO_QUERIES)} themes.")
        return raw_data

    def normalize(self, raw_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not llm.available:
            print(f"[{self.job_name}] No OPENAI_API_KEY — keyword fallback.")
            return self._keyword_fallback(raw_data)

        try:
            # Build batch items: each needs 'id' and 'text'
            batch_items = [
                {"id": a["id"], "text": f"Title: {a['title']}\n\n{a['full_text']}"}
                for a in raw_data
            ]

            print(f"[{self.job_name}] Submitting {len(batch_items)} articles to OpenAI Batch API...")
            results = llm.batch_extract(
                items=batch_items,
                json_schema=MACRO_SCHEMA,
                system_prompt=SYSTEM_PROMPT,
            )

            # Map results back
            for article in raw_data:
                a = results.get(article["id"])
                if a:
                    article["macro_category"] = a.get("macro_category", "OTHER")
                    article["impact_direction"] = a.get("impact_direction", "NEUTRAL")
                    article["affected_tickers"] = json.dumps(a.get("affected_tickers", ["*"]))
                    article["affected_sectors"] = json.dumps(a.get("affected_sectors", []))
                    article["key_figures"] = json.dumps(a.get("key_figures", []))
                    article["summary"] = a.get("summary", article["title"])
                else:
                    self._apply_defaults(article)

            print(f"[{self.job_name}] Enriched {len(results)}/{len(raw_data)} via batch.")
            return raw_data

        except Exception as e:
            print(f"[{self.job_name}] Batch failed: {e}. Using keyword fallback.")
            return self._keyword_fallback(raw_data)

    def _apply_defaults(self, article: Dict[str, Any]) -> None:
        article["macro_category"] = "OTHER"
        article["impact_direction"] = "NEUTRAL"
        article["affected_tickers"] = json.dumps(["*"])
        article["affected_sectors"] = json.dumps([])
        article["key_figures"] = json.dumps([])
        article["summary"] = article["title"]

    def _keyword_fallback(self, raw_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        for article in raw_data:
            text = (article["title"] + " " + article.get("full_text", "")).lower()
            if any(w in text for w in ["fed", "fomc", "interest rate", "monetary", "powell"]):
                article["macro_category"] = "MONETARY_POLICY"
            elif any(w in text for w in ["cpi", "inflation", "consumer price"]):
                article["macro_category"] = "INFLATION"
            elif any(w in text for w in ["tariff", "trade war", "import duty"]):
                article["macro_category"] = "TRADE"
            elif any(w in text for w in ["gdp", "growth", "recession"]):
                article["macro_category"] = "FISCAL"
            elif any(w in text for w in ["jobs", "unemployment", "nonfarm", "labor"]):
                article["macro_category"] = "LABOR"
            elif any(w in text for w in ["earnings", "revenue", "profit"]):
                article["macro_category"] = "EARNINGS"
            else:
                article["macro_category"] = "OTHER"

            if any(w in text for w in ["cut", "boost", "rally", "surge", "bullish"]):
                article["impact_direction"] = "BULLISH"
            elif any(w in text for w in ["hike", "crash", "plunge", "bearish", "risk"]):
                article["impact_direction"] = "BEARISH"
            else:
                article["impact_direction"] = "NEUTRAL"

            article["affected_tickers"] = json.dumps(["*"])
            article["affected_sectors"] = json.dumps([])
            article["key_figures"] = json.dumps([])
            article["summary"] = article["title"]
        return raw_data

    def load(self, normalized_data: List[Dict[str, Any]]) -> None:
        print(f"[{self.job_name}] Loading {len(normalized_data)} macro events...")
        now = datetime.now(timezone.utc)

        for data in normalized_data:
            payload_hash = self.generate_hash(data)
            self.db.execute("""
                INSERT INTO macro_events
                    (id, title, url, source, published_at, description,
                     macro_category, impact_direction, affected_tickers, affected_sectors,
                     key_figures, summary, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (id) DO UPDATE SET
                    macro_category = EXCLUDED.macro_category,
                    impact_direction = EXCLUDED.impact_direction,
                    affected_tickers = EXCLUDED.affected_tickers,
                    affected_sectors = EXCLUDED.affected_sectors,
                    key_figures = EXCLUDED.key_figures,
                    summary = EXCLUDED.summary,
                    payload_sha256 = EXCLUDED.payload_sha256
            """, (
                data["id"], data["title"], data["url"], data["source"],
                data["published_at"], data["description"],
                data["macro_category"], data["impact_direction"],
                data["affected_tickers"], data["affected_sectors"],
                data["key_figures"], data["summary"],
                self.trace_id, now, payload_hash
            ))
            self.records_processed += 1

    def render_evidence(self) -> None:
        print(f"[{self.job_name}] Rendering macro evidence to Obsidian...")
        events = self.db.fetch_all("""
            SELECT id, title, url, source, published_at, macro_category,
                   impact_direction, affected_tickers, affected_sectors,
                   key_figures, summary
            FROM macro_events WHERE trace_id = %s
        """, (self.trace_id,))

        for evt in events:
            filename = f"macro_{evt['id']}.md"
            frontmatter = {
                "type": "macro_event",
                "category": evt["macro_category"],
                "impact": evt["impact_direction"],
                "source": evt["source"],
                "published": evt["published_at"].isoformat() if evt["published_at"] else "",
                "trace_id": self.trace_id,
            }

            tickers = evt["affected_tickers"] if isinstance(evt["affected_tickers"], list) else json.loads(evt["affected_tickers"]) if evt["affected_tickers"] else []
            sectors = evt["affected_sectors"] if isinstance(evt["affected_sectors"], list) else json.loads(evt["affected_sectors"]) if evt["affected_sectors"] else []
            figures = evt["key_figures"] if isinstance(evt["key_figures"], list) else json.loads(evt["key_figures"]) if evt["key_figures"] else []

            content = f"# {evt['title']}\n\n"
            content += f"**Source:** [{evt['source']}]({evt['url']})\n\n"
            content += f"**Category:** {evt['macro_category']} | **Impact:** {evt['impact_direction']}\n\n"
            content += f"**Summary:** {evt['summary']}\n\n"
            if tickers and tickers != ["*"]:
                content += f"**Affected Tickers:** {', '.join(tickers)}\n\n"
            if sectors:
                content += f"**Affected Sectors:** {', '.join(sectors)}\n\n"
            if figures:
                content += f"**Key Figures:** {', '.join(figures)}\n\n"

            self.vault.write_evidence(filename, frontmatter, content)
