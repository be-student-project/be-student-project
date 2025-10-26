from __future__ import annotations
import asyncio, os, datetime
from typing import Dict, Any, List, Tuple
from opcua import Client
from opcua.common.subscription import Subscription

OPCUA_ENDPOINT   = os.getenv("OPCUA_ENDPOINT", "opc.tcp://opc-sim:4840/freeopcua/server/")
OPCUA_NS_INDEX   = int(os.getenv("OPCUA_NS_INDEX", "2"))
OPCUA_EQUIPMENT  = [x.strip() for x in os.getenv("OPCUA_EQUIPMENT", "Equipment_1").split(",")]

def _iso(ts) -> str:
    if not ts:
        return datetime.datetime.utcnow().isoformat() + "Z"
    try:
        return ts.isoformat()
    except Exception:
        return str(ts)

class _Handler:
    def __init__(self, q: asyncio.Queue, idmap: Dict[str, Tuple[str,str]]):
        self.q = q
        self.idmap = idmap

    def datachange_notification(self, node, val, data):
        nid = str(node.nodeid)
        equip, feat = self.idmap.get(nid, ("?", "?"))
        try:
            v = float(val)
        except Exception:
            try:
                v = float(str(val))
            except Exception:
                v = None
        payload = {
            "equipment": equip,
            "feature": feat,
            "value": v,
            "node": nid,
            "server_ts": _iso(getattr(data.monitored_item.Value, "ServerTimestamp", None)),
        }
        try:
            self.q.put_nowait(payload)
        except asyncio.QueueFull:
            pass

async def subscribe_equipment_features(
    q: asyncio.Queue,
    features: List[str],
    endpoint: str = OPCUA_ENDPOINT,
    ns: int = OPCUA_NS_INDEX,
    equipments: List[str] = OPCUA_EQUIPMENT,
    interval_ms: int = 500,
):

    client = Client(endpoint)
    await asyncio.to_thread(client.connect)

    root = client.get_root_node()
    idmap: Dict[str, Tuple[str,str]] = {}
    nodes: List[Any] = []

    for eq in equipments:
        eq_node = root.get_child(["0:Objects", f"{ns}:SimulatedData", f"{ns}:{eq}"])
        for f in features:
            var = eq_node.get_child([f"{ns}:{f}"])
            nodes.append(var)
            idmap[str(var.nodeid)] = (eq, f)

    for var in nodes:
        eq, feat = idmap[str(var.nodeid)]
        try:
            v = float(var.get_value())
        except Exception:
            try:
                v = float(str(var.get_value()))
            except Exception:
                v = None
        try:
            q.put_nowait({
                "equipment": eq,
                "feature": feat,
                "value": v,
                "node": str(var.nodeid),
                "server_ts": datetime.datetime.utcnow().isoformat() + "Z",
            })
        except asyncio.QueueFull:
            pass

    handler = _Handler(q, idmap)
    sub: Subscription = await asyncio.to_thread(client.create_subscription, interval_ms, handler)
    handles = await asyncio.to_thread(sub.subscribe_data_change, nodes)

    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        try:
            await asyncio.to_thread(sub.unsubscribe, handles)
        except Exception:
            pass
        await asyncio.to_thread(client.disconnect)
