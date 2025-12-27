from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import MySQLdb

from config import DB_CONFIG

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


# Hysteresis thresholds
_TRIGGER_CONSEC = 3  # K: anomalies in a row to start episode
_CLEAR_CONSEC = 5    # L: normals in a row to clear episode

# Per-equipment state
_EPISODES: Dict[str, _EpisodeState] = {}


def _get_conn():
    """
    Open a new DB connection using DB_CONFIG.
    """
    return MySQLdb.connect(**DB_CONFIG)


def init_schema() -> None:
    """
    Ensure the insight_anomalies table exists.
    """
    ddl = """
    CREATE TABLE IF NOT EXISTS insight_anomalies (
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
        KEY idx_equipment_started (equipment_id, started_at DESC),
        KEY idx_equipment_active (equipment_id, cleared_at),
        KEY idx_ack (is_acknowledged)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(ddl)
        conn.commit()
    finally:
        conn.close()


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

    sql = """
    INSERT INTO insight_anomalies (
        equipment_id, started_at, cleared_at,
        anomaly_type, severity_model, severity_advisor,
        affected_tag, score, threshold, ratio,
        description_model, description_full,
        advisor_primary_title, advisor_primary_short,
        advisor_actions, advisor_payload, context_snapshot,
        is_acknowledged, acknowledged_at, acknowledged_by
    ) VALUES (
        %(equipment_id)s, %(started_at)s, NULL,
        %(anomaly_type)s, %(severity_model)s, NULL,
        %(affected_tag)s, %(score)s, %(threshold)s, %(ratio)s,
        %(description_model)s, NULL,
        NULL, NULL,
        NULL, NULL, %(context_snapshot)s,
        0, NULL, NULL
    )
    """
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

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        anomaly_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()

    logger.info(
        "inserted anomaly row %d for %s type=%s severity=%d ratio=%.2f",
        anomaly_id,
        equipment_id,
        anomaly_type,
        severity_model,
        ratio,
    )
    print(
        f"[insight.anomalies.store] inserted anomaly row {anomaly_id} "
        f"for {equipment_id} type={anomaly_type}",
        flush=True,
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
    This is used by the advisor to persist suggestions even if the store
    hysteresis loop hasn't triggered a new episode row yet.
    """
    # We simply insert a new row. The advisor logic has already checked
    # for an existing recent row before calling this.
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
    sql = """
    UPDATE insight_anomalies
    SET cleared_at = %(cleared_at)s
    WHERE id = (
        SELECT id FROM (
            SELECT id
            FROM insight_anomalies
            WHERE equipment_id = %(equipment_id)s
            ORDER BY started_at DESC
            LIMIT 1
        ) AS sub
    )
    """
    now = dt.datetime.utcnow()
    params = {"equipment_id": equipment_id, "cleared_at": now}

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        if cur.rowcount:
            conn.commit()
            logger.info(
                "marked latest anomaly as cleared for %s", equipment_id
            )
            print(
                f"[insight.anomalies.store] marked latest anomaly as cleared for {equipment_id}",
                flush=True,
            )
        else:
            logger.info(
                "no anomaly to clear for %s", equipment_id
            )
    finally:
        conn.close()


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

    sql = """
    UPDATE insight_anomalies
    SET severity_advisor = %(severity_advisor)s,
        description_full = %(description_full)s,
        advisor_payload = %(advisor_payload)s,
        advisor_primary_title = %(advisor_primary_title)s,
        advisor_primary_short = %(advisor_primary_short)s,
        advisor_actions = %(advisor_actions)s
    WHERE id = %(anomaly_id)s
    """
    params = {
        "severity_advisor": severity_advisor,
        "description_full": description_full,
        "advisor_payload": payload_json,
        "advisor_primary_title": primary_title,
        "advisor_primary_short": primary_short,
        "advisor_actions": actions_json,
        "anomaly_id": anomaly_id,
    }

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        conn.commit()
    finally:
        conn.close()

    logger.info(
        "updated anomaly %d with advisor severity=%s title=%r actions=%d",
        anomaly_id,
        severity_advisor,
        primary_title,
        len(primary_actions or []),
    )
    print(
        f"[insight.anomalies.store] updated anomaly {anomaly_id} with advisor "
        f"severity={severity_advisor} title={primary_title!r} "
        f"actions={len(primary_actions or [])}",
        flush=True,
    )


def get_latest_active_anomaly_id(equipment_id: str) -> Optional[int]:
    """
    Get the ID of the most recent unclosed anomaly for the given equipment.
    Returns None if no active anomaly exists.
    """
    sql = """
    SELECT id
    FROM insight_anomalies
    WHERE equipment_id = %(equipment_id)s
      AND cleared_at IS NULL
    ORDER BY started_at DESC
    LIMIT 1
    """
    params = {"equipment_id": equipment_id}
    
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        row = cur.fetchone()
        if row:
            return int(row[0])
        return None
    finally:
        conn.close()


def get_anomaly(anomaly_id: int) -> Optional[AnomalyRecord]:
    """
    Fetch one anomaly by id.
    """
    sql = """
    SELECT
        id, equipment_id, started_at, cleared_at,
        anomaly_type, severity_model, severity_advisor,
        affected_tag, score, threshold, ratio,
        description_model, description_full,
        advisor_primary_title, advisor_primary_short,
        advisor_actions, advisor_payload, context_snapshot,
        is_acknowledged, acknowledged_at, acknowledged_by
    FROM insight_anomalies
    WHERE id = %(anomaly_id)s
    """
    conn = _get_conn()
    try:
        cur = conn.cursor(MySQLdb.cursors.DictCursor)
        cur.execute(sql, {"anomaly_id": anomaly_id})
        row = cur.fetchone()
        if not row:
            return None
        return _row_to_record(row)
    finally:
        conn.close()


def list_anomalies(
    equipment_id: Optional[str],
    status: str,
    limit: int,
    offset: int,
) -> List[AnomalyRecord]:
    """
    List anomalies with optional equipment filter and status filter.

    status:
      - "unacknowledged": not acknowledged (is_acknowledged = 0)
      - "active": not cleared (cleared_at IS NULL)
      - "cleared": cleared (cleared_at IS NOT NULL)
      - anything else: no status filter
    """
    where_clauses = []
    params: Dict[str, Any] = {}

    if equipment_id:
        where_clauses.append("equipment_id = %(equipment_id)s")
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

    sql = f"""
    SELECT
        id, equipment_id, started_at, cleared_at,
        anomaly_type, severity_model, severity_advisor,
        affected_tag, score, threshold, ratio,
        description_model, description_full,
        advisor_primary_title, advisor_primary_short,
        advisor_actions, advisor_payload, context_snapshot,
        is_acknowledged, acknowledged_at, acknowledged_by
    FROM insight_anomalies
    {where_sql}
    ORDER BY started_at DESC
    LIMIT %(limit)s OFFSET %(offset)s
    """
    params["limit"] = limit
    params["offset"] = offset

    conn = _get_conn()
    try:
        cur = conn.cursor(MySQLdb.cursors.DictCursor)
        cur.execute(sql, params)
        rows = cur.fetchall()
        return [_row_to_record(r) for r in rows]
    finally:
        conn.close()


def find_latest_open_for_equipment(equipment_id: str) -> Optional[int]:
    """
    Return the id of the latest anomaly for the equipment that is not cleared,
    or None if none exists.
    """
    sql = """
    SELECT id
    FROM insight_anomalies
    WHERE equipment_id = %(equipment_id)s
      AND cleared_at IS NULL
    ORDER BY started_at DESC
    LIMIT 1
    """
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(sql, {"equipment_id": equipment_id})
        row = cur.fetchone()
        if not row:
            return None
        return int(row[0])
    finally:
        conn.close()


def find_latest_for_equipment_and_type(
    equipment_id: str,
    anomaly_type: str,
) -> Optional[int]:
    """
    Return the id of the latest anomaly for the given equipment and type.
    """
    sql = """
    SELECT id
    FROM insight_anomalies
    WHERE equipment_id = %(equipment_id)s
      AND anomaly_type = %(anomaly_type)s
    ORDER BY started_at DESC
    LIMIT 1
    """
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            sql,
            {"equipment_id": equipment_id, "anomaly_type": anomaly_type},
        )
        row = cur.fetchone()
        if not row:
            return None
        return int(row[0])
    finally:
        conn.close()


def ack_anomaly(anomaly_id: int, acknowledged_by: Optional[str]) -> None:
    """
    Mark an anomaly as acknowledged.
    """
    now = dt.datetime.utcnow()
    sql = """
    UPDATE insight_anomalies
    SET is_acknowledged = 1,
        acknowledged_at = %(acknowledged_at)s,
        acknowledged_by = %(acknowledged_by)s
    WHERE id = %(anomaly_id)s
    """
    params = {
        "acknowledged_at": now,
        "acknowledged_by": acknowledged_by,
        "anomaly_id": anomaly_id,
    }

    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _row_to_record(row: Dict[str, Any]) -> AnomalyRecord:
    """
    Convert a DB row dict into an AnomalyRecord.
    """
    def _parse_json(val: Any) -> Optional[Dict[str, Any]]:
        if val is None:
            return None
        if isinstance(val, dict):
            return val
        try:
            return json.loads(val)
        except Exception:
            return None

    actions = None
    if row.get("advisor_actions") is not None:
        try:
            actions = json.loads(row["advisor_actions"])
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
    """
    if not per_feature:
        return "generic_anomaly"

    # Simple heuristics based on feature names
    lower_keys = {k.lower(): v for k, v in per_feature.items()}

    if any("lane" in k for k in lower_keys):
        return "lane_drift_suspected"
    if any("ion" in k for k in lower_keys):
        return "ion_fault_suspected"
    if any("wind" in k or "winder" in k for k in lower_keys):
        return "winder_slip_suspected"

    return "generic_anomaly"


def _dominant_feature(per_feature: Dict[str, float]) -> Optional[str]:
    """
    Return the feature name with largest absolute contribution.
    """
    if not per_feature:
        return None
    return max(per_feature.items(), key=lambda kv: abs(kv[1]))[0]


def _map_severity_from_ratio(ratio: float) -> int:
    """
    Map score/threshold ratio to numeric severity bucket [1..3].
    """
    if ratio < 1.05:
        return 1
    if ratio < 1.3:
        return 2
    return 3


async def handle_event(ev: Dict[str, Any]) -> None:
    """
    OPC UA streamer callback to maintain episode state and write DB rows.

    - Maintains K/L hysteresis per equipment.
    - Starts a new episode by inserting a DB row when K consecutive strong
      anomalies are seen.
    - Marks the latest anomaly as cleared after L consecutive normal scores.
    - When a new episode row is created, its id is attached into the event as
      ev["_anomaly_row_id"] so that the advisor can bind suggestions to the
      correct row.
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

    strong_anom = anomaly_flag and ratio >= 1.05 # strong anomaly condition, if you want to get more anomalies lower ratio

    if strong_anom:
        state.consec_anom += 1
        state.consec_normal = 0
    else:
        state.consec_normal += 1
        state.consec_anom = 0

    if state.active:
        if state.consec_normal >= _CLEAR_CONSEC:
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

    if state.consec_anom < _TRIGGER_CONSEC:
        return

    state.active = True
    state.consec_anom = 0

    per_feature = ev.get("per_feature") or {}
    anomaly_type = _guess_anomaly_type(per_feature)
    affected_tag = _dominant_feature(per_feature)
    severity_model = _map_severity_from_ratio(ratio)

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
        logger.exception(
            "Failed to insert anomaly row for %s", equipment_id
        )
