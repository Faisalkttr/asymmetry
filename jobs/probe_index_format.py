"""Definitive answer: which daily-index files exist, and what company.idx actually contains."""
import os, sys, requests
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from asymx.config import S

BASE = "https://www.sec.gov/Archives/edgar/daily-index/2026/QTR4/"
H = {"User-Agent": S.sec_ua}


def main():
    for name in ("index.json", ""):
        r = requests.get(BASE + name, headers=H, timeout=30)
        print(f"--- listing {name or '(html)'}: {r.status_code} {len(r.content)} bytes")
        if r.status_code == 200:
            t = r.text
            for line in t.splitlines():
                if "20261211" in line or "20261204" in line:
                    print("   ", line.strip()[:200])
            break

    for fname in ("company.20261211.idx", "master.20261204.idx"):
        r = requests.get(BASE + fname, headers=H, timeout=30)
        t = r.text if r.status_code == 200 else ""
        print(f"\n--- {fname}: {r.status_code} type={r.headers.get('Content-Type')} "
              f"bytes={len(r.content)}")
        if not t:
            continue
        print(f"    pipes={t.count('|')} tabs={t.count(chr(9))} lines={len(t.splitlines())}")
        for i, line in enumerate(t.splitlines()[:30]):
            print(f"    {i:2d} {line[:170]!r}")


if __name__ == "__main__":
    main()