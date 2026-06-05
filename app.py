"""Keyword pipeline HTTP API.

Auth: Authorization: Bearer <API_KEY>

Endpoints:
  GET  /                — public info banner
  GET  /healthz         — liveness + DB connectivity
  GET  /v1/expand       — run a seed (?seed=X&method=auto|labs&format=json|csv)
  GET  /v1/keywords     — query stored keywords (?seed=X&min_words=3&limit=1000&format=json|csv)
"""
import asyncio
import csv
import io
import os
import secrets

import psycopg2
from fastapi import FastAPI, Header, HTTPException, Query, Response

import run
import longtail

API_KEY = os.environ["API_KEY"]
PG_DSN = os.environ["PG_DSN"]

app = FastAPI(title="keyword-pipeline", version="1.0")


def check_auth(authorization: str | None):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    if not secrets.compare_digest(authorization[7:], API_KEY):
        raise HTTPException(status_code=403, detail="invalid token")


@app.get("/")
def root():
    return {"service": "keyword-pipeline", "version": "1.0", "auth": "Bearer <API_KEY>"}


@app.get("/healthz")
def healthz():
    try:
        conn = psycopg2.connect(PG_DSN)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM keywords")
            (total,) = cur.fetchone()
        conn.close()
        return {"ok": True, "db": True, "keyword_count": total}
    except Exception as e:
        return {"ok": False, "db": False, "error": str(e)}


@app.get("/v1/expand")
def expand(
    seed: str = Query(..., min_length=2, max_length=80),
    method: str = Query("auto", pattern="^(auto|labs)$"),
    format: str = Query("json", pattern="^(json|csv)$"),
    authorization: str | None = Header(None),
):
    check_auth(authorization)
    seed = seed.strip().lower()

    if method == "labs":
        items = longtail.fetch_ideas([seed], limit=1000, offset=0)
        rows = [longtail.normalize(it, seed) for it in items]
        longtail.upsert_many(rows)
        count = len(rows)
    else:
        keywords = asyncio.run(run.expand_seed(seed))
        api_rows = run.fetch_volumes(keywords)
        run.store(seed, api_rows)
        count = len(api_rows)

    if format == "csv":
        return _seed_csv(seed)
    return {"seed": seed, "method": method, "count": count}


@app.get("/v1/keywords")
def list_keywords(
    seed: str | None = Query(None, max_length=80),
    min_words: int = Query(1, ge=1, le=10),
    limit: int = Query(1000, ge=1, le=10000),
    format: str = Query("json", pattern="^(json|csv)$"),
    authorization: str | None = Header(None),
):
    check_auth(authorization)

    conn = psycopg2.connect(PG_DSN)
    try:
        with conn.cursor() as cur:
            where = ["array_length(string_to_array(keyword, ' '), 1) >= %s"]
            params: list = [min_words]
            if seed:
                where.append("seed = %s")
                params.append(seed.strip().lower())
            sql = f"""
                SELECT keyword,
                       array_length(string_to_array(keyword, ' '), 1) AS words,
                       search_volume, cpc, competition_index,
                       low_top_bid, high_top_bid
                FROM keywords
                WHERE {' AND '.join(where)}
                ORDER BY search_volume DESC NULLS LAST, keyword
                LIMIT %s
            """
            params.append(limit)
            cur.execute(sql, params)
            rows = cur.fetchall()
    finally:
        conn.close()

    if format == "csv":
        return _rows_csv(rows)

    return {
        "count": len(rows),
        "items": [
            {
                "keyword": r[0],
                "word_count": r[1],
                "search_volume": r[2],
                "cpc": float(r[3]) if r[3] is not None else None,
                "competition_index": r[4],
                "low_top_bid": float(r[5]) if r[5] is not None else None,
                "high_top_bid": float(r[6]) if r[6] is not None else None,
            }
            for r in rows
        ],
    }


def _seed_csv(seed: str):
    conn = psycopg2.connect(PG_DSN)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT keyword, search_volume, cpc, competition_index
                FROM keywords WHERE seed = %s
                ORDER BY search_volume DESC NULLS LAST, keyword
                """,
                (seed,),
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["keyword", "search_volume", "cpc", "competition_index"])
    w.writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv")


def _rows_csv(rows):
    buf = io.StringIO()
    w = csv.writer(buf)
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
    return Response(buf.getvalue(), media_type="text/csv")
