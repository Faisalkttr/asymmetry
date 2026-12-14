"""Coverage-bias report — mandatory disclosure before Phase 2.

Quantifies who got screened/qualified vs the full pool, by exchange, SIC division,
and ticker prefix — exposing the alphabetical-prefix sampling bias. DB-only.

Output is written to both stdout (Actions log) and `coverage_bias_report.txt`
(uploaded as a workflow artifact).
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store


def q(sql, params=None):
    with store.conn(S.neon_dsn) as c:
        return c.execute(sql, params).fetchall()


def main():
    lines = []

    def out(s=""):
        print(s)
        lines.append(s)

    tot = q("SELECT COUNT(*) n FROM companies")[0]["n"]
    screened = q("SELECT COUNT(DISTINCT cik) n FROM qualification_log")[0]["n"]
    active = q("SELECT COUNT(*) n FROM companies WHERE active")[0]["n"]
    out(f"pool={tot:,}  screened={screened:,} ({screened/tot:.1%})  "
        f"never_screened={tot-screened:,}  active={active}")

    out("\n--- by exchange ---")
    for r in q("""SELECT COALESCE(exchange,'?') ex, COUNT(*) pool,
                         COUNT(*) FILTER (WHERE active) act
                  FROM companies GROUP BY 1 ORDER BY pool DESC"""):
        out(f"  {r['ex']:<10} pool={r['pool']:<6} active={r['act']}")

    out("\n--- by SIC 2-digit (top 15 pool) ---")
    for r in q("""SELECT LEFT(sic,2) sic, COUNT(*) pool,
                         COUNT(*) FILTER (WHERE active) act
                  FROM companies WHERE sic IS NOT NULL
                  GROUP BY 1 ORDER BY pool DESC LIMIT 15"""):
        out(f"  SIC {r['sic']}  pool={r['pool']:<6} active={r['act']}")

    out("\n--- ticker first-letter: screened vs pool (alphabetical bias) ---")
    rows = q("""SELECT LEFT(ticker,1) L,
                       COUNT(*) pool,
                       COUNT(*) FILTER (WHERE screened) scr
                FROM (SELECT c.ticker,
                             EXISTS(SELECT 1 FROM qualification_log q WHERE q.cik=c.cik) screened
                      FROM companies c) t
                GROUP BY 1 ORDER BY 1""")
    max_scr = max((x["scr"] for x in rows), default=1) or 1
    for r in rows:
        bar = "#" * int(40 * r["scr"] / max_scr)
        out(f"  {r['l']}  {r['scr']:>5}/{r['pool']:<5} {bar}")

    out("\nDISCLOSURE: up to 2026-12-14 the candidate queue was ordered by ticker, so the")
    out("earlier screened slice is an alphabetical prefix of the pool, and the active")
    out("universe was largely drawn from it. New screening is ordered by md5(cik).")
    out("The active universe is NOT a representative sample. Phase 2 peer")
    out("normalization must state this limitation; record it in the decision log.")

    # Write the report to a file for the workflow artifact upload.
    report_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "coverage_bias_report.txt")
    with open(report_path, "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"\nreport written to {report_path}")


if __name__ == "__main__":
    main()
