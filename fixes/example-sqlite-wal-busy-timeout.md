---
title: Enable SQLite WAL mode and per-connection busy_timeout
tags: [database, async]
repo: sample-app
permalink: playbook/fixes/example-sqlite-wal-busy-timeout
status: active
verified: 2026-01-15
---
## Symptom
Concurrent background workers threw `sqlite3.OperationalError: database is locked` under light read/write contention.

## Root Cause
Default rollback journal mode blocks readers during writes, and SQLite's default `busy_timeout` is `0` ms per connection.

## Working Fix
Set `PRAGMA journal_mode=WAL;` once at DB initialization and execute `PRAGMA busy_timeout=5000;` on every new connection.

## Dead Ends
Increasing connection pool size without `busy_timeout` worsened lock contention.
