"""Shadow compatibility vs compact DB (R4): PIT reader, exceptions, dedupe."""
import os, sys, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.pit import facts_asof
from asymx.facts_store import load_existing, context_hash
import psycopg
from psycopg.rows import tuple_row
from asymx import egress_guard as G

dsn = os.environ["NEON_DSN_COMPACT"]
print("SHADOW COMPAT REPORT")
conn = G.connect(dsn, row_factory=tuple_row, autocommit=True)
cur = conn.cursor()
for ticker in ["JAKK","ALOY","AMSC","KOPN","GYRE"]:
    row = cur.execute("SELECT cik FROM companies WHERE ticker=%s", (ticker,)).fetchone()
    if not row:
        print(ticker, "NOT FOUND"); continue
    sel, audit = facts_asof(dsn, row[0], dt.date(2026,12,17))
    print(ticker, "cik", row[0], "selected", len(sel), "available", audit["available_observations"])
# dedupe: hash recompute matches stored for sample
rows = cur.execute("""SELECT source_kind,cik,accession,taxonomy,tag,unit,period_start::text,
  period_end::text,fy,fp,form,frame,dimension_key,source_context_hash
  FROM facts_raw LIMIT 1000""").fetchall()
cols = ["source_kind","cik","accession","taxonomy","tag","unit","period_start","period_end",
        "fy","fp","form","frame","dimension_key"]
match = sum(1 for r in rows if context_hash(dict(zip(cols, r))) == r[-1])
print("hash_recompute_match", match, "/", len(rows))
existing = load_existing(dsn, rows[0][1])
print("load_existing_hashes", len(existing))
print("companies_total", cur.execute("SELECT COUNT(*) FROM companies").fetchone()[0])
print("companies_active", cur.execute("SELECT COUNT(*) FROM companies WHERE active").fetchone()[0])
