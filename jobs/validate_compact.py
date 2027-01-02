"""Validate compact DB (R4 gate): counts, quarantine, tags, PIT sample."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import psycopg
from psycopg.rows import tuple_row
from asymx import egress_guard as G

conn = G.connect(os.environ["NEON_DSN_COMPACT"], row_factory=tuple_row, autocommit=True)
cur = conn.cursor()
q = lambda sql: cur.execute(sql).fetchone()[0]
print("COMPACT VALIDATION REPORT")
print("total", q("SELECT COUNT(*) FROM facts_raw"))
print("active_scope", q("""SELECT COUNT(*) FROM facts_raw f JOIN companies c ON c.cik=f.cik
  WHERE c.active AND f.filed_at<='2026-12-17'"""))
print("inactive", q("""SELECT COUNT(*) FROM facts_raw f LEFT JOIN companies c ON c.cik=f.cik
  WHERE c.cik IS NULL OR NOT c.active"""))
print("quarantined", q("SELECT COUNT(*) FROM facts_raw WHERE quarantined"))
print("tags", q("SELECT COUNT(DISTINCT tag) FROM facts_raw"))
print("companies", q("SELECT COUNT(*) FROM companies"))
print("size_mb", float(q("SELECT pg_database_size(current_database())/1e6")))
# PIT sample: GYRE CFO restated leg visible only after 2026-11-06
print("gyre_pit_before", q("""SELECT COUNT(*) FROM facts_raw WHERE cik='1124105'
  AND tag='NetCashProvidedByUsedInOperatingActivities' AND accession='0001193125-26-450334'
  AND filed_at<='2026-11-05'"""))
print("gyre_pit_after", q("""SELECT COUNT(*) FROM facts_raw WHERE cik='1124105'
  AND tag='NetCashProvidedByUsedInOperatingActivities' AND accession='0001193125-26-450334'
  AND filed_at<='2026-12-17'"""))
