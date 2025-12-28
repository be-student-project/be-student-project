from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from opcua import Client, ua, Node

from config import OPCUA_ENDPOINT, OPCUA_NS_INDEX, OPCUA_EQUIPMENT


logger = logging.getLogger("insight.advisor")

ADVISOR_RESOLVE_BACKOFF_SEC = float(os.getenv("OPCUA_RESOLVE_BACKOFF_SEC", "2.0"))


@dataclass
class EquipmentState:
    """
    Per-equipment smoothing and advisor state.

    This structure tracks:

      • Whether an anomaly is currently considered active.
      • How many consecutive anomalous windows have been seen.
      • How many consecutive normal windows have been seen.
      • When the last advisor suggestion was triggered.
      • The last anomaly score observed.

    The values are used to apply K/L hysteresis and per-equipment cooldown
    so that the HMI does not flicker and the advisor is not spammed.
    """

    active: bool = False
    consec_anom: int = 0
    consec_normal: int = 0
    last_trigger_ts: float = 0.0
    last_score: float = 0.0


from .severity import calculate_anomaly_severity

# NOTE: The implementation was moved to `insight-backend/explanation/severity.py` to
# centralize the calculation. Import the canonical function above.


def _host_resolves(host: str, port: int) -> bool:
    """
    Check whether endpoint host:port is currently resolvable.
    """
    try:
        socket.getaddrinfo(host, port)
        return True
    except OSError:
        return False


def _parse_endpoint() -> Tuple[str, int]:
    """
    Parse OPC UA endpoint into (host, port) for DNS checks.
    """
    u = urlparse(OPCUA_ENDPOINT)
    host = u.hostname or ""
    port = u.port or 4840
    return host, port


class AnomalyAdvisor:
    """
    Streaming anomaly advisor for OPC UA.

    This component subscribes to streaming anomaly events emitted by the
    LSTM autoencoder engine via the Streamer. It applies temporal smoothing
    (K/L consecutive-window hysteresis), maps anomaly scores to OPC UA
    "Anomalies" nodes, and obtains LLM-based suggestions from /advisor/suggest.

    The smoothing rules are:

      • An anomaly becomes active when K consecutive anomalous windows are
        observed, each sufficiently above the model threshold.

      • An active anomaly is cleared when L consecutive windows are
        classified as normal.

      • A per-equipment cooldown prevents repeated advisor requests in rapid
        succession, even if anomalies recur.

    The advisor assumes that the simulator exposes, for each machine:

      Objects/
        Machines/
          MachineN/
            Anomalies/
              Active, Type, AffectedTag, Severity, Description, ErrorCode
              Suggestions/ (optional)
            Advisor/
              SuggestionAvailable, TargetTag, TargetID,
              SuggestedValue, SuggestionMessage, AcceptCommand
    """

    def __init__(self) -> None:
        """
        Initialize smoothing parameters, static tag registry, and OPC UA
        client without connecting. The actual connection and node discovery
        are performed in start().
        """
        self.trigger_consec: int = int(os.getenv("INSIGHT_ADVISOR_K", "4"))
        self.clear_consec: int = int(os.getenv("INSIGHT_ADVISOR_L", "6"))
        self.score_margin: float = float(os.getenv("INSIGHT_ADVISOR_MARGIN", "1.05"))
        self.cooldown_sec: float = float(os.getenv("INSIGHT_ADVISOR_COOLDOWN_SEC", "60.0"))
        self._timeout_sec: Optional[float] = self._parse_timeout(
            os.getenv("INSIGHT_ADVISOR_TIMEOUT_SEC", "300")
        )

        self._states: Dict[str, EquipmentState] = {}
        self._client: Optional[Client] = None
        self._equipment_nodes: Dict[str, Dict[str, Dict[str, Node]]] = {}
        self._ready: bool = False
        self._opc_lock: asyncio.Lock = asyncio.Lock()

        self._connect_task: Optional[asyncio.Task] = None
        self._stop_event: asyncio.Event = asyncio.Event()

        self._tag_registry: Dict[str, int] = {
            "WaitOffset": 10,
            "TapeLength": 20,
            "AxisMaster": 30,
            "SpeedOffset": 40,
            "SparkSensitivity": 50,
            "Dual_mode": 70,
            "LayOn": 80,
            "OnRollPosMM": 90,
            "OnRollPosMMs": 100,
            "ChuckSpeedRPM": 110,
            "ChuckSpeedMMs": 120,
        }
        self.available_tags: List[str] = sorted(self._tag_registry.keys())

        self._scenario_feature_map: Dict[str, List[str]] = {
            "lane_drift_suspected": ["DiffBetwLanes", "Web1", "Web2", "AxisInfeedNip"],
            "registration_issue_suspected": ["MissingRegMarks"],
            "sensor_stuck_suspected": ["Web1", "Web2"],
            "ion_fault_suspected": ["IonizationStatus"],
            "winder_slip_suspected": ["OnRollPosMMs", "ChuckSpeedMMs"],
        }

        self._advisor_url: str = (
            os.getenv("INSIGHT_ADVISOR_URL")
            or os.getenv("INSIGHT_MCP_AGENT_URL")
            or "http://mcp:8090/advisor/suggest"
        )

    @staticmethod
    def _parse_timeout(raw: str) -> Optional[float]:
        """
        Parse a timeout string into a float or None for unlimited.

        A value of "none" (case-insensitive) disables explicit timeouts,
        letting the underlying socket default apply.
        """
        raw = raw.strip().lower()
        if raw in ("", "none", "off", "disable", "disabled"):
            return None
        try:
            v = float(raw)
        except ValueError:
            return 300.0
        if v <= 0:
            return None
        return v

    async def start(self) -> None:
        """
        Start a background connection loop to the OPC UA endpoint.

        This returns immediately and never raises, even if the simulator
        is not yet running. The loop will keep retrying until a connection
        and node discovery succeed.
        """
        # print(f"=== ADVISOR.start() called, _ready={self._ready}, _connect_task={self._connect_task} ===", flush=True)
        async with self._opc_lock:
            if self._connect_task is not None:
                # print("=== ADVISOR.start(): _connect_task already exists, returning ===", flush=True)
                return
            self._stop_event.clear()
            # print(f"=== ADVISOR.start(): Creating _connect_task for {OPCUA_ENDPOINT} ===", flush=True)
            self._connect_task = asyncio.create_task(
                self._connect_loop(), name="advisor-opc-connect"
            )
        # print("=== ADVISOR.start(): Task created, returning ===", flush=True)

    async def _connect_loop(self) -> None:
        """
        Background loop that attempts OPC UA connection + node discovery
        with a small backoff if the endpoint is not yet available.
        """
        # print(f"=== ADVISOR._connect_loop(): Starting, endpoint={OPCUA_ENDPOINT} ===", flush=True)
        host, port = _parse_endpoint()
        told_unresolvable = False

        while not self._stop_event.is_set():
            try:
                if not _host_resolves(host, port):
                    if not told_unresolvable:
                        # print(f"=== ADVISOR._connect_loop(): Host {host}:{port} not resolvable yet ===", flush=True)
                        logger.info(
                            "Advisor: OPC UA endpoint not resolvable yet: %s (will retry)",
                            OPCUA_ENDPOINT,
                        )
                        told_unresolvable = True
                    await asyncio.sleep(ADVISOR_RESOLVE_BACKOFF_SEC)
                    continue

                # print(f"=== ADVISOR._connect_loop(): Connecting to {OPCUA_ENDPOINT} ===", flush=True)
                logger.info("Advisor: connecting to OPC UA endpoint: %s", OPCUA_ENDPOINT)
                client = Client(OPCUA_ENDPOINT)
                client.uaclient._timeout = 10  # Increase connection timeout to 10 seconds
                client.connect()

                async with self._opc_lock:
                    self._client = client
                    self._discover_equipment_nodes()
                    self._ready = True

                print(f"=== ADVISOR._connect_loop(): SUCCESS! Ready=True, equipment count={len(self._equipment_nodes)} ===", flush=True)
                logger.info(
                    "Advisor OPC UA discovery completed for %d equipment(s)",
                    len(self._equipment_nodes),
                )
                return

            except Exception as exc:
                print(f"=== ADVISOR._connect_loop(): Connection failed: {exc} ===", flush=True)
                logger.warning(
                    "Advisor OPC UA connection attempt failed; will retry in %.1fs: %s",
                    ADVISOR_RESOLVE_BACKOFF_SEC,
                    exc,
                )
                async with self._opc_lock:
                    if self._client is not None:
                        try:
                            self._client.disconnect()
                        except Exception:
                            pass
                        self._client = None
                    self._ready = False

                await asyncio.sleep(ADVISOR_RESOLVE_BACKOFF_SEC)

    async def stop(self) -> None:
        """
        Stop the background connection loop and close the OPC UA client.
        """
        async with self._opc_lock:
            self._stop_event.set()
            if self._connect_task is not None:
                self._connect_task.cancel()
                self._connect_task = None

            if self._client is not None:
                try:
                    self._client.disconnect()
                except Exception:
                    pass
                self._client = None

            self._ready = False

    def _find_child_by_name(self, parent: Node, name: str) -> Node:
        """
        Find a direct child node of parent by its BrowseName.Name, ignoring
        namespace index differences.
        """
        for child in parent.get_children():
            try:
                bname = child.get_browse_name().Name
            except Exception:
                continue
            if bname == name:
                return child
        raise KeyError(name)

    def _discover_suggestion_slots(self, suggestions_parent: ua.Node) -> List[Dict[str, ua.Node]]:
        """
        Discover suggestion slots under Anomalies/Suggestions in a robust manner.

        Expected (one possible layout):

          Anomalies/
            Suggestions/
              Suggestion1/
                Title, ShortText, Actions OR Action1..ActionN
              Suggestion2/ ...

        The discovery tolerates partial layouts and missing nodes.
        """
        slots: List[Dict[str, ua.Node]] = []

        children: List[Tuple[str, ua.Node]] = []
        for c in suggestions_parent.get_children():
            try:
                children.append((c.get_browse_name().Name, c))
            except Exception:
                continue

        def _slot_key(name: str) -> Tuple[int, str]:
            digits = "".join([ch for ch in name if ch.isdigit()])
            if digits:
                try:
                    return (int(digits), name)
                except Exception:
                    return (9999, name)
            return (9999, name)

        children.sort(key=lambda kv: _slot_key(kv[0]))

        for nm, node in children:
            if not nm.lower().startswith("suggestion"):
                continue

            slot_nodes: Dict[str, ua.Node] = {"slot": node}

            for field in ("Title", "ShortText", "Text", "Actions", "TargetTag", "Mode", "Adjustment"):
                try:
                    slot_nodes[field.lower()] = self._find_child_by_name(node, field)
                except Exception:
                    pass

            action_children: List[Tuple[str, ua.Node]] = []
            for c2 in node.get_children():
                try:
                    nm2 = c2.get_browse_name().Name
                except Exception:
                    continue
                if nm2.lower().startswith("action") and nm2.lower() != "actions":
                    action_children.append((nm2, c2))
            action_children.sort(key=lambda kv: _slot_key(kv[0]))
            for i, (_, act_node) in enumerate(action_children[:8]):
                slot_nodes[f"action_{i+1}"] = act_node

            if any(k in slot_nodes for k in ("title", "shorttext", "text", "actions")) or any(
                k.startswith("action_") for k in slot_nodes.keys()
            ):
                slots.append(slot_nodes)

        return slots

    def _discover_equipment_nodes(self) -> None:
        """
        Discover Anomalies and Advisor nodes for all configured equipment.

        For each equipment name in OPCUA_EQUIPMENT this method attempts to
        locate the corresponding MachineN object and its Anomalies and
        Advisor sub-objects. If Anomalies or Advisor is missing, that
        capability is disabled for the specific equipment.
        """
        if self._client is None:
            raise RuntimeError("Advisor OPC UA client is not connected")

        root = self._client.get_root_node()
        machines_folder = root.get_child(["0:Objects", f"{OPCUA_NS_INDEX}:Machines"])

        self._equipment_nodes.clear()

        for eq_name in OPCUA_EQUIPMENT:
            try:
                machine = machines_folder.get_child([f"{OPCUA_NS_INDEX}:{eq_name}"])
            except Exception:
                logger.warning(
                    "Advisor: equipment %s not found in OPC UA address space",
                    eq_name,
                )
                continue

            anomalies_nodes: Dict[str, Node] = {}
            advisor_nodes: Dict[str, Node] = {}
            suggestion_slots: List[Dict[str, Node]] = []

            try:
                anomalies = self._find_child_by_name(machine, "Anomalies")
                anomalies_nodes["active"] = self._find_child_by_name(anomalies, "Active")
                anomalies_nodes["type"] = self._find_child_by_name(anomalies, "Type")
                anomalies_nodes["affected_tag"] = self._find_child_by_name(anomalies, "AffectedTag")
                anomalies_nodes["severity"] = self._find_child_by_name(anomalies, "Severity")
                anomalies_nodes["description"] = self._find_child_by_name(anomalies, "Description")
                anomalies_nodes["error_code"] = self._find_child_by_name(anomalies, "ErrorCode")

                try:
                    suggestions = self._find_child_by_name(anomalies, "Suggestions")
                    suggestion_slots = self._discover_suggestion_slots(suggestions)
                except Exception:
                    suggestion_slots = []

            except Exception:
                logger.warning(
                    "Equipment %s has no Anomalies folder; ML anomaly write-back disabled for this equipment",
                    eq_name,
                )

            try:
                advisor = self._find_child_by_name(machine, "Advisor")
                advisor_nodes["available"] = self._find_child_by_name(advisor, "SuggestionAvailable")
                advisor_nodes["target_tag"] = self._find_child_by_name(advisor, "TargetTag")
                advisor_nodes["target_id"] = self._find_child_by_name(advisor, "TargetID")
                advisor_nodes["value"] = self._find_child_by_name(advisor, "SuggestedValue")
                advisor_nodes["message"] = self._find_child_by_name(advisor, "SuggestionMessage")
                advisor_nodes["accept"] = self._find_child_by_name(advisor, "AcceptCommand")

                # Try to discover extended legacy nodes (optional)
                for key, bname in [
                    ("title", "SuggestionTitle"),
                    ("summary", "SuggestionSummary"),
                    ("severity_str", "SuggestionSeverity"),
                    ("action_count", "SuggestionActionCount"),
                    ("action1", "SuggestionAction1"),
                    ("action2", "SuggestionAction2"),
                    ("action3", "SuggestionAction3"),
                ]:
                    try:
                        advisor_nodes[key] = self._find_child_by_name(advisor, bname)
                    except Exception:
                        pass
            except Exception:
                logger.warning(
                    "Equipment %s has no Advisor folder; advisor suggestions disabled for this equipment",
                    eq_name,
                )

            if anomalies_nodes or advisor_nodes:
                self._equipment_nodes[eq_name] = {
                    "anomaly": anomalies_nodes,
                    "advisor": advisor_nodes,
                    "suggestion_slots": suggestion_slots,
                }
                logger.info("Equipment %s discovery: found advisor keys: %s", eq_name, list(advisor_nodes.keys()))

    async def handle_event(self, ev: Dict) -> None:
        """
        Entry point for streaming anomaly events from the OPC UA Streamer.

        This coroutine implements the K/L hysteresis logic.
        """
        # print(f"=== ADVISOR.handle_event(): Received event type={ev.get('type')}, equipment_id={ev.get('equipment_id')}, anomaly={ev.get('anomaly')}, score={ev.get('score')} ===", flush=True)
        
        if ev.get("type") != "score":
            # print(f"=== ADVISOR.handle_event(): Ignoring event (type != score) ===", flush=True)
            return

        equipment_id = ev.get("equipment_id")
        if not equipment_id:
            # print(f"=== ADVISOR.handle_event(): Ignoring event (no equipment_id) ===", flush=True)
            return

        state = self._states.setdefault(equipment_id, EquipmentState())
        score = float(ev.get("score", 0.0))
        threshold = float(ev.get("threshold", 0.0))
        is_anom = bool(ev.get("anomaly", False))
        now = float(ev.get("ts", time.time()))
        state.last_score = score

        strong_anomaly = is_anom and (threshold <= 0.0 or score > threshold * self.score_margin)
        # print(f"=== ADVISOR.handle_event(): equipment_id={equipment_id}, score={score:.2f}, threshold={threshold:.2f}, is_anom={is_anom}, strong_anomaly={strong_anomaly}, consec_anom={state.consec_anom}, consec_normal={state.consec_normal}, active={state.active} ===", flush=True)

        if strong_anomaly:
            state.consec_anom += 1
            state.consec_normal = 0
        else:
            state.consec_normal += 1
            state.consec_anom = 0

        if state.active:
            if state.consec_normal >= self.clear_consec:
                state.active = False
                await self._clear_equipment_anomaly(equipment_id)
            # print(f"=== ADVISOR.handle_event(): Already active, checking clear condition (consec_normal={state.consec_normal}, clear_consec={self.clear_consec}) ===", flush=True)
            return

        if not strong_anomaly:
            # print(f"=== ADVISOR.handle_event(): Not a strong anomaly, ignoring ===", flush=True)
            return

        if state.consec_anom < self.trigger_consec:
            # print(f"=== ADVISOR.handle_event(): Not enough consecutive anomalies (consec_anom={state.consec_anom}, trigger_consec={self.trigger_consec}) ===", flush=True)
            return

        if now - state.last_trigger_ts < self.cooldown_sec:
            # print(f"=== ADVISOR.handle_event(): Still in cooldown period ===", flush=True)
            return

        # print(f"=== ADVISOR.handle_event(): TRIGGERING ADVISOR for {equipment_id}! ===", flush=True)
        state.active = True
        state.last_trigger_ts = now

        try:
            anomaly_type = self._guess_anomaly_type(ev.get("per_feature") or {})
            await self._write_equipment_anomaly(equipment_id, anomaly_type, ev)
            await self._handle_suggestion(equipment_id, anomaly_type, ev)
        except Exception:
            logger.exception(
                "Failed to handle anomaly event for %s",
                equipment_id,
            )

    def _guess_anomaly_type(self, per_feature: Dict[str, float]) -> str:
        """
        Infer a coarse anomaly type label from per-feature reconstruction
        error values.
        """
        if not per_feature:
            return "data_anomaly"

        best_label = "data_anomaly"
        best_score = -1.0

        for label, keys in self._scenario_feature_map.items():
            total = sum(float(per_feature.get(k, 0.0)) for k in keys)
            if total > best_score:
                best_score = total
                best_label = label

        return best_label

    def _dominant_feature(self, per_feature: Dict[str, float]) -> str:
        """
        Select the feature with the largest reconstruction error as a single
        "affected tag" indicator for the Anomalies node.
        """
        if not per_feature:
            return ""
        return max(per_feature.items(), key=lambda kv: float(kv[1]))[0]

    def _severity_str_to_int(self, severity: str) -> int:
        """
        Map advisor severity strings into the existing Anomalies.Severity integer.
        """
        s = (severity or "").strip().lower()
        if s in ("none", ""):
            return 0
        if s == "low":
            return 1
        if s == "moderate":
            return 2
        if s in ("high"):
            return 3
        return 0

    async def _clear_equipment_anomaly(self, equipment_id: str) -> None:
        """
        Clear OPC UA Anomalies and Advisor state for the given equipment.

        This operation sets Anomalies.Active to False, resets the textual
        fields, hides any advisor suggestion currently visible, and clears
        suggestion slots if present.
        """
        if not self._ready or equipment_id not in self._equipment_nodes:
            return

        async with self._opc_lock:
            nodes = self._equipment_nodes.get(equipment_id, {})
            anomaly_nodes = nodes.get("anomaly", {})
            advisor_nodes = nodes.get("advisor", {})
            slots = nodes.get("suggestion_slots", []) or []

            try:
                if anomaly_nodes:
                    anomaly_nodes.get("active").set_value(ua.Variant(False, ua.VariantType.Boolean))
                    anomaly_nodes.get("type").set_value(ua.Variant("", ua.VariantType.String))
                    anomaly_nodes.get("affected_tag").set_value(ua.Variant("", ua.VariantType.String))
                    anomaly_nodes.get("severity").set_value(ua.Variant(0, ua.VariantType.Int16))
                    anomaly_nodes.get("description").set_value(ua.Variant("", ua.VariantType.String))
                    anomaly_nodes.get("error_code").set_value(ua.Variant(0, ua.VariantType.Int16))

                for slot in slots:
                    if "title" in slot:
                        slot["title"].set_value(ua.Variant("", ua.VariantType.String))
                    if "shorttext" in slot:
                        slot["shorttext"].set_value(ua.Variant("", ua.VariantType.String))
                    if "text" in slot:
                        slot["text"].set_value(ua.Variant("", ua.VariantType.String))
                    if "actions" in slot:
                        slot["actions"].set_value(ua.Variant("", ua.VariantType.String))
                    for k, n in slot.items():
                        if k.startswith("action_"):
                            n.set_value(ua.Variant("", ua.VariantType.String))
                    if "targettag" in slot:
                        slot["targettag"].set_value(ua.Variant("", ua.VariantType.String))
                    if "mode" in slot:
                        slot["mode"].set_value(ua.Variant("", ua.VariantType.String))
                    if "adjustment" in slot:
                        slot["adjustment"].set_value(ua.Variant(0.0, ua.VariantType.Double))

                if advisor_nodes:
                    advisor_nodes.get("available").set_value(ua.Variant(False, ua.VariantType.Boolean))
                    advisor_nodes.get("target_tag").set_value(ua.Variant("", ua.VariantType.String))
                    advisor_nodes.get("target_id").set_value(ua.Variant(0, ua.VariantType.Int16))
                    advisor_nodes.get("value").set_value(ua.Variant(0.0, ua.VariantType.Double))
                    advisor_nodes.get("message").set_value(ua.Variant("", ua.VariantType.String))
                    advisor_nodes.get("accept").set_value(ua.Variant(False, ua.VariantType.Boolean))

                    # Clear extended legacy nodes
                    for k in ["title", "summary", "severity_str", "action1", "action2", "action3"]:
                        if k in advisor_nodes:
                            advisor_nodes[k].set_value(ua.Variant("", ua.VariantType.String))
                    if "action_count" in advisor_nodes:
                        advisor_nodes["action_count"].set_value(ua.Variant(0, ua.VariantType.Int16))

                logger.info("Cleared anomaly and advisor state for %s", equipment_id)
            except Exception as exc:
                logger.exception(
                    "Failed to clear OPC UA anomaly state for %s: %s",
                    equipment_id,
                    exc,
                )

    async def _write_equipment_anomaly(self, equipment_id: str, anomaly_type: str, ev: Dict) -> None:
        """
        Write the current anomaly status for an equipment to OPC UA nodes.

        The severity is derived heuristically from the ratio between the
        anomaly score and the model threshold. The description is a generic
        message that references the inferred anomaly type and the current
        score.
        """
        if not self._ready or equipment_id not in self._equipment_nodes:
            return

        score = float(ev.get("score", 0.0))
        threshold = float(ev.get("threshold", 0.0))

        if threshold > 0.0:
            ratio = score / threshold
        else:
            ratio = 1.0

        severity = calculate_anomaly_severity(score, threshold)

        description = (
            f"Model detected {anomaly_type.replace('_', ' ')} "
            f"(score={score:.3f}, threshold={threshold:.3f}, ratio={ratio:.2f})."
        )

        async with self._opc_lock:
            nodes = self._equipment_nodes.get(equipment_id, {})
            anomaly_nodes = nodes.get("anomaly", {})

            if not anomaly_nodes:
                return

            try:
                anomaly_nodes["active"].set_value(ua.Variant(True, ua.VariantType.Boolean))
                anomaly_nodes["type"].set_value(ua.Variant(anomaly_type, ua.VariantType.String))
                anomaly_nodes["affected_tag"].set_value(
                    ua.Variant(self._dominant_feature(ev.get("per_feature") or {}), ua.VariantType.String)
                )
                anomaly_nodes["severity"].set_value(ua.Variant(severity, ua.VariantType.Int16))
                anomaly_nodes["description"].set_value(ua.Variant(description, ua.VariantType.String))
                anomaly_nodes["error_code"].set_value(ua.Variant(900 + severity, ua.VariantType.Int16))
                logger.info(
                    "Wrote anomaly state for %s: type=%s severity=%d score=%.3f",
                    equipment_id,
                    anomaly_type,
                    severity,
                    score,
                )
            except Exception as exc:
                logger.exception(
                    "Failed to write OPC UA anomaly state for %s: %s",
                    equipment_id,
                    exc,
                )

    def _compute_suggested_value(
        self,
        target_tag: str,
        mode: str,
        adjustment: float,
        ev: Dict,
    ) -> float:
        """
        Convert (mode, adjustment) into an absolute SuggestedValue.

        For relative mode, this adds the adjustment to the most recent value
        when available, otherwise it returns the adjustment as-is.
        """
        m = (mode or "").strip().lower()
        if m == "absolute":
            return float(adjustment)

        recent = ev.get("recent") or {}
        if isinstance(recent, dict) and target_tag in recent:
            try:
                return float(recent.get(target_tag)) + float(adjustment)
            except Exception:
                return float(adjustment)

        return float(adjustment)

    def _pick_primary_param_suggestion(self, suggestions: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """
        Pick the first suggestion that contains a usable (target_tag, adjustment) pair.
        """
        for s in suggestions:
            if not isinstance(s, dict):
                continue
            target_tag = s.get("target_tag")
            adjustment = s.get("adjustment")
            if isinstance(target_tag, str) and target_tag.strip() and adjustment is not None:
                try:
                    float(adjustment)
                    return s
                except Exception:
                    continue
        return None

    async def _handle_suggestion(self, equipment_id: str, anomaly_type: str, ev: Dict) -> None:
        """
        Obtain advisor suggestions and write them to OPC UA.

        This keeps the legacy Advisor mailbox nodes intact for UI compatibility,
        and also writes to Anomalies/Suggestions slots when present.
        """
        # print(f"=== _handle_suggestion(): Called for {equipment_id}, _ready={self._ready}, has_equipment_nodes={equipment_id in self._equipment_nodes} ===", flush=True)
        if not self._ready or equipment_id not in self._equipment_nodes:
            # print(f"=== _handle_suggestion(): Early return (not ready or equipment not found) ===", flush=True)
            return

        # print(f"=== _handle_suggestion(): Fetching suggestion from MCP for {equipment_id}, anomaly_type={anomaly_type} ===", flush=True)
        resp = await self._fetch_suggestion(equipment_id, anomaly_type, ev)
        if not resp:
            # print(f"=== _handle_suggestion(): No response from MCP, returning ===", flush=True)
            return
        # print(f"=== _handle_suggestion(): Got MCP response with {len(resp.get('suggestions', []))} suggestions ===", flush=True)

        severity_str = str(resp.get("severity") or "")
        analysis = str(resp.get("analysis") or "")
        suggestions = resp.get("suggestions") or []

        if not isinstance(suggestions, list) or not suggestions:
            logger.warning("Advisor suggest response missing suggestions for %s: %s", equipment_id, resp)
            # print(f"=== _handle_suggestion(): No valid suggestions list, returning ===", flush=True)
            return
        
        # print(f"=== _handle_suggestion(): severity='{severity_str}', suggestions={len(suggestions)}, starting OPC UA writes ===", flush=True)
        
        # Get current timestamp for last_updated field
        import datetime
        now_str = datetime.datetime.utcnow().isoformat() + "Z"

        async with self._opc_lock:
            nodes = self._equipment_nodes.get(equipment_id, {})
            anomaly_nodes = nodes.get("anomaly", {})
            advisor_nodes = nodes.get("advisor", {})
            slots = nodes.get("suggestion_slots", []) or []

            try:
                if anomaly_nodes:
                    anomaly_nodes.get("severity").set_value(
                        ua.Variant(self._severity_str_to_int(severity_str), ua.VariantType.Int16)
                    )
                    if analysis:
                        anomaly_nodes.get("description").set_value(ua.Variant(analysis, ua.VariantType.String))

                for i, s in enumerate(suggestions):
                    if not isinstance(s, dict):
                        continue

                    title = str(s.get("title") or "")
                    short_text = str(s.get("short_text") or s.get("text") or "")
                    actions = s.get("actions") or []
                    if not isinstance(actions, list):
                        actions = []
                    actions_list = [str(a).strip() for a in actions if str(a).strip()]
                    actions_joined = "\n".join([f"- {a}" for a in actions_list]) if actions_list else ""

                    target_tag = str(s.get("target_tag") or "")
                    mode = str(s.get("mode") or "")
                    adjustment = s.get("adjustment", None)

                    if i < len(slots):
                        slot = slots[i]
                        if "title" in slot:
                            slot["title"].set_value(ua.Variant(title, ua.VariantType.String))
                        if "shorttext" in slot:
                            slot["shorttext"].set_value(ua.Variant(short_text, ua.VariantType.String))
                        if "text" in slot and short_text:
                            slot["text"].set_value(ua.Variant(short_text, ua.VariantType.String))

                        if "actions" in slot:
                            slot["actions"].set_value(ua.Variant(actions_joined, ua.VariantType.String))
                        else:
                            for j in range(1, 9):
                                key = f"action_{j}"
                                if key in slot:
                                    val = actions_list[j - 1] if j - 1 < len(actions_list) else ""
                                    slot[key].set_value(ua.Variant(val, ua.VariantType.String))

                        if "targettag" in slot and target_tag:
                            slot["targettag"].set_value(ua.Variant(target_tag, ua.VariantType.String))
                        if "mode" in slot and mode:
                            slot["mode"].set_value(ua.Variant(mode, ua.VariantType.String))
                        if "adjustment" in slot and adjustment is not None:
                            try:
                                slot["adjustment"].set_value(
                                    ua.Variant(float(adjustment), ua.VariantType.Double)
                                )
                            except Exception:
                                pass

                primary = self._pick_primary_param_suggestion(suggestions)
                if advisor_nodes:
                    advisor_nodes["available"].set_value(ua.Variant(True, ua.VariantType.Boolean))
                    advisor_nodes["accept"].set_value(ua.Variant(False, ua.VariantType.Boolean))

                    if primary is None:
                        msg = short_text or title or analysis or "AI suggestion available"
                        advisor_nodes["target_tag"].set_value(ua.Variant("", ua.VariantType.String))
                        advisor_nodes["target_id"].set_value(ua.Variant(0, ua.VariantType.Int16))
                        advisor_nodes["value"].set_value(ua.Variant(0.0, ua.VariantType.Double))
                        advisor_nodes["message"].set_value(ua.Variant(msg, ua.VariantType.String))
                        actions_for_fields = []
                    else:
                        target_tag = str(primary.get("target_tag") or "")
                        mode = str(primary.get("mode") or "")
                        adjustment = float(primary.get("adjustment"))
                        value = self._compute_suggested_value(target_tag, mode, adjustment, ev)
                        tag_id = int(self._tag_registry.get(target_tag, 0))

                        msg = str(primary.get("short_text") or primary.get("title") or analysis or "AI suggestion")
                        actions_for_fields = primary.get("actions") or []
                        if not isinstance(actions_for_fields, list):
                            actions_for_fields = []
                        
                        advisor_nodes["target_tag"].set_value(ua.Variant(target_tag, ua.VariantType.String))
                        advisor_nodes["target_id"].set_value(ua.Variant(tag_id, ua.VariantType.Int16))
                        advisor_nodes["value"].set_value(ua.Variant(float(value), ua.VariantType.Double))
                        advisor_nodes["message"].set_value(ua.Variant(msg, ua.VariantType.String))

                    for idx, action in enumerate(actions_for_fields, start=1):
                        key = f"action{idx}"
                        node = advisor_nodes.get(key)
                        if node is not None:
                            node.set_value(
                                ua.Variant(str(action), ua.VariantType.String)
                            )

                    for idx in range(len(actions_for_fields) + 1, 4):
                        key = f"action{idx}"
                        node = advisor_nodes.get(key)
                        if node is not None:
                            node.set_value(
                                ua.Variant("", ua.VariantType.String)
                            )

                    if "last_updated" in advisor_nodes:
                        advisor_nodes["last_updated"].set_value(
                            ua.Variant(now_str, ua.VariantType.String)
                        )

                logger.info(
                    "Advisor suggestions written for %s: severity=%s suggestions=%d slots=%d",
                    equipment_id,
                    severity_str,
                    len(suggestions),
                    len(slots),
                )
                # print(f"=== _handle_suggestion(): OPC UA writes completed, checking for anomaly_id ===", flush=True)
                
                # Update database with advisor suggestions if anomaly_id is available
                # Note: ev may have _anomaly_row_id set by anomaly store, but there's a race condition
                # If not present, query the database for the most recent active anomaly for this equipment
                anomaly_id = ev.get("_anomaly_row_id")
                # print(f"=== _handle_suggestion(): anomaly_id from event: {anomaly_id} ===", flush=True)
                
                if not anomaly_id:
                    # Query database for most recent unclosed anomaly for this equipment
                    # print(f"=== _handle_suggestion(): No anomaly_id in event, querying database for {equipment_id} ===", flush=True)
                    try:
                        from anomalies import store as anomaly_store
                        anomaly_id = anomaly_store.get_latest_active_anomaly_id(equipment_id)
                        # print(f"=== _handle_suggestion(): Found anomaly_id from database: {anomaly_id} ===", flush=True)
                    except Exception as query_exc:
                        logger.warning(
                            "Failed to query latest anomaly ID for %s: %s",
                            equipment_id,
                            query_exc
                        )
                
                if anomaly_id:
                    # print(f"=== _handle_suggestion(): Attempting database update for anomaly {anomaly_id} ===", flush=True)
                    try:
                        from anomalies import store as anomaly_store
                        
                        # Extract primary suggestion for database
                        primary = suggestions[0] if suggestions else {}
                        primary_title = str(primary.get("title") or "")
                        primary_short = str(primary.get("short_text") or "")
                        primary_actions_raw = primary.get("actions") or []
                        primary_actions = [str(a).strip() for a in primary_actions_raw if str(a).strip()]
                        
                        # print(f"=== _handle_suggestion(): Calling update_anomaly_with_advisor (id={anomaly_id}, severity={severity_str}, title='{primary_title}') ===", flush=True)
                        anomaly_store.update_anomaly_with_advisor(
                            anomaly_id=int(anomaly_id),
                            severity_advisor=severity_str,
                            description_full=analysis,
                            advisor_payload=resp,
                            primary_title=primary_title or None,
                            primary_short=primary_short or None,
                            primary_actions=primary_actions or None,
                        )
                        # print(f"=== _handle_suggestion(): DATABASE UPDATE SUCCESS for anomaly {anomaly_id} ===", flush=True)
                        logger.info(
                            "Updated database anomaly %d with advisor suggestions",
                            anomaly_id
                        )
                    except Exception as db_exc:
                        logger.exception(
                            "Failed to update database with advisor suggestions for anomaly %d: %s",
                            anomaly_id,
                            db_exc
                        )
            except Exception as exc:
                logger.exception(
                    "Failed to write Advisor suggestion for %s: %s",
                    equipment_id,
                    exc,
                )

    async def _fetch_suggestion(self, equipment_id: str, anomaly_type: str, ev: Dict) -> Optional[Dict[str, Any]]:
        """
        Call POST /advisor/suggest and parse its JSON response.

        Expected response shapes:
          {equipment_id, anomaly_type, severity, analysis, suggestions[]}
        or
          {ok:true, result:{...}} for older wrappers.
        """
        per_feature = ev.get("per_feature") or {}
        recent = ev.get("recent") or {}

        payload_obj = {
            "equipment_id": str(equipment_id),
            "anomaly_type": str(anomaly_type),
            "score": float(ev.get("score", 0.0)),
            "threshold": float(ev.get("threshold", 0.0)),
            "per_feature": per_feature if isinstance(per_feature, dict) else {},
            "recent": recent if isinstance(recent, dict) else {},
        }
        payload = json.dumps(payload_obj).encode("utf-8")

        def _call() -> Optional[Dict[str, Any]]:
            import urllib.request
            import urllib.error

            req = urllib.request.Request(
                self._advisor_url,
                data=payload,
                headers={"Content-Type": "application/json"},
            )

            # print(f"=== _fetch_suggestion(): Calling MCP at {self._advisor_url}, timeout={self._timeout_sec}s ===", flush=True)
            try:
                if self._timeout_sec is None:
                    resp = urllib.request.urlopen(req)
                else:
                    resp = urllib.request.urlopen(req, timeout=self._timeout_sec)
                # print(f"=== _fetch_suggestion(): MCP responded with status {resp.status} ===", flush=True)
            except urllib.error.URLError as exc:
                # print(f"=== _fetch_suggestion(): URLError: {exc} ===", flush=True)
                logger.error(
                    "Advisor suggest call failed for %s: %r",
                    equipment_id,
                    exc,
                )
                return None

            try:
                raw = resp.read().decode("utf-8")
            finally:
                resp.close()

            try:
                data = json.loads(raw)
            except Exception:
                logger.warning(
                    "Advisor suggest response for %s was not JSON: %s",
                    equipment_id,
                    raw[:200],
                )
                return None

            if isinstance(data, dict) and "result" in data and isinstance(data.get("result"), dict):
                data = data["result"]

            if not isinstance(data, dict):
                return None

            if data.get("ok") is False:
                return None

            if "suggestions" not in data:
                return None

            return data

        return await asyncio.to_thread(_call)

    def _build_prompt(self, ev: Dict, anomaly_type: str) -> str:
        """
        Legacy prompt builder retained for compatibility.

        The current implementation uses /advisor/suggest and does not rely on
        a raw prompt-based /agent/solve call, but this helper is kept so that
        downstream code or future switches can reuse it without breaking.
        """
        equipment_id = ev.get("equipment_id", "unknown")
        score = float(ev.get("score", 0.0))
        threshold = float(ev.get("threshold", 0.0))
        per_feature = ev.get("per_feature") or {}
        recent = ev.get("recent") or {}

        sorted_feats = sorted(per_feature.items(), key=lambda kv: float(kv[1]), reverse=True)
        top_feats = [f"{name}:{val:.4f}" for name, val in sorted_feats[:5]]
        recent_items = [f"{k}={v}" for k, v in recent.items()]
        recent_snippet = ", ".join(recent_items[:12])

        available_tags = ", ".join(self.available_tags)

        return (
            "You are an industrial automation expert assisting an operator on a "
            "converting and winding machine.\n"
            f"Equipment id: {equipment_id}\n"
            f"Inferred anomaly type: {anomaly_type}\n"
            f"Anomaly score: {score:.6f}\n"
            f"Detection threshold: {threshold:.6f}\n"
            f"Top contributing features: {top_feats or 'n/a'}\n"
            f"Recent process snapshot: {recent_snippet or 'n/a'}\n"
            "\n"
            "You must suggest exactly one control tag to adjust and a concrete numeric value.\n"
            f"Available control tags: {available_tags}\n"
            "Respond with a single JSON object and nothing else.\n"
        )
