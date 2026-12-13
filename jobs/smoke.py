"""Connectivity + pipeline sanity. Reads only, except ONE price credit."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, pit
from asymx.ingest.sec import SEC, raw_fact_rows
from asymx.ingest.prices import twelvedata_call

CIK = "6201"   # AAL


def main():
    print("db counts:", store.counts(S.neon_dsn))
    sec = SEC(S.sec_ua)
    sub = sec.submissions(CIK)
    forms = sub.get("filings", {}).get("recent", {}).get("form") or []
    print(f"sec submissions ok · {len(forms)} recent filings · entityType={sub.get('entityType')}")
    cf = sec.companyfacts(CIK)
    p = raw_fact_rows(CIK, cf)
    print(f"raw_fact_rows: source={p['source_count']} rows={len(p['rows'])} skipped={p['skipped']}")
    rows, msg, meta = twelvedata_call("AAL")
    print(f"twelvedata: {len(rows or [])} bars · msg={msg!r} · currency={(meta or {}).get('currency')}")
    sel, audit = pit.facts_asof(S.neon_dsn, CIK, "2026-12-13")
    print(f"pit: {len(sel)} economic keys · excluded={len(audit['excluded'])}")
    print("SMOKE OK")


if __name__ == "__main__":
    main()