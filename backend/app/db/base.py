from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""

    # Matches the index names the migrations use, so `alembic check` can compare.
    metadata = MetaData(naming_convention={"ix": "idx_%(table_name)s_%(column_0_name)s"})
