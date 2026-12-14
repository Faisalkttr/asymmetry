"""Idempotency harness — client condition 2.

Content-hashes the authoritative tables over BUSINESS columns (excluding ingest
metadata: raw_fact_id, ingested_at, run_id). Run `snapshot` before an identical
rerun and `compare` after. Zero deltas = idempotent. Snapshots persist in Neon so
no artifact download is needed between runs.

Covers: facts_raw, filings, facts_normalized, quarterly_revenue, companies, and
qualification_log (append-only: count grows, but latest verdict per cik must hold).
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store

MODE = (sys.argv[1] if len(sys.argv) > 1 else "snapshot").strip()
LABEL = (sys.argv[2] if len(sys.argv) > 2 else MODE).strip()

HASH = {
    "facts_raw": ("md5(string_agg(h, '|' ORDER BY h))",
                  "SELECT md5(cik||coalesce(source_context_hash,'')||coalesce(value::text,'')) h FROM facts_raw"),
    "filings": ("md5(string_agg(h, '|' ORDER BY h))",
                "SELECT md5(accession||coalesce(cik,'')||coalesce(form,'')||coalesce(filed::text,'')) h FROM filings"),
    "facts_normalized": ("md5(string_agg(h, '|' ORDER BY h))",
                         "SELECT md5(t::text) h FROM facts_normalized t"),
    "quarterly_revenue": ("md5(string_agg(h, '|' ORDER BY h))",
                          "SELECT md5(cik||period_start::text||period_end::text||coalesce(revenue::text,'')||coalesce(source,'')) h FROM quarterly_revenue"),
    "companies": ("md5(string_agg(h, '|' ORDER BY h))",
                  "SELECT md5(cik||coalesce(ticker,'')||coalesce(sic,'')||coalesce(active::text,'')||coalesce(reporting_continuity,'')||coalesce(screen_status,'')) h FROM companies"),
    "qualification_latest": ("md5(string_agg(h, '|' ORDER BY h))",
                             "SELECT md5(cik||coalesce(status,'')||coalesce(reason_code,'')) h FROM (SELECT DISTINCT ON (cik) cik, status, reason_code FROM qualification_log ORDER BY cik, id DESC) t"),
}
COUNT = {
    "facts_raw": "SELECT COUNT(*) n FROM facts_raw",
    "filings": "SELECT COUNT(*) n FROM filings",
    "quarterly_revenue": "SELECT COUNT(*) n FROM quarterly_revenue",
    "companies": "SELECT COUNT(*) n FROM companies",
    "qualification_log": "SELECT COUNT(*) n FROM qualification_log",
}


def capture():
    hashes, counts = {}, {}
    with store.conn(S.neon_dsn) as c:
        for name, (agg, src) in HASH.items():
            hashes[name] = c.execute(f"SELECT {agg} v FROM ({src}) s").fetchone()["v"]
        for name, q in COUNT.items():
            counts[name] = c.execute(q).fetchone()["n"]
    return hashes, counts


def main():
    hashes, counts = capture()
    if MODE == "snapshot":
        with store.conn(S.neon_dsn) as c:
            c.execute("INSERT INTO idempotency_snapshot(label, hashes, counts) VALUES(%s,%s,%s)",
                      (LABEL, json.dumps(hashes), json.dumps(counts)))
            c.commit()
        print(f"snapshot '{LABEL}' stored.")
        for k in hashes:
            print(f"  {k:<22} {hashes[k]}  ({counts.get(k, '-')} rows)")
        return

    with store.conn(S.neon_dsn) as c:
        prev = c.execute("""SELECT label, hashes, counts FROM idempotency_snapshot
                            ORDER BY id DESC LIMIT 1""").fetchone()
    if not prev:
        print("no prior snapshot; run `snapshot` first"); raise SystemExit(2)
    ph, pc = prev["hashes"], prev["counts"]
    if isinstance(ph, str): ph = json.loads(ph)
    if isinstance(pc, str): pc = json.loads(pc)

    print(f"=== IDEMPOTENCY: '{prev['label']}' -> now ===")
    bad = 0
    for k in HASH:
        same = ph.get(k) == hashes[k]
        if not same:
            bad += 1
        print(f"[{'OK' if same else 'CHANGED'}] {k}")
    print("\nrow counts (append-only tables may grow):")
    for k in COUNT:
        d = counts[k] - pc.get(k, 0)
        print(f"  {k:<22} {pc.get(k,0):>10,} -> {counts[k]:>10,}  ({d:+,})")
    print(f"\ncontent-hash changes: {bad} (qualification_log count may rise; its "
          f"latest-verdict hash must not).")
    if bad:
        raise SystemExit(1)
    print("IDEMPOTENT: authoritative content identical across rerun.")


if __name__ == "__main__":
    main()
