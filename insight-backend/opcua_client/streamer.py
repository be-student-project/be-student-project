from __future__ import annotations
import asyncio, os, time
from typing import Callable, Dict, Any, List
from config import FEATURES
from inference.engine import AnomalyEngine
from .subscriber import subscribe_equipment_features

Callback = Callable[[Dict[str, Any]], None | Any]

class Streamer:
    def __init__(self, engine: AnomalyEngine):
        self.engine = engine
        self._subs: list[Callback] = []
        self._q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._tasks: list[asyncio.Task] = []
        self._latest: dict[str, dict[str, float]] = {}

        self._endpoint = os.getenv("OPCUA_ENDPOINT", "opc.tcp://opc-sim:4840/freeopcua/server/")
        self._ns = int(os.getenv("OPCUA_NS_INDEX", "2"))
        self._equip = [x.strip() for x in os.getenv("OPCUA_EQUIPMENT", "Equipment_1").split(",")]

    def subscribe(self, cb: Callback):
        if cb not in self._subs:
            self._subs.append(cb)

    async def start(self):
        t_sub = asyncio.create_task(
            subscribe_equipment_features(
                self._q,
                features=self.engine.features,
                endpoint=self._endpoint,
                ns=self._ns,
                equipments=self._equip,
                interval_ms=500,
            )
        )
        t_cons = asyncio.create_task(self._consume_loop())
        self._tasks.extend([t_sub, t_cons])

    async def stop(self):
        for t in self._tasks:
            t.cancel()
        self._tasks.clear()

    async def _consume_loop(self):
        while True:
            change = await self._q.get()
            equip = change.get("equipment")
            feat = change.get("feature")
            val = change.get("value")
            if equip is None or feat is None or val is None:
                continue

            cur = self._latest.setdefault(equip, {})
            cur[feat] = float(val)

            # Only score when we have a complete feature vector
            if all(f in cur for f in self.engine.features):
                result = self.engine.score_stream_sample(equip, cur)
                if result.get("ready"):
                    evt = {
                        "type": "score",
                        "equipment_id": equip,
                        "anomaly": bool(result["anomaly"]),
                        "score": float(result["score"]),
                        "threshold": float(result["threshold"]),
                        "per_feature": result.get("per_feature", {}),
                        "recent": {f: float(cur[f]) for f in self.engine.features},
                        "ts": time.time(),
                    }
                    await self._broadcast(evt)

    async def _broadcast(self, ev: Dict[str, Any]):
        for cb in list(self._subs):
            try:
                r = cb(ev)
                if asyncio.iscoroutine(r):
                    await r
            except Exception:
                try:
                    self._subs.remove(cb)
                except ValueError:
                    pass
