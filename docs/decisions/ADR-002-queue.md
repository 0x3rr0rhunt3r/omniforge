# ADR-002 — arq on Valkey for background jobs

- **Status:** Accepted (2026-10-20)
- **Context:** Phase 2 introduces long-running conversions. Options were arq, Celery and RQ.

## Decision

Use **arq** with **Valkey 8** (Redis-compatible, BSD-3-Clause).

## Rationale

- arq is asyncio-native, which matches FastAPI and the async SQLAlchemy engine already in use.
- Its feature set (retries, deferred jobs, cron, per-job timeouts) covers everything this
  project needs without Celery's routing/result-backend/beat configuration.
- Valkey avoids the licensing ambiguity of Redis ≥ 7.4 (RSALv2/SSPL).
- Queue semantics are simple: one job id per message, worker re-reads state from PostgreSQL.

## Consequences

- Less tooling familiarity than Celery on a CV; mitigated by documenting the trade-off here.
- Job state lives in PostgreSQL, so the broker can be flushed without losing history.
- Cancellation is cooperative (worker polls a flag) plus process-group kill.

## Alternative

**Celery + Redis** would be chosen if the project needed complex routing, result backends or a
large existing team. It costs roughly one extra day of configuration for no functional gain here.
