"""Re-derive each adjudicated golden-set company's status and continuity; fail on drift."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S
from asymx import store


def main():
    with store.conn(S.neon_dsn) as c:
        rows = c.execute("""SELECT cik, ticker, bucket, verdict, expected_status,
                                   expected_continuity FROM golden_set
                            WHERE verdict IS NOT NULL""").fetchall()
        pending = c.execute("SELECT COUNT(*) n FROM golden_set WHERE verdict IS NULL").fetchone()["n"]
    if not rows:
        print(f"golden_check: no adjudicated rows yet ({pending} awaiting verdicts). Nothing to guard.")
        return
    bad = 0
    for r in rows:
        with store.conn(S.neon_dsn) as c:
            cur_status = c.execute("""SELECT status FROM qualification_log
                                      WHERE cik=%s ORDER BY id DESC LIMIT 1""", (r["cik"],)).fetchone()
            cur_cont = c.execute("SELECT reporting_continuity FROM companies WHERE cik=%s",
                                 (r["cik"],)).fetchone()
        cs = cur_status["status"] if cur_status else None
        cc = cur_cont["reporting_continuity"] if cur_cont else None
        ok_s = (r["expected_status"] in (None, "", cs))
        ok_c = (r["expected_continuity"] in (None, "", cc))
        if not (ok_s and ok_c):
            bad += 1
            print(f"DRIFT {r['ticker']} [{r['bucket']}]: status {cs} (expected {r['expected_status']}), "
                  f"continuity {cc} (expected {r['expected_continuity']})")
    print(f"golden_check: {len(rows)} adjudicated, {bad} drifted, {pending} pending")
    if bad:
        raise SystemExit(1)


if __name__ == "__main__":
    main()