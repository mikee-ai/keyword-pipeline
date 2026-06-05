#!/usr/bin/env python3
"""Seed keyword -> Google autocomplete expansion -> DataForSEO volume -> Postgres."""
import asyncio
import json
import os
import string
import sys
from base64 import b64encode

import httpx
import psycopg2

DFS_LOGIN = os.environ["DFS_LOGIN"]
DFS_PASSWORD = os.environ["DFS_PASSWORD"]
DFS_AUTH = b64encode(f"{DFS_LOGIN}:{DFS_PASSWORD}".encode()).decode()
PG_DSN = os.environ["PG_DSN"]

QUESTION_PREFIXES = ["how to", "what is", "why", "when", "where", "best", "how do", "can i"]
MODIFIERS = [
    "near me", "free", "tool", "software", "service", "platform",
    "for small business", "2025", "2026", "vs", "alternative",
    "tutorial", "course", "examples", "guide", "company", "agency",
    "cost", "price", "review",
]


async def _autocomplete(client, q):
    try:
        r = await client.get(
            "https://suggestqueries.google.com/complete/search",
            params={"client": "firefox", "q": q, "hl": "en"},
            timeout=10,
        )
        if r.status_code == 200:
            return r.json()[1]
    except Exception:
        pass
    return []


async def expand_seed(seed: str) -> list[str]:
    queries = (
        [seed]
        + [f"{seed} {c}" for c in string.ascii_lowercase]
        + [f"{p} {seed}" for p in QUESTION_PREFIXES]
        + [f"{seed} {m}" for m in MODIFIERS]
    )
    async with httpx.AsyncClient() as client:
        batches = await asyncio.gather(*[_autocomplete(client, q) for q in queries])
    found = set()
    for b in batches:
        for kw in b:
            kw = kw.strip().lower()
            if kw and len(kw) <= 80:
                found.add(kw)
    return sorted(found)


def fetch_volumes(keywords: list[str]) -> list[dict]:
    rows = []
    for i in range(0, len(keywords), 1000):
        batch = keywords[i : i + 1000]
        r = httpx.post(
            "https://api.dataforseo.com/v3/keywords_data/google_ads/search_volume/live",
            headers={"Authorization": f"Basic {DFS_AUTH}"},
            json=[{"keywords": batch, "location_code": 2840, "language_code": "en"}],
            timeout=120,
        )
        r.raise_for_status()
        data = r.json()
        if data["status_code"] != 20000:
            raise RuntimeError(f"DFS error: {data['status_message']}")
        rows.extend(data["tasks"][0]["result"] or [])
    return rows


def store(seed: str, rows: list[dict]) -> int:
    conn = psycopg2.connect(PG_DSN)
    n = 0
    try:
        with conn, conn.cursor() as cur:
            for r in rows:
                cur.execute(
                    """
                    INSERT INTO keywords
                      (keyword, seed, search_volume, cpc, competition_index,
                       low_top_bid, high_top_bid, monthly_searches, fetched_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,NOW())
                    ON CONFLICT (keyword) DO UPDATE SET
                      seed = EXCLUDED.seed,
                      search_volume = EXCLUDED.search_volume,
                      cpc = EXCLUDED.cpc,
                      competition_index = EXCLUDED.competition_index,
                      low_top_bid = EXCLUDED.low_top_bid,
                      high_top_bid = EXCLUDED.high_top_bid,
                      monthly_searches = EXCLUDED.monthly_searches,
                      fetched_at = NOW()
                    """,
                    (
                        r["keyword"],
                        seed,
                        r.get("search_volume"),
                        r.get("cpc"),
                        r.get("competition_index"),
                        r.get("low_top_of_page_bid"),
                        r.get("high_top_of_page_bid"),
                        json.dumps(r.get("monthly_searches") or []),
                    ),
                )
                n += 1
    finally:
        conn.close()
    return n


def main():
    if len(sys.argv) < 2:
        print("usage: run.py <seed>", file=sys.stderr)
        sys.exit(1)
    seed = sys.argv[1].strip().lower()

    print(f"[1/3] expanding '{seed}' via Google autocomplete...")
    keywords = asyncio.run(expand_seed(seed))
    print(f"      -> {len(keywords)} unique phrases")
    if not keywords:
        print("no keywords found, aborting", file=sys.stderr)
        sys.exit(2)

    print(f"[2/3] fetching volumes from DataForSEO ({len(keywords)} keywords)...")
    rows = fetch_volumes(keywords)
    print(f"      -> {len(rows)} rows with volume data")

    print(f"[3/3] upserting to Postgres...")
    n = store(seed, rows)
    print(f"      -> {n} rows upserted")
    print(f"done. seed='{seed}'")


if __name__ == "__main__":
    main()
