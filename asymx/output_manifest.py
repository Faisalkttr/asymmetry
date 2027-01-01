"""D8 Layer B: immutable OUTPUT snapshot manifest for a quality or survival run (client letter 19 Dec).

Layer A (the input snapshot) is asymx/snapshot.py. Layer B records what a run produced and
exactly what it was produced from, so a result can be reproduced and audited later:
snapshot id and checksum, evaluation date, source cutoff, policy version, code commit,
calculation version, every factor's state / value / flags / reason codes, the evidence
references behind each factor, and a checksum over the whole output.

Immutable: write_manifest refuses to overwrite an existing file; verify_manifest recomputes
the output checksum so any later edit is detected. Pure functions, no database access."""
from __future__ import annotations
import hashlib, json, os

FORMAT = "asymx-quality-output/2"  # /2: evaluation_asof + asof_source
ACCEPTED_FORMATS = (FORMAT, "asymx-quality-output/1")  # /1 readable, never written
CHECKSUM_FIELD = "output_sha256"


class ManifestError(RuntimeError):
    pass


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def _sha(obj):
    return hashlib.sha256(_canon(obj).encode()).hexdigest()


def evidence_refs(ev):
    """Every accession / period reference found anywhere in an evidence dict, sorted and
    de-duplicated. Walks nested dicts and lists; ignores everything else."""
    out = set()

    def walk(x):
        if isinstance(x, dict):
            if x.get("accession"):
                out.add((str(x["accession"]), str(x.get("filed_at") or ""),
                         str(x.get("period_end") or "")))
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
    walk(ev)
    return [dict(accession=a, filed_at=f, period_end=p) for a, f, p in sorted(out)]


def _factor_row(f):
    return dict(state=f.get("state") or f.get("status"), value=f.get("value"), raw_value=f.get("raw_value"),
                band=f.get("band"), flags=sorted(f.get("flags") or []),
                reasons=list(f.get("reasons") or []), reason_code=f.get("reason"),
                calculation_valid=f.get("calculation_valid"),
                evidence_refs=evidence_refs(f.get("evidence") or {}))


def build(results, factors, *, evaluation_date, policy_version, calculation_version,
          code_commit, source_cutoff=None, snapshot_meta=None, snapshot_run_id=None,
          universe_size=None, engine="quality", asof_source=None):
    """results: {ticker: tier1 dict}. snapshot_meta: Layer A meta.json dict, or None for a
    live read (then the input is recorded as NOT snapshot-backed, never as a snapshot)."""
    if snapshot_meta:
        inp = dict(kind="snapshot", snapshot_id=snapshot_meta.get("snapshot_id"),
                   snapshot_manifest_sha256=snapshot_meta.get("manifest_sha256"),
                   snapshot_run_id=snapshot_run_id, snapshot_cutoff=snapshot_meta.get("cutoff"))
        cutoff = source_cutoff or snapshot_meta.get("cutoff")
    else:
        inp = dict(kind="live_database", snapshot_id=None, snapshot_manifest_sha256=None,
                   snapshot_run_id=None, snapshot_cutoff=None)
        cutoff = source_cutoff
    companies = {t: {f: _factor_row(r[f]) for f in factors} for t, r in sorted(results.items())}
    body = dict(format=FORMAT, engine=engine, evaluation_date=str(evaluation_date),
                evaluation_asof=str(evaluation_date), asof_source=asof_source, source_cutoff=cutoff,
                policy_version=policy_version, calculation_version=calculation_version,
                code_commit=code_commit or "UNRECORDED", input=inp, factors=list(factors),
                universe_size=universe_size if universe_size is not None else len(companies),
                companies=companies)
    body[CHECKSUM_FIELD] = _sha(body)
    return body


def write(path, manifest):
    if os.path.exists(path):
        raise ManifestError(f"{path} already exists; output manifests are immutable")
    with open(path, "x") as fh:
        json.dump(manifest, fh, sort_keys=True, indent=1, default=str)
    return path


def verify(path):
    """Recompute the output checksum. Raises ManifestError on any mismatch; returns the
    manifest otherwise."""
    with open(path) as fh:
        m = json.load(fh)
    if m.get("format") not in ACCEPTED_FORMATS:
        raise ManifestError(f"unsupported manifest format {m.get('format')!r}")
    claimed = m.get(CHECKSUM_FIELD)
    body = {k: v for k, v in m.items() if k != CHECKSUM_FIELD}
    if claimed != _sha(body):
        raise ManifestError("output checksum mismatch: manifest was altered after it was written")
    return m
