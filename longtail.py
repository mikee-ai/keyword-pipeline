#!/usr/bin/env python3
"""DataForSEO Labs keyword_ideas -> Postgres -> top-1000 long-tail CSV."""
import csv
import json
import os
import sys
from base64 import b64encode

import httpx
import psycopg2

DFS_LOGIN = os.environ["DFS_LOGIN"]
DFS_PASSWORD = os.environ["DFS_PASSWORD"]
DFS_AUTH = b64encode(f"{DFS_LOGIN}:{DFS_PASSWORD}".encode()).decode()
PG_DSN = os.environ["PG_DSN"]

TARGET = 1000
MIN_WORDS = 3
OUTPUT = "longtail_1000.csv"

SEEDS = [
    "ai for small business",
    "ai chatbot development",
    "ai marketing automation",
]


def fetch_ideas(seeds, limit=1000, offset=0):
    r = httpx.post(
        "https://api.dataforseo.com/v3/dataforseo_labs/google/keyword_ideas/live",
        headers={"Authorization": f"Basic {DFS_AUTH}"},
        json=[
            {
                "keywords": seeds,
                "location_code": 2840,
                "language_code": "en",
                "limit": limit,
                "offset": offset,
                "order_by": ["keyword_info.search_volume,desc"],
            }
        ],
        timeout=180,
    )
    r.raise_for_status()
    d = r.json()
    if d["status_code"] != 20000:
        raise RuntimeError(f"DFS error: {d['status_message']}")
    res = d["tasks"][0]["result"]
    return (res[0].get("items") or []) if res else []


def normalize(item, seed_label):
    ki = item.get("keyword_info") or {}
    ci = ki.get("competition_index")
    if ci is None and ki.get("competition") is not None:
        ci = int(round(ki["competition"] * 100))
    return {
        "keyword": item["keyword"].strip().lower(),
        "seed": seed_label,
        "search_volume": ki.get("search_volume"),
        "cpc": ki.get("cpc"),
        "competition_index": ci,
        "low_top_bid": ki.get("low_top_of_page_bid"),
        "high_top_bid": ki.get("high_top_of_page_bid"),
        "monthly_searches": json.dumps(ki.get("monthly_searches") or []),
    }


def upsert_many(rows):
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
                    VALUES (%(keyword)s, %(seed)s, %(search_volume)s, %(cpc)s,
                            %(competition_index)s, %(low_top_bid)s, %(high_top_bid)s,
                            %(monthly_searches)s, NOW())
                    ON CONFLICT (keyword) DO UPDATE SET
                      search_volume = EXCLUDED.search_volume,
                      cpc = EXCLUDED.cpc,
                      competition_index = EXCLUDED.competition_index,
                      low_top_bid = EXCLUDED.low_top_bid,
                      high_top_bid = EXCLUDED.high_top_bid,
                      monthly_searches = EXCLUDED.monthly_searches,
                      fetched_at = NOW()
                    """,
                    r,
                )
                n += 1
    finally:
        conn.close()
    return n


def export_longtail_csv(path, target=1000, min_words=3):
    conn = psycopg2.connect(PG_DSN)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT keyword,
                       array_length(string_to_array(keyword, ' '), 1) AS words,
                       search_volume, cpc, competition_index,
                       low_top_bid, high_top_bid
                FROM keywords
                WHERE array_length(string_to_array(keyword, ' '), 1) >= %s
                ORDER BY search_volume DESC NULLS LAST,
                         array_length(string_to_array(keyword, ' '), 1) DESC,
                         keyword
                LIMIT %s
                """,
                (min_words, target),
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "keyword",
                "word_count",
                "search_volume",
                "cpc",
                "competition_index",
                "low_top_bid",
                "high_top_bid",
            ]
        )
        w.writerows(rows)
    return len(rows)


def main():
    label = "deep:ideas"
    seen = set()
    all_rows = []

    for seed in SEEDS:
        print(f"[fetch] seed='{seed}'")
        items = fetch_ideas([seed], limit=1000, offset=0)
        new = 0
        for it in items:
            kw = (it.get("keyword") or "").strip().lower()
            if kw and kw not in seen and len(kw) <= 200:
                seen.add(kw)
                all_rows.append(normalize(it, label))
                new += 1
        print(f"        -> {len(items)} items ({new} new after dedup)")

    longtail_count = sum(1 for r in all_rows if len(r["keyword"].split()) >= MIN_WORDS)
    print(f"[filter] {len(all_rows)} total -> {longtail_count} long-tail ({MIN_WORDS}+ words)")

    print(f"[store] upserting {len(all_rows)} rows...")
    n = upsert_many(all_rows)
    print(f"        -> {n} upserted")

    print(f"[export] writing top {TARGET} long-tail to {OUTPUT}...")
    count = export_longtail_csv(OUTPUT, TARGET, MIN_WORDS)
    print(f"        -> {count} rows in CSV")


if __name__ == "__main__":
    main()
