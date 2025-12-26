"""
Comprehensive test suite for database integration.

Tests all database functions for:
- Correctness
- Error handling
- Resource management
- Data integrity
"""

import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

import logging
from typing import Dict, Any

logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger(__name__)

def test_database_connection():
    """Test database connection and pooling."""
    logger.info("=" * 60)
    logger.info("TEST 1: Database Connection")
    logger.info("=" * 60)
    
    try:
        from database.connection import test_connection, get_db_connection
        
        # Test connection
        result = test_connection()
        assert result, "Database connection failed"
        logger.info("✅ Connection test passed")
        
        # Test connection pool (get multiple connections)
        connections = []
        for i in range(3):
            conn = get_db_connection()
            connections.append(conn)
            logger.info(f"✅ Connection {i+1} acquired")
        
        # Close all connections
        for conn in connections:
            conn.close()
        logger.info("✅ All connections closed properly")
        
        return True
    except Exception as e:
        logger.error(f"❌ Connection test failed: {e}")
        return False


def test_schema_exists():
    """Verify all tables and views exist."""
    logger.info("=" * 60)
    logger.info("TEST 2: Schema Validation")
    logger.info("=" * 60)
    
    try:
        from database.connection import get_db_connection
        
        expected_tables = [
            'optimizer_states',
            'optimization_episodes',
            'optimization_suggestions',
            'optimization_metrics',
            'optimization_config',
        ]
        
        expected_views = [
            'v_recent_episodes',
            'v_suggestion_summary',
            'v_optimizer_progress',
        ]
        
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Check tables
        for table in expected_tables:
            cursor.execute(f"SHOW TABLES LIKE '{table}'")
            result = cursor.fetchone()
            assert result, f"Table {table} not found"
            logger.info(f"✅ Table exists: {table}")
        
        # Check views
        for view in expected_views:
            cursor.execute(f"SHOW TABLES LIKE '{view}'")
            result = cursor.fetchone()
            assert result, f"View {view} not found"
            logger.info(f"✅ View exists: {view}")
        
        cursor.close()
        conn.close()
        return True
    except Exception as e:
        logger.error(f"❌ Schema validation failed: {e}")
        return False


def test_episode_archival():
    """Test saving episodes to database."""
    logger.info("=" * 60)
    logger.info("TEST 3: Episode Archival")
    logger.info("=" * 60)
    
    try:
        from optimization.historical_pretraining import generate_historical_episodes
        from optimization.database_integration import archive_episode_to_db
        from database.connection import get_db_connection
        import time
        
        # Generate test episodes
        logger.info("Generating 5 test episodes...")
        episodes = generate_historical_episodes(5)
        
        episode_ids = []
        timestamp = int(time.time())
        for i, episode in enumerate(episodes):
            episode_id = archive_episode_to_db(
                episode,
                equipment_id='TestMachine',
                episode_number=timestamp + i,  # Use timestamp to ensure uniqueness
                optimizer_observations=i
            )
            episode_ids.append(episode_id)
            logger.info(f"✅ Episode {i+1} saved with ID {episode_id}")
        
        # Verify data in database
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT COUNT(*) as count 
            FROM optimization_episodes 
            WHERE equipment_id = 'TestMachine'
        """)
        result = cursor.fetchone()
        count = result[0]
        assert count >= 5, f"Expected at least 5 episodes, found {count}"
        logger.info(f"✅ Verified {count} episodes in database")
        
        # Check data integrity
        cursor.execute("""
            SELECT reward, throughput_per_min, setpoints
            FROM optimization_episodes 
            WHERE equipment_id = 'TestMachine'
            ORDER BY episode_number
            LIMIT 1
        """)
        row = cursor.fetchone()
        reward, throughput, setpoints = row[0], row[1], row[2]
        
        # Verify required fields are present and valid
        assert reward is not None, "Reward is NULL"
        assert throughput is not None, "Throughput is NULL"
        assert setpoints is not None, "Setpoints is NULL"
        logger.info(f"✅ Data integrity verified (reward={reward:.2f})")
        
        cursor.close()
        conn.close()
        return True
    except Exception as e:
        logger.error(f"❌ Episode archival test failed: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_optimizer_state_persistence():
    """Test saving and loading optimizer state."""
    logger.info("=" * 60)
    logger.info("TEST 4: Optimizer State Persistence")
    logger.info("=" * 60)
    
    try:
        from optimization.bayesian import BayesianOptimizer
        from optimization.database_integration import (
            save_optimizer_state_to_db,
            load_optimizer_state_from_db
        )
        
        # Check if Bayesian optimizer is available
        try:
            from optimization.bayesian import SKOPT_AVAILABLE
            if not SKOPT_AVAILABLE:
                logger.warning("⚠️ Scikit-optimize not available, skipping optimizer test")
                return True
        except:
            logger.warning("⚠️ Bayesian optimizer not available, skipping test")
            return True
        
        logger.info("Creating test optimizer...")
        bounds = {
            'ChuckSpeedRPM': (70.0, 150.0),
            'AxisInfeedNip': (30.0, 80.0),
        }
        
        from optimization.bayesian import create_optimizer
        optimizer = create_optimizer(
            parameter_bounds=bounds,
            state_path=None  # Don't use file-based state
        )
        
        # Train optimizer with a few observations
        logger.info("Training optimizer with test data...")
        for i in range(3):
            setpoints = optimizer.ask()
            reward = -100.0 + i * 10  # Mock reward
            
            from optimization.models import EpisodeResult, EpisodeMetrics
            episode = EpisodeResult(
                episode_id=f"test_{i}",
                setpoints=setpoints,
                metrics=EpisodeMetrics(
                    throughput_per_minute=100.0,
                    avg_anomaly_score=2.0,
                    max_anomaly_score=5.0,
                    alarm_fraction=0.0,
                    scrap_fraction=0.0,
                    setpoint_change_penalty=0.0
                ),
                reward=reward,
                raw_trace=[]
            )
            optimizer.tell_episode(episode)
        
        logger.info(f"✅ Optimizer trained ({optimizer.n_observations} observations)")
        
        # Save to database
        logger.info("Saving optimizer state to database...")
        state_id = save_optimizer_state_to_db(
            optimizer,
            equipment_id='TestMachine',
            metadata={'test': True}
        )
        assert state_id > 0, "State ID should be positive"
        logger.info(f"✅ State saved with ID {state_id}")
        
        # Load from database
        logger.info("Loading optimizer state from database...")
        loaded_state = load_optimizer_state_from_db(equipment_id='TestMachine')
        assert loaded_state is not None, "Failed to load state"
        assert 'observations' in loaded_state, "State missing observations"
        assert len(loaded_state['observations']) == 3, "Wrong number of observations"
        logger.info(f"✅ State loaded ({len(loaded_state['observations'])} observations)")
        
        return True
    except Exception as e:
        logger.error(f"❌ Optimizer state test failed: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_suggestion_workflow():
    """Test complete suggestion workflow."""
    logger.info("=" * 60)
    logger.info("TEST 5: Suggestion Workflow")
    logger.info("=" * 60)
    
    try:
        from optimization.database_integration import (
            save_suggestion_to_db,
            get_pending_suggestions,
            accept_suggestion,
            record_suggestion_outcome
        )
        
        # Create a suggestion
        logger.info("Creating test suggestion...")
        suggestion_id = save_suggestion_to_db(
            equipment_id='TestMachine',
            target_parameter='ChuckSpeedRPM',
            suggested_value=105.5,
            confidence=0.85,
            severity='medium',
            reason='Optimize throughput',
            analysis='Increase chuck speed to improve production rate',
            current_value=95.0,
            episode_id='test_episode_1',
            expected_reward=-50.0,
            expires_in_hours=24
        )
        assert suggestion_id > 0, "Suggestion ID should be positive"
        logger.info(f"✅ Suggestion created with ID {suggestion_id}")
        
        # Get pending suggestions
        logger.info("Querying pending suggestions...")
        pending = get_pending_suggestions(equipment_id='TestMachine', limit=10)
        assert len(pending) > 0, "No pending suggestions found"
        assert any(s['id'] == suggestion_id for s in pending), "Created suggestion not in pending list"
        logger.info(f"✅ Found {len(pending)} pending suggestion(s)")
        
        # Accept suggestion
        logger.info("Accepting suggestion...")
        accept_suggestion(suggestion_id, operator_comment="Testing acceptance")
        logger.info(f"✅ Suggestion {suggestion_id} accepted")
        
        # Record outcome
        logger.info("Recording suggestion outcome...")
        record_suggestion_outcome(
            suggestion_id=suggestion_id,
            actual_reward=-45.0,
            success=True
        )
        logger.info(f"✅ Outcome recorded (actual_reward=-45.0, success=True)")
        
        # Verify acceptance in database
        from database.connection import get_db_connection
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT status, operator_comment, success, actual_reward
            FROM optimization_suggestions
            WHERE id = %s
        """, (suggestion_id,))
        row = cursor.fetchone()
        status, operator_comment, success, actual_reward = row[0], row[1], row[2], row[3]
        
        assert status == 'accepted', f"Status should be 'accepted', got '{status}'"
        assert success == True, "Success should be True"
        assert actual_reward == -45.0, f"Actual reward should be -45.0, got {actual_reward}"
        logger.info("✅ Suggestion workflow completed successfully")
        
        cursor.close()
        conn.close()
        return True
    except Exception as e:
        logger.error(f"❌ Suggestion workflow test failed: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_database_logger():
    """Test automatic database logger."""
    logger.info("=" * 60)
    logger.info("TEST 6: Database Logger")
    logger.info("=" * 60)
    
    try:
        from optimization.database_logger import OptimizationLogger
        from optimization.historical_pretraining import generate_historical_episodes
        import time
        
        # Create logger
        db_logger = OptimizationLogger(equipment_id='TestLogger', enabled=True)
        logger.info("✅ Database logger initialized")
        
        # Log an episode
        episodes = generate_historical_episodes(1)
        episode = episodes[0]
        
        # Make episode_id unique to avoid conflicts
        timestamp = int(time.time())
        episode.episode_id = f"test_logger_{timestamp}"
        
        success = db_logger.log_episode(
            episode=episode,
            episode_number=timestamp,  # Use timestamp to ensure uniqueness
            optimizer_observations=50,
            exploration_mode='bayesian'
        )
        assert success, "Episode logging failed"
        logger.info(f"✅ Episode logged (episodes_logged={db_logger.episodes_logged})")
        
        # Log a suggestion
        success = db_logger.log_suggestion(
            target_parameter='Web1',
            suggested_value=125.0,
            confidence=0.75,
            severity='low',
            reason='Test suggestion',
            analysis='Test analysis',
            current_value=120.0,
            episode_id=episode.episode_id,
            expected_reward=-60.0
        )
        assert success, "Suggestion logging failed"
        logger.info(f"✅ Suggestion logged (suggestions_logged={db_logger.suggestions_logged})")
        
        # Check statistics
        stats = db_logger.get_statistics()
        logger.info(f"✅ Logger stats: {stats}")
        
        return True
    except Exception as e:
        logger.error(f"❌ Database logger test failed: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_resource_cleanup():
    """Test that connections are properly cleaned up."""
    logger.info("=" * 60)
    logger.info("TEST 7: Resource Cleanup")
    logger.info("=" * 60)
    
    try:
        from database.connection import get_db_connection
        import gc
        
        # Create and close multiple connections
        logger.info("Testing connection lifecycle...")
        for i in range(10):
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            cursor.fetchone()
            cursor.close()
            conn.close()
        
        logger.info("✅ 10 connections opened and closed successfully")
        
        # Force garbage collection
        gc.collect()
        logger.info("✅ Garbage collection completed")
        
        # Verify pool still works
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        result = cursor.fetchone()
        assert result[0] == 1
        cursor.close()
        conn.close()
        logger.info("✅ Connection pool still functional")
        
        return True
    except Exception as e:
        logger.error(f"❌ Resource cleanup test failed: {e}")
        return False


def test_error_handling():
    """Test error handling for invalid inputs."""
    logger.info("=" * 60)
    logger.info("TEST 8: Error Handling")
    logger.info("=" * 60)
    
    try:
        from optimization.database_integration import (
            save_optimizer_state_to_db,
            load_optimizer_state_from_db,
            get_pending_suggestions
        )
        
        # Test loading non-existent state
        logger.info("Testing load of non-existent optimizer state...")
        state = load_optimizer_state_from_db(equipment_id='NonExistentMachine')
        assert state is None, "Should return None for non-existent state"
        logger.info("✅ Correctly returns None for non-existent state")
        
        # Test getting suggestions for non-existent equipment
        logger.info("Testing query for non-existent equipment...")
        suggestions = get_pending_suggestions(equipment_id='NonExistent', limit=10)
        assert isinstance(suggestions, list), "Should return empty list"
        assert len(suggestions) == 0, "Should be empty for non-existent equipment"
        logger.info("✅ Correctly returns empty list for non-existent equipment")
        
        return True
    except Exception as e:
        logger.error(f"❌ Error handling test failed: {e}")
        import traceback
        traceback.print_exc()
        return False


def cleanup_test_data():
    """Clean up test data from database."""
    logger.info("=" * 60)
    logger.info("Cleaning Up Test Data")
    logger.info("=" * 60)
    
    try:
        from database.connection import get_db_connection
        
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Delete test data
        cursor.execute("DELETE FROM optimization_suggestions WHERE equipment_id IN ('TestMachine', 'TestLogger')")
        deleted_suggestions = cursor.rowcount
        
        cursor.execute("DELETE FROM optimization_episodes WHERE equipment_id IN ('TestMachine', 'TestLogger')")
        deleted_episodes = cursor.rowcount
        
        cursor.execute("DELETE FROM optimizer_states WHERE equipment_id IN ('TestMachine', 'TestLogger')")
        deleted_states = cursor.rowcount
        
        conn.commit()
        cursor.close()
        conn.close()
        
        logger.info(f"✅ Deleted {deleted_suggestions} suggestions")
        logger.info(f"✅ Deleted {deleted_episodes} episodes")
        logger.info(f"✅ Deleted {deleted_states} optimizer states")
        
        return True
    except Exception as e:
        logger.error(f"❌ Cleanup failed: {e}")
        return False


def run_all_tests():
    """Run all tests and report results."""
    print("\n")
    print("=" * 60)
    print("OPTIMIZATION DATABASE INTEGRATION TEST SUITE")
    print("=" * 60)
    print("\n")
    
    tests = [
        ("Database Connection", test_database_connection),
        ("Schema Validation", test_schema_exists),
        ("Episode Archival", test_episode_archival),
        ("Optimizer State Persistence", test_optimizer_state_persistence),
        ("Suggestion Workflow", test_suggestion_workflow),
        ("Database Logger", test_database_logger),
        ("Resource Cleanup", test_resource_cleanup),
        ("Error Handling", test_error_handling),
    ]
    
    results = {}
    for test_name, test_func in tests:
        try:
            result = test_func()
            results[test_name] = result
            print()
        except Exception as e:
            logger.error(f"Test '{test_name}' crashed: {e}")
            results[test_name] = False
            import traceback
            traceback.print_exc()
            print()
    
    # Cleanup
    cleanup_test_data()
    
    # Summary
    print("\n")
    print("=" * 60)
    print("TEST RESULTS SUMMARY")
    print("=" * 60)
    
    passed = sum(1 for r in results.values() if r)
    total = len(results)
    
    for test_name, result in results.items():
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"{status:10} {test_name}")
    
    print("=" * 60)
    print(f"Results: {passed}/{total} tests passed ({100*passed//total}%)")
    print("=" * 60)
    
    return passed == total


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
