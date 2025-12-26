"""
Test script for OPC UA parameter discovery feature.

Run this to verify the discovery mechanism works without breaking existing functionality.
"""

import sys
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def test_backend_import():
    """Test that backend module imports successfully."""
    try:
        from optimization.backend import OpcuaEpisodeBackend
        logger.info("✓ Backend import successful")
        return True
    except Exception as e:
        logger.error("✗ Backend import failed: %s", e)
        return False


def test_capabilities_import():
    """Test that capabilities module imports successfully."""
    try:
        from optimization.capabilities import get_cache
        cache = get_cache()
        logger.info("✓ Capabilities cache import successful")
        return True
    except Exception as e:
        logger.error("✗ Capabilities import failed: %s", e)
        return False


def test_backend_initialization():
    """Test that backend can be initialized with default parameters."""
    try:
        from optimization.backend import OpcuaEpisodeBackend
        
        # Test with discovery disabled (backward compatible mode)
        backend = OpcuaEpisodeBackend(
            equipment_id="Machine1",
            use_discovered_params=False
        )
        logger.info("✓ Backend initialization (discovery disabled) successful")
        
        # Test with discovery enabled (new mode)
        backend_with_discovery = OpcuaEpisodeBackend(
            equipment_id="Machine1",
            use_discovered_params=True
        )
        logger.info("✓ Backend initialization (discovery enabled) successful")
        
        return True
    except Exception as e:
        logger.error("✗ Backend initialization failed: %s", e)
        return False


def test_hardcoded_defaults():
    """Test that hardcoded defaults are still available."""
    try:
        from optimization.backend import (
            DEFAULT_BASELINE_SETPOINTS,
            DEFAULT_SAFETY_LIMITS,
            TAG_GROUP_MAP
        )
        
        logger.info("✓ Hardcoded defaults available:")
        logger.info("  - Baseline setpoints: %d tags", len(DEFAULT_BASELINE_SETPOINTS))
        logger.info("  - Safety limits: %d tags", len(DEFAULT_SAFETY_LIMITS))
        logger.info("  - Tag group map: %d tags", len(TAG_GROUP_MAP))
        
        # Verify some expected tags exist
        expected_tags = ["ChuckSpeedRPM", "DualMode", "LayOn"]
        for tag in expected_tags:
            assert tag in DEFAULT_BASELINE_SETPOINTS, f"Missing baseline for {tag}"
            assert tag in DEFAULT_SAFETY_LIMITS, f"Missing limits for {tag}"
            assert tag in TAG_GROUP_MAP, f"Missing group map for {tag}"
        
        logger.info("✓ All expected default tags present")
        return True
        
    except Exception as e:
        logger.error("✗ Hardcoded defaults check failed: %s", e)
        return False


def test_discovery_methods_exist():
    """Test that new discovery methods are available."""
    try:
        from optimization.backend import OpcuaEpisodeBackend
        
        backend = OpcuaEpisodeBackend()
        
        # Check methods exist
        assert hasattr(backend, 'discover_writable_parameters'), "Missing discover_writable_parameters"
        assert hasattr(backend, 'infer_safety_limits_from_discovered'), "Missing infer_safety_limits_from_discovered"
        assert hasattr(backend, 'merge_discovered_with_defaults'), "Missing merge_discovered_with_defaults"
        
        logger.info("✓ All discovery methods present")
        return True
        
    except Exception as e:
        logger.error("✗ Discovery methods check failed: %s", e)
        return False


def main():
    """Run all tests."""
    logger.info("=" * 60)
    logger.info("Testing OPC UA Parameter Discovery Implementation")
    logger.info("=" * 60)
    
    tests = [
        ("Module Imports", test_backend_import),
        ("Capabilities Cache", test_capabilities_import),
        ("Backend Initialization", test_backend_initialization),
        ("Hardcoded Defaults", test_hardcoded_defaults),
        ("Discovery Methods", test_discovery_methods_exist),
    ]
    
    results = []
    for name, test_func in tests:
        logger.info("")
        logger.info("Testing: %s", name)
        logger.info("-" * 60)
        result = test_func()
        results.append((name, result))
    
    logger.info("")
    logger.info("=" * 60)
    logger.info("Test Results Summary")
    logger.info("=" * 60)
    
    for name, result in results:
        status = "PASS" if result else "FAIL"
        logger.info("%s: %s", status, name)
    
    all_passed = all(r for _, r in results)
    
    if all_passed:
        logger.info("")
        logger.info("✓ All tests passed! Implementation is backward compatible.")
        return 0
    else:
        logger.error("")
        logger.error("✗ Some tests failed. Please review the implementation.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
