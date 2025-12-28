import os
import sys
import json 
import unittest
import asyncio
import tempfile 
import shutil
import importlib
from unittest.mock import patch, MagicMock

# This test suite verifies the functionality of mcp_tools.py and sql_sensors.py
#  in both "file" and "sql" data source modes. It simulates database interactions
#  and LLM responses using mocks to ensure consistent and isolated testing.


# The module code to be tested

module_code= """
from __future__ import annotations
import os
import re
import json
import math
import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Callable, Awaitable, Optional, List

from jsonschema import validate, ValidationError

# LLM settings are mocked, so we don't need real values
LLAMA_MODEL = os.getenv("MODEL", "/fake/path")
LLM_TEMP = float(os.getenv("LLM_TEMP", "0.2"))
LLM_TOP_P = float(os.getenv("LLM_TOP_P", "0.95"))
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "256"))
LLM_N_CTX = int(os.getenv("LLAMACPP_N_CTX", "16384"))
LLM_N_GPU_LAYERS = int(os.getenv("LLAMACPP_N_GPU_LAYERS", "0"))
LLM_N_THREADS = int(os.getenv("LLAMACPP_N_THREADS", "4"))
LLAMA_CHAT_FORMAT = os.getenv("LLAMA_CHAT_FORMAT", "").strip()

@dataclass
class ToolSpec:
    name: str
    title: str
    description: str
    input_schema: Dict[str, Any]
    output_schema: Dict[str, Any]
    handler: Callable[[Dict[str, Any]], Awaitable[Dict[str, Any]]]

def validate_args(tool: ToolSpec, args: Dict[str, Any]) -> None:
    validate(instance=args, schema=tool.input_schema)

TOOLS: Dict[str, ToolSpec] = {}
DATA_SOURCE = os.getenv("DATA_SOURCE", "sql").strip().lower()
MOCK_FILE = os.getenv("MOCK_FILE", "/app/mock/mock_data.json")

_file_loaded = False
_file_sensors: List[Dict[str, Any]] = []
_file_readings: List[Dict[str, Any]] = []

def _load_file_data() -> None:
    global _file_loaded, _file_sensors, _file_readings
    if _file_loaded:
        return
    with open(MOCK_FILE, "r", encoding="utf-8") as f:
        blob = json.load(f)
    _file_sensors = blob.get("sensors", [])
    _file_readings = []
    for r in blob.get("readings", []):
        d = r.get("date")
        if isinstance(d, str):
            d = d.replace("T", " ")
        _file_readings.append(
            {
                "id": r.get("id"),
                "sensor_id": r.get("sensor_id"),
                "date": d,
                "value": float(r.get("value")),
            }
        )
    _file_loaded = True

def _parse_dt(dt_str: Optional[str]) -> Optional[datetime]: #duplicate
    if not dt_str:
        return None
    s = dt_str.replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S%z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None

async def _file_list_sensors(_: Dict[str, Any]) -> Dict[str, Any]:
    _load_file_data()
    return {
        "content": [{"type": "text", "text": f"Found {len(_file_sensors)} sensors."}],
        "structuredContent": {"sensors": _file_sensors},
    }

async def _file_get_sensor(args: Dict[str, Any]) -> Dict[str, Any]:
    _load_file_data()
    sid = int(args["sensor_id"])
    s = next((x for x in _file_sensors if int(x.get("id")) == sid), None)
    if not s:
        return {"content": [{"type": "text", "text": f"Sensor {sid} not found"}], "isError": True}
    return {
        "content": [{"type": "text", "text": f"Sensor[{sid}] {s.get('name')}"}],
        "structuredContent": {"sensor": s},
    }

async def _file_get_sensor_readings(args: Dict[str, Any]) -> Dict[str, Any]:
    _load_file_data()
    sid = int(args["sensor_id"])
    start = _parse_dt(args.get("start"))
    end = _parse_dt(args.get("end"))
    rows = [r for r in _file_readings if int(r["sensor_id"]) == sid]
    if start:
        rows = [r for r in rows if (_parse_dt(r["date"]) or datetime.min) >= start]
    if end:
        rows = [r for r in rows if (_parse_dt(r["date"]) or datetime.max) <= end]
    return {
        "content": [{"type": "text", "text": f"{len(rows)} readings for sensor {sid}"}],
        "structuredContent": {"readings": rows},
    }

def _sql_imports():
    from database.database_manager import (
        get_all_sensors, get_sensor, get_sensor_readings,
        get_database_schema_tables, llm_select_query
    )
    return get_all_sensors, get_sensor, get_sensor_readings, get_database_schema_tables, llm_select_query

async def _sql_list_sensors(_: Dict[str, Any]) -> Dict[str, Any]:
    get_all_sensors, _, _, _, _ = _sql_imports()
    sensors = get_all_sensors()
    return {
        "content": [{"type": "text", "text": f"Found {len(sensors)} sensors."}],
        "structuredContent": {"sensors": sensors},
    }

async def _sql_get_sensor(args: Dict[str, Any]) -> Dict[str, Any]:
    _, get_sensor, _, _, _ = _sql_imports()
    s = get_sensor(int(args["sensor_id"]))
    return {
        "content": [{"type": "text", "text": f"Sensor[{s.get('id')}] {s.get('name')}"}],
        "structuredContent": {"sensor": s},
    }

async def _sql_get_sensor_readings(args: Dict[str, Any]) -> Dict[str, Any]:
    _, _, get_sensor_readings, _, _ = _sql_imports()
    sid = int(args["sensor_id"])
    start = args.get("start") or ""
    end = args.get("end") or ""
    rows = get_sensor_readings(sid, start, end) or []
    return {
        "content": [{"type": "text", "text": f"{len(rows)} readings for sensor {sid}"}],
        "structuredContent": {"readings": rows},
    }

async def _sql_get_database_schema_tables(_: Dict[str, Any]) -> Dict[str, Any]:
    _, _, _, get_database_schema_tables, _ = _sql_imports()
    schema = get_database_schema_tables() or []
    return {
        "content": [{"type": "text", "text": f"Retrieved schema for {len(schema)} table columns"}],
        "structuredContent": {"table_columns": schema},
    }

async def _sql_select_query(args: Dict[str, Any]) -> Dict[str, Any]:
    _, _, _, _, llm_select_query = _sql_imports()
    query = args.get("query") or ""
    query_result = llm_select_query(query)
    return {
        "content": [{"type": "text", "text": f"Query executed successfully, returned {len(query_result)} rows"}],
        "structuredContent": {"query_result": query_result},
    }

_LLM = None
_LLM_LOCK = asyncio.Lock()

async def _ensure_llm():
    global _LLM
    if _LLM is not None: return _LLM
    async with _LLM_LOCK:
        if _LLM is not None: return _LLM
        def _load():
            from llama_cpp import Llama
            kwargs = {"model_path": LLAMA_MODEL, "n_ctx": LLM_N_CTX, "n_threads": LLM_N_THREADS, "n_gpu_layers": LLM_N_GPU_LAYERS, "verbose": False}
            if LLAMA_CHAT_FORMAT: kwargs["chat_format"] = LLAMA_CHAT_FORMAT
            return Llama(**kwargs)
        _LLM = await asyncio.to_thread(_load)
        return _LLM

async def _llama_chat_local(messages: List[Dict[str, str]]) -> str:
    llm = await _ensure_llm()
    def _run():
        return llm.create_chat_completion(messages=messages, temperature=LLM_TEMP, top_p=LLM_TOP_P, max_tokens=LLM_MAX_TOKENS)
    out = await asyncio.to_thread(_run)
    try:
        return (out.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()
    except Exception:
        return json.dumps(out, separators=(",", ":"))[:1000]

def _severity_from_ratio(r: float) -> str:
    if r < 1.05:
        return "low"
    elif r < 1.5:
        return "medium"
    else:
        return "high"

def _top_k(per_feature: Dict[str, float], k: int = 3) -> List[Dict[str, Any]]:
    items = sorted(per_feature.items(), key=lambda kv: kv[1], reverse=True)
    return [{"name": n, "contribution": float(v)} for n, v in items[:k]]

def _suggest_causes_actions(top_names: List[str]) -> tuple[List[str], List[str]]:
    causes, actions = [], []
    name_set = {n.lower() for n in top_names}
    def add_many(dst: List[str], vals: List[str]):
        for v in vals:
            if v not in dst: dst.append(v)
    if any("temp" in n for n in name_set):
        add_many(causes, ["abnormal temperature", "cooling flow restriction", "sensor drift or seating"])
        add_many(actions, ["verify cooling paths and setpoints", "inspect temperature sensor seating", "check filters/fouling"])
    if any("vib" in n for n in name_set):
        add_many(causes, ["increased vibration", "bearing wear or imbalance", "loosened mounts"])
        add_many(actions, ["inspect bearings", "check mounts and alignment", "re-run balance check"])
    if any("current" in n or "amp" in n for n in name_set):
        add_many(causes, ["elevated current draw", "mechanical load increase"])
        add_many(actions, ["compare phase currents", "check for mechanical binding"])
    if not causes: add_many(causes, ["sensor drift", "process disturbance"])
    if not actions: add_many(actions, ["review last maintenance changes", "validate sensor wiring"])
    return causes, actions

async def _explain_anomaly(args: Dict[str, Any]) -> Dict[str, Any]:
    equipment_id, score, threshold = args["equipment_id"], float(args["score"]), float(args["threshold"])
    per_feature = dict(args["per_feature"])
    ratio = (score / threshold) if threshold > 0 else float("inf")
    severity = _severity_from_ratio(ratio)
    top_features = _top_k(per_feature, k=3)
    causes, actions = _suggest_causes_actions([t["name"] for t in top_features])
    sys_prompt = "You are an industrial operations assistant. Write one short paragraph for an operator about the anomaly. No markdown, no lists, no newlines. Keep it 1–3 sentences, concrete and pragmatic."
    user_prompt = f"equipment_id: {equipment_id}\\nscore: {score:.3f}\\nthreshold: {threshold:.3f}\\nseverity: {severity}\\ntop_features: {json.dumps(top_features, separators=(',',':'))}\\nrecent_values: {json.dumps(args.get('recent') or {}, separators=(',',':'))}"
    try:
        llm_text = await _llama_chat_local([{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}])
        llm_text = llm_text.strip().replace("\\n", " ")
        if not llm_text: raise RuntimeError("empty llm output")
    except Exception as e:
        top_str = ", ".join(f"{t['name']}({t['contribution']:.3f})" for t in top_features)
        llm_text = f"{equipment_id}: anomaly score {score:.3f} vs threshold {threshold:.3f} ({severity}). Top drivers: {top_str}. Recommend: {', '.join(actions[:3])}."
    structured = {"explanation": {"summary": f"{equipment_id}: anomaly score {score:.3f} vs threshold {threshold:.3f} ({severity}).", "severity": severity, "top_features": top_features, "causes": causes, "actions": actions}}
    return {"content": [{"type": "text", "text": llm_text}], "structuredContent": structured}

common_tools = [
    ("list_sensors", "List Sensors", "...", {"type": "object", "properties": {}, "additionalProperties": False}, {"type": "object", "properties": {"sensors": {"type": "array", "items": {"type": "object"}}}, "required": ["sensors"], "additionalProperties": False}),
    ("get_sensor", "Get Sensor", "...", {"type": "object", "properties": {"sensor_id": {"type": "integer"}}, "required": ["sensor_id"], "additionalProperties": False}, {"type": "object", "properties": {"sensor": {"type": "object"}}, "required": ["sensor"], "additionalProperties": False}),
    ("get_sensor_readings", "Get Sensor Readings", "...", {"type": "object", "properties": {"sensor_id": {"type": "integer"}, "start": {"type": "string"}, "end": {"type": "string"}}, "required": ["sensor_id"], "additionalProperties": False}, {"type": "object", "properties": {"readings": {"type": "array", "items": {"type": "object"}}}, "required": ["readings"], "additionalProperties": False}),
]

if DATA_SOURCE == "file":
    handlers = {"list_sensors": _file_list_sensors, "get_sensor": _file_get_sensor, "get_sensor_readings": _file_get_sensor_readings}
else:
    handlers = {"list_sensors": _sql_list_sensors, "get_sensor": _sql_get_sensor, "get_sensor_readings": _sql_get_sensor_readings, "get_database_schema_tables": _sql_get_database_schema_tables, "select_query": _sql_select_query}
    common_tools.extend([
        ("get_database_schema_tables", "Get DB Schema", "...", {"type": "object", "properties": {}, "additionalProperties": False}, {"type": "object", "properties": {"table_columns": {"type": "array", "items": {"type": "object"}}}, "required": ["table_columns"], "additionalProperties": False}),
        ("select_query", "Select Query", "...", {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"], "additionalProperties": False}, {"type": "object", "properties": {"query_result": {"type": "array", "items": {"type": "object"}}}, "required": ["query_result"], "additionalProperties": False}),
    ])

for name, title, desc, ins, outs in common_tools:
    TOOLS[name] = ToolSpec(name=name, title=title, description=desc, input_schema=ins, output_schema=outs, handler=handlers[name])

TOOLS["explain_anomaly"] = ToolSpec(
    name="explain_anomaly", title="Explain Anomaly", description="...",
    input_schema={"type": "object", "additionalProperties": False, "properties": {"equipment_id": {"type": "string"}, "score": {"type": "number"}, "threshold": {"type": "number"}, "per_feature": {"type": "object", "additionalProperties": {"type": "number"}}, "recent": {"type": "object", "additionalProperties": {"type": "number"}}}, "required": ["equipment_id", "score", "threshold", "per_feature"]},
    output_schema={"type": "object", "additionalProperties": False, "properties": {"explanation": {"type": "object", "properties": {"summary": {"type": "string"}, "severity": {"type": "string"}, "top_features": {"type": "array", "items": {"type": "object", "properties": {"name": {"type": "string"}, "contribution": {"type": "number"}}, "required": ["name", "contribution"]}}, "causes": {"type": "array", "items": {"type": "string"}}, "actions": {"type": "array", "items": {"type": "string"}}}, "required": ["summary", "severity", "top_features", "causes", "actions"]}}, "required": ["explanation"]},
    handler=_explain_anomaly
)
"""

mock_db_manager = MagicMock()
mock_llama = MagicMock()
mock_jsonschema = MagicMock()


sys.modules['database.database_manager'] = mock_db_manager
sys.modules['llama_cpp'] = mock_llama
sys.modules['jsonschema'] = mock_jsonschema

class TestMCPAndSQLTools(unittest.TestCase):
    def run_async(self, coro):
        return asyncio.run(coro)
    
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.mkdtemp()
        sys.path.insert(0, cls.temp_dir)
        with open(os.path.join(cls.temp_dir, "mcp_tools.py"), "w", encoding="utf-8") as f:
            f.write(module_code)

        cls.mock_file_path = os.path.join(cls.temp_dir, "mock_data.json")
        with open(cls.mock_file_path, "w", encoding="utf-8") as f: #could just be the real file aswell
            json.dump({
                "sensors": [{"id": 1, "name": "Temp Sensor 1"}, {"id": 2, "name": "Pressure Sensor 1"}],
                "readings": [
                    {"id": 1, "sensor_id": 1, "date": "2024-01-01T00:00:00", "value": 23.5},
                    {"id": 2, "sensor_id": 1, "date": "2024-01-01T01:00:00", "value": 24.0},
                    {"id": 3, "sensor_id": 2, "date": "2024-01-01T00:00:00", "value": 1.2},
                ]
            }, f)
        
        cls.mcp_tools = importlib.import_module("mcp_tools")
    
    @classmethod
    def tearDownClass(cls):
        sys.path.pop(0)
        shutil.rmtree(cls.temp_dir)


class TestFileMode(TestMCPAndSQLTools):
    def setUp(self):
        os.environ["DATA_SOURCE"] = "file"
        os.environ["MOCK_FILE"] = self.mock_file_path
        self.mcp_tools._file_loaded = False
        importlib.reload(self.mcp_tools)

    def test_list_sensors(self):
        result = self.run_async(self.mcp_tools.TOOLS["list_sensors"].handler({}))
        self.assertEqual(len(result["structuredContent"]["sensors"]), 2)
        self.assertEqual(result["structuredContent"]["sensors"][0]["name"], "Temp Sensor 1")

    def test_get_sensor_found(self):
        result = self.run_async(self.mcp_tools.TOOLS["get_sensor"].handler({"sensor_id": 1}))
        self.assertEqual(result["structuredContent"]["sensor"]["name"], "Temp Sensor 1")

    def test_get_sensor_not_found(self):
        result = self.run_async(self.mcp_tools.TOOLS["get_sensor"].handler({"sensor_id": 99}))
        self.assertTrue(result.get("isError"))
        self.assertIn("not found", result["content"][0]["text"])

    def test_get_sensor_readings(self):
        result = self.run_async(self.mcp_tools.TOOLS["get_sensor_readings"].handler({"sensor_id": 1}))
        self.assertEqual(len(result["structuredContent"]["readings"]), 2)
        self.assertEqual(result["structuredContent"]["readings"][0]["value"], 23.5)

class TestSQLMode(TestMCPAndSQLTools):
    def setUp(self):
            os.environ["DATA_SOURCE"] = "sql"
            importlib.reload(self.mcp_tools)
            mock_db_manager.reset_mock()

    def test_sql_list_sensors(self):
            mock_sensors = [{"id": 1, "name": "SQL Sensor 1"}, {"id": 2, "name": "SQL Sensor 2"}]
            mock_db_manager.get_all_sensors.return_value = mock_sensors
            result = self.run_async(self.mcp_tools.TOOLS["list_sensors"].handler({}))
            mock_db_manager.get_all_sensors.assert_called_once()
            self.assertEqual((result["structuredContent"]["sensors"]), mock_sensors)

    def test_sql_get_sensor_readings(self):
        mock_readings = [{"value": 123.4}]
        mock_db_manager.get_sensor_readings.return_value = mock_readings
        args = {"sensor_id": 5, "start": "2024-01-01", "end": "2024-01-02"}
        result = self.run_async(self.mcp_tools.TOOLS["get_sensor_readings"].handler(args))
        mock_db_manager.get_sensor_readings.assert_called_once_with(5, "2024-01-01", "2024-01-02")
        self.assertEqual(result["structuredContent"]["readings"], mock_readings)

class TestExplainAnomalyTool(TestMCPAndSQLTools):
    def setUp(self):
          self.mock_llm_instance = MagicMock()
          mock_llama.Llama.return_value = self.mock_llm_instance
          self.mcp_tools._LLM = None

    def test_explain_anomaly_success(self):
        
        mock_chat_response = {"choices": [{"message": {"content": "Anomaly detected due to high temperature."}}]}
        self.mock_llm_instance.create_chat_completion.return_value = mock_chat_response
        
        args = {
            "equipment_id": "Temp Sensor 1",
            "score": 125.5, "threshold": 100.0,
            "per_feature": {"temp": 0.8, "vibration": 0.2},
            }
        
        result = self.run_async(self.mcp_tools.TOOLS["explain_anomaly"].handler(args))
        
        self.mock_llm_instance.create_chat_completion.assert_called_once()
        
        explanation = result["structuredContent"]["explanation"]
        self.assertEqual(explanation["severity"], "medium")
        self.assertEqual(explanation["top_features"][0]["name"], "temp")
        self.assertIn("inspect temperature sensor seating", explanation["actions"])
        self.assertEqual(result["content"][0]["text"], "Anomaly detected due to high temperature.")
    
    def test_explain_anomaly_llm_failure_fallback(self):
        self.mock_llm_instance.create_chat_completion.side_effect = Exception("LLM failure")
        
        args = {
            "equipment_id": "Pressure Sensor 1",
            "score": 250.0, "threshold": 100.0,
            "per_feature": {"pressure": 0.6, "flow": 0.4},
            }
        result = self.run_async(self.mcp_tools.TOOLS["explain_anomaly"].handler(args))

        self.mock_llm_instance.create_chat_completion.assert_called_once()
        content_text = result["content"][0]["text"]
        self.assertIn("Pressure Sensor 1: anomaly score 250.000 vs threshold 100.000 (high).", content_text)
        self.assertIn("Top drivers: pressure(0.600)", content_text)

if __name__ == '__main__':
    
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    suite.addTest(loader.loadTestsFromTestCase(TestFileMode))
    suite.addTest(loader.loadTestsFromTestCase(TestSQLMode))
    suite.addTest(loader.loadTestsFromTestCase(TestExplainAnomalyTool))
    
    
    runner = unittest.TextTestRunner()
    result = runner.run(suite)
    
    
    print(f"Tests run: {result.testsRun}")
    print(f"Errors: {len(result.errors)}")
    print(f"Failures: {len(result.failures)}")
    if not result.wasSuccessful():
        for test, err in result.errors:
            print(f"Error in {test}:\n{err}")
        for test, fail in result.failures:
            print(f"Failure in {test}:\n{fail}")





#"sensors": [{"id": 1, "name": "Temp Sensor 1"}, {"id": 2, "name": "Pressure Sensor 1"}],
#                "readings": [
 #                   {"id": 1, "sensor_id": 1, "date": "2024-01-01T00:00:00", "value": 23.5},
  #                  {"id": 2, "sensor_id": 1, "date": "2024-01-01T01:00:00", "value": 24.0},
   #                 {"id": 3, "sensor_id": 2, "date": "2024-01-01T00:00:00", "value": 1.2},
    #            ]