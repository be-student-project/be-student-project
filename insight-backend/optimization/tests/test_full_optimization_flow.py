#!/usr/bin/env python3
"""
Comprehensive test for the full optimization system.

Tests:
1. Database logging with NULL value validation
2. Suggestion data integrity
3. Accept/reject workflow
4. Episode lifecycle
"""
import sys
from pathlib import Path
from typing import Dict, Any, Optional
from datetime import datetime, timedelta

# Direct imports to avoid module initialization issues
import mysql.connector
from mysql.connector import Error


class OptimizationFlowTester:
    """Test the complete optimization flow."""
    
    def __init__(self):
        self.test_results: Dict[str, Any] = {}
        self.episode_id: Optional[str] = None
        self.suggestion_ids: list[int] = []
        self.conn = None
        
    def connect_db(self):
        """Connect to the database."""
        try:
            self.conn = mysql.connector.connect(
                host="localhost",
                port=8082,  # MySQL is exposed on port 8082
                user="root",
                password="ONN>s<85oEt|l1}u@[tw",
                database="mock_data"
            )
            return True
        except Error as e:
            print(f"Database connection error: {e}")
            return False
    
    def print_header(self, test_name: str):
        """Print a test section header."""
        print(f"\n{'='*80}")
        print(f"  {test_name}")
        print(f"{'='*80}\n")
    
    def print_result(self, test_name: str, passed: bool, details: str = ""):
        """Print test result."""
        status = "✅ PASS" if passed else "❌ FAIL"
        print(f"{status} - {test_name}")
        if details:
            print(f"    {details}")
        self.test_results[test_name] = {"passed": passed, "details": details}
    
    def test_1_database_connection(self):
        """Test database connection."""
        self.print_header("Test 1: Database Connection")
        
        connected = self.connect_db()
        self.print_result(
            "Database Connection",
            connected,
            "Connected to optimization_db" if connected else "Failed to connect"
        )
        return connected
    
    def test_2_table_structure(self):
        """Verify table structure."""
        self.print_header("Test 2: Table Structure")
        
        if not self.conn:
            self.print_result("Table Structure", False, "No database connection")
            return False
        
        try:
            cursor = self.conn.cursor(dictionary=True)
            
            # Check optimization_suggestions table
            cursor.execute("""
                SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE, COLUMN_DEFAULT
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = 'mock_data'
                AND TABLE_NAME = 'optimization_suggestions'
                AND COLUMN_NAME = 'suggested_value'
            """)
            
            column = cursor.fetchone()
            if column:
                is_nullable = column['IS_NULLABLE'] == 'YES'
                self.print_result(
                    "suggested_value Column",
                    not is_nullable,
                    f"Type: {column['DATA_TYPE']}, Nullable: {is_nullable}"
                )
                
                if not is_nullable:
                    print("    ✓ Column correctly requires NOT NULL")
                
            # Check all tables exist
            cursor.execute("""
                SELECT TABLE_NAME
                FROM INFORMATION_SCHEMA.TABLES
                WHERE TABLE_SCHEMA = 'mock_data'
                AND TABLE_NAME IN ('optimization_episodes', 'optimization_suggestions', 'optimizer_states')
            """)
            
            tables = [row['TABLE_NAME'] for row in cursor.fetchall()]
            self.print_result(
                "Required Tables",
                len(tables) == 3,
                f"Found tables: {', '.join(tables)}"
            )
            
            cursor.close()
            return True
            
        except Error as e:
            self.print_result("Table Structure", False, f"Error: {str(e)}")
            return False
    
    def test_3_insert_episode(self):
        """Test episode insertion."""
        self.print_header("Test 3: Episode Insertion")
        
        if not self.conn:
            self.print_result("Episode Insertion", False, "No database connection")
            return False
        
        try:
            cursor = self.conn.cursor()
            self.episode_id = f"test_episode_{int(datetime.now().timestamp())}"
            
            cursor.execute("""
                INSERT INTO optimization_episodes
                (episode_id, equipment_id, started_at, setpoints, reward)
                VALUES (%s, %s, %s, %s, %s)
            """, (
                self.episode_id,
                "TEST_MACHINE",
                datetime.now() - timedelta(minutes=5),
                '{"Setpoint_1": 50.0, "Setpoint_2": 75.0}',
                85.0
            ))
            
            self.conn.commit()
            cursor.close()
            
            self.print_result(
                "Episode Insertion",
                True,
                f"Episode ID: {self.episode_id}"
            )
            return True
            
        except Error as e:
            self.print_result("Episode Insertion", False, f"Error: {str(e)}")
            return False
    
    def test_4_insert_valid_suggestion(self):
        """Test suggestion insertion with valid value."""
        self.print_header("Test 4: Valid Suggestion Insertion")
        
        if not self.conn:
            self.print_result("Valid Suggestion", False, "No database connection")
            return False
        
        try:
            cursor = self.conn.cursor()
            
            cursor.execute("""
                INSERT INTO optimization_suggestions
                (equipment_id, episode_id, target_parameter, suggested_value, confidence, 
                 severity, reason, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                "TEST_MACHINE",
                self.episode_id,
                "Setpoint_1",
                52.5,  # Valid value
                0.85,
                "medium",
                "Test optimization suggestion",
                "pending"
            ))
            
            self.conn.commit()
            suggestion_id = cursor.lastrowid
            self.suggestion_ids.append(suggestion_id)
            cursor.close()
            
            self.print_result(
                "Valid Suggestion Insertion",
                True,
                f"Suggestion ID: {suggestion_id}"
            )
            return True
            
        except Error as e:
            self.print_result("Valid Suggestion Insertion", False, f"Error: {str(e)}")
            return False
    
    def test_5_reject_null_suggestion(self):
        """Test that NULL values are rejected."""
        self.print_header("Test 5: NULL Value Rejection")
        
        if not self.conn:
            self.print_result("NULL Rejection", False, "No database connection")
            return False
        
        try:
            cursor = self.conn.cursor()
            
            cursor.execute("""
                INSERT INTO optimization_suggestions
                (equipment_id, episode_id, target_parameter, suggested_value, confidence, 
                 severity, reason, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                "TEST_MACHINE",
                self.episode_id,
                "Setpoint_2",
                None,  # NULL value - should be rejected
                0.75,
                "low",
                "Test NULL value handling",
                "pending"
            ))
            
            self.conn.commit()
            cursor.close()
            
            # If we got here, NULL was accepted (BUG!)
            self.print_result(
                "NULL Value Rejection",
                False,
                "NULL value was accepted (BUG!)"
            )
            return False
            
        except Error as e:
            # Expected error
            if "cannot be null" in str(e).lower():
                self.print_result(
                    "NULL Value Rejection",
                    True,
                    "NULL value correctly rejected by database"
                )
                return True
            else:
                self.print_result("NULL Value Rejection", False, f"Unexpected error: {str(e)}")
                return False
    
    def test_6_update_suggestion_status(self):
        """Test updating suggestion status."""
        self.print_header("Test 6: Update Suggestion Status")
        
        if not self.conn or not self.suggestion_ids:
            self.print_result("Update Status", False, "No suggestions to update")
            return False
        
        try:
            cursor = self.conn.cursor()
            suggestion_id = self.suggestion_ids[0]
            
            cursor.execute("""
                UPDATE optimization_suggestions
                SET status = %s,
                    accepted_at = %s,
                    actual_improvement = %s,
                    operator_comment = %s
                WHERE id = %s
            """, (
                "accepted",
                datetime.now(),
                52.5,
                "Test acceptance",
                suggestion_id
            ))
            
            self.conn.commit()
            rows_updated = cursor.rowcount
            cursor.close()
            
            self.print_result(
                "Update Suggestion Status",
                rows_updated == 1,
                f"Updated {rows_updated} row(s)"
            )
            return rows_updated == 1
            
        except Error as e:
            self.print_result("Update Status", False, f"Error: {str(e)}")
            return False
    
    def test_7_verify_data_integrity(self):
        """Verify data integrity."""
        self.print_header("Test 7: Data Integrity")
        
        if not self.conn or not self.suggestion_ids:
            self.print_result("Data Integrity", False, "No data to verify")
            return False
        
        try:
            cursor = self.conn.cursor(dictionary=True)
            suggestion_id = self.suggestion_ids[0]
            
            # Verify suggestion
            cursor.execute("""
                SELECT id, target_parameter, suggested_value,
                       confidence, severity, reason, status, actual_improvement
                FROM optimization_suggestions
                WHERE id = %s
            """, (suggestion_id,))
            
            suggestion = cursor.fetchone()
            
            if suggestion:
                # Check all required fields
                checks = [
                    ("id", suggestion['id'] is not None),
                    ("target_parameter", suggestion['target_parameter'] is not None),
                    ("suggested_value", suggestion['suggested_value'] is not None),
                    ("confidence", suggestion['confidence'] is not None),
                    ("severity", suggestion['severity'] is not None),
                    ("reason", suggestion['reason'] is not None),
                    ("status", suggestion['status'] == "accepted"),
                    ("actual_improvement", suggestion['actual_improvement'] == 52.5),
                ]
                
                all_passed = all(check[1] for check in checks)
                
                if all_passed:
                    self.print_result(
                        "Data Integrity",
                        True,
                        "All fields correctly populated"
                    )
                else:
                    failed = [check[0] for check in checks if not check[1]]
                    self.print_result(
                        "Data Integrity",
                        False,
                        f"Failed checks: {', '.join(failed)}"
                    )
                
                # Print suggestion details
                print("\nSuggestion Details:")
                for key, value in suggestion.items():
                    print(f"  {key}: {value}")
                
                cursor.close()
                return all_passed
            else:
                self.print_result("Data Integrity", False, "Suggestion not found")
                cursor.close()
                return False
            
        except Error as e:
            self.print_result("Data Integrity", False, f"Error: {str(e)}")
            return False
    
    def test_8_query_suggestions(self):
        """Test querying suggestions."""
        self.print_header("Test 8: Query Suggestions")
        
        if not self.conn:
            self.print_result("Query Suggestions", False, "No database connection")
            return False
        
        try:
            cursor = self.conn.cursor(dictionary=True)
            
            # Query recent suggestions
            cursor.execute("""
                SELECT id, target_parameter, suggested_value,
                       status, created_at
                FROM optimization_suggestions
                ORDER BY created_at DESC
                LIMIT 5
            """)
            
            suggestions = cursor.fetchall()
            cursor.close()
            
            self.print_result(
                "Query Suggestions",
                len(suggestions) > 0,
                f"Found {len(suggestions)} recent suggestions"
            )
            
            if suggestions:
                print("\nRecent Suggestions:")
                for sug in suggestions:
                    print(f"  ID {sug['id']}: {sug['target_parameter']} = {sug['suggested_value']} ({sug['status']})")
            
            return True
            
        except Error as e:
            self.print_result("Query Suggestions", False, f"Error: {str(e)}")
            return False
    
    def run_all_tests(self):
        """Run all tests in sequence."""
        print("\n" + "="*80)
        print("  OPTIMIZATION DATABASE - COMPREHENSIVE TEST SUITE")
        print("="*80)
        
        tests = [
            ("Database Connection", self.test_1_database_connection),
            ("Table Structure", self.test_2_table_structure),
            ("Episode Insertion", self.test_3_insert_episode),
            ("Valid Suggestion", self.test_4_insert_valid_suggestion),
            ("NULL Rejection", self.test_5_reject_null_suggestion),
            ("Update Status", self.test_6_update_suggestion_status),
            ("Data Integrity", self.test_7_verify_data_integrity),
            ("Query Suggestions", self.test_8_query_suggestions),
        ]
        
        for test_name, test_func in tests:
            try:
                test_func()
            except Exception as e:
                self.print_result(test_name, False, f"Unexpected error: {str(e)}")
        
        # Cleanup
        if self.conn:
            self.conn.close()
        
        # Summary
        self.print_summary()
    
    def print_summary(self):
        """Print test summary."""
        self.print_header("Test Summary")
        
        total = len(self.test_results)
        passed = sum(1 for r in self.test_results.values() if r["passed"])
        
        print(f"Total Tests: {total}")
        print(f"Passed: {passed}")
        print(f"Failed: {total - passed}")
        print(f"Success Rate: {(passed/total*100):.1f}%\n")
        
        if passed == total:
            print("🎉 All tests passed!")
        else:
            print("\n❌ Failed Tests:")
            for name, result in self.test_results.items():
                if not result["passed"]:
                    print(f"  - {name}: {result['details']}")
        
        print("\n" + "="*80 + "\n")


def main():
    """Run the comprehensive test suite."""
    tester = OptimizationFlowTester()
    tester.run_all_tests()


if __name__ == "__main__":
    main()

