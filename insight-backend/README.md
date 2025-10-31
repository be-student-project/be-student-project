# Insight Backend (LSTM-AE + Explanations)

## Train

```bash
python -m training.train --epochs 8 --seq-len 60 --samples 20000
```

## Run API

```bash
uvicorn api.server:app --host 0.0.0.0 --port 8088 --reload
```

## Endpoints

- `GET /status`
- `POST /detect`  
  **Body:**  
  ```json
  {
    "equipment_id": "...",
    "features": "...",
    "samples": [ { "feat": "val" }, ... ]
  }
  ```
- `POST /explain`  
  **Body:**  
  ```json
  {
    "equipment_id": "...",
    "per_feature": "...",
    "score": "...",
    "threshold": "...",
    "recent": "..."
  }
  ```

## Live data

Use `opcua_client/ingestor.py` to poll your simulator and feed the `inference.engine.AnomalyEngine.score_stream_sample(...)`.
