"""Queue port.

The API depends on this protocol only. Production uses arq + Valkey; tests use
an in-process recorder. There is deliberately **no** in-memory fallback in
production: if the broker is down the job stays ``queued`` and the response
says so, rather than pretending the work was scheduled.
"""

from __future__ import annotations

import uuid
from typing import Protocol, runtime_checkable


@runtime_checkable
class JobQueue(Protocol):
    async def enqueue_convert(self, job_id: uuid.UUID) -> bool:
        """Enqueue a conversion. Returns False when the id was already queued."""
        ...

    async def close(self) -> None: ...
