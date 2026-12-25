# ADR-003 — PostgreSQL and a storage abstraction

- **Status:** Accepted (2026-10-20)

## Decision

- **PostgreSQL 16** as the only supported database, including local development.
- **No SQLite fallback** for the application; SQLite is not used even for unit tests.
- **Files** live behind a `StorageBackend` interface. Phase 1 ships the local filesystem
  implementation only; S3-compatible storage is a later adapter.

## Rationale

- Job state is JSONB + partial indexes + concurrent workers; SQLite would diverge exactly where
  concurrency matters.
- `LISTEN/NOTIFY` is available later for SSE fan-out without adding a second broker.
- A storage interface keeps the eventual move to R2/S3 from touching job logic.
- Tests avoid the database entirely (they assert readiness *fails* correctly), so no container is
  required for the Phase 1 suite.

## Consequences

- Docker (or a local PostgreSQL) is required to run the API meaningfully.
- `alembic upgrade head` must run before the API can serve anything that touches the DB.
- Migration `0001_baseline` targets PostgreSQL and uses `JSONB` and `Identity`; it is not portable
  to SQLite by design.
