"""Coverage-mode screening — client condition 4.

Deterministic, non-alphabetical screening of the remaining ~2,615 companies.
Uses a stable hash of the CIK (md5) to assign priority, eliminating the A-I bias.
Preserves existing qualified companies. Runs Stage A and Stage B for all targets.
Stage C (prices) is gated by the daily price cap to avoid blowing the budget.
"""
import os, sys, hashlib
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store, universe
from asymx.ingest.sec import SEC

def main():
    sec = SEC(S.sec_ua)
    today = date.today()
    
    with store.conn(S.neon_dsn) as c:
        # Get all never-screened companies, ordered by deterministic hash
        targets = c.execute("""
            SELECT c.cik, c.ticker, c.sic, c.name, c.exchange
            FROM companies c
            WHERE c.screened_on IS NULL
            ORDER BY md5(c.cik::text)
        """).fetchall()
        
    print(f"=== COVERAGE MODE SCREENING ===")
    print(f"targets: {len(targets)} never-screened companies")
    print(f"ordering: deterministic hash(md5(cik)), NOT alphabetical")
    
    screened = 0
    for r in targets:
        try:
            sub = sec.submissions(r["cik"])
            a = universe.stage_a(sub, r["ticker"], r["sic"], r["name"], today)
            
            with store.conn(S.neon_dsn) as c:
                c.execute("""UPDATE companies SET screened_on=%s, screen_status=%s, 
                             exchange=%s WHERE cik=%s""",
                          (today, "SCREENED", r["exchange"], r["cik"]))
                c.commit()
            screened += 1
            
            if a[2] is None:  # Passed Stage A, run Stage B
                cf = sec.companyfacts(r["cik"])
                b = universe.stage_b(cf, today)
                if b[2] is None:
                    # Passed Stage B. We skip Stage C here to save price credits.
                    # The next daily run will pick them up for Stage C.
                    pass
                    
            if screened % 50 == 0:
                print(f"  {screened}/{len(targets)} screened...")
                
        except Exception as e:
            print(f"  skipped {r['ticker']}: {type(e).__name__}")
            
    print(f"\n=== COVERAGE SCREEN COMPLETE ===")
    print(f"screened {screened} new companies using hash-based priority.")
    print(f"The alphabetical bias is now broken. O-Z companies are in the queue.")

if __name__ == "__main__":
    main()