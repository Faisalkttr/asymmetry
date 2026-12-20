"""Layer A TEXT snapshot: MD&A and Risk Factors from each company's latest 10-K
and 10-Q, pulled straight from SEC EDGAR.

NEON-FREE BY DESIGN: this job imports no asymx.store / facts_source / snapshot
module and opens no database connection. Output lives only in layer_a_text/.
It therefore consumes none of the Neon allowance and none of the storage
ceiling. EDGAR is public and free; we declare a contact UA and stay under
~8 requests/second.

Immutability: a record file is write-once. Re-extracting the same accession
with identical content is UNCHANGED; different content for the same accession
raises TextSnapshotIntegrityError. Detection re-hashes the record AS IT NOW
SITS ON DISK — trusting the sha256 field stored inside the file would let a
tampered file pass, because tampering does not rewrite that field.

A violation is FATAL, not a per-company error: it propagates out of main()
before the manifest is regenerated. Swallowing it would let the job rewrite
manifest.json without the tampered company, i.e. accept the tampering by
omission. Transient failures (network, malformed JSON, missing keys) remain
counted per company in summary["errors"] and never silent.

Sections are extracted by SEC item markers. A missing section is recorded as
None with a reason; it is never replaced by an empty string pretending to be
content, and never estimated.
"""
from __future__ import annotations
import hashlib, json, os, re, sys, time
import urllib.request
from html.parser import HTMLParser

BATCH_20 = [
    ("KOPN", 771266, "grant/R&D revenue composition; FY2018 restatement + sign error"),
    ("ALOY", 1567900, "reverse recapitalization boundary 2026-02-24"),
    ("JAKK", 1009829, "verified FY2025 revenue period-context mis-tag"),
    ("AMSC", 880807, "fiscal-year lineage; R3 guard unverified against filing"),
    ("ACEL", 1698991, "18 basis keys, repeated sign flips 2019-2021"),
    ("AZTA", 933974, "34 basis keys; largest discontinuity count in baseline"),
    ("CXT", 25445, "30 basis keys; assets and CFO sign flips"),
    ("IBRX", 1326110, "29 basis keys; zero-change revenue history"),
    ("GYRE", 1124105, "25 basis keys; 2022-2023 sign flips"),
    ("BKSY", 1753539, "DEF 14A proxy history; predecessor entity"),
    ("HPK", 1792849, "proxy contamination + 2020 historical stub"),
    ("ADEA", 1803696, "24 basis keys across revenue and EBIT"),
    ("FSLR", 1274494, "clean AVAILABLE control"),
    ("DECK", 910521, "clean AVAILABLE control"),
    ("ACM", 868857, "annual-only PARTIAL control"),
    ("AEHR", 1040470, "stale UNKNOWN control"),
    ("INVH", 1687229, "REIT NOT_APPLICABLE control"),
    ("ARWR", 879407, "IMPLAUSIBLE_TREND_MAGNITUDE suppression control"),
    ("CELH", 1341766, "sign-flip history control"),
    ("DAN", 26780, "2024-2026 sign flips control"),
]

_SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
_ARCHIVES = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"
_SLEEP = 0.15

_MARKERS = {
    "10-K": {"mda": (r"Item\s+7\.?\s+Management'?s\s+Discussion", r"Item\s+7A\.?|Item\s+8\.?"),
             "risk": (r"Item\s+1A\.?\s+Risk\s+Factors", r"Item\s+1B\.?|Item\s+2\.?")},
    "10-Q": {"mda": (r"Item\s+2\.?\s+Management'?s\s+Discussion", r"Item\s+3\.?"),
             "risk": (r"Item\s+1A\.?\s+Risk\s+Factors", r"Item\s+2\.?")},
}


class TextSnapshotIntegrityError(RuntimeError):
    """A Layer A text record on disk contradicts a fresh extraction, or its own
    stored checksum. Always fatal: the manifest must never be regenerated
    around a tampered or corrupted record."""


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in ("p", "div", "tr", "td", "th", "br", "li", "h1", "h2", "h3", "h4"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    p = _Text()
    p.feed(html)
    return re.sub(r"\s+", " ", "".join(p.parts)).strip()


def _section(text: str, form: str, key: str):
    start_pat, end_pat = _MARKERS[form][key]
    m = re.search(start_pat, text, re.IGNORECASE)
    if not m:
        return None, f"{key} marker not found for {form}"
    rest = text[m.end():]
    e = re.search(end_pat, rest, re.IGNORECASE)
    return (rest[:e.start()].strip() if e else rest.strip()), None


def default_fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": os.environ.get("EDGAR_CONTACT", "")})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


class _Budget:
    def __init__(self, cap):
        self.cap, self.used = cap, 0

    def take(self):
        self.used += 1
        return self.used <= self.cap


def _pick(recent, form):
    forms = recent.get("form", [])
    for idx, f in enumerate(forms):
        if f == form:                       # exact; amendments ("10-K/A") excluded
            return {k: recent[k][idx] for k in
                    ("form", "accessionNumber", "filingDate", "primaryDocument", "reportDate")}
    return None


def _record_sha(rec: dict) -> str:
    core = {k: rec[k] for k in ("cik", "ticker", "form", "accession", "period_end", "sections")}
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()


def main(tickers=None, fetch=None, env=None, out_dir="layer_a_text", max_requests=80):
    env = os.environ if env is None else env
    if not str(env.get("EDGAR_CONTACT", "")).strip():
        raise SystemExit("EDGAR_CONTACT (email for the SEC User-Agent) must be set")
    fetch = fetch or default_fetch
    budget = _Budget(max_requests)
    tickers = tickers or BATCH_20
    os.makedirs(out_dir, exist_ok=True)
    summary = dict(written=[], unchanged=[], skipped=[], truncated=False,
                   requests=0, errors=[])

    def get(url):
        if not budget.take():
            summary["truncated"] = True
            raise StopIteration("request budget exhausted")
        time.sleep(_SLEEP)
        return fetch(url)

    records = []
    for ticker, cik, rationale in tickers:
        tdir = os.path.join(out_dir, ticker)
        os.makedirs(tdir, exist_ok=True)
        try:
            subs = json.loads(get(_SUBMISSIONS.format(cik=cik)).decode())
            recent = subs["filings"]["recent"]
            for form in ("10-K", "10-Q"):
                hit = _pick(recent, form)
                if not hit:
                    summary["skipped"].append((ticker, form, "no such form in recent filings"))
                    continue
                acc = hit["accessionNumber"]
                url = _ARCHIVES.format(cik=cik, acc=acc.replace("-", ""),
                                       doc=hit["primaryDocument"])
                text = html_to_text(get(url).decode("utf-8", "replace"))
                sections, reasons = {}, {}
                for key in ("mda", "risk"):
                    body, why = _section(text, form, key)
                    sections[key] = body
                    if why:
                        reasons[key] = why
                rec = dict(cik=cik, ticker=ticker, form=form, accession=acc,
                           filed_at=hit["filingDate"], period_end=hit.get("reportDate"),
                           source_url=url, rationale=rationale,
                           sections=sections, section_missing=reasons)
                rec["sha256"] = _record_sha(rec)
                path = os.path.join(tdir, f"{acc}_{form}.json")
                if os.path.exists(path):
                    with open(path) as fh:
                        old = json.load(fh)
                    # Hash the record AS STORED NOW. Comparing old["sha256"] to the
                    # recomputed hash would pass a tampered file, because tampering
                    # does not rewrite the stored hash field.
                    if _record_sha(old) != rec["sha256"]:
                        raise TextSnapshotIntegrityError(
                            f"layer_a_text immutability violation: {path} content changed")
                    summary["unchanged"].append((ticker, form, acc))
                else:
                    with open(path, "w") as fh:
                        json.dump(rec, fh, sort_keys=True, indent=1)
                    summary["written"].append((ticker, form, acc))
                records.append(rec)
        except TextSnapshotIntegrityError:
            raise                       # fatal: halt before any manifest rewrite
        except StopIteration:
            break
        except Exception as exc:                      # counted, never silent
            summary["errors"].append((ticker, type(exc).__name__, str(exc)[:200]))
    summary["requests"] = budget.used

    pairs = sorted((r["ticker"], r["form"], r["accession"], r["sha256"]) for r in records)
    manifest_sha = hashlib.sha256(json.dumps(pairs, sort_keys=True).encode()).hexdigest()
    with open(os.path.join(out_dir, "manifest.json"), "w") as fh:
        json.dump(dict(format="asymx-text-snapshot/1", manifest_sha256=manifest_sha,
                       records=pairs), fh, sort_keys=True, indent=1)
    summary["manifest_sha"] = manifest_sha
    return summary


if __name__ == "__main__":
    s = main()
    print(json.dumps({k: s[k] for k in
                      ("written", "unchanged", "skipped", "truncated", "requests",
                       "errors", "manifest_sha")}, indent=1, default=str))
    sys.exit(1 if s["errors"] else 0)
