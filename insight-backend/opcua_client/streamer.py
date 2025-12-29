from __future__ import annotations

import asyncio
import logging
import os
import socket
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from opcua import Client, ua

from config import OPCUA_ENDPOINT, OPCUA_EQUIPMENT, OPCUA_FEATURE_MAP, OPCUA_NS_INDEX


logger = logging.getLogger("insight.streamer")

SUB_INTERVAL_MS = int(float(os.getenv("OPCUA_SUB_INTERVAL", "500")))

OPCUA_MODE = os.getenv("OPCUA_MODE", "auto").lower()
RESOLVE_BACKOFF_SEC = float(os.getenv("OPCUA_RESOLVE_BACKOFF_SEC", "2.0"))
MAX_CONNECT_RETRIES = int(os.getenv("OPCUA_MAX_CONNECT_RETRIES", "10"))
CONNECT_RETRY_BACKOFF_SEC = float(os.getenv("OPCUA_CONNECT_RETRY_BACKOFF_SEC", "5.0"))

ANOMALY_WRITE_BACK = os.getenv("INSIGHT_WRITE_BACK", "on").lower() in ("on", "true", "1")


class _Handler:
    """
    Simple handler that pushes data change events into an asyncio.Queue.
    """

    def __init__(self, q: asyncio.Queue):
        self.q = q

    def datachange_notification(self, node, val, data):
        try:
            self.q.put_nowait((node, val, data))
        except asyncio.QueueFull:
            pass


def _parse_endpoint(url: str) -> Tuple[str, int]:
    """
    Parse an OPC UA endpoint URL into host and port.
    """
    u = urlparse(url)
    host = u.hostname or ""
    port = u.port or 4840
    return host, port


def _host_resolves(host: str, port: int) -> bool:
    """
    Check whether a host:port is DNS-resolvable.
    """
    try:
        socket.getaddrinfo(host, port)
        return True
    except OSError:
        return False


class Streamer:
    """
    OPC UA subscription streamer.

    If OPCUA_MODE=off: disabled.
    If OPCUA_MODE=auto: idle when endpoint is unresolved; retry with backoff.
    If OPCUA_MODE=on: keep retrying hard failures.

    This implementation expects the simulator's address space:

      Objects/
        Machines/
          MachineN/
            Production/...
            Axes/...
            Winding/...
            Sensors/...
            Recipe/...
            Alarms/...
            System/...
            Anomalies/...

    Leaf Variable nodes used as inputs are filtered by the model's feature
    names; an optional OPCUA_FEATURE_MAP can remap browse names to model
    feature names for other plants or schemas.

    When a full window is available and the model is ready, an anomaly score
    is produced and broadcast to local subscribers, and, if configured,
    written back into each machine's Anomalies/* nodes over OPC UA.
    """

    def __init__(self, engine):
        """
        Initialize streamer with an anomaly engine instance.

        The engine must expose:
          • features: List[str]
          • score_stream_sample(equipment_id: str, sample: Dict[str, float]) -> Dict
        """
        self._engine = engine
        self._callbacks: List[Callable[[dict], Awaitable[None]]] = []
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._node_to_meta: Dict[str, Tuple[str, str]] = {}
        self._latest: Dict[str, Dict[str, float]] = {}
        self._anom_nodes: Dict[str, Dict[str, Any]] = {}
        self._last_written_state: Dict[str, Tuple[bool, str, str]] = {}

    def subscribe(self, cb: Callable[[dict], Awaitable[None]]):
        """
        Register a callback to receive anomaly events.
        """
        self._callbacks.append(cb)

    async def start(self):
        """
        Start the background streamer task.
        """
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self.run(), name="opcua-streamer")

    async def stop(self):
        """
        Signal the streamer to stop and wait for completion.
        """
        self._stop.set()
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout=5)
            except Exception:
                self._task.cancel()

    async def _emit(self, ev: dict):
        """
        Broadcast an event to all registered callbacks.
        """
        for cb in list(self._callbacks):
            try:
                await cb(ev)
            except Exception:
                logger.exception("broadcast failed")

    def _collect_machine_variables(self, equip_node) -> List[Any]:
        """
        Recursively collect all Variable nodes under a Machine node.
        """
        stack = [equip_node]
        variables: List[Any] = []
        while stack:
            node = stack.pop()
            for child in node.get_children():
                try:
                    kind = child.get_node_class()
                except Exception:
                    continue
                if kind == ua.NodeClass.Variable:
                    variables.append(child)
                else:
                    stack.append(child)
        return variables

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

    def _init_anomaly_nodes(self, machines_folder) -> None:
        """
        Discover Anomalies/* nodes for each configured equipment and store
        them for later write-back.
        """
        self._anom_nodes.clear()
        for eq in OPCUA_EQUIPMENT:
            try:
                equip = machines_folder.get_child([f"{OPCUA_NS_INDEX}:{eq}"])
            except Exception:
                logger.warning(
                    "Equipment %s not found in Machines folder; ML anomaly write-back disabled",
                    eq,
                )
                continue

            try:
                anomalies = self._find_child_by_name(equip, "Anomalies")
                nodes = {
                    "Active": self._find_child_by_name(anomalies, "Active"),
                    "Type": self._find_child_by_name(anomalies, "Type"),
                    "AffectedTag": self._find_child_by_name(anomalies, "AffectedTag"),
                    "Severity": self._find_child_by_name(anomalies, "Severity"),
                    "Description": self._find_child_by_name(anomalies, "Description"),
                    "ErrorCode": self._find_child_by_name(anomalies, "ErrorCode"),
                }
                self._anom_nodes[eq] = nodes
                logger.info("Discovered Anomalies nodes for %s", eq)
            except Exception:
                logger.warning(
                    "Equipment %s has no Anomalies folder; ML anomaly write-back disabled for this equipment",
                    eq,
                )

    def _classify_scenario(self, per_feature: Dict[str, float]) -> Tuple[str, str]:
        """
        Infer a coarse scenario label and affected tag from per-feature MSE.

        Returns (scenario_type, affected_tag_name).
        """
        if not per_feature:
            return "generic_anomaly", ""

        top_feat = max(per_feature, key=per_feature.get)

        if top_feat in ("DiffBetwLanes", "Web1", "Web2"):
            return "lane_drift", "DiffBetwLanes"
        if top_feat == "MissingRegMarks":
            return "registration_issue", "MissingRegMarks"
        if top_feat == "Web1":
            return "sensor_stuck", "Web1"
        if top_feat == "IonizationStatus":
            return "ion_fault", "IonizationStatus"
        if top_feat in ("OnRollPosMMs", "ChuckSpeedMMs"):
            return "winder_slip", "ChuckSpeedMMs"

        return "generic_anomaly", top_feat

    def _scenario_meta(self, scenario: str, affected_tag: str) -> Dict[str, Any]:
        """
        Map a scenario label into metadata compatible with the existing
        Anomalies/* OPC UA pins.
        """
        base = {
            "lane_drift": {
                "severity": 2,
                "description": "Lane drift detected - web lanes diverging (ML)",
                "error_code": 101,
                "affected_tag": "DiffBetwLanes",
            },
            "registration_issue": {
                "severity": 2,
                "description": "Registration issue detected - missing marks (ML)",
                "error_code": 102,
                "affected_tag": "MissingRegMarks",
            },
            "sensor_stuck": {
                "severity": 3,
                "description": "Sensor anomaly detected - possible encoder issue (ML)",
                "error_code": 103,
                "affected_tag": "Web1",
            },
            "ion_fault": {
                "severity": 3,
                "description": "Ionization anomaly detected (ML)",
                "error_code": 201,
                "affected_tag": "IonizationStatus",
            },
            "winder_slip": {
                "severity": 3,
                "description": "Winder slip / tension anomaly detected (ML)",
                "error_code": 301,
                "affected_tag": "ChuckSpeedMMs",
            },
        }

        if scenario in base:
            meta = dict(base[scenario])
        else:
            meta = {
                "severity": 1,
                "description": "Generic anomaly detected by ML model",
                "error_code": 999,
                "affected_tag": affected_tag or "",
            }

        meta["type"] = scenario
        return meta

    def _build_clear_payload(self) -> Dict[str, Any]:
        """
        Build an anomaly-clearing payload for Anomalies/* nodes.
        """
        return {
            "Active": False,
            "Type": "",
            "AffectedTag": "",
            "Severity": 0,
            "Description": "",
            "ErrorCode": 0,
        }

    def _build_anomaly_payload(self, result: Dict[str, Any]) -> Dict[str, Any]:
        """
        Build an anomaly payload from a model result.
        """
        per_feature = result.get("per_feature", {})
        scenario, affected_tag = self._classify_scenario(per_feature)
        meta = self._scenario_meta(scenario, affected_tag)
        return {
            "Active": True,
            "Type": meta["type"],
            "AffectedTag": meta["affected_tag"],
            "Severity": int(meta["severity"]),
            "Description": meta["description"],
            "ErrorCode": int(meta["error_code"]),
        }

    def _write_anomaly_to_opc(
        self,
        equipment_id: str,
        anomaly: bool,
        result: Dict[str, Any],
    ) -> None:
        """
        Write anomaly state into OPC UA Anomalies/* nodes for a given equipment.
        """
        if not ANOMALY_WRITE_BACK:
            return

        nodes = self._anom_nodes.get(equipment_id)
        if not nodes:
            return

        payload = (
            self._build_anomaly_payload(result)
            if anomaly
            else self._build_clear_payload()
        )

        current_identity = (
            bool(payload["Active"]),
            str(payload["Type"]),
            str(payload["AffectedTag"])
        )

        last_identity = self._last_written_state.get(equipment_id)
        if current_identity == last_identity:
            return

        try:
            nodes["Active"].set_value(
                ua.Variant(bool(payload["Active"]), ua.VariantType.Boolean)
            )
            nodes["Type"].set_value(
                ua.Variant(str(payload["Type"]), ua.VariantType.String)
            )
            nodes["AffectedTag"].set_value(
                ua.Variant(str(payload["AffectedTag"]), ua.VariantType.String)
            )
            nodes["Severity"].set_value(
                ua.Variant(int(payload["Severity"]), ua.VariantType.Int16)
            )
            nodes["Description"].set_value(
                ua.Variant(str(payload["Description"]), ua.VariantType.String)
            )
            nodes["ErrorCode"].set_value(
                ua.Variant(int(payload["ErrorCode"]), ua.VariantType.Int16)
            )

            self._last_written_state[equipment_id] = current_identity

        except Exception:
            logger.exception(
                "Failed to write anomaly state to OPC UA for equipment %s",
                equipment_id,
            )

    async def run(self):
        """
        Main streaming loop; manages connection, subscription, scoring and
        optional write-back into the OPC UA simulator.
        """
        if OPCUA_MODE == "off":
            logger.info("OPC UA streamer disabled (OPCUA_MODE=off)")
            while not self._stop.is_set():
                await asyncio.sleep(5.0)
            return

        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        host, port = _parse_endpoint(OPCUA_ENDPOINT)
        told_unresolvable = False

        while not self._stop.is_set():
            if OPCUA_MODE in ("auto", "on"):
                if not _host_resolves(host, port):
                    if OPCUA_MODE == "auto":
                        if not told_unresolvable:
                            logger.warning(
                                "OPC UA endpoint not resolvable: %s (idle; will retry)",
                                OPCUA_ENDPOINT,
                            )
                            told_unresolvable = True
                        await asyncio.sleep(RESOLVE_BACKOFF_SEC)
                        continue
                    # In 'on' mode with unresolvable host, we log and retry but don't crash
                    logger.warning(
                        "OPC UA endpoint not resolvable: %s (retrying)",
                        OPCUA_ENDPOINT,
                    )
                    await asyncio.sleep(RESOLVE_BACKOFF_SEC)
                    continue

            client = Client(OPCUA_ENDPOINT)
            client.uaclient._timeout = 10  # Increase connection timeout to 10 seconds
            sub = None
            handles = None
            connect_retry_count = 0
            try:
                while connect_retry_count < MAX_CONNECT_RETRIES:
                    try:
                        logger.info("Connecting to OPC UA: %s (attempt %d/%d)", 
                                  OPCUA_ENDPOINT, connect_retry_count + 1, MAX_CONNECT_RETRIES)
                        await asyncio.to_thread(client.connect)
                        logger.info("Connected to OPC UA.")
                        told_unresolvable = False
                        break  # Connection successful
                    except (ConnectionRefusedError, OSError) as conn_e:
                        connect_retry_count += 1
                        if connect_retry_count >= MAX_CONNECT_RETRIES:
                            logger.error("Failed to connect to OPC UA after %d attempts: %s", 
                                       MAX_CONNECT_RETRIES, conn_e)
                            raise
                        backoff_time = CONNECT_RETRY_BACKOFF_SEC * (2 ** (connect_retry_count - 1))
                        logger.warning("OPC UA connection failed (attempt %d/%d): %s. Retrying in %.1f seconds", 
                                     connect_retry_count, MAX_CONNECT_RETRIES, conn_e, backoff_time)
                        await asyncio.sleep(backoff_time)
                    except Exception as e:
                        # For non-connection errors, don't retry
                        logger.error("Unexpected error connecting to OPC UA: %s", e)
                        raise

                handler = _Handler(q)
                sub = await asyncio.to_thread(
                    client.create_subscription, SUB_INTERVAL_MS, handler
                )

                self._node_to_meta.clear()
                self._latest = {eq: {} for eq in OPCUA_EQUIPMENT}
                self._anom_nodes.clear()

                root = client.get_root_node()
                machines_folder = root.get_child(
                    ["0:Objects", f"{OPCUA_NS_INDEX}:Machines"]
                )

                expected_features = list(self._engine.features)
                feature_map: Dict[str, str] = OPCUA_FEATURE_MAP or {}

                self._init_anomaly_nodes(machines_folder)

                nodes: List[Any] = []
                for eq in OPCUA_EQUIPMENT:
                    try:
                        equip = machines_folder.get_child([f"{OPCUA_NS_INDEX}:{eq}"])
                    except Exception:
                        continue
                    var_nodes = self._collect_machine_variables(equip)
                    for var_node in var_nodes:
                        try:
                            browse_name = var_node.get_browse_name().Name
                        except Exception:
                            continue
                        model_feat = feature_map.get(browse_name, browse_name)
                        if model_feat not in expected_features:
                            continue
                        self._node_to_meta[str(var_node.nodeid)] = (eq, model_feat)
                        nodes.append(var_node)

                if not nodes:
                    logger.warning(
                        "No OPC UA variables matched model features %s",
                        expected_features,
                    )
                else:
                    handles = await asyncio.to_thread(
                        sub.subscribe_data_change,
                        nodes,
                    )
                    logger.info(
                        "Subscribed to %d nodes across %d machines",
                        len(nodes),
                        len(OPCUA_EQUIPMENT),
                    )

                while not self._stop.is_set():
                    try:
                        node, val, data = await asyncio.wait_for(q.get(), timeout=1.0)
                    except asyncio.TimeoutError:
                        continue

                    meta = self._node_to_meta.get(str(node.nodeid))
                    if not meta:
                        continue
                    eq, feat = meta
                    try:
                        self._latest[eq][feat] = float(val)
                    except Exception:
                        continue

                    if all(f in self._latest[eq] for f in expected_features):
                        result = self._engine.score_stream_sample(eq, self._latest[eq])
                        if result.get("ready"):
                            anomaly_flag = bool(result["anomaly"])

                            if ANOMALY_WRITE_BACK:
                                await asyncio.to_thread(
                                    self._write_anomaly_to_opc,
                                    eq,
                                    anomaly_flag,
                                    result,
                                )

                            ev = {
                                "type": "score",
                                "ts": time.time(),
                                "equipment_id": eq,
                                "anomaly": anomaly_flag,
                                "score": result["score"],
                                "threshold": result["threshold"],
                                "per_feature": result["per_feature"],
                                "recent": self._latest[eq].copy(),
                            }
                            await self._emit(ev)

            except Exception as e:
                logger.exception("Streamer transient error: %s", e)
                await asyncio.sleep(RESOLVE_BACKOFF_SEC)
            finally:
                try:
                    if sub and handles:
                        await asyncio.to_thread(sub.unsubscribe, handles)
                except Exception:
                    pass
                try:
                    await asyncio.to_thread(client.disconnect)
                except Exception:
                    pass
