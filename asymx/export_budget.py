"""Export sizing per the client's D3/D9 rules (19 Dec 2026).

EstimatedEgress = rows x 1,000 bytes (measured planning assumption); AuthorizedBudget = x 1.20.
This is a SIZING formula, not an authorisation. At least 20% of the monthly network allowance is
preserved for operational recovery. If the full scope does not fit, undimensioned analytical facts
take priority and dimensioned enrichment is deferred. Quarantined rows are exportable for
forensics but never eligible for normal factor selection.
"""
BYTES_PER_ROW = 1000
PROVISIONAL_BYTES_PER_ROW = 190  # client R2: console-inclusive measured
PROVISIONAL_CONTINGENCY = 1.5
CONTINGENCY = 1.20
RESERVE_FRACTION = 0.20
MONTHLY_ALLOWANCE_BYTES = 5 * 1000 ** 3          # Neon free plan: 5 GB public network transfer

COUNT_SQL = """
SELECT
  COUNT(*)                                                                   AS total_rows,
  COUNT(*) FILTER (WHERE COALESCE(dimension_key,'') = ''
                     AND COALESCE(quarantined, FALSE) = FALSE)               AS undimensioned_rows,
  COUNT(*) FILTER (WHERE COALESCE(dimension_key,'') <> ''
                     AND COALESCE(quarantined, FALSE) = FALSE)               AS dimensioned_rows,
  COUNT(*) FILTER (WHERE COALESCE(quarantined, FALSE) = TRUE)                AS quarantined_rows,
  COUNT(DISTINCT tag)                                                        AS distinct_tags
FROM facts_raw
WHERE cik = ANY(%s) AND filed_at IS NOT NULL AND filed_at <= %s
"""


def size(counts, used_bytes=None, allowance=MONTHLY_ALLOWANCE_BYTES):
    """counts: dict from COUNT_SQL. used_bytes: Neon console transfer reading (manual)."""
    full = int(counts["total_rows"])
    core = int(counts["undimensioned_rows"])
    est = lambda rows: rows * BYTES_PER_ROW
    out = dict(
        eligible_rows=full, undimensioned_rows=core,
        dimensioned_rows=int(counts["dimensioned_rows"]),
        quarantined_rows=int(counts["quarantined_rows"]),
        distinct_tags=int(counts["distinct_tags"]),
        estimated_egress_full=est(full), authorized_budget_full=int(est(full) * CONTINGENCY),
        estimated_egress_core=est(core), authorized_budget_core=int(est(core) * CONTINGENCY),
        reserve_bytes=int(allowance * RESERVE_FRACTION))
    if used_bytes is None:
        out.update(remaining_allowance=None, usable_headroom=None, decision="ALLOWANCE READING MISSING")
        return out
    remaining = allowance - int(used_bytes)
    headroom = remaining - out["reserve_bytes"]
    out.update(remaining_allowance=remaining, usable_headroom=headroom)
    if out["authorized_budget_full"] <= headroom:
        out["decision"] = "FULL SCOPE FITS (still needs explicit approval of the exact budget)"
    elif out["authorized_budget_core"] <= headroom:
        out["decision"] = ("FULL SCOPE DOES NOT FIT: export undimensioned analytical facts first, "
                           "defer dimensioned enrichment (client D9)")
    else:
        out["decision"] = "NOTHING FITS WITHIN THE RESERVE RULE: do not export"
    return out


def mb(n):
    return "n/a" if n is None else f"{n / 1e6:,.1f} MB"


def render(r, cutoff, resumable):
    lines = ["=== SCOPED COUNT REPORT (client D3 / D9) ===", f"source cutoff (frozen): {cutoff}",
             f"1. eligible rows: {r['eligible_rows']:,} "
             f"(undimensioned {r['undimensioned_rows']:,}, dimensioned {r['dimensioned_rows']:,}, "
             f"quarantined {r['quarantined_rows']:,})",
             f"2. estimated transfer (rows x {BYTES_PER_ROW} bytes): full {mb(r['estimated_egress_full'])}, "
             f"undimensioned only {mb(r['estimated_egress_core'])}",
             f"3. estimated network allowance remaining: {mb(r['remaining_allowance'])} "
             f"(20% reserve {mb(r['reserve_bytes'])}; usable headroom {mb(r['usable_headroom'])})",
             f"4. export scope and tag coverage: all {r['distinct_tags']:,} tags present; "
             f"quarantined rows exported for forensics only, never used in normal selection",
             f"5. expected snapshot size: uncompressed ~{mb(r['estimated_egress_full'])}; compressed size "
             f"is not measurable before an export (the budget uses wire bytes, not artifact size)",
             "6. recovery if the export stops midway: "
             + ("chunked and resumable from the last verified fact id (D11)" if resumable else
                "NOT YET IMPLEMENTED: the current export restarts from zero (D11 requires chunked, "
                "resumable export BEFORE reset day)"),
             f"authorized budget if approved (x{CONTINGENCY} contingency): full "
             f"{mb(r['authorized_budget_full'])}, undimensioned only {mb(r['authorized_budget_core'])}",
             f"DECISION INPUT: {r['decision']}",
             "This report is a sizing formula, NOT an authorisation. Restore NEON_PAUSED=true now."]
    return "\n".join(lines)


# ---- export authorisation gate (client 20 Dec: the D3 formula is a proposed ceiling, NOT an
# authorisation; the actual budget is approved separately after the scoped COUNT is reviewed) ----
class ExportNotAuthorized(RuntimeError):
    pass


_PHASE_ROWS = {"core": "undimensioned_rows", "dimensioned": "dimensioned_rows",
               "quarantined": "quarantined_rows"}


def proposed_ceiling(scoped, phases):
    """Formula ceiling (rows x 1,000 bytes x 1.20) for the requested phases. A proposal only."""
    rows = sum(int(scoped[_PHASE_ROWS[p]]) for p in phases)
    return int(rows * BYTES_PER_ROW * CONTINGENCY)


def check_export_authorized(env, phases, scoped):
    """Raises ExportNotAuthorized unless ALL hold: a written-approval reference is recorded, the
    scoped COUNT result was supplied (so sizing was reviewed), and the approved budget is a
    positive number not above the formula's ceiling for the requested phases. Runs before any
    database connection. Returns a summary line for the log."""
    from asymx import egress_guard
    ref = (env.get("EXPORT_AUTHORIZATION_REF") or "").strip()
    if not ref:
        raise ExportNotAuthorized("no EXPORT_AUTHORIZATION_REF: the export needs a reference to the "
                                  "client's separate written approval of the transfer budget")
    if not scoped:
        raise ExportNotAuthorized("no scoped COUNT result supplied: the sizing must be reviewed "
                                  "before any export is approved")
    approved = egress_guard.budget_bytes(env)
    if approved is None:
        raise ExportNotAuthorized("EGRESS_BUDGET_MB is missing or not a positive number")
    try:
        ceiling = proposed_ceiling(scoped, phases)
    except (KeyError, ValueError, TypeError) as e:
        raise ExportNotAuthorized(f"scoped COUNT result is incomplete for phases {list(phases)}: {e}")
    if approved > ceiling:
        raise ExportNotAuthorized(f"approved budget {approved/1e6:,.1f} MB exceeds the formula "
                                  f"ceiling {ceiling/1e6:,.1f} MB for {list(phases)}")
    return (f"export authorised by reference {ref!r}: budget {approved/1e6:,.1f} MB "
            f"(formula ceiling {ceiling/1e6:,.1f} MB)")


def check_resume_authorized(env, phases, scoped, partial):
    """Resume within the approved budget+reference needs no fresh authorisation.
    partial: dict with approval_ref, bytes_transferred, rows_remaining.
    Exceeding the budget or a different reference refuses before any connection."""
    summary = check_export_authorized(env, phases, scoped)
    if partial is None:
        return summary
    ref = (env.get("EXPORT_AUTHORIZATION_REF") or "").strip()
    if partial.get("approval_ref") != ref:
        raise ExportNotAuthorized("partial export carries a different approval reference; "
                                  "fresh written authorisation required")
    from asymx import egress_guard
    approved = egress_guard.budget_bytes(env)
    projected = float(partial.get("bytes_transferred") or 0) + \
        int(partial.get("rows_remaining", 0)) * BYTES_PER_ROW
    if projected > approved:
        raise ExportNotAuthorized(f"resume projected {projected/1e6:.1f} MB exceeds approved "
                                  f"{approved/1e6:.1f} MB; fresh written authorisation required")
    return summary + " (resume within approved budget, no fresh authorisation)"


# Delta count: filings available after the frozen cutoff, incl. amended/restated
# facts for earlier periods (client R3: filter by filed_at, never period_end).
DELTA_COUNT_SQL = """
SELECT
  COUNT(*) AS total_rows,
  COUNT(*) FILTER (WHERE COALESCE(dimension_key,'') = ''
                     AND COALESCE(quarantined, FALSE) = FALSE) AS undimensioned_rows,
  COUNT(*) FILTER (WHERE COALESCE(dimension_key,'') <> ''
                     AND COALESCE(quarantined, FALSE) = FALSE) AS dimensioned_rows,
  COUNT(*) FILTER (WHERE COALESCE(quarantined, FALSE) = TRUE) AS quarantined_rows,
  COUNT(DISTINCT tag) AS distinct_tags,
  COUNT(DISTINCT cik) AS distinct_companies
FROM facts_raw
WHERE cik = ANY(%s) AND filed_at IS NOT NULL AND filed_at > %s AND filed_at <= %s
"""


def delta_budget(rows):
    """Client R2 provisional sizing + conservative comparison. Proposal only;
    every export needs separate written authorisation."""
    return dict(rows=int(rows),
                provisional_estimate_bytes=int(rows * PROVISIONAL_BYTES_PER_ROW),
                provisional_budget_bytes=int(rows * PROVISIONAL_BYTES_PER_ROW
                                             * PROVISIONAL_CONTINGENCY),
                conservative_ceiling_bytes=int(rows * BYTES_PER_ROW * CONTINGENCY))
