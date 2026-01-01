from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from sqlalchemy import text

from database.connection import get_engine
from config import (
    SCENARIO_FEATURE_MAP,
    ANOMALY_TRIGGER_CONSEC,
    ANOMALY_CLEAR_CONSEC,
    ANOMALY_SCORE_MARGIN
)
from config import calculate_anomaly_severity

logger = logging.getLogger("insight.anomalies.store")


@dataclass
class AnomalyRecord:
    """
    In-memory representation of an anomaly DB row.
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
    is_acknowledged: bool
    acknowledged_at: Optional[dt.datetime]
    acknowledged_by: Optional[str]
    advisor_payload: Optional[Dict[str, Any]]
    context_snapshot: Optional[Dict[str, Any]]


@dataclass
class _EpisodeState:
    """
    Per-equipment in-memory episode state for hysteresis.
    """
    active: bool = False
    consec_anom: int = 0
    consec_normal: int = 0


# Per-equipment state cache
_EPISODES: Dict[str, _EpisodeState] = {}


def init_schema() -> None:
    """
    Ensure the insight_anomalies table exists.
    """
    ddl = text("""
               CREATE TABLE IF NOT EXISTS insight_anomalies
               (
                   id BIGINT AUTO_INCREMENT PRIMARY KEY,
                   equipment_id VARCHAR(64) NOT NULL,
                   started_at DATETIME NOT NULL,
                   cleared_at DATETIME NULL,
                   anomaly_type VARCHAR(64) NOT NULL,
                   severity_model INT NOT NULL,
                   severity_advisor VARCHAR(16) NULL,
                   affected_tag VARCHAR(128) NULL,
                   score DOUBLE NOT NULL,
                   threshold DOUBLE NOT NULL,
                   ratio DOUBLE NOT NULL,
                   description_model TEXT NOT NULL,
                   description_full TEXT NULL,
                   advisor_primary_title VARCHAR(255) NULL,
                   advisor_primary_short VARCHAR(255) NULL,
                   advisor_actions JSON NULL,
                   advisor_payload JSON NULL,
                   context_snapshot JSON NULL,
                   is_acknowledged TINYINT(1) NOT NULL DEFAULT 0,
                   acknowledged_at DATETIME NULL,
                   acknowledged_by VARCHAR(64) NULL,
                   KEY idx_equipment_started(equipment_id, started_at DESC),
                   KEY idx_equipment_active(equipment_id, cleared_at),
                   KEY idx_ack(is_acknowledged)
                   ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
               """)

    with get_engine().begin() as conn:
        conn.execute(ddl)


def insert_anomaly_from_event(
        equipment_id: str,
        anomaly_type: str,
        severity_model: int,
        affected_tag: Optional[str],
        score: float,
        threshold: float,
        ratio: float,
        description_model: str,
        context_snapshot: Optional[Dict[str, Any]] = None,
) -> int:
    """
    Insert a new anomaly row and return its id.
    """
    now = dt.datetime.utcnow()
    ctx_json = json.dumps(context_snapshot) if context_snapshot is not None else None

    sql = text("""
               INSERT INTO insight_anomalies (equipment_id, started_at, cleared_at,
                                              anomaly_type, severity_model, severity_advisor,
                                              affected_tag, score, threshold, ratio,
                                              description_model, description_full,
                                              advisor_primary_title, advisor_primary_short,
                                              advisor_actions, advisor_payload, context_snapshot,
                                              is_acknowledged, acknowledged_at, acknowledged_by)
               VALUES (:equipment_id, :started_at, NULL,
                       :anomaly_type, :severity_model, NULL,
                       :affected_tag, :score, :threshold, :ratio,
                       :description_model, NULL,
                       NULL, NULL,
                       NULL, NULL, :context_snapshot,
                       0, NULL, NULL)
               """)

    params = {
        "equipment_id": equipment_id,
        "started_at": now,
        "anomaly_type": anomaly_type,
        "severity_model": severity_model,
        "affected_tag": affected_tag,
        "score": score,
        "threshold": threshold,
        "ratio": ratio,
        "description_model": description_model,
        "context_snapshot": ctx_json,
    }

    with get_engine().begin() as conn:
        result = conn.execute(sql, params)
        anomaly_id = result.lastrowid

    logger.info(
        "inserted anomaly row %d for %s type=%s severity=%d ratio=%.2f",
        anomaly_id,
        equipment_id,
        anomaly_type,
        severity_model,
        ratio,
    )
    return int(anomaly_id)


def ensure_anomaly_for_event(
        equipment_id: str,
        anomaly_type: str,
        severity_model: int,
        affected_tag: Optional[str],
        score: float,
        threshold: float,
        ratio: float,
        description_model: str,
        context_snapshot: Optional[Dict[str, Any]] = None,
) -> int:
    """
    Ensure an anomaly row exists for the given event.
    """
    return insert_anomaly_from_event(
        equipment_id=equipment_id,
        anomaly_type=anomaly_type,
        severity_model=severity_model,
        affected_tag=affected_tag,
        score=score,
        threshold=threshold,
        ratio=ratio,
        description_model=description_model,
        context_snapshot=context_snapshot,
    )


def mark_latest_cleared_for_equipment(equipment_id: str) -> None:
    """
    Mark the most recent anomaly for the equipment as cleared.
    """
    # MySQL generally forbids updating the same table you select from in a subquery,
    # so we use a nested subquery alias (AS sub) to bypass this limitation.
    sql = text("""
               UPDATE insight_anomalies
               SET cleared_at = :cleared_at
               WHERE id = (SELECT id
                           FROM (SELECT id
                                 FROM insight_anomalies
                                 WHERE equipment_id = :equipment_id
                                 ORDER BY started_at DESC LIMIT 1) AS sub)
               """)
    now = dt.datetime.utcnow()
    params = {"equipment_id": equipment_id, "cleared_at": now}

    with get_engine().begin() as conn:
        result = conn.execute(sql, params)
        if result.rowcount:
            logger.info("marked latest anomaly as cleared for %s", equipment_id)
        else:
            logger.info("no anomaly to clear for %s", equipment_id)


def update_anomaly_with_advisor(
        anomaly_id: int,
        severity_advisor: str,
        description_full: str,
        advisor_payload: Optional[Dict[str, Any]],
        primary_title: Optional[str],
        primary_short: Optional[str],
        primary_actions: Optional[List[str]],
) -> None:
    """
    Attach advisor information to an existing anomaly row.
    """
    payload_json = json.dumps(advisor_payload) if advisor_payload is not None else None
    actions_json = json.dumps(primary_actions) if primary_actions is not None else None

    sql = text("""
               UPDATE insight_anomalies
               SET severity_advisor      = :severity_advisor,
                   description_full      = :description_full,
                   advisor_payload       = :advisor_payload,
                   advisor_primary_title = :advisor_primary_title,
                   advisor_primary_short = :advisor_primary_short,
                   advisor_actions       = :advisor_actions
               WHERE id = :anomaly_id
               """)

    params = {
        "severity_advisor": severity_advisor,
        "description_full": description_full,
        "advisor_payload": payload_json,
        "advisor_primary_title": primary_title,
        "advisor_primary_short": primary_short,
        "advisor_actions": actions_json,
        "anomaly_id": anomaly_id,
    }

    with get_engine().begin() as conn:
        conn.execute(sql, params)

    logger.info("updated anomaly %d with advisor info", anomaly_id)


def get_latest_active_anomaly_id(equipment_id: str) -> Optional[int]:
    """
    Get the ID of the most recent unclosed anomaly for the given equipment.
    """
    sql = text("""
               SELECT id
               FROM insight_anomalies
               WHERE equipment_id = :equipment_id
                 AND cleared_at IS NULL
               ORDER BY started_at DESC LIMIT 1
               """)

    with get_engine().connect() as conn:
        # Use mappings() to get dictionary-like access if needed, or just fetchone()
        row = conn.execute(sql, {"equipment_id": equipment_id}).fetchone()
        if row:
            return int(row[0])
        return None


def get_anomaly(anomaly_id: int) -> Optional[AnomalyRecord]:
    """
    Fetch one anomaly by id.
    """
    sql = text("""
               SELECT *
               FROM insight_anomalies
               WHERE id = :anomaly_id
               """)

    with get_engine().connect() as conn:
        # mappings() returns rows as dict-like objects
        row = conn.execute(sql, {"anomaly_id": anomaly_id}).mappings().fetchone()
        if not row:
            return None
        return _row_to_record(dict(row))


def list_anomalies(
        equipment_id: Optional[str],
        status: str,
        limit: int,
        offset: int,
) -> List[AnomalyRecord]:
    """
    List anomalies with optional equipment filter and status filter.
    """
    where_clauses = []
    params: Dict[str, Any] = {"limit": limit, "offset": offset}

    if equipment_id:
        where_clauses.append("equipment_id = :equipment_id")
        params["equipment_id"] = equipment_id

    if status == "unacknowledged":
        where_clauses.append("is_acknowledged = 0")
    elif status == "active":
        where_clauses.append("cleared_at IS NULL")
    elif status == "cleared":
        where_clauses.append("cleared_at IS NOT NULL")

    where_sql = ""
    if where_clauses:
        where_sql = "WHERE " + " AND ".join(where_clauses)

    sql = text(f"""
    SELECT *
    FROM insight_anomalies
    {where_sql}
    ORDER BY started_at DESC
    LIMIT :limit OFFSET :offset
    """)

    with get_engine().connect() as conn:
        rows = conn.execute(sql, params).mappings().all()
        return [_row_to_record(dict(r)) for r in rows]


def find_latest_open_for_equipment(equipment_id: str) -> Optional[int]:
    """
    Return the id of the latest anomaly for the equipment that is not cleared.
    """
    sql = text("""
               SELECT id
               FROM insight_anomalies
               WHERE equipment_id = :equipment_id
                 AND cleared_at IS NULL
               ORDER BY started_at DESC LIMIT 1
               """)
    with get_engine().connect() as conn:
        row = conn.execute(sql, {"equipment_id": equipment_id}).fetchone()
        if row:
            return int(row[0])
        return None


def find_latest_for_equipment_and_type(
        equipment_id: str,
        anomaly_type: str,
) -> Optional[int]:
    """
    Return the id of the latest anomaly for the given equipment and type.
    """
    sql = text("""
               SELECT id
               FROM insight_anomalies
               WHERE equipment_id = :equipment_id
                 AND anomaly_type = :anomaly_type
               ORDER BY started_at DESC LIMIT 1
               """)
    with get_engine().connect() as conn:
        row = conn.execute(sql, {
            "equipment_id": equipment_id,
            "anomaly_type": anomaly_type
        }).fetchone()
        if row:
            return int(row[0])
        return None


def ack_anomaly(anomaly_id: int, acknowledged_by: Optional[str]) -> None:
    """
    Mark an anomaly as acknowledged.
    """
    now = dt.datetime.utcnow()
    sql = text("""
               UPDATE insight_anomalies
               SET is_acknowledged = 1,
                   acknowledged_at = :acknowledged_at,
                   acknowledged_by = :acknowledged_by
               WHERE id = :anomaly_id
               """)
    params = {
        "acknowledged_at": now,
        "acknowledged_by": acknowledged_by,
        "anomaly_id": anomaly_id,
    }

    with get_engine().begin() as conn:
        conn.execute(sql, params)


def _row_to_record(row: Dict[str, Any]) -> AnomalyRecord:
    """
    Convert a DB row dict into an AnomalyRecord.
    """

    def _parse_json(val: Any) -> Optional[Dict[str, Any]]:
        if val is None:
            return None
        if isinstance(val, dict):
            return val
        if isinstance(val, str):
            try:
                return json.loads(val)
            except Exception:
                return None
        return None

    actions = None
    if row.get("advisor_actions") is not None:
        try:
            if isinstance(row["advisor_actions"], str):
                actions = json.loads(row["advisor_actions"])
            else:
                actions = row["advisor_actions"]
        except Exception:
            actions = None

    return AnomalyRecord(
        id=row["id"],
        equipment_id=row["equipment_id"],
        started_at=row["started_at"],
        cleared_at=row["cleared_at"],
        anomaly_type=row["anomaly_type"],
        severity_model=row["severity_model"],
        severity_advisor=row["severity_advisor"],
        affected_tag=row["affected_tag"],
        score=row["score"],
        threshold=row["threshold"],
        ratio=row["ratio"],
        description_model=row["description_model"],
        description_full=row["description_full"],
        advisor_primary_title=row["advisor_primary_title"],
        advisor_primary_short=row["advisor_primary_short"],
        advisor_actions=actions,
        is_acknowledged=bool(row["is_acknowledged"]),
        acknowledged_at=row["acknowledged_at"],
        acknowledged_by=row["acknowledged_by"],
        advisor_payload=_parse_json(row.get("advisor_payload")),
        context_snapshot=_parse_json(row.get("context_snapshot")),
    )


def _guess_anomaly_type(per_feature: Dict[str, float]) -> str:
    """
    Heuristic to pick an anomaly_type label from per-feature scores.
    Uses the centralized SCENARIO_FEATURE_MAP from config.py.
    """
    if not per_feature:
        return "generic_anomaly"

    best_label = "generic_anomaly"
    best_score = -1.0

    # Logic fixed to sum errors rather than just check for key existence
    for label, keys in SCENARIO_FEATURE_MAP.items():
        total = sum(float(per_feature.get(k, 0.0)) for k in keys)
        if total > best_score:
            best_score = total
            best_label = label

    return best_label


def _dominant_feature(per_feature: Dict[str, float]) -> Optional[str]:
    """
    Return the feature name with largest absolute contribution.
    """
    if not per_feature:
        return None
    # Ensure values are treated as floats to avoid type errors
    return max(per_feature.items(), key=lambda kv: abs(float(kv[1])))[0]


async def handle_event(ev: Dict[str, Any]) -> None:
    """
    OPC UA streamer callback to maintain episode state and write DB rows.
    Uses shared constants from config.py for hysteresis.
    """
    if ev.get("type") != "score":
        return

    equipment_id = ev.get("equipment_id")
    if not equipment_id:
        return

    score = float(ev.get("score", 0.0))
    threshold = float(ev.get("threshold", 0.0)) or 1e-9
    ratio = score / threshold if threshold > 0 else 0.0
    anomaly_flag = bool(ev.get("anomaly", False))

    state = _EPISODES.setdefault(equipment_id, _EpisodeState())

    # Use shared margin constant
    strong_anom = anomaly_flag and ratio >= ANOMALY_SCORE_MARGIN

    if strong_anom:
        state.consec_anom += 1
        state.consec_normal = 0
    else:
        state.consec_normal += 1
        state.consec_anom = 0

    if state.active:
        # Use shared CLEAR constant
        if state.consec_normal >= ANOMALY_CLEAR_CONSEC:
            state.active = False
            state.consec_normal = 0
            try:
                mark_latest_cleared_for_equipment(equipment_id)
            except Exception:
                logger.exception(
                    "Failed to mark latest anomaly cleared for %s",
                    equipment_id,
                )
        return

    if not strong_anom:
        return

    # Use shared TRIGGER constant
    if state.consec_anom < ANOMALY_TRIGGER_CONSEC:
        return

    state.active = True
    state.consec_anom = 0

    per_feature = ev.get("per_feature") or {}
    anomaly_type = _guess_anomaly_type(per_feature)
    affected_tag = _dominant_feature(per_feature)
    severity_model = calculate_anomaly_severity(score, threshold)

    # Consistent formatting
    description_model = (
        f"Model detected {anomaly_type.replace('_', ' ')} "
        f"(score={score:.3f}, threshold={threshold:.3f}, ratio={ratio:.2f})."
    )

    context_snapshot = {
        "equipment_id": equipment_id,
        "score": score,
        "threshold": threshold,
        "ratio": ratio,
        "anomaly_type": anomaly_type,
        "per_feature": per_feature,
        "recent": ev.get("recent") or {},
    }

    try:
        anomaly_id = insert_anomaly_from_event(
            equipment_id=equipment_id,
            anomaly_type=anomaly_type,
            severity_model=severity_model,
            affected_tag=affected_tag,
            score=score,
            threshold=threshold,
            ratio=ratio,
            description_model=description_model,
            context_snapshot=context_snapshot,
        )
        ev["_anomaly_row_id"] = anomaly_id

        logger.info(
            "Episode started for %s anomaly_id=%d type=%s severity=%d ratio=%.2f",
            equipment_id,
            anomaly_id,
            anomaly_type,
            severity_model,
            ratio,
        )
        print(
            f"[insight.anomalies.store] episode started for {equipment_id} "
            f"anomaly_id={anomaly_id} type={anomaly_type} "
            f"severity={severity_model} ratio={ratio:.2f}",
            flush=True,
        )
    except Exception:
        logger.exception("Failed to insert anomaly row for %s", equipment_id)