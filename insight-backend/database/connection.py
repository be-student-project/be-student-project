"""
Database connection for insight-backend.

Connects to the same MySQL database as mcp-server.
"""

import os
import logging
from sqlalchemy import create_engine, text, Engine
from sqlalchemy.engine import URL

logger = logging.getLogger("insight.database")

def _get_db_url() -> URL:
    """
    Construct the database URL from environment variables.
    """
    return URL.create(
        drivername="mysql+mysqldb",
        username=os.getenv("DB_USER"),
        password=os.getenv("DB_PSW"),
        host=os.getenv("DB_HOST", "db"),
        port=int(os.getenv("DB_PORT", "3306")),
        database=os.getenv("DB_NAME", "mock_data"),
    )

ENGINE = create_engine(
    _get_db_url(),
    pool_recycle=3600,
    pool_pre_ping=True
)

def get_engine() -> Engine:
    """
    Return the global engine instance.
    """
    return ENGINE

def check_connection() -> bool:
    """
    Simple health check.
    """
    try:
        with ENGINE.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception as e:
        logger.error(f"Database health check failed: {e}")
        return False



