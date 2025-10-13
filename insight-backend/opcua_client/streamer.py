# opcua_client/streamer.py
from __future__ import annotations
import asyncio
import json
import time
from typing import Dict, List, Callable, Awaitable, Optional

from opcua import Client
from inference.engine import AnomalyEngine
from config import OPCUA_ENDPOINT, OPCUA_NS_INDEX, OPCUA_EQUIPMENT, OPCUA_POLL_INTERVAL, EXPLAIN_PROVIDER
from explanation.templates import explain as template_explain
from explanation.mcp_client import generate_explanation_async

FEATURES = ["Temperature","Pressure","Torque","Humidity","Voltage","Watts"]

class Streamer:
    """
    Polls OPC UA values -> scores -> publishes events to subscribers.
    Subscribers are async callables that accept a dict event.
    """
    def __init__(self, engine: AnomalyEngine):
        self.engine = engine
        self.client: Optional[Client] = None
        self._task: Optional[asyncio.Task] = None
        self._subs: set[Callable[[dict], Awaitable[None]]] = set()
        self._running = asyncio.Event()

    async def start(self):
        self._running.set()
        self._task = asyncio.create_task(self._run(), name="opcua-streamer")

    async def stop(self):
        self._running.clear()
        if self._task:
            await self._task
            self._task = None
        if self.client:
            try:
                self.client.disconnect()
            except Exception:
                pass
            self.client = None

    def subscribe(self, fn: Callable[[dict], Awaitable[None]]):
        self._subs.add(fn)
    def unsubscribe(self, fn: Callable[[dict], Awaitable[None]]):
        self._subs.discard(fn)

    async def _publish(self, ev: dict):
        coros = [sub(ev) for sub in list(self._subs)]
        if coros:
            await asyncio.gather(*coros, return_exceptions=True)

    def _connect(self):
        c = Client(OPCUA_ENDPOINT)
        c.connect()
        return c

    def _read_equipment_snapshot(self, equipment: str) -> Dict[str, float]:
        root = self.client.get_root_node()
        # Objects -> SimulatedData -> Equipment_X -> var
        sim = root.get_child([f"0:Objects", f"{OPCUA_NS_INDEX}:SimulatedData", f"{OPCUA_NS_INDEX}:{equipment}"])
        vals: Dict[str, float] = {}
        for f in FEATURES:
            node = sim.get_child([f"{OPCUA_NS_INDEX}:{f}"])
            vals[f] = float(node.get_value())
        return vals

    async def _run(self):
        # connect
        self.client = self._connect()
        try:
            while self._running.is_set():
                t0 = time.monotonic()
                for equip in OPCUA_EQUIPMENT:
                    snap = self._read_equipment_snapshot(equip)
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

                    # If anomalous, enrich with explanation
                    if res["anomaly"]:
                        try:
                            if EXPLAIN_PROVIDER == "mcp":
                                txt = await generate_explanation_async(
                                    equip, res["per_feature"], res["score"], res["threshold"], snap
                                )
                                event["explanation"] = txt
                            else:
                                # deterministic templates fallback
                                message = template_explain(equip, res["per_feature"], res["score"], res["threshold"], snap)
                                event["explanation"] = message["message"]
                        except Exception as e:
                            event["explanation"] = f"Explanation error: {e}"

                    await self._publish(event)

                # pacing
                dt = time.monotonic() - t0
                await asyncio.sleep(max(0.0, OPCUA_POLL_INTERVAL - dt))
        finally:
            try:
                self.client.disconnect()
            except Exception:
                pass
