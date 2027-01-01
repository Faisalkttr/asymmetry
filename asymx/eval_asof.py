"""Evaluation-clock resolution — policy quality-v1.2 (1 Jan 2027, rev 2).

Principle: the evaluation clock must match the observation world.
  live database   -> today's clock            (monitoring semantics)
  frozen snapshot -> the snapshot's cutoff    (replay semantics)
  compare mode    -> the baseline's asof      (like-for-like certification)
  ASYMX_ASOF set  -> explicit override, EXCEPT in compare mode, where it is
                     accepted only if it equals the baseline asof (an override
                     must never re-date a certification).

Snapshot meta compatibility: the cutoff key is 'cutoff' in format /2;
'asof' is accepted only as a legacy fallback and the key actually used is
reported. A snapshot meta carrying neither is an error, not a guess.

Rationale (reset-day incident, survival run 53096389114): evaluating the
2026-12-17 snapshot at date.today() (2027-01-01) aged CAG's observations past
the 200-day staleness thresholds, moving Debt 24m TRIGGERED->UNKNOWN and
Net Debt CLEARED->UNKNOWN against a baseline evaluated at 2026-12-17. That is
calendar drift, not engine change, and must never surface as INVESTIGATE or
REGRESSION in compare mode.
"""
from __future__ import annotations
import datetime as dt
import os


class EvalAsOfError(ValueError):
    pass


def _norm(s, what):
    t = str(s or "").strip()[:10]
    try:
        dt.date.fromisoformat(t)
    except ValueError:
        raise EvalAsOfError(f"{what} is not an ISO date: {s!r}")
    return t


def _cutoff(snapshot_meta):
    """Returns (value, key_used). Accepts 'cutoff' (format /2) then legacy 'asof'."""
    if not snapshot_meta:
        return None, None
    for key in ("cutoff", "asof"):
        if snapshot_meta.get(key):
            return _norm(snapshot_meta[key], f"snapshot {key}"), key
    raise EvalAsOfError("snapshot meta carries neither 'cutoff' nor 'asof'")


def resolve_asof(*, compare_baseline=None, snapshot_meta=None,
                 source_kind=None, env=None, today=None):
    """-> dict(asof, source, meta_key=None, explicit_matched=False)."""
    env = os.environ if env is None else env
    today = today or dt.date.today().isoformat()
    explicit = str(env.get("ASYMX_ASOF", "")).strip()

    if compare_baseline is not None:
        prov = compare_baseline.get("provenance") or {}
        raw = compare_baseline.get("asof") or prov.get("asof")
        if not raw:
            raise EvalAsOfError(
                "compare mode requires the baseline to carry its asof "
                "(top level or provenance.asof)")
        basof = _norm(raw, "baseline asof")
        matched = False
        if explicit:
            if _norm(explicit, "ASYMX_ASOF") != basof:
                raise EvalAsOfError(
                    f"ASYMX_ASOF={explicit} conflicts with compare-mode baseline "
                    f"asof {basof}; compare mode may not be re-dated")
            matched = True
        cut, key = _cutoff(snapshot_meta) if snapshot_meta is not None else (None, None)
        if cut is not None and cut < basof:
            raise EvalAsOfError(
                f"snapshot cutoff {cut} precedes baseline asof {basof}; the snapshot "
                "cannot reproduce the baseline; refuse to compare")
        return dict(asof=basof, source="baseline", meta_key=key,
                    explicit_matched=matched)

    if explicit:
        return dict(asof=_norm(explicit, "ASYMX_ASOF"), source="explicit",
                    meta_key=None, explicit_matched=False)

    if snapshot_meta is not None or source_kind == "snapshot":
        cut, key = _cutoff(snapshot_meta)
        if cut is None:
            raise EvalAsOfError("snapshot source carries no cutoff in meta.json")
        return dict(asof=cut, source="snapshot_cutoff", meta_key=key,
                    explicit_matched=False)

    return dict(asof=_norm(today, "today"), source="live_today",
                meta_key=None, explicit_matched=False)
