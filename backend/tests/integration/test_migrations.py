"""The migrations produce the schema the models describe."""

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration


def test_models_and_migrations_agree() -> None:
    """If this fails, a model changed without a migration, or the other way round."""
    # In its own process: alembic runs its own event loop.
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "check"],
        cwd=Path(__file__).parents[2],
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr[-2000:]
