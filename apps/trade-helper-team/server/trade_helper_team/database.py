"""Database engine for the account API and local administration commands."""

import os
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine


@lru_cache(maxsize=1)
def database() -> Engine:
    """Create the process pool on first use."""
    return create_engine(
        os.environ["TRADE_HELPER_DATABASE_URL"],
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
        hide_parameters=True,
    )
