# WebIQ Widget Guide

Complete guide for the optimization widget in WebIQ.

---

## Table of Contents

- [Overview](#overview)
- [Getting Started](#getting-started)
- [Widget Features](#widget-features)
- [Parameter Cards](#parameter-cards)
- [Hidden Parameters](#hidden-parameters)
- [Suggestion System](#suggestion-system)
- [Multi-Widget Setup](#multi-widget-setup)
- [Styling & Customization](#styling--customization)
- [Troubleshooting](#troubleshooting)

---

## Overview

The optimization widget displays:
- **Parameter Cards**: Current values and AI suggestions
- **System Status**: Backend connection and optimization state
- **Hidden Parameter Management**: Filter view per operator

### Files

| File | Purpose |
|------|---------|
| `optimization_settings.html` | Widget layout and styling |
| `optimization_settings.ls.js` | Controller logic |

---

## Getting Started

### Add Widget to Screen

1. Open iX Developer project
2. Navigate to target screen (e.g., Overview)
3. Insert Custom Widget → Select optimization_settings
4. Configure equipment via `data-options`:

```html
<div class="optimization-widget" 
     data-options='{"equipment": "Machine1"}'>
</div>
```

### Verify Connection

1. Widget shows "Connecting..." initially
2. Changes to "Online" with green indicator
3. Parameters load after successful connection

---

## Widget Features

### Toolbar

| Button | Function |
|--------|----------|
| 🔄 | Refresh data from backend |
| 👁 | Toggle hidden parameters view |
| 🔍 | Search/filter parameters |
| Status | Backend connection indicator |

### Status Indicators

| State | Meaning |
|-------|---------|
| ⬤ Online | Backend connected, optimization active |
| ⬤ Offline | Cannot reach backend |
| ⬤ Paused | Connected but optimization disabled |

---

## Parameter Cards

Each parameter displays:

```
┌─────────────────────────────────┐
│ [OPT]                        👁 │  ← Badge + Hide button
│ ChuckSpeedRPM                   │  ← Parameter name
│ ══════════════════════════      │  ← Deviation bar
│ Current: 95.0    Suggest: 100.0 │  ← Values
└─────────────────────────────────┘
```

### Elements

| Element | Description |
|---------|-------------|
| **OPT badge** | Red badge = has pending suggestion |
| **Hide button** | Eye icon, click to hide parameter |
| **Name** | OPC UA tag name |
| **Deviation bar** | Visual diff between current and suggested |
| **Current** | Live value from OPC UA |
| **Suggested** | AI recommendation (if any) |

### Deviation Bar Colors

| Color | Meaning |
|-------|---------|
| Blue fill | Suggested value range |
| Empty | No change needed |
| Full span | Large deviation |

### Clicking a Card

If suggestion exists:
1. Card becomes highlighted
2. Confirmation popup appears
3. "Apply" writes suggestion to OPC UA
4. "Cancel" dismisses popup

---

## Hidden Parameters

### Two-Level System

1. **Admin Hidden** (config file): Cannot unhide
2. **Operator Hidden** (localStorage): Can toggle

### Hiding Parameters

1. Hover over parameter card (or touch on mobile)
2. Click 👁 eye icon in top-right
3. Parameter moves to hidden list

### Viewing Hidden

1. Click "👁 Hidden (N)" button in toolbar
2. Popup shows all operator-hidden params
3. Click parameter name to unhide
4. Click "Clear" to unhide all

### Admin Hidden

Admin-hidden parameters never appear. Set in config file:

```json
{
  "hidden_parameters": {
    "tags": ["MachineRunning", "SystemDiagnostic"]
  }
}
```

---

## Suggestion System

### Suggestion Badge

Red "OPT" badge appears when:
- Backend has calculated a suggestion
- Suggestion differs from current value
- Suggestion is within allowed range

### Applying Suggestions

1. Click parameter card with OPT badge
2. Review current vs suggested value
3. Click "Apply" to write to OPC UA
4. Badge clears after successful write

### Suggestion Sources

Suggestions come from `/optimization/status` endpoint:
- `suggested_params`: Map of tag → value
- Updated after each optimization episode

### Cooldown

After applying a suggestion, 2-minute cooldown prevents:
- Rapid successive changes
- System instability
- Conflicting suggestions

---

## Multi-Widget Setup

### Multiple Machines

For multi-equipment systems:

```html
<!-- Machine 1 Widget -->
<div class="optimization-widget" 
     data-options='{"equipment": "Machine1", "widgetId": "opt-m1"}'>
</div>

<!-- Machine 2 Widget -->
<div class="optimization-widget" 
     data-options='{"equipment": "Machine2", "widgetId": "opt-m2"}'>
</div>
```

### Required Options

| Option | Description |
|--------|-------------|
| `equipment` | OPC UA equipment folder name |
| `widgetId` | Unique ID for localStorage (optional) |

### localStorage Keys

Each widget uses unique keys:
```
opt_hidden_params_{widgetId}
opt_last_refresh_{widgetId}
```

### Backend Endpoints

Widget calls these with equipment parameter:
```
/optimization/status?equipment=Machine1
/optimization/config?equipment=Machine1
```

---

## Styling & Customization

### CSS Variables

Override in custom stylesheet:

```css
:root {
  --opt-card-bg: #ffffff;
  --opt-card-border: #e0e0e0;
  --opt-badge-color: #e53935;
  --opt-online-color: #4caf50;
  --opt-offline-color: #9e9e9e;
}
```

### Card Sizing

Default card size in `optimization_settings.html`:

```css
.optimization-card {
  min-width: 280px;
  max-width: 350px;
  min-height: 120px;
}
```

### Responsive Layout

Cards use flexbox with wrap:
- Desktop: 3-4 cards per row
- Tablet: 2 cards per row
- Mobile: 1 card per row

### Touchscreen Mode

For industrial touchscreens:
- Hide button always visible (opacity: 1)
- Larger touch targets
- No hover-dependent interactions

Current setting in `optimization_settings.html`:
```css
.optimization-card .hide-param-btn {
  opacity: 1;  /* Always visible for touch */
}
```

---

## API Integration

### Endpoints Used

| Endpoint | Purpose |
|----------|---------|
| `/optimization/status` | Current values, suggestions, state |
| `/optimization/config` | Hidden params, targets, capabilities |
| `/optimization/suggest/{param}` | Apply single suggestion |

### Status Response

```json
{
  "optimization_enabled": true,
  "current_params": {
    "ChuckSpeedRPM": 95.0,
    "FilmTension": 12.5
  },
  "suggested_params": {
    "ChuckSpeedRPM": 100.0
  },
  "episode_count": 42,
  "best_reward": 0.85
}
```

### Config Response

```json
{
  "hidden_parameters": ["MachineRunning"],
  "optimization_targets": ["throughput", "anomaly_score"],
  "targets": {...},
  "capabilities": {
    "can_discover": true,
    "can_write": true
  }
}
```

---

## Troubleshooting

### Widget Shows "Offline"

1. Check backend is running: `curl http://localhost:8088/health`
2. Verify network connectivity from WebIQ server
3. Check browser console for CORS errors

### No Parameters Appear

1. Check OPC UA connection in backend logs
2. Verify equipment name matches OPC UA folder
3. Ensure discovery is enabled: `OPTIMIZATION_DISCOVER_PARAMS=true`

### Suggestions Not Applying

1. Check browser console for errors
2. Verify OPC UA write permissions
3. Check cooldown hasn't blocked write

### Hidden Button Not Visible

Ensure CSS has:
```css
.hide-param-btn {
  opacity: 1;
  pointer-events: auto;
}
```

### Wrong Equipment Data

1. Verify `data-options` JSON is valid
2. Check equipment name spelling (case-sensitive)
3. Ensure unique widgetId for each widget

### Performance Issues

1. Reduce poll interval in controller
2. Limit visible parameters via hidden list
3. Check backend response times

---

## Controller Reference

### Key Functions in optimization_settings.ls.js

| Function | Purpose |
|----------|---------|
| `init()` | Initialize widget, load config |
| `fetchStatus()` | Get current optimization state |
| `renderParams()` | Build parameter cards |
| `hideParameter()` | Add param to hidden list |
| `unhideParameter()` | Remove from hidden list |
| `applySuggestion()` | Write suggestion to OPC UA |
| `toggleHiddenPopup()` | Show/hide hidden params |

### Events

| Event | Trigger |
|-------|---------|
| `refresh-click` | User clicks refresh button |
| `card-click` | User clicks parameter card |
| `hide-click` | User clicks hide button |
| `apply-click` | User confirms suggestion |

### LocalStorage

| Key | Content |
|-----|---------|
| `opt_hidden_params_{id}` | JSON array of hidden tag names |
| `opt_expanded_{id}` | Widget expansion state |
