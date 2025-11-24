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
    Parse OPC UA endpoint URL into host and port.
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
          Machine1/
            Production/...
            Axes/...
            Winding/...
            Sensors/...
            Recipe/...
            Alarms/...
            System/...

    Leaf Variable nodes are filtered by the model's feature names; an optional
    OPCUA_FEATURE_MAP can remap browse names to model feature names for other
    plants or schemas.
    """

    def __init__(self, engine):
        self._engine = engine
        self._callbacks: List[Callable[[dict], Awaitable[None]]] = []
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._node_to_meta: Dict[str, Tuple[str, str]] = {}
        self._latest: Dict[str, Dict[str, float]] = {}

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

    async def run(self):
        """
        Main streaming loop; manages connection, subscription and scoring.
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
                    logger.warning(
                        "OPC UA endpoint not resolvable: %s (retrying)",
                        OPCUA_ENDPOINT,
                    )
                    await asyncio.sleep(RESOLVE_BACKOFF_SEC)
                    continue

            client = Client(OPCUA_ENDPOINT)
            sub = None
            handles = None
            try:
                logger.info("Connecting to OPC UA: %s", OPCUA_ENDPOINT)
                await asyncio.to_thread(client.connect)
                logger.info("Connected to OPC UA.")
                told_unresolvable = False

                handler = _Handler(q)
                sub = await asyncio.to_thread(
                    client.create_subscription, SUB_INTERVAL_MS, handler
                )

                self._node_to_meta.clear()
                nodes: List[Any] = []

                root = client.get_root_node()
                machines_folder = root.get_child(
                    ["0:Objects", f"{OPCUA_NS_INDEX}:Machines"]
                )

                expected_features = list(self._engine.features)
                feature_map: Dict[str, str] = OPCUA_FEATURE_MAP or {}
                self._latest = {eq: {} for eq in OPCUA_EQUIPMENT}

                for eq in OPCUA_EQUIPMENT:
                    equip = machines_folder.get_child([f"{OPCUA_NS_INDEX}:{eq}"])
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
                        "No OPC UA variables matched model features %s", expected_features
                    )
                else:
                    handles = await asyncio.to_thread(sub.subscribe_data_change, nodes)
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
                            ev = {
                                "type": "score",
                                "ts": time.time(),
                                "equipment_id": eq,
                                "anomaly": result["anomaly"],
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
