"""
Explain-anomaly MCP tool.

This module registers a single tool named 'explain_anomaly' that produces a concise,
operator-focused explanation for an anomaly. It is provider-agnostic and does not
depend on any LLM runtime. The output contains both human-readable text and a
structured payload with summary, probable causes, suggested actions, severity, and
top contributing features.

Functions
---------
register(tools, ToolSpec)
    Injects the explain_anomaly tool into the provided registry using the given
    ToolSpec factory class from the caller's module.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple


def _rank_features(per_feature: Dict[str, float], k: int = 3) -> List[Tuple[str, float]]:
    """
    Return the top-k features by absolute contribution.
    """
    items = sorted(per_feature.items(), key=lambda kv: abs(float(kv[1])), reverse=True)
    return items[: max(0, k)]


def _cause_hints(feature: str) -> List[str]:
    """
    Provide domain-agnostic hints for a feature name.
    """
    f = feature.lower()
    if any(t in f for t in ("temp", "heat", "therm")):
        return ["abnormal temperature", "cooling flow restrictions", "sensor drift or placement"]
    if any(t in f for t in ("press", "bar", "kpa")):
        return ["pressure excursions", "valve sticking or blockage", "pump performance degradation"]
    if any(t in f for t in ("vib", "accel", "rms")):
        return ["increased vibration", "bearing wear or imbalance", "loosened mounts"]
    if any(t in f for t in ("current", "amps", "amp", "a_phase")):
        return ["elevated current draw", "mechanical load increase", "electrical phase imbalance"]
    if any(t in f for t in ("volt", "v_phase", "supply")):
        return ["supply voltage deviation", "loose terminals", "power quality issues"]
    if any(t in f for t in ("rpm", "speed", "freq", "hz")):
        return ["speed instability", "drive tuning or slip", "mechanical coupling issues"]
    return ["instrumentation outlier", "process upset", "data quality issue"]


def _action_hints(feature: str) -> List[str]:
    """
    Provide minimal actionable checks for a feature name.
    """
    f = feature.lower()
    if any(t in f for t in ("temp", "heat", "therm")):
        return ["verify cooling paths and setpoints", "inspect temperature sensor seating", "check fouling or clogged filters"]
    if any(t in f for t in ("press", "bar", "kpa")):
        return ["inspect valves and strainers", "verify pump state and NPSH", "bleed trapped air if applicable"]
    if any(t in f for t in ("vib", "accel", "rms")):
        return ["check mounts and alignment", "inspect bearings", "re-run balance check if recent maintenance"]
    if any(t in f for t in ("current", "amps", "amp", "a_phase")):
        return ["compare phase currents", "check for mechanical binding", "inspect drive parameters"]
    if any(t in f for t in ("volt", "v_phase", "supply")):
        return ["measure supply voltage at terminals", "tighten connections", "review power quality logs"]
    if any(t in f for t in ("rpm", "speed", "freq", "hz")):
        return ["verify speed reference and feedback", "inspect coupling", "review recent drive alarms"]
    return ["re-seat connector and re-read", "compare to last good baseline", "log a follow-up reading"]


def register(tools: Dict[str, Any], ToolSpec: Any) -> None:
    """
    Register the explain_anomaly tool in the given tools registry.

    The tool expects:
      equipment_id: str
      score: number
      threshold: number
      per_feature: object<string, number>
      recent: optional object<string, number>
      severity: optional int|string (1-5 scale, "low"/"medium"/"high"/"critical", or numeric multiplier)

    The tool returns:
      content: list of text segments
      structuredContent.explanation: object with summary, causes, actions, severity, and top_features
    """
    input_schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "equipment_id": {"type": "string"},
            "score": {"type": "number"},
            "threshold": {"type": "number"},
            "per_feature": {
                "type": "object",
                "additionalProperties": {"type": "number"},
            },
            "recent": {
                "type": "object",
                "additionalProperties": {"type": "number"},
            },
            "severity": {
                "oneOf": [
                    {"type": "integer", "minimum": 1, "maximum": 5},
                    {"type": "string", "enum": ["low", "medium", "high", "critical"]},
                    {"type": "number", "not": {"type": "integer"}}
                ]
            },
        },
        "required": ["equipment_id", "score", "threshold", "per_feature", "severity"],
    }

    output_schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "explanation": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "summary": {"type": "string"},
                    "severity": {"type": "string"},
                    "top_features": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "name": {"type": "string"},
                                "contribution": {"type": "number"},
                            },
                            "required": ["name", "contribution"],
                        },
                    },
                    "causes": {"type": "array", "items": {"type": "string"}},
                    "actions": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["summary", "severity", "top_features", "causes", "actions"],
            }
        },
        "required": ["explanation"],
    }

    async def _handler(args: Dict[str, Any]) -> Dict[str, Any]:
        """
        Produce a concise explanation and structured guidance for an anomaly.
        """
        equipment_id = str(args["equipment_id"])
        score = float(args["score"])
        threshold = float(args["threshold"])
        per_feature = {str(k): float(v) for k, v in (args.get("per_feature") or {}).items()}
        recent = {str(k): float(v) for k, v in (args.get("recent") or {}).items()} if args.get("recent") else {}

        # Parse severity from args (now required)
        severity_input = args["severity"]
        if isinstance(severity_input, str):
            # String severity
            sev = severity_input.lower()
            if sev not in ["low", "medium", "high", "critical"]:
                sev = "medium"  # default fallback
        elif isinstance(severity_input, int):
            # Integer severity (1-5 scale)
            if severity_input >= 4:
                sev = "critical"
            elif severity_input >= 3:
                sev = "high"
            elif severity_input >= 2:
                sev = "medium"
            else:
                sev = "low"
        elif isinstance(severity_input, (int, float)):
            # Numeric severity - assume it's a score multiplier
            if severity_input >= 2.0:
                sev = "critical"
            elif severity_input >= 1.5:
                sev = "high"
            elif severity_input >= 1.0:
                sev = "medium"
            else:
                sev = "low"
        else:
            sev = "medium"  # fallback

        top = _rank_features(per_feature, 3)
        top_names = [n for n, _ in top]
        top_struct = [{"name": n, "contribution": float(c)} for n, c in top]

        causes: List[str] = []
        actions: List[str] = []
        for n in top_names:
            for c in _cause_hints(n):
                if c not in causes:
                    causes.append(c)
            for a in _action_hints(n):
                if a not in actions:
                    actions.append(a)

        summary = f"{equipment_id}: anomaly score {score:.3f} vs threshold {threshold:.3f} ({sev}). Top drivers: " + ", ".join(
            f"{n}({per_feature.get(n, 0.0):.3f})" for n in top_names
        )

        text_lines = [
            summary,
            "",
            "Likely causes:",
            *[f"- {c}" for c in causes[:5]],
            "",
            "Next actions:",
            *[f"- {a}" for a in actions[:5]],
        ]
        text_blob = "\n".join(text_lines).strip()

        structured = {
            "explanation": {
                "summary": summary,
                "severity": sev,
                "top_features": top_struct,
                "causes": causes[:8],
                "actions": actions[:8],
            }
        }

        return {
            "content": [{"type": "text", "text": text_blob}],
            "structuredContent": structured,
        }

    tools["explain_anomaly"] = ToolSpec(
        name="explain_anomaly",
        title="Explain Anomaly",
        description="Generate a concise operator-facing explanation with likely causes and next actions.",
        input_schema=input_schema,
        output_schema=output_schema,
        handler=_handler,
    )
