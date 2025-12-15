from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from anomalies import store

router = APIRouter(
    prefix="/anomalies",
    tags=["anomalies"],
)


class AnomalyOut(BaseModel):
    """
    Serialized anomaly record for API responses.
    """

    id: int
    equipment_id: str
    started_at: dt.datetime
    cleared_at: Optional[dt.datetime]
    anomaly_type: str
    severity_model: int
    severity_advisor: Optional[str]
    affected_tag: Optional[str]
    score: float
    threshold: float
    ratio: float
    description_model: str
    description_full: Optional[str]
    advisor_primary_title: Optional[str]
    advisor_primary_short: Optional[str]
    advisor_actions: Optional[List[str]]
    advisor_payload: Optional[Dict[str, Any]]
    context_snapshot: Optional[Dict[str, Any]]
    is_acknowledged: bool
    acknowledged_at: Optional[dt.datetime]
    acknowledged_by: Optional[str]

    class Config:
        from_attributes = True


class AnomalyListResponse(BaseModel):
    items: List[AnomalyOut]
    total: int


class AckRequest(BaseModel):
    user: Optional[str] = None


def _to_out(rec: store.AnomalyRecord) -> AnomalyOut:
    return AnomalyOut(
        id=rec.id,
        equipment_id=rec.equipment_id,
        started_at=rec.started_at,
        cleared_at=rec.cleared_at,
        anomaly_type=rec.anomaly_type,
        severity_model=rec.severity_model,
        severity_advisor=rec.severity_advisor,
        affected_tag=rec.affected_tag,
        score=rec.score,
        threshold=rec.threshold,
        ratio=rec.ratio,
        description_model=rec.description_model,
        description_full=rec.description_full,
        advisor_primary_title=rec.advisor_primary_title,
        advisor_primary_short=rec.advisor_primary_short,
        advisor_actions=rec.advisor_actions,
        advisor_payload=rec.advisor_payload,
        context_snapshot=rec.context_snapshot,
        is_acknowledged=rec.is_acknowledged,
        acknowledged_at=rec.acknowledged_at,
        acknowledged_by=rec.acknowledged_by,
    )


@router.get("", response_model=AnomalyListResponse)
def list_anomalies_endpoint(
    equipment_id: Optional[str] = Query(None),
    status: str = Query("unacknowledged"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> AnomalyListResponse:
    """
    List anomalies, optionally filtered by equipment and status.

    status:
      - "unacknowledged" (default)
      - "active"
      - "cleared"
      - anything else → no status filter
    """
    records = store.list_anomalies(
        equipment_id=equipment_id,
        status=status,
        limit=limit,
        offset=offset,
    )
    items = [_to_out(r) for r in records]
    return AnomalyListResponse(items=items, total=len(items))


@router.get("/{anomaly_id}", response_model=AnomalyOut)
def get_anomaly_endpoint(anomaly_id: int) -> AnomalyOut:
    """
    Get a single anomaly by id.
    """
    rec = store.get_anomaly(anomaly_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Anomaly not found")
    return _to_out(rec)


@router.post("/{anomaly_id}/ack")
def ack_anomaly_endpoint(anomaly_id: int, body: AckRequest) -> Dict[str, Any]:
    """
    Acknowledge an anomaly by id.
    """
    store.ack_anomaly(
        anomaly_id,
        acknowledged_by=body.user,
    )
    return {"ok": True, "id": anomaly_id}
