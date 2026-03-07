"""
Centralized OpenAI connector — singleton pattern like db.py and graph.py.

All LLM calls (sync, batch, embeddings) go through this module.
Model names are configured in ONE place so swaps are instant.
"""

import os
import json
import time
import tempfile
from typing import Any, Dict, List, Optional, Type
from dotenv import load_dotenv


# ── Model Configuration (change here, takes effect everywhere) ──────
CHAT_MODEL = "gpt-5-mini"
EMBEDDING_MODEL = "text-embedding-3-small"


class LLMConnector:
    """Singleton OpenAI client with sync, batch, and embedding methods."""

    def __init__(self):
        load_dotenv("/Users/trade/Documents/date_ingestion/.env")
        self.api_key = os.environ.get("OPENAI_API_KEY")
        self._client = None
        self._instructor_client = None

    @property
    def client(self):
        """Lazy-init raw OpenAI client."""
        if self._client is None:
            from openai import OpenAI
            if not self.api_key:
                raise RuntimeError("OPENAI_API_KEY not set in environment.")
            self._client = OpenAI(api_key=self.api_key)
        return self._client

    @property
    def instructor_client(self):
        """Lazy-init Instructor-wrapped client for Pydantic structured output."""
        if self._instructor_client is None:
            import instructor
            self._instructor_client = instructor.from_openai(self.client)
        return self._instructor_client

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    # ── Sync: single structured extraction via Instructor ───────────

    def extract(self, response_model: Type, text: str,
                system_prompt: str = "Extract the requested information.",
                model: Optional[str] = None) -> Any:
        """Single synchronous structured extraction. Returns a Pydantic model instance."""
        return self.instructor_client.chat.completions.create(
            model=model or CHAT_MODEL,
            response_model=response_model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text}
            ]
        )

    # ── Embeddings ──────────────────────────────────────────────────

    def embed(self, text: str, model: Optional[str] = None) -> List[float]:
        """Get embedding vector for a single text."""
        resp = self.client.embeddings.create(
            input=text,
            model=model or EMBEDDING_MODEL,
        )
        return resp.data[0].embedding

    def embed_json(self, text: str, model: Optional[str] = None) -> str:
        """Get embedding as JSON string (for Postgres storage)."""
        return json.dumps(self.embed(text, model))

    # ── Batch API: upload JSONL → poll → parse ──────────────────────

    def batch_extract(self, items: List[Dict[str, Any]],
                      json_schema: Dict[str, Any],
                      system_prompt: str,
                      model: Optional[str] = None,
                      poll_interval: int = 10,
                      max_wait: int = 900) -> Dict[str, Any]:
        """
        Submit a batch of extraction requests and return results.

        Args:
            items: list of dicts, each must have 'id' and 'text' keys
            json_schema: OpenAI response_format json_schema dict
            system_prompt: system prompt for extraction
            model: override model name (defaults to CHAT_MODEL)
            poll_interval: seconds between status checks
            max_wait: max seconds to wait

        Returns:
            dict mapping item 'id' -> parsed JSON result
        """
        use_model = model or CHAT_MODEL

        # 1. Build JSONL
        lines = []
        for item in items:
            lines.append(json.dumps({
                "custom_id": item["id"],
                "method": "POST",
                "url": "/v1/chat/completions",
                "body": {
                    "model": use_model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": item["text"]}
                    ],
                    "response_format": json_schema,
                }
            }))

        # 2. Upload
        with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False) as f:
            f.write("\n".join(lines))
            jsonl_path = f.name

        with open(jsonl_path, 'rb') as f:
            uploaded = self.client.files.create(file=f, purpose="batch")

        # 3. Create batch
        batch = self.client.batches.create(
            input_file_id=uploaded.id,
            endpoint="/v1/chat/completions",
            completion_window="24h",
        )
        print(f"[LLM] Batch {batch.id} created ({len(lines)} requests). Polling...")

        # 4. Poll
        elapsed = 0
        while elapsed < max_wait:
            batch = self.client.batches.retrieve(batch.id)
            if batch.status == "completed":
                done = batch.request_counts.completed
                total = batch.request_counts.total
                print(f"[LLM] Batch done ({done}/{total}).")
                break
            elif batch.status in ("failed", "expired", "cancelled"):
                raise RuntimeError(f"Batch {batch.id} ended: {batch.status}")
            time.sleep(poll_interval)
            elapsed += poll_interval
            if elapsed % 60 == 0:
                print(f"[LLM]   ...waiting ({elapsed}s, {batch.status})")
        else:
            raise RuntimeError(f"Batch {batch.id} timed out after {max_wait}s")

        # 5. Parse results
        result_file = self.client.files.content(batch.output_file_id)
        results: Dict[str, Any] = {}
        for line in result_file.text.strip().split("\n"):
            row = json.loads(line)
            cid = row["custom_id"]
            try:
                content = row["response"]["body"]["choices"][0]["message"]["content"]
                results[cid] = json.loads(content)
            except (KeyError, json.JSONDecodeError) as e:
                print(f"[LLM] Parse error for {cid}: {e}")

        # Cleanup
        try:
            os.unlink(jsonl_path)
        except OSError:
            pass

        return results


# ── Singleton ───────────────────────────────────────────────────────
llm = LLMConnector()
