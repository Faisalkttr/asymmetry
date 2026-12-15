"""READ-ONLY archive readiness check. Deletes and writes nothing.

Per candidate cut year: rows and estimated MiB that would be archived, how many of those are
old periods RE-REPORTED in recent filings (comparatives), survival-tag rows, quarantined
rows, and impossible (future) period_end dates. Use it to choose the cut year.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import date
from asymx.config import S
from asymx import store, storage_guard
from asymx.ingest.sec import SURVIVAL_TAGS

MIB = storage_guard.MIB


def main():
    today = date.today()
    with store.conn(S.neon_dsn) as c:
        c.execute("SET TRANSACTION READ ONLY")
        tot = c.execute("""SELECT COUNT(*) n, pg_relation_size('facts_raw') + pg_indexes_size('facts_raw') b
                           FROM facts_raw""").fetchone()
        per_row = tot["b"] / max(tot["n"], 1)
        db = c.execute("SELECT pg_database_size(current_database()) b").fetchone()["b"]
        print(f"DB {storage_guard.describe(db)} · facts_raw {tot['n']:,} rows · {per_row:,.0f} bytes/row")
        print("\nimpossible period_end (> 1 year in the future) — quarantine candidates:")
        for r in c.execute("""SELECT raw_fact_id, cik, tag, period_end, filed_at, accession, value
                              FROM facts_raw WHERE period_end > %s ORDER BY period_end""",
                           (date(today.year + 1, today.month, 1),)).fetchall():
            print("  ", dict(r))
        print(f"\n{'cut (period_end <)':<20}{'rows':>11}{'est MiB':>10}{'survival':>10}"
              f"{'quarant.':>9}{'filed<3y ago':>14}{'companies':>10}")
        recent = date(today.year - 3, today.month, 1)
        for y in (2012, 2014, 2015, 2016, 2017, 2018, 2019, 2020):
            r = c.execute("""SELECT COUNT(*) n,
                                    COUNT(*) FILTER (WHERE tag = ANY(%s)) sv,
                                    COUNT(*) FILTER (WHERE quarantined) q,
                                    COUNT(*) FILTER (WHERE filed_at >= %s) rec,
                                    COUNT(DISTINCT cik) ciks
                             FROM facts_raw WHERE period_end < %s""",
                          (sorted(SURVIVAL_TAGS), recent, date(y, 1, 1))).fetchone()
            print(f"{y:<20}{r['n']:>11,}{r['n']*per_row/MIB:>10.1f}{r['sv']:>10,}"
                  f"{r['q']:>9,}{r['rec']:>14,}{r['ciks']:>10,}")
        print("\n'filed<3y ago' = archived-period rows that a recent filing re-reported. They are the")
        print("rows a PIT lookup for a recent as-of date could still see; compare against the")
        print("live (post-cut) copy before choosing the cut year.")
        print("\nDeleting frees pages for REUSE (after a plain VACUUM); the file itself does not shrink.")


if __name__ == "__main__":
    main()
