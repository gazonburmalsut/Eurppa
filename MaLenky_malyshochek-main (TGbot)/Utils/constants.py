"""Shared, repository-wide compile-time constants.

These intentionally live outside `config.Settings` because they are not
runtime/env-driven — they are *literal* magic numbers we want to give a
name so SonarQube/Ruff stop flagging duplicate `60`/`3600`/`160`/`15 * 1024 * 1024`
literals across the codebase.

Scope rule:
  • Anything that depends on env vars or admin tunables → `config.Settings`.
  • Anything that's a pure code-level constant (units, hard caps,
    keyboard layout sizes) → here.
"""
from __future__ import annotations

# ── Time ──────────────────────────────────────────────────────────────────
SECONDS_PER_MINUTE: int = 60
SECONDS_PER_HOUR: int = 60 * SECONDS_PER_MINUTE
MINUTES_PER_HOUR: int = 60

# ── Upload / payload guards ───────────────────────────────────────────────
# Hard cap on a single client-uploaded photo (multipart). Telegram itself
# allows up to 50 MB for `sendDocument` and 10 MB for `sendPhoto`; 15 MB is
# our "good enough for portrait references" middle ground.
MAX_UPLOAD_BYTES: int = 15 * 1024 * 1024

# ── CRM preview text limits ───────────────────────────────────────────────
# When summarising client wishes / order metadata in the CRM card we trim
# to this many characters with "…". Keeps the inline keyboard short.
CRM_PREVIEW_CHAR_LIMIT: int = 160

# ── Result / refinement counters ─────────────────────────────────────────
# How many refinement attempts we expose in `/sendmode` countdown rows
# (matches the keyboard width we want).
SENDMODE_DELAY_OPTIONS: tuple[int, ...] = (0, 5, 15, 30, 60)
ROUTE_DELAY_OPTIONS: tuple[int, ...] = (0, 30, 60, 90, 120)

# ── HTTP status used in comparisons (Sonar PLR2004) ──────────────────────
HTTP_OK: int = 200
HTTP_BAD_REQUEST: int = 400
