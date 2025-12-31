# API Reference

This document documents the HTTP endpoints exposed by the **Insight Backend** (`:8088`).

## General

### `GET /status`
Returns the service status and current configuration.
- **Response:**
  ```json
  {
    "ok": true,
    "features": ["..."],
    "seq_len": 60,
    "explain_provider": "mcp"
  }
  ```

### `GET /metrics`
Prometheus metrics endpoint.

## Anomaly Detection

### `POST /detect`
Score a batch of samples for anomalies.
- **Request Body:**
  ```json
  {
    "equipment_id": "string",
    "features": ["feat1", "feat2"],
    "samples": [{"feat1": 0.1, "feat2": 0.5}, ...]
  }
  ```
- **Response:**
  ```json
  {
    "equipment_id": "string",
    "anomaly": true,
    "score": 1.5,
    "threshold": 1.0,
    "per_feature": {"feat1": 0.5}
  }
  ```

### `GET /stream/sse`
Subscribe to real-time anomaly events via Server-Sent Events (SSE).
- **Format:** `text/event-stream`

### `GET /stream/ws`
WebSocket alternative for anomaly events.

## Explanations

### `POST /explain`
Generate a textual explanation for an anomaly (Synchronous).
- **Request Body:**
  ```json
  {
    "equipment_id": "string",
    "score": 1.5,
    "threshold": 1.0,
    "per_feature": {"..."},
    "recent": {"..."}
  }
  ```

### `POST /explain/stream`
Stream an explanation token-by-token (SSE).
- **Request Body:** Same as `/explain`.

## Optimization (Advisor)

### `GET /optimization/capabilities`
Discover writable parameters on the machine via OPC UA.

### `POST /optimization/setpoint`
Change a machine parameter.
- **Request Body:**
  ```json
  {
    "equipment_id": "Machine1",
    "parameter": "Speed",
    "value": 100.0
  }
  ```

### `GET /optimization/suggestions/pending`
Get pending suggestions from the database.

### `POST /optimization/accept`
Signal OPC UA to accept the current optimization suggestion.
