from typing import Dict, List

# Simple, deterministic text. Swap this for MCP + llama.cpp later.
# (LLM would turn the structured context into richer guidance.)

FEATURE_TIPS = {
    "Temperature": "Check cooling, lubrication and ambient airflow.",
    "Pressure":    "Inspect valves, filters, and possible line restrictions.",
    "Torque":      "Possible mechanical load changes, bearing wear, or misalignment.",
    "Humidity":    "Look for condensation risk and enclosure sealing.",
    "Voltage":     "Check supply stability, wiring, and loads.",
    "Watts":       "Correlate with Torque/Voltage; investigate load spikes."
}

def explain(equipment_id: str, per_feature: Dict[str, float], score: float, threshold: float, recent: Dict[str, float] | None = None) -> Dict:
    # Rank features by contribution
    ranked: List[tuple[str, float]] = sorted(per_feature.items(), key=lambda kv: kv[1], reverse=True)
    top_feats = [f for f,_ in ranked[:3]]
    bullets = [f"- {f}: {FEATURE_TIPS.get(f, 'Investigate sensor and process context.')}" for f in top_feats]
    msg = (
        f"Anomaly detected on {equipment_id}. Overall score {score:.4f} exceeds threshold {threshold:.4f}.\n"
        f"Top contributing signals:\n" + "\n".join(bullets)
    )
    if recent:
        msg += "\nRecent values: " + ", ".join(f"{k}={recent[k]:.2f}" for k in top_feats if k in recent)
    return {"equipment_id": equipment_id, "message": msg, "top_features": top_feats}
