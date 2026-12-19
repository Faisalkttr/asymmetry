"""Neon egress guard: one pause switch and one byte meter for every database read.

Why: the Neon free plan allows 5 GB of public network transfer per project per month
and suspends compute when it is exhausted. Every job connects through `connect()`,
which

  1. refuses to connect while NEON_PAUSED is set (the repo variable of the same name
     is passed to every workflow, so one flip pauses all database jobs), and
  2. meters the bytes of every row returned and stops the job when it passes its
     budget (EGRESS_BUDGET_MB). A summary is printed at exit.

The meter is an ESTIMATE of wire bytes (text length of each returned value). It
undercounts protocol overhead slightly, so budgets should keep a margin. It counts
only bytes this process fetches; Neon's own console figure is the authority.
"""
from __future__ import annotations
import atexit
import os
import sys
import threading

import psycopg
from psycopg.rows import dict_row

_TRUTHY = {"1", "true", "yes", "on", "paused"}


class NeonPaused(RuntimeError):
    """Raised instead of connecting while the pause switch is on."""


class EgressBudgetExceeded(RuntimeError):
    """Raised when a job has fetched more than its budget."""


def is_paused(env=None):
    e = os.environ if env is None else env
    return str(e.get("NEON_PAUSED", "")).strip().lower() in _TRUTHY


def budget_bytes(env=None):
    e = os.environ if env is None else env
    raw = str(e.get("EGRESS_BUDGET_MB", "")).strip()
    if not raw:
        return None
    try:
        mb = float(raw)
    except ValueError:
        return None
    return int(mb * 1_000_000) if mb > 0 else None


class Meter:
    def __init__(self, budget=None):
        self.budget = budget
        self.bytes = 0
        self.rows = 0
        self._lock = threading.Lock()

    def add(self, values):
        n = 0
        for v in values:
            if v is None:
                n += 1
            elif isinstance(v, (bytes, bytearray, memoryview)):
                n += len(v)
            else:
                n += len(str(v))
        with self._lock:
            self.bytes += n
            self.rows += 1
            over = self.budget is not None and self.bytes > self.budget
        if over:
            raise EgressBudgetExceeded(
                f"egress budget exceeded: ~{self.bytes / 1e6:.1f} MB fetched, "
                f"budget {self.budget / 1e6:.0f} MB (EGRESS_BUDGET_MB)")

    def summary(self):
        b = "none" if self.budget is None else f"{self.budget / 1e6:.0f} MB"
        return (f"EGRESS_ESTIMATE ~{self.bytes / 1e6:.2f} MB over {self.rows} rows "
                f"(budget {b}; estimate of bytes fetched by this job, not Neon's figure)")


METER = Meter(budget_bytes())


def reset(budget=None):
    """Test hook and long-running callers: fresh meter."""
    global METER
    METER = Meter(budget)
    return METER


def _metered(base):
    def factory(cursor):
        make = base(cursor)

        def row(values):
            METER.add(values)
            return make(values)
        return row
    return factory


def connect(dsn, row_factory=dict_row, **kw):
    if is_paused():
        raise NeonPaused("NEON_PAUSED is set: database access is switched off "
                         "(Neon free-plan egress protection). Unset the variable to resume.")
    METER.budget = budget_bytes()
    return psycopg.connect(dsn, row_factory=_metered(row_factory), **kw)


def _report():
    if METER.rows == 0:
        return
    line = METER.summary()
    print(line, file=sys.stderr)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        try:
            with open(path, "a") as f:
                f.write(f"\n{line}\n")
        except OSError:
            pass


atexit.register(_report)
