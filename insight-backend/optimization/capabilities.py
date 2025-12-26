"""
Caching and management for dynamically discovered OPC UA optimization capabilities.

Provides a singleton cache that stores discovered writable parameters and their
metadata, avoiding repeated OPC UA browsing operations.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, Optional

logger = logging.getLogger("insight.optimization.capabilities")


class CapabilitiesCache:
    """
    Thread-safe cache for OPC UA optimization capabilities.
    
    Stores discovered writable parameters and their metadata with TTL-based
    invalidation to handle dynamic OPC UA server changes.
    """
    
    def __init__(self, ttl_seconds: float = 300.0):
        """
        Initialize capabilities cache.
        
        Parameters
        ----------
        ttl_seconds :
            Time-to-live for cached data in seconds (default 5 minutes)
        """
        self._lock = threading.RLock()
        self._ttl = ttl_seconds
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._timestamp: Optional[float] = None
        self._safety_limits: Dict[str, Dict[str, float]] = {}
        self._tag_group_map: Dict[str, tuple] = {}
        
    def is_valid(self) -> bool:
        """Check if cached data is still valid (not expired)."""
        with self._lock:
            if self._timestamp is None:
                return False
            age = time.time() - self._timestamp
            return age < self._ttl
            
    def get_capabilities(self) -> Optional[Dict[str, Dict[str, Any]]]:
        """
        Get cached capabilities if valid.
        
        Returns
        -------
        Optional[Dict]
            Cached capabilities or None if cache is invalid/empty
        """
        with self._lock:
            if self.is_valid():
                return self._cache.copy()
            return None
            
    def get_safety_limits(self) -> Optional[Dict[str, Dict[str, float]]]:
        """Get cached safety limits if valid."""
        with self._lock:
            if self.is_valid():
                return self._safety_limits.copy()
            return None
            
    def get_tag_group_map(self) -> Optional[Dict[str, tuple]]:
        """Get cached tag-to-group mapping if valid."""
        with self._lock:
            if self.is_valid():
                return self._tag_group_map.copy()
            return None
            
    def update(
        self,
        capabilities: Dict[str, Dict[str, Any]],
        safety_limits: Dict[str, Dict[str, float]],
        tag_group_map: Dict[str, tuple]
    ) -> None:
        """
        Update cache with new discovered data.
        
        Parameters
        ----------
        capabilities :
            Discovered writable parameters metadata
        safety_limits :
            Inferred safety limits for each parameter
        tag_group_map :
            Mapping from tag names to (group, variant_type)
        """
        with self._lock:
            self._cache = capabilities.copy()
            self._safety_limits = safety_limits.copy()
            self._tag_group_map = tag_group_map.copy()
            self._timestamp = time.time()
            logger.info("Updated capabilities cache with %d parameters", len(capabilities))
            
    def invalidate(self) -> None:
        """Invalidate the cache, forcing refresh on next access."""
        with self._lock:
            self._timestamp = None
            logger.info("Capabilities cache invalidated")
            
    def clear(self) -> None:
        """Clear all cached data."""
        with self._lock:
            self._cache.clear()
            self._safety_limits.clear()
            self._tag_group_map.clear()
            self._timestamp = None
            logger.info("Capabilities cache cleared")


# Global singleton instance
_global_cache = CapabilitiesCache()


def get_cache() -> CapabilitiesCache:
    """Get the global capabilities cache instance."""
    return _global_cache
