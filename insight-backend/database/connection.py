"""
Database connection for insight-backend.

Uses MySQLdb (mysqlclient) for database access.
Connects to the same MySQL database as mcp-server.
"""

import os
import logging
from contextlib import contextmanager
import MySQLdb

logger = logging.getLogger("insight.database")

# Database configuration from environment (same as mcp-server)
DB_CONFIG = {
    'host': os.getenv('DB_HOST', 'db'),
    'port': int(os.getenv('DB_PORT', '3306')),
    'user': os.getenv('DB_USER', 'root'),
    'passwd': os.getenv('DB_PSW', ''),  # MySQLdb uses 'passwd' not 'password'
    'db': os.getenv('DB_NAME', 'mock_data'),
    'charset': 'utf8mb4',
}


def init_connection_pool(pool_size: int = 5) -> None:
    """Compatibility function - no-op since we use direct connections."""
    logger.info("Using direct MySQL connections (no pooling)")


def get_db_connection():
    """
    Get a database connection.
    
    Returns:
        MySQLdb.Connection
        
    Raises:
        Exception: If connection cannot be established
    """
    try:
        conn = MySQLdb.connect(**DB_CONFIG)
        return conn
    except Exception as e:
        logger.error(f"Failed to connect to database: {e}")
        raise


@contextmanager
def get_cursor(dictionary=False):
    """
    Context manager for database cursor.
    
    Args:
        dictionary: If True, return rows as dicts instead of tuples
    
    Usage:
        with get_cursor(dictionary=True) as cur:
            cur.execute("SELECT * FROM table")
            rows = cur.fetchall()
    """
    conn = get_db_connection()
    try:
        if dictionary:
            cursor = conn.cursor(MySQLdb.cursors.DictCursor)
        else:
            cursor = conn.cursor()
        yield cursor
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        if 'cursor' in locals():
            cursor.close()
        conn.close()


def test_connection() -> bool:
    """
    Test database connection.
    
    Returns:
        bool: True if connection successful
    """
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        result = cursor.fetchone()
        cursor.close()
        conn.close()
        logger.info("✅ Database connection test successful")
        return result[0] == 1
    except Exception as e:
        logger.error(f"❌ Database connection test failed: {e}")
        return False


if __name__ == "__main__":
    # Test the connection
    logging.basicConfig(level=logging.INFO)
    if test_connection():
        print("Database connection working!")
    else:
        print("Database connection failed!")


