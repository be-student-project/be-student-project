# WebIQ Widget Guide

Complete guide for the optimization widget, AI-Chat widget and Anomalies widget in WebIQ.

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
- [AI Chat Widget](#ai-chat-widget)
- [Anomaly List Widget](#anomaly-list-widget)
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

## AI Chat Widget

### Overview

The AI Chat widget provides an interactive AI assistant interface for operators to:
- Ask questions about machine operation
- Get help with anomalies and issues
- Receive context-aware guidance
- Access system insights and recommendations

### Files

| File | Purpose |
|------|---------|
| `ai-widget.html` | Chat interface layout and styling |
| `ai_chat_widget.ls.js` | Chat controller and API communication |

---

### Widget Layout

```
┌─────────────────────────────────┐
│ Prompt                          │
│ ┌─────────────────────────────┐ │
│ │ Enter your question...      │ │
│ │                             │ │
│ └─────────────────────────────┘ │
│ [Ask]            [Clear]        │
│ Status: idle                    │
├─────────────────────────────────┤
│ Assistant                       │
│ ┌─────────────────────────────┐ │
│ │ Response will appear here   │ │
│ │                             │ │
│ └─────────────────────────────┘ │
└─────────────────────────────────┐
```

### Adding to WebIQ

1. Insert Custom Widget → Select ai-widget
2. Widget connects to AI service automatically
3. No additional configuration required

---

### Using the Chat

#### Asking Questions

1. Type question in the **Prompt** textarea
2. Click **Ask** button
3. Watch status indicator for progress
4. Response streams into **Assistant** area

#### Example Questions

- "What is causing the current anomaly?"
- "How can I improve machine throughput?"
- "Explain the last suggestion"
- "What parameters affect quality?"

#### Clear Button

Clears the prompt textarea for new input. Does not clear the assistant response.

---

### Status Indicators

| Status | Meaning |
|--------|---------|
| **idle** | Ready for new question |
| **waiting for response** | Request sent, awaiting AI |
| **receiving response** | Streaming answer from AI |
| **busy** | Server processing queue |
| **error** | Failed to get response |
| **timeout** | No response received (2 min) |

Status indicator shows color-coded background:
- Gray: idle
- Yellow/pulsing: waiting/busy
- Green: working/receiving
- Red: error/timeout

### Queue Position

When backend is busy, status shows:
```
busy (Queue position: 2)
```

Indicates how many requests ahead in queue.

---

### Virtual Items

Chat widget uses WebIQ virtual items for data binding:

| Virtual Item | Purpose |
|--------------|---------|
| `virtual:AI_Query` | Current prompt text |
| `virtual:AI_Response` | Assistant's answer |
| `virtual:AI_Status` | Connection/processing status |
| `virtual:AI_Queue` | Queue position (if busy) |
| `virtual:AI_ContextTitle` | Anomaly context title |
| `virtual:AI_ContextBody` | Full anomaly context |
| `virtual:AI_SelectedAnomaly` | Selected anomaly ID |

### Integration with Anomalies

When "Open in chat" is clicked from anomaly widget:
1. `AI_Query` is pre-filled with anomaly context
2. `AI_ContextBody` contains full anomaly details
3. Operator can immediately ask questions

---

### Configuration

#### Backend URL

Set in `ai_chat_widget.ls.js`:

```javascript
const BASE_URL = "http://127.0.0.1:8090";
```

Update to match your AI service endpoint.

#### Item Names

Customize virtual item names if needed:

```javascript
const PROMPT_ITEM = "virtual:AI_Query";
const ANSWER_ITEM = "virtual:AI_Response";
const STATUS_ITEM = "virtual:AI_Status";
```

#### Timeout

Default response timeout: 120 seconds (2 minutes)

Adjust in `ai_chat_widget.ls.js`:
```javascript
setTimeout(function () {
  // timeout logic
}, 120000); // milliseconds
```

---

### User Actions

Widget calls WebIQ user actions for AI requests:

| Action | Purpose |
|--------|---------|
| `ai-ask-stream` | Streaming chat request |
| `ai-ask-once` | Single-shot request (fallback) |

Ensure these user actions are registered in WebIQ.

---

### Styling

#### CSS Classes

| Class | Element |
|-------|---------|
| `.ai-panel` | Main container |
| `.ai-card` | Prompt/answer sections |
| `.ai-prompt` | Question textarea |
| `.ai-answer` | Response textarea |
| `.ai-status` | Status indicator |
| `.ai-btn` | Action buttons |

#### Status Colors

```css
.ai-status.status-idle { color: #6b7280; }
.ai-status.status-busy { color: #f59e0b; }
.ai-status.status-working { color: #22c55e; }
.ai-status.status-error { color: #ef4444; }
```

#### Customization

Override styles in custom stylesheet:

```css
.ai-panel {
  background: #161b24;
  color: #f9fafb;
}

.ai-btn {
  background: #00e0c6;
  color: #042326;
}
```

---

## Anomaly List Widget

### Overview

The Anomaly List widget displays detected anomalies with:
- Real-time anomaly monitoring
- Severity classification and filtering
- Detailed anomaly information
- AI advisor actions and recommendations
- Direct integration with AI chat

### Files

| File | Purpose |
|------|---------|
| `anomalies_widget.html` | Anomaly list layout and styling |
| `anomalies_ls.js` | Controller, backend integration, filtering |

---

### Widget Layout

```
┌─────────────────────────────────────────────────┐
│ Anomaly List    [Acknowledge] [Acknowledge all] │
│ [✓] Errors [✓] Warnings [✓] Notifications       │
│ Filter: ____________________                    │
├─────────────────┬───────────────────────────────┤
│ List            │ Detail                        │
│ ┌─────────────┐ │ No anomaly selected          │
│ │ LEV. ID     │ │                              │
│ │ 🔴 3 12:30  │ │                              │
│ │ Machine1    │ │                              │
│ └─────────────┘ │                              │
│ 2 entries       │ [Acknowledge] [Open in chat] │
└─────────────────┴───────────────────────────────┘
```

---

### Anomaly Table Columns

| Column | Description |
|--------|-------------|
| **LEV.** | Severity level (0-3) with color pill |
| **ID** | Unique anomaly identifier |
| **Started** | Timestamp when detected |
| **Equipment** | Affected equipment/machine |
| **Type** | Anomaly classification |
| **Tag** | Affected OPC UA tag |
| **Score** | Anomaly score (0-1) |
| **Ack.** | Acknowledgment status (Yes/No) |

---

### Severity Levels

| Level | Label | Color | Meaning |
|-------|-------|-------|---------|
| 0 | Info | Gray | Informational, no action needed |
| 1 | Info | Green | Normal operation info |
| 2 | Warning | Yellow | Attention required |
| 3 | Error | Red | Critical issue, immediate action |

### Severity Pill Display

```
┌────────────┐
│ Warning    │  ← Yellow background
└────────────┘

┌────────────┐
│ Error      │  ← Red background
└────────────┘
```

---

### Filtering Anomalies

#### Severity Chips

Toggle anomaly types:
- **Errors** (severity 3): Critical issues
- **Warnings** (severity 2): Caution items
- **Notifications** (severity 0-1): Info messages

Click chip to enable/disable that severity level.

#### Text Filter

Search by:
- Equipment name
- Anomaly type
- Affected tag
- Description text

Type in filter box, results update immediately.

---

### Viewing Anomaly Details

1. Click any row in the anomaly table
2. Right panel shows full details:
   - Title and severity badge
   - Equipment, started time, status
   - Full description
   - AI advisor actions (if available)
3. Selected row highlights with cyan accent

### Detail Panel Sections

| Section | Content |
|---------|---------|
| **Header** | Title, severity badge |
| **Meta** | Equipment, started time, status |
| **Description** | Full anomaly explanation |
| **Advisor Actions** | Recommended steps from AI |

---

### Acknowledging Anomalies

#### Single Acknowledgment

1. Select anomaly from list
2. Click **Acknowledge** in detail panel
3. Anomaly marked as acknowledged
4. Refreshes from backend

#### Acknowledge All

1. Click **Acknowledge all** in header
2. All visible anomalies marked
3. Confirmation in console/logs

### Acknowledgment Effects

- Sets `is_acknowledged: true` on anomaly
- Status changes to "Ack." in detail
- Anomaly may be filtered out (depending on backend config)
- Backend API: `POST /anomalies/{id}/ack`

---

### AI Chat Integration

#### Open in Chat

1. Select anomaly from list
2. Click **Open in chat** button
3. AI chat widget receives:
   - Full anomaly context
   - Feature contributions
   - Advisor actions
   - Pre-filled prompt

#### Context Provided

```
Anomaly context
----------------
ID: 42
Equipment: Machine1
Type: HighAnomalyScore
Tag: ChuckSpeedRPM
Score: 0.875
Severity: 3
Started: 2026-01-09 14:23:15

Description:
Detected unusual pattern in chuck speed...

Feature contributions:
ChuckSpeedRPM: 0.456
FilmTension: 0.234
...

Advisor actions:
1. Check chuck speed sensor calibration
2. Inspect mechanical components
3. Review recent parameter changes

Help me resolve this
```

Operator can then ask specific questions about the anomaly.

---

### Backend Integration

#### Polling

Widget polls backend every 5 seconds:

```javascript
const POLL_INTERVAL_MS = 5000;
```

Adjust in `anomalies_ls.js` if needed.

#### Backend URL

```javascript
const INSIGHT_BASE_URL = "http://localhost:8088";
```

Update to match your backend server.

#### Endpoints Used

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/anomalies?status=unacknowledged&limit=100` | GET | Fetch active anomalies |
| `/anomalies/{id}/ack` | POST | Acknowledge single anomaly |

---

### Configuration

#### Visible Anomalies

Default query parameters:
- `status=unacknowledged`: Only show unacknowledged
- `limit=100`: Maximum 100 anomalies

Modify in `anomalies_ls.js`:

```javascript
const url = INSIGHT_BASE_URL + 
  "/anomalies?status=unacknowledged&limit=100";
```

#### Auto-refresh

Automatic refresh every 5 seconds. To change:

```javascript
const POLL_INTERVAL_MS = 10000; // 10 seconds
```

Or disable auto-refresh, use manual refresh button only.

---

### Virtual Items Integration

Widget writes to virtual items for external access:

| Virtual Item | Purpose |
|--------------|---------|
| `AI_ContextTitle` | Selected anomaly title |
| `AI_ContextBody` | Full context for chat |
| `AI_SelectedAnomaly` | Selected anomaly ID |
| `AI_Query` | Pre-filled chat prompt |

Also writes to variable store:

| Variable | Purpose |
|----------|---------|
| `SelectedAnomalyAction` | Last action taken (e.g., "ack:42") |

---

### Styling & Customization

#### CSS Variables

```css
:root {
  --anomaly-bg: #161b24;
  --anomaly-card-bg: #0f172a;
  --anomaly-border: #1f2937;
  --anomaly-text: #f9fafb;
  --anomaly-accent: #00e0c6;
}
```

#### Severity Colors

```css
.ai-sev-0 { background: #111827; color: #9ca3af; }
.ai-sev-1 { background: #22c55e1f; color: #22c55e; }
.ai-sev-2 { background: #eab3081f; color: #eab308; }
.ai-sev-3 { background: #ef44441f; color: #ef4444; }
```

#### Responsive Layout

At narrow widths (<900px), layout switches to vertical:

```css
@media (max-width: 900px) {
  .ai-anomaly-layout {
    flex-direction: column;
  }
}
```

List appears above detail panel on mobile/small screens.

---

### Button Actions

#### Toolbar Buttons

| Button | Data Attribute | Action |
|--------|----------------|--------|
| Acknowledge | `data-ai-action="ack-selected"` | Ack selected anomaly |
| Acknowledge all | `data-ai-action="ack-all"` | Ack all visible anomalies |
| Refresh | `data-ai-action="refresh"` | Manual refresh from backend |

#### Detail Panel Buttons

| Button | Data Attribute | Action |
|--------|----------------|--------|
| Acknowledge | `data-ai-action="ack-selected-detail"` | Ack from detail view |
| Open in chat | `data-ai-action="open-chat-context"` | Send to AI chat |

All buttons call `handleButtonClick()` event handler.

---

### Data Mapping

#### Severity Mapping

Widget checks multiple fields for severity:

```javascript
function mapSeverity(item) {
  if (typeof item.severity_advisor_code === "number") 
    return item.severity_advisor_code;
  if (typeof item.severity_model === "number")
    return item.severity_model;
  if (typeof item.severity === "number")
    return item.severity;
  return 0;
}
```

#### Acknowledgment Status

Checks multiple field names for compatibility:

```javascript
function mapAck(item) {
  if (typeof item.is_acknowledged !== "undefined")
    return !!item.is_acknowledged;
  if (typeof item.acknowledged !== "undefined")
    return !!item.acknowledged;
  return false;
}
```

---

### Feature Contributions

Detail panel includes feature contribution data for AI analysis:

```javascript
if (item.context_snapshot && 
    item.context_snapshot.per_feature) {
  // Sort by absolute contribution value
  const sortedFeatures = Object.keys(perFeature)
    .map(key => ({ name: key, value: perFeature[key] }))
    .sort((a, b) => 
      Math.abs(b.value) - Math.abs(a.value)
    );
}
```

Helps AI chat provide better context-aware recommendations.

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
---

### AI Chat Issues

#### No Response from AI

1. Check AI service is running on configured port
2. Verify `BASE_URL` in `ai_chat_widget.ls.js`
3. Check browser console for network errors
4. Ensure user actions `ai-ask-stream` is registered

#### Status Stuck on "waiting for response"

1. Check 2-minute timeout hasn't been reached
2. Verify backend AI service is processing
3. Look for queue position indicator
4. Try refreshing the page

#### Response Not Streaming

1. Ensure `ai-ask-stream` action is available
2. Check virtual items are properly bound
3. Verify WebIQ ItemManager access
4. Check browser console for JavaScript errors

#### Widget Not Found Error

Widget shows: "AI widget not found: ensure HTML root has id='ai-panel'"

**Fix:**
1. Verify `ai-widget.html` has `<div id="ai-panel">`
2. Check widget loaded correctly in iX Developer
3. Ensure no duplicate IDs in page

#### Virtual Items Not Updating

1. Check ItemManager is available: `shmi.requires("visuals.session.ItemManager")`
2. Verify virtual items exist in WebIQ configuration
3. Check browser console for write errors
4. Ensure item names match exactly (case-sensitive)

---

### Anomaly Widget Issues

#### No Anomalies Appear

1. Check backend URL: `http://localhost:8088/anomalies`
2. Verify anomalies exist in database
3. Check query parameters (status, limit)
4. Review browser console for fetch errors

#### Poll Not Working

1. Verify `POLL_INTERVAL_MS` is set correctly
2. Check `pollTimer` is not null
3. Ensure `self.onDisable` hasn't cleared timer
4. Check browser console for repeated errors

#### Cannot Acknowledge Anomalies

1. Verify backend endpoint: `POST /anomalies/{id}/ack`
2. Check CORS headers if cross-origin
3. Ensure backend accepts JSON body
4. Review network tab for response codes

#### Filter Not Working

1. Check text input has correct ID: `ai-anomaly-filter-text`
2. Verify chip checkboxes have `data-ai-filter` attribute
3. Ensure `filterItems()` is called on input
4. Check browser console for errors

#### Detail Panel Empty

1. Verify row click handler is attached
2. Check `selectedId` is set correctly
3. Ensure `renderDetail()` receives valid item
4. Look for missing detail element IDs

#### Open in Chat Not Working

1. Verify AI chat widget is on same page/view
2. Check virtual items are being written
3. Ensure `writeVirtual()` function works
4. Verify AI chat widget reads context items

#### Table Layout Broken

1. Check CSS classes are properly defined
2. Verify responsive media queries are active
3. Ensure no conflicting styles from parent
4. Check browser zoom level

---

### Integration Issues

#### Chat Not Receiving Anomaly Context

1. Verify both widgets use same virtual item names
2. Check `AI_ContextBody` is written correctly
3. Ensure chat widget polls for item changes
4. Review timing of writes vs reads

#### Multiple Widgets Conflict

1. Ensure unique widget IDs if multiple instances
2. Check localStorage keys don't overlap
3. Verify backend queries use correct equipment parameter
4. Ensure each widget has separate polling timer

#### Performance Degradation

1. Reduce anomaly polling frequency (increase `POLL_INTERVAL_MS`)
2. Limit anomaly query results (reduce `limit` parameter)
3. Disable auto-refresh, use manual refresh only
4. Check for memory leaks in browser console

---