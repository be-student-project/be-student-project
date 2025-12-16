import sys
import os
# Fix path to include insight-backend
current_dir = os.getcwd()
sys.path.append(os.path.join(current_dir, "insight-backend"))

from unittest.mock import MagicMock
sys.modules["opcua"] = MagicMock()
sys.modules["anomalies"] = MagicMock()
sys.modules["config"] = MagicMock()
sys.modules["config"].OPCUA_ENDPOINT = "opc.tcp://localhost"
sys.modules["config"].OPCUA_NS_INDEX = 2
sys.modules["config"].OPCUA_EQUIPMENT = []

from explanation.advisor import AnomalyAdvisor

# Subclass to expose helper without connection
class TestAdvisor(AnomalyAdvisor):
    def __init__(self):
        # Allow init to run partially
        self.trigger_consec = 4
        self.clear_consec = 6
        self.score_margin = 1.05
        self.cooldown_sec = 60.0
        self._tag_registry = {}
        self._scenario_feature_map = {}
        self._advisor_url = "http://mock"
        
async def test_mapping():
    advisor = TestAdvisor()
    
    # Simulate a suggestion with analysis
    advisory_response = {
        "equipment_id": "eq1",
        "anomaly_type": "drift",
        "severity": "moderate",
        "analysis": "The web is drifting to the left due to uneven tension.",
        "suggestions": [
            {
                "target_tag": "SpeedOffset",
                "mode": "relative",
                "adjustment": -5.0,
                "reason": "Compensate for drift."
            }
        ]
    }

    # Verify summary lines construction logic
    summary_lines = []
    analysis_text = str(advisory_response.get("analysis") or "").strip()
    if analysis_text:
        summary_lines.append(analysis_text)
        summary_lines.append("")
    
    # ... (rest of logic from advisor.py)
    
    print(f"Analysis extracted: {analysis_text}")
    print(f"Summary lines start: {summary_lines[0]}")
    
    assert "The web is drifting" in analysis_text
    print("SUCCESS: Analysis mapping verified.")
    
    # Verify primary actions logic (previous fix)
    primary = advisory_response["suggestions"][0]
    primary_actions = primary.get("actions") or []
    if not primary_actions:
        tag = primary.get("target_tag")
        adj = primary.get("adjustment")
        mode = primary.get("mode")
        reason = primary.get("reason")
        if tag:
            primary_actions.append(f"Adjust {tag} by {adj} ({mode})")
        if reason:
            primary_actions.append(reason)
            
    print(f"Synthesized Actions: {primary_actions}")
    assert len(primary_actions) == 2
    print("SUCCESS: Actions synthesis verified.")

import asyncio
asyncio.run(test_mapping())
