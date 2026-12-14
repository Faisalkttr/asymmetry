"""Coverage-bias report — mandatory disclosure before Phase 2.

Quantifies who got screened/qualified vs the full pool, by exchange, SIC division,
and ticker prefix — exposing the alphabetical-prefix sampling bias. DB-only.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store


def q(sql, params=None):
    with store.conn(S.neon_dsn) as c:
        return c.execute(sql, params).fetchall()


def main():
    tot = q("SELECT COUNT(*) n FROM companies")[0]["n"]
    screened = q("SELECT COUNT(DISTINCT cik) n FROM qualification_log")[0]["n"]
    active = q("SELECT COUNT(*) n FROM companies WHERE active")[0]["n"]
    print(f"pool={tot:,}  screened={screened:,} ({screened/tot:.1%})  "
          f"never_screened={tot-screened:,}  active={active}")

    print("\n--- by exchange ---")
    for r in q("""SELECT COALESCE(exchange,'?') ex, COUNT(*) pool,
                         COUNT(*) FILTER (WHERE active) act
                  FROM companies GROUP BY 1 ORDER BY pool DESC"""):
        print(f"  {r['ex']:<10} pool={r['pool']:<6} active={r['act']}")

    print("\n--- by SIC 2-digit (top 15 pool) ---")
    for r in q("""SELECT LEFT(sic,2) sic, COUNT(*) pool,
                         COUNT(*) FILTER (WHERE active) act
                  FROM companies WHERE sic IS NOT NULL
                  GROUP BY 1 ORDER BY pool DESC LIMIT 15"""):
        print(f"  SIC {r['sic']}  pool={r['pool']:<6} active={r['act']}")

    print("\n--- ticker first-letter: screened vs pool (alphabetical bias) ---")
    rows = q("""SELECT LEFT(ticker,1) L,
                       COUNT(*) pool,
                       COUNT(*) FILTER (WHERE screened) scr
                FROM (SELECT c.ticker,
                             EXISTS(SELECT 1 FROM qualification_log q WHERE q.cik=c.cik) screened
                      FROM companies c) t
                GROUP BY 1 ORDER BY 1""")
    for r in rows:
        bar = "#" * int(40 * r["scr"] / max(x["scr"] for x in rows))
        print(f"  {r['l']}  {r['scr']:>5}/{r['pool']:<5} {bar}")

    print("\nDISCLOSURE: the candidate queue orders (screened_on IS NULL) DESC, ticker,")
    print("so the screened slice is an alphabetical prefix of the pool, and the active")
    print("universe is drawn from it. This is NOT a representative sample. Phase 2 peer")
    print("normalization must state this limitation; record it in the decision log.")


if __name__ == "__main__":
    main()
