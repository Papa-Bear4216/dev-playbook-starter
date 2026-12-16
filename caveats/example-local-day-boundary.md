---
title: Compare billing calendar dates in local timezone, not UTC midnight
tags: [math, state]
repo: sample-app
files:
- src/billing/date_utils.py
permalink: playbook/caveats/example-local-day-boundary
status: active
verified: 2026-01-15
---
## The Caveat (Rule / Invariant)
Billing cutoff dates (`YYYY-MM-DD`) must be compared against local midnight in the tenant's `ZoneInfo` timezone, never `datetime.now(timezone.utc).date()` or naive UTC midnight.

## Why the Naive Approach Fails
In US evening hours (e.g. 19:00 `America/Chicago` = 01:00 UTC next day), UTC-based date comparisons advance the calendar day early and mark same-day invoices as overdue.

## Required Pattern
Convert `datetime.now(ZoneInfo(tz_name)).date()` before comparing against `YYYY-MM-DD` billing dates, and use `date + timedelta(days=n)` for pure calendar-day arithmetic.

## Do Not Refactor Away
Do not replace `ZoneInfo` local-date conversion with `datetime.utcnow().date()` or `timestamp / 86400`.
