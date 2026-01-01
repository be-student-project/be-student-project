"""Database connection module for insight-backend."""

from .connection import get_engine, check_connection

__all__ = ["get_engine", "check_connection"]
