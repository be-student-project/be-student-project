from __future__ import annotations
import asyncio, json, time
from typing import Dict, List, Callable, Awaitable, Optional, Tuple
from opcua import Client, ua
from inference.engine import AnomalyEngine
from config import OPCUA_ENDPOINT, OPCUA_NS_INDEX, OPCUA_EQUIPMENT, EXPLAIN_PROVIDER
from explanation.templates import explain as template_explain
from explanation.mcp_client import generate_explanation_async

FEATURES = ["Temperature","Pressure","Torque","Humidity","Voltage","Watts"]

class _SubHandler(object):
    """
    FreeOpcUa subscription handler. Called from a background thread by the client.
    We forward events into the asyncio loop via a thread-safe queue.
    """
    def __init__(self, node_map: Dict[str, Tuple[str,str]], put_fn):
        # nodeid_str -> (equipment_id, feature)
        self.node_map = node_map
        self.put = put_fn

    def datachange_notification(self, node, val, data):
        try:
            key = node.nodeid.to_string()
            equip, feat = self.node_map.get(key, (None, None))
            if equip is None:
                return
            # push into asyncio queue (type: "sample-update")
            self.put({
                "type": "sample-update",
                "equipment_id": equip,
                "feature": feat,
                "value": float(val),
                "ts": time.time(),
            })
        except Exception:
            # swallow handler errors to keep subscription alive
            pass

class Streamer:
    """
    Subscription-based streamer:
      - connects to OPC UA
      - subscribes to all feature nodes for configured equipments
      - maintains last-known values
      - every update computes a full sample and scores it
      - publishes score events; if anomalous, fetch explanation (MCP or template)
    """
    def __init__(self, engine: AnomalyEngine):
        self.engine = engine
        self.client: Optional[Client] = None
        self.sub = None
        self._subsinks: set[Callable[[dict], Awaitable[None]]] = set()
        self._run_task: Optional[asyncio.Task] = None
        self._queue: asyncio.Queue = asyncio.Queue()
        self._running = False
        # state
        self._last: Dict[str, Dict[str, float]] = {eq: {f: 0.0 for f in FEATURES} for eq in OPCUA_EQUIPMENT}
        self._node_map: Dict[str, Tuple[str,str]] = {}  # nodeid_str -> (equipment, feature)

    def subscribe(self, fn: Callable[[dict], Awaitable[None]]) -> None:
        self._subsinks.add(fn)
    def unsubscribe(self, fn: Callable[[dict], Awaitable[None]]) -> None:
        self._subsinks.discard(fn)

    async def start(self):
        self._running = True
        await self._connect_and_subscribe()
        self._run_task = asyncio.create_task(self._drain_loop(), name="opcua-subscriber")

    async def stop(self):
        self._running = False
        if self._run_task:
            self._run_task.cancel()
            try: await self._run_task
            except: pass
            self._run_task = None
        try:
            if self.sub:
                self.sub.delete()
        except Exception:
            pass
        try:
            if self.client:
                self.client.disconnect()
        except Exception:
            pass
        self.client = None

    async def _publish(self, ev: dict):
        if self._subsinks:
            await asyncio.gather(*(sink(ev) for sink in list(self._subsinks)), return_exceptions=True)

    async def _drain_loop(self):
        while self._running:
            msg = await self._queue.get()
            if msg.get("type") != "sample-update":
                continue
            equip = msg["equipment_id"]
            feat  = msg["feature"]
            val   = msg["value"]
            self._last[equip][feat] = val

            # build a full sample using last-known values
            snap = dict(self._last[equip])
            res = self.engine.score_stream_sample(equip, snap)
            if not res.get("ready"):
                continue

            event = {
                "type": "score",
                "equipment_id": equip,
                "anomaly": res["anomaly"],
                "score": res["score"],
                "threshold": res["threshold"],
                "per_feature": res["per_feature"],
                "recent": snap,
                "ts": time.time()
            }

            if res["anomaly"]:
                try:
                    if EXPLAIN_PROVIDER == "mcp":
                        txt = await generate_explanation_async(equip, res["per_feature"], res["score"], res["threshold"], snap)
                        event["explanation"] = txt
                    else:
                        event["explanation"] = template_explain(equip, res["per_feature"], res["score"], res["threshold"], snap)["message"]
                except Exception as e:
                    fallback = template_explain(equip, res["per_feature"], res["score"], res["threshold"], snap)["message"]
                    event["explanation"] = f"Explanation error: {e}; fallback: {fallback}"

            await self._publish(event)

    async def _connect_and_subscribe(self):
        loop = asyncio.get_running_loop()
        # do blocking OPC UA setup in a thread
        await asyncio.to_thread(self._blocking_setup, loop)

    def _blocking_setup(self, loop: asyncio.AbstractEventLoop):
        self.client = Client(OPCUA_ENDPOINT)
        self.client.connect()

        root = self.client.get_root_node()
        # Objects -> SimulatedData -> Equipment_X -> variables
        sim = root.get_child([f"0:Objects", f"{OPCUA_NS_INDEX}:SimulatedData"])
        nodes_to_monitor = []

        # initial read + map
        for equip in OPCUA_EQUIPMENT:
            eqnode = sim.get_child([f"{OPCUA_NS_INDEX}:{equip}"])
            for f in FEATURES:
                vnode = eqnode.get_child([f"{OPCUA_NS_INDEX}:{f}"])
                nodeid_str = vnode.nodeid.to_string()
                self._node_map[nodeid_str] = (equip, f)
                # seed last-known values
                try:
                    self._last[equip][f] = float(vnode.get_value())
                except Exception:
                    pass
                nodes_to_monitor.append(vnode)

        # create subscription (publishing interval in ms)
        handler = _SubHandler(self._node_map, put_fn=lambda ev: loop.call_soon_threadsafe(self._queue.put_nowait, ev))
        self.sub = self.client.create_subscription(250, handler)  # ~4Hz, adjust as you wish
        for n in nodes_to_monitor:
            self.sub.subscribe_data_change(n)
