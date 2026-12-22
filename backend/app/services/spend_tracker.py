"""Total OpenRouter spend per ingestion job and per question.

Every OpenRouter call already logs its own cost. Wrapping a unit of work in
`track("job ...")` also logs one line with the total when it ends:

    spend job=… calls=7 cost=$0.012345 unpriced=0 by_operation={...}

`unpriced` counts calls whose cost OpenRouter did not report, including errors
returned inside a 200 response, which may still be billed. A nonzero count is
where logged spend and billed spend can part.

The tracker lives in a context variable, so concurrent requests keep separate
totals, and tasks started inside a tracked block (such as the worker's
heartbeat) add to the same one.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class Spend:
    label: str
    calls: int = 0
    cost: float = 0.0
    unpriced: int = 0
    by_operation: dict[str, float] = field(default_factory=dict)


_current: ContextVar[Spend | None] = ContextVar("openrouter_spend", default=None)


def record(operation: str, cost: float | None) -> None:
    """Count one OpenRouter call; a no-op outside a tracked block."""
    spend = _current.get()
    if spend is None:
        return
    spend.calls += 1
    if cost is None:
        spend.unpriced += 1
        return
    spend.cost += cost
    spend.by_operation[operation] = spend.by_operation.get(operation, 0.0) + cost


@contextmanager
def track(label: str) -> Iterator[Spend]:
    """Total the OpenRouter calls made inside the block, and log it at the end."""
    spend = Spend(label)
    token = _current.set(spend)
    try:
        yield spend
    finally:
        try:
            _current.reset(token)
        except ValueError:
            # A stream whose reader left can be closed from another context, where
            # there is nothing to restore.
            pass
        if spend.calls:
            logger.info(
                "spend %s calls=%d cost=$%.6f unpriced=%d by_operation=%s",
                spend.label,
                spend.calls,
                spend.cost,
                spend.unpriced,
                {name: round(cost, 6) for name, cost in sorted(spend.by_operation.items())},
            )
