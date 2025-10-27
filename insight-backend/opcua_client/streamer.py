from __future__ import annotations
import asyncio, os, time, logging
from typing import Dict, Any, List, Callable, Awaitable
from opcua import Client

logger = logging.getLogger("insight.streamer")

OPCUA_ENDPOINT   = os.getenv("OPCUA_ENDPOINT", "opc.tcp://opc-sim:4840/freeopcua/server/")
OPCUA_NS_INDEX   = int(os.getenv("OPCUA_NS_INDEX", "2"))
OPCUA_EQUIPMENT  = [x.strip() for x in os.getenv("OPCUA_EQUIPMENT", "Equipment_1").split(",")]
SUB_INTERVAL_MS  = int(float(os.getenv("OPCUA_SUB_INTERVAL", "500")))

class _Handler:
    """Runs in FreeOpcUa thread; hand off to asyncio queue."""
    def __init__(self, q: asyncio.Queue):
        self.q = q
    def datachange_notification(self, node, val, data):
        try:
            self.q.put_nowait((node, val, data))
        except asyncio.QueueFull:
            pass

class Streamer:
    """
    Subscribes to OPC UA variable nodes:
      Objects -> ns:SimulatedData -> ns:Equipment_N -> ns:Variable
    Aggregates per-equipment samples and emits scoring events via callbacks.
    """
    def __init__(self, engine):
        self._engine = engine
        self._callbacks: list[Callable[[dict], Awaitable[None]]] = []
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

        # runtime state
        self._node_to_meta: dict[str, tuple[str,str]] = {}
        self._latest: dict[str, dict[str, float]] = {}

    def subscribe(self, cb: Callable[[dict], Awaitable[None]]):
        self._callbacks.append(cb)

    async def start(self):
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self.run(), name="opcua-streamer")

    async def stop(self):
        self._stop.set()
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout=5)
            except Exception:
                self._task.cancel()

    async def _emit(self, ev: dict):
        for cb in list(self._callbacks):
            try:
                await cb(ev)
            except Exception:
                logger.exception("broadcast failed")

    async def run(self):
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)

        while not self._stop.is_set():
            client = Client(OPCUA_ENDPOINT)
            sub = None
            handles = None
            try:
                logger.info("Connecting to OPC UA: %s", OPCUA_ENDPOINT)
                await asyncio.to_thread(client.connect)
                logger.info("Connected.")

                handler = _Handler(q)
                sub = await asyncio.to_thread(client.create_subscription, SUB_INTERVAL_MS, handler)

                self._node_to_meta.clear()
                nodes: List[Any] = []

                root = client.get_root_node()
                for eq in OPCUA_EQUIPMENT:
                    equip = root.get_child(["0:Objects",
                                            f"{OPCUA_NS_INDEX}:SimulatedData",
                                            f"{OPCUA_NS_INDEX}:{eq}"])
                    for var_node in equip.get_children():
                        try:
                            browse_name = var_node.get_browse_name().Name
                        except Exception:
                            browse_name = str(var_node.nodeid)
                        self._node_to_meta[str(var_node.nodeid)] = (eq, browse_name)
                        nodes.append(var_node)

                handles = await asyncio.to_thread(sub.subscribe_data_change, nodes)
                logger.info("Subscribed to %d nodes across %d equipment", len(nodes), len(OPCUA_EQUIPMENT))

                expected_features = list(self._engine.features)
                self._latest = {eq: {} for eq in OPCUA_EQUIPMENT}

                while not self._stop.is_set():
                    try:
                        node, val, data = await asyncio.wait_for(q.get(), timeout=1.0)
                    except asyncio.TimeoutError:
                        continue

                    meta = self._node_to_meta.get(str(node.nodeid))
                    if not meta:
                        continue
                    eq, feat = meta
                    # Only keep features the model knows about
                    if feat not in expected_features:
                        continue
                    try:
                        self._latest[eq][feat] = float(val)
                    except Exception:
                        continue

                    # When we have at least one value per feature, run scoring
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
                                "recent": self._latest[eq].copy()
                            }
                            await self._emit(ev)

            except Exception as e:
                logger.exception("Streamer crashed: %s", e)
                await asyncio.sleep(2.0)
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
