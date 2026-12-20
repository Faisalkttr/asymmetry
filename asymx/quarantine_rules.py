"""Quarantine reasons. The database stores only a yes/no `quarantined` flag. The one code path in
this repository that sets it (jobs/quarantine_duration_defects.py) applies a deterministic rule,
so the reason for rows that match that rule can be DERIVED at read time. It is never stored,
never invented for rows that do not match, and always labelled as derived."""
DEFECT_TAGS = [
    "ShareBasedCompensation", "ResearchAndDevelopmentExpense",
    "PaymentsToAcquirePropertyPlantAndEquipment",
    "WeightedAverageNumberOfDilutedSharesOutstanding", "NetIncomeLoss",
    "IncomeTaxExpenseBenefit", "InterestExpense", "Revenues",
]
RULE_DEFECT_NULL_START = "DEFECT_TAG_NULL_PERIOD_START"
UNRECORDED = "REASON_NOT_RECORDED"


def derived_reason(tag, period_start):
    """(reason, basis). basis is always 'DERIVED_FROM_RULE' or 'NOT_RECORDED'."""
    if tag in DEFECT_TAGS and not period_start:
        return RULE_DEFECT_NULL_START, "DERIVED_FROM_RULE"
    return UNRECORDED, "NOT_RECORDED"

RULE_VERSION = "defect-null-period-start/v1"      # bump when the predicate above changes
RECORDED_COLUMNS = ("quarantine_reason", "quarantine_rule_version", "quarantined_at")
DDL = ("ALTER TABLE facts_raw ADD COLUMN IF NOT EXISTS quarantine_reason TEXT",
       "ALTER TABLE facts_raw ADD COLUMN IF NOT EXISTS quarantine_rule_version TEXT",
       "ALTER TABLE facts_raw ADD COLUMN IF NOT EXISTS quarantined_at TIMESTAMPTZ")
