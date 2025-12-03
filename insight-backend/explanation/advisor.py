from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from opcua import Client, ua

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


def _host_resolves(host: str, port: int) -> bool:
    """
    Check whether endpoint host:port is currently resolvable.
    """
    try:
        socket.getaddrinfo(host, port)
        return True
    except OSError:
        return False


def _parse_endpoint() -> tuple[str, int]:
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
    "Anomalies" nodes, and optionally obtains an LLM-based suggestion which
    is written into the "Advisor" mailbox nodes.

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
            Advisor/
              SuggestionAvailable, TargetTag, TargetID,
              SuggestedValue, SuggestionMessage, AcceptCommand,
              SuggestionTitle, SuggestionSummary, SuggestionSeverity,
              SuggestionActionCount, SuggestionAction1, SuggestionAction2,
              SuggestionAction3, SuggestionLastUpdated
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
        self._equipment_nodes: Dict[str, Dict[str, Dict[str, ua.Node]]] = {}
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

        self._advisor_url: str = os.getenv(
            "INSIGHT_ADVISOR_URL",
            "http://mcp:8090/advisor/suggest",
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
        async with self._opc_lock:
            if self._connect_task is not None:
                return
            self._stop_event.clear()
            self._connect_task = asyncio.create_task(
                self._connect_loop(), name="advisor-opc-connect"
            )

    async def _connect_loop(self) -> None:
        """
        Background loop that attempts OPC UA connection + node discovery
        with a small backoff if the endpoint is not yet available.
        """
        host, port = _parse_endpoint()
        told_unresolvable = False

        while not self._stop_event.is_set():
            try:
                if not _host_resolves(host, port):
                    if not told_unresolvable:
                        logger.info(
                            "Advisor: OPC UA endpoint not resolvable yet: %s (will retry)",
                            OPCUA_ENDPOINT,
                        )
                        told_unresolvable = True
                    await asyncio.sleep(ADVISOR_RESOLVE_BACKOFF_SEC)
                    continue

                logger.info("Advisor: connecting to OPC UA endpoint: %s", OPCUA_ENDPOINT)
                client = Client(OPCUA_ENDPOINT)
                client.connect()

                async with self._opc_lock:
                    self._client = client
                    self._discover_equipment_nodes()
                    self._ready = True

                logger.info(
                    "Advisor OPC UA discovery completed for %d equipment(s)",
                    len(self._equipment_nodes),
                )
                return

            except Exception as exc:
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

    def _find_child_by_name(self, parent: ua.Node, name: str) -> ua.Node:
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

            anomalies_nodes: Dict[str, ua.Node] = {}
            advisor_nodes: Dict[str, ua.Node] = {}

            try:
                anomalies = self._find_child_by_name(machine, "Anomalies")
                anomalies_nodes["active"] = self._find_child_by_name(anomalies, "Active")
                anomalies_nodes["type"] = self._find_child_by_name(anomalies, "Type")
                anomalies_nodes["affected_tag"] = self._find_child_by_name(anomalies, "AffectedTag")
                anomalies_nodes["severity"] = self._find_child_by_name(anomalies, "Severity")
                anomalies_nodes["description"] = self._find_child_by_name(anomalies, "Description")
                anomalies_nodes["error_code"] = self._find_child_by_name(anomalies, "ErrorCode")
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

                advisor_nodes["title"] = self._find_child_by_name(advisor, "SuggestionTitle")
                advisor_nodes["summary"] = self._find_child_by_name(advisor, "SuggestionSummary")
                advisor_nodes["severity_text"] = self._find_child_by_name(advisor, "SuggestionSeverity")
                advisor_nodes["action_count"] = self._find_child_by_name(advisor, "SuggestionActionCount")
                advisor_nodes["action1"] = self._find_child_by_name(advisor, "SuggestionAction1")
                advisor_nodes["action2"] = self._find_child_by_name(advisor, "SuggestionAction2")
                advisor_nodes["action3"] = self._find_child_by_name(advisor, "SuggestionAction3")
                advisor_nodes["last_updated"] = self._find_child_by_name(advisor, "SuggestionLastUpdated")
            except Exception:
                logger.warning(
                    "Equipment %s has no Advisor folder; advisor suggestions disabled for this equipment",
                    eq_name,
                )

            if anomalies_nodes or advisor_nodes:
                self._equipment_nodes[eq_name] = {
                    "anomaly": anomalies_nodes,
                    "advisor": advisor_nodes,
                }

    async def handle_event(self, ev: Dict) -> None:
        """
        Entry point for streaming anomaly events from the OPC UA Streamer.

        This coroutine implements the K/L hysteresis logic:

          • For each equipment_id, maintain counters of consecutive anomalous
            and normal windows.

          • If an equipment reaches the configured anomalous window count and
            meets score margin and cooldown requirements, mark the anomaly as
            active, write OPC UA Anomalies tags, and request an advisor
            suggestion from the LLM.

          • If an active anomaly sees enough consecutive normal windows, clear
            the OPC UA Anomalies tags while leaving advisor suggestions
            available until the operator has acted on them or they are
            superseded.
        """
        if ev.get("type") != "score":
            return

        equipment_id = ev.get("equipment_id")
        if not equipment_id:
            return

        state = self._states.setdefault(equipment_id, EquipmentState())
        score = float(ev.get("score", 0.0))
        threshold = float(ev.get("threshold", 0.0))
        is_anom = bool(ev.get("anomaly", False))
        now = float(ev.get("ts", time.time()))
        state.last_score = score

        strong_anomaly = is_anom and (threshold <= 0.0 or score > threshold * self.score_margin)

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
            return

        if not strong_anomaly:
            return

        if state.consec_anom < self.trigger_consec:
            return

        if now - state.last_trigger_ts < self.cooldown_sec:
            return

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

        This heuristic sums error contributions across feature groups known
        to correlate with particular scripted anomaly scenarios and returns
        the label whose group has the highest total error. The labels are
        intended as hints for the HMI and advisor prompt, not ground truth.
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

    async def _clear_equipment_anomaly(self, equipment_id: str) -> None:
        """
        Clear OPC UA Anomalies state for the given equipment.

        This operation sets Anomalies.Active to False, resets the textual
        fields and error code, but intentionally leaves Advisor suggestions
        intact so that the operator can still view and act on them after the
        anomaly has cleared unless a new suggestion overwrites them.
        """
        if not self._ready or equipment_id not in self._equipment_nodes:
            return

        async with self._opc_lock:
            nodes = self._equipment_nodes.get(equipment_id, {})
            anomaly_nodes = nodes.get("anomaly", {})

            try:
                if anomaly_nodes:
                    anomaly_nodes.get("active").set_value(ua.Variant(False, ua.VariantType.Boolean))
                    anomaly_nodes.get("type").set_value(ua.Variant("", ua.VariantType.String))
                    anomaly_nodes.get("affected_tag").set_value(ua.Variant("", ua.VariantType.String))
                    anomaly_nodes.get("severity").set_value(ua.Variant(0, ua.VariantType.Int16))
                    anomaly_nodes.get("description").set_value(ua.Variant("", ua.VariantType.String))
                    anomaly_nodes.get("error_code").set_value(ua.Variant(0, ua.VariantType.Int16))

                logger.info("Cleared anomaly state for %s (advisor state kept)", equipment_id)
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
        score. The advisor may later refine severity and description.
        """
        if not self._ready or equipment_id not in self._equipment_nodes:
            return

        score = float(ev.get("score", 0.0))
        threshold = float(ev.get("threshold", 0.0))

        if threshold > 0.0:
            ratio = score / threshold
        else:
            ratio = 1.0

        if ratio < 1.2:
            severity = 1
        elif ratio < 1.6:
            severity = 2
        else:
            severity = 3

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

    def _dominant_feature(self, per_feature: Dict[str, float]) -> str:
        """
        Select the feature with the largest reconstruction error as a single
        "affected tag" indicator for the Anomalies node.
        """
        if not per_feature:
            return ""
        return max(per_feature.items(), key=lambda kv: float(kv[1]))[0]

    def _map_advisor_severity(self, severity: str, ratio: float) -> int:
        """
        Map textual advisor severity and score ratio into the HMI severity scale.
        """
        s = (severity or "").strip().lower()
        if s in ("none", ""):
            return 0 if ratio < 1.0 else 1
        if s == "low":
            return 1
        if s in ("medium", "moderate"):
            return 2
        if s in ("high", "critical"):
            return 3

        if ratio < 1.2:
            return 1
        if ratio < 1.6:
            return 2
        return 3

    async def _handle_suggestion(self, equipment_id: str, anomaly_type: str, ev: Dict) -> None:
        """
        Obtain a structured advisor suggestion and write it into OPC UA.

        The advisor backend is expected to return a JSON object of the form:

          {
            "equipment_id": "...",
            "anomaly_type": "...",
            "severity": "low|medium|high|critical|none",
            "suggestions": [
              {
                "id": "s1",
                "title": "short title",
                "short_text": "one or two sentences",
                "target_tag": "WaitOffset" | null,
                "value": 12.3 | null,
                "rationale": "free-form text",
                "actions": ["step 1", "step 2", ...]
              },
              ...
            ]
          }

        Severity is mapped onto Anomalies.Severity, and the primary suggestion
        is broken out into the Advisor suggestion fields for easy binding in
        the HMI. Additional suggestions are summarized in Anomalies.Description.
        """
        if not self._ready or equipment_id not in self._equipment_nodes:
            return

        advisory = await self._fetch_suggestion(ev, anomaly_type)
        if not advisory:
            return

        score = float(ev.get("score", 0.0))
        threshold = float(ev.get("threshold", 0.0))
        ratio = (score / threshold) if threshold > 0.0 else 1.0

        severity_text = str(advisory.get("severity", "") or "")
        suggestions_raw = advisory.get("suggestions") or []
        suggestions: List[Dict[str, Any]] = (
            suggestions_raw if isinstance(suggestions_raw, list) else []
        )

        summary_lines: List[str] = []

        advisor_anom_type = str(advisory.get("anomaly_type") or anomaly_type)
        if severity_text:
            summary_lines.append(
                f"Advisor severity: {severity_text} for anomaly type {advisor_anom_type} on {equipment_id}."
            )
        else:
            summary_lines.append(
                f"Advisor suggestions for anomaly type {advisor_anom_type} on {equipment_id}."
            )

        if suggestions:
            summary_lines.append("")
            summary_lines.append("Advisor suggestions:")
            for idx, s in enumerate(suggestions[:3], start=1):
                title = str(s.get("title") or f"Suggestion {idx}")
                short_text = str(s.get("short_text") or "").strip()
                line = f"{idx}. {title}"
                if short_text:
                    line = f"{line}: {short_text}"
                summary_lines.append(line)

                actions = s.get("actions") or []
                if actions:
                    joined = "; ".join(str(a) for a in actions[:3])
                    summary_lines.append(f"   Actions: {joined}")

        description_block = "\n".join(summary_lines).strip()

        sev_code = self._map_advisor_severity(severity_text, ratio)

        actionable: Optional[Dict[str, Any]] = None
        for s in suggestions:
            if s.get("target_tag") and s.get("value") is not None:
                actionable = s
                break

        primary = actionable or (suggestions[0] if suggestions else None)

        if primary:
            primary_title = str(primary.get("title") or "Advisor suggestion")
            primary_short = str(primary.get("short_text") or "").strip()
            primary_actions = primary.get("actions") or []
        else:
            primary_title = "Advisor suggestion"
            primary_short = ""
            primary_actions = []

        actions_for_fields = [str(a) for a in primary_actions[:3]]
        action_count_val = len(actions_for_fields)

        msg_parts: List[str] = [primary_title]
        if primary_short:
            msg_parts.append(primary_short)
        if actions_for_fields:
            msg_parts.append("Actions: " + "; ".join(actions_for_fields))
        message = " — ".join(msg_parts)

        now_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())

        async with self._opc_lock:
            nodes = self._equipment_nodes.get(equipment_id, {})
            anomaly_nodes = nodes.get("anomaly", {})
            advisor_nodes = nodes.get("advisor", {})

            try:
                if anomaly_nodes:
                    try:
                        prev_desc = anomaly_nodes["description"].get_value()
                    except Exception:
                        prev_desc = ""
                    if prev_desc:
                        full_desc = f"{prev_desc}\n\n{description_block}"
                    else:
                        full_desc = description_block

                    anomaly_nodes["severity"].set_value(
                        ua.Variant(int(sev_code), ua.VariantType.Int16)
                    )
                    anomaly_nodes["description"].set_value(
                        ua.Variant(full_desc, ua.VariantType.String)
                    )

                if advisor_nodes:
                    advisor_nodes.get("title").set_value(
                        ua.Variant(primary_title, ua.VariantType.String)
                    )
                    advisor_nodes.get("summary").set_value(
                        ua.Variant(primary_short, ua.VariantType.String)
                    )
                    advisor_nodes.get("severity_text").set_value(
                        ua.Variant(severity_text, ua.VariantType.String)
                    )
                    advisor_nodes.get("action_count").set_value(
                        ua.Variant(action_count_val, ua.VariantType.Int16)
                    )

                    for idx, action in enumerate(actions_for_fields, start=1):
                        key = f"action{idx}"
                        node = advisor_nodes.get(key)
                        if node is not None:
                            node.set_value(
                                ua.Variant(action, ua.VariantType.String)
                            )

                    for idx in range(len(actions_for_fields) + 1, 4):
                        key = f"action{idx}"
                        node = advisor_nodes.get(key)
                        if node is not None:
                            node.set_value(
                                ua.Variant("", ua.VariantType.String)
                            )

                    advisor_nodes.get("last_updated").set_value(
                        ua.Variant(now_str, ua.VariantType.String)
                    )

                    if actionable:
                        target_tag = str(actionable.get("target_tag"))
                        value = float(actionable.get("value"))
                        tag_id = int(self._tag_registry.get(target_tag, 0))

                        advisor_nodes["target_tag"].set_value(
                            ua.Variant(target_tag, ua.VariantType.String)
                        )
                        advisor_nodes["value"].set_value(
                            ua.Variant(value, ua.VariantType.Double)
                        )
                        advisor_nodes["message"].set_value(
                            ua.Variant(message, ua.VariantType.String)
                        )
                        advisor_nodes["target_id"].set_value(
                            ua.Variant(tag_id, ua.VariantType.Int16)
                        )
                        advisor_nodes["available"].set_value(
                            ua.Variant(True, ua.VariantType.Boolean)
                        )
                        advisor_nodes["accept"].set_value(
                            ua.Variant(False, ua.VariantType.Boolean)
                        )

                        logger.info(
                            "Advisor suggestion for %s: %s -> %.3f (id=%d, severity=%s)",
                            equipment_id,
                            target_tag,
                            value,
                            tag_id,
                            severity_text or "n/a",
                        )
                    elif suggestions:
                        advisor_nodes["target_tag"].set_value(
                            ua.Variant("", ua.VariantType.String)
                        )
                        advisor_nodes["value"].set_value(
                            ua.Variant(0.0, ua.VariantType.Double)
                        )
                        advisor_nodes["message"].set_value(
                            ua.Variant(message, ua.VariantType.String)
                        )
                        advisor_nodes["target_id"].set_value(
                            ua.Variant(0, ua.VariantType.Int16)
                        )
                        advisor_nodes["available"].set_value(
                            ua.Variant(True, ua.VariantType.Boolean)
                        )
                        advisor_nodes["accept"].set_value(
                            ua.Variant(False, ua.VariantType.Boolean)
                        )

                        logger.info(
                            "Advisor summary-only suggestion for %s (no setpoint recommendation, severity=%s)",
                            equipment_id,
                            severity_text or "n/a",
                        )
                elif suggestions:
                    logger.warning(
                        "Equipment %s has no Advisor nodes; suggestions only written into Anomalies.Description",
                        equipment_id,
                    )
            except Exception as exc:
                logger.exception(
                    "Failed to write Advisor suggestions for %s: %s",
                    equipment_id,
                    exc,
                )

    async def _fetch_suggestion(self, ev: Dict, anomaly_type: str) -> Optional[Dict[str, Any]]:
        """
        Call the advisor backend (/advisor/suggest) and parse its JSON response.

        The advisor endpoint is expected to return:

          {"ok": true, "result": { ...advisory object... }}

        If any step fails, this method logs a warning and returns None.
        """
        if not self._advisor_url:
            logger.warning("INSIGHT_ADVISOR_URL is not configured; skipping advisor call")
            return None

        equipment_id = ev.get("equipment_id", "unknown")
        score = float(ev.get("score", 0.0))
        threshold = float(ev.get("threshold", 0.0))
        per_feature = ev.get("per_feature") or {}
        recent = ev.get("recent") or {}

        payload_obj = {
            "equipment_id": equipment_id,
            "anomaly_type": anomaly_type,
            "score": score,
            "threshold": threshold,
            "per_feature": per_feature,
            "recent": recent,
        }
        payload = json.dumps(payload_obj).encode("utf-8")

        def _call_advisor() -> Optional[Dict[str, Any]]:
            import urllib.error
            import urllib.request

            req = urllib.request.Request(
                self._advisor_url,
                data=payload,
                headers={"Content-Type": "application/json"},
            )

            try:
                if self._timeout_sec is None:
                    resp = urllib.request.urlopen(req)
                else:
                    resp = urllib.request.urlopen(req, timeout=self._timeout_sec)
            except urllib.error.URLError as exc:
                logger.error(
                    "Advisor MCP call failed for %s: %r",
                    equipment_id,
                    exc,
                )
                return None

            try:
                raw = resp.read().decode("utf-8", errors="replace")
            finally:
                resp.close()

            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                logger.warning(
                    "Advisor backend returned invalid JSON for %s: %s",
                    equipment_id,
                    exc,
                )
                return None

            if not isinstance(data, dict):
                logger.warning(
                    "Advisor backend returned non-object top-level JSON for %s",
                    equipment_id,
                )
                return None

            if not data.get("ok", False):
                logger.warning(
                    "Advisor backend returned error for %s: %s",
                    equipment_id,
                    data.get("error", "unknown error"),
                )
                return None

            result = data.get("result")
            if not isinstance(result, dict):
                logger.warning(
                    "Advisor backend result payload invalid for %s",
                    equipment_id,
                )
                return None

            return result

        return await asyncio.to_thread(_call_advisor)
