# Optimization Settings Widget - Complete Guide

## 📋 Overview

Modern WebIQ widget system for **dynamic parameter discovery** and **optimization management** with AI-powered suggestions.

### Features

✅ **Dynamic Discovery** - Automatically discovers all optimizable parameters from OPC UA  
✅ **Modern UI** - Clean, gradient-based design with animations  
✅ **Real-time Suggestions** - Shows optimization suggestions with confidence levels  
✅ **Visual Indicators** - Icons and highlighting show what can be optimized  
✅ **Detailed Popup** - Rich suggestion details with accept/reject actions  
✅ **Database Integration** - Tracks accepted suggestions and history  
✅ **AI Chat Ready** - Pre-filled prompts for AI assistance  
✅ **Search & Filter** - Quickly find parameters  
✅ **Auto-refresh** - Stays synchronized with backend  

---

## 🗂️ Files

### 1. `optimization_settings.html`
Main widget displaying all parameters in a grid layout.

**Key Elements:**
- Header with status badge
- Search bar
- Parameter cards with adjustment controls
- Optimization indicators (⚙️ can optimize, ✨ has suggestion)
- Suggestion badges (clickable)

### 2. `optimization_details_popup.html`
Modal popup showing detailed suggestion information.

**Content:**
- Parameter name and value change
- Confidence meter
- Expected impact metrics
- Recommendation reason
- Detailed analysis
- Accept/Reject/Ask AI buttons

### 3. `optimization_settings.ls.js`
LiveScript controller managing all logic and API communication.

**Responsibilities:**
- Fetch parameters via `/optimization/capabilities`
- Load suggestions via `/optimization/suggestions/pending`
- Handle accept/reject via POST endpoints
- Manage popup state
- Search/filter parameters
- Auto-refresh every 10 seconds

---

## 🚀 Usage

### 1. Add to WebIQ Project

Copy files to your WebIQ project:
```
project/
  widgets/
    optimization_settings.html
    optimization_details_popup.html
  scripts/
    optimization_settings.ls.js
```

### 2. Include in Page

```html
<!-- Include the script -->
<script src="scripts/optimization_settings.ls.js"></script>

<!-- Main settings widget -->
<div id="opt-settings-container">
    <!-- Insert optimization_settings.html content -->
</div>

<!-- Popup (can be at body level) -->
<!-- Insert optimization_details_popup.html content -->
```

### 3. Configure API Endpoint

Edit `optimization_settings.ls.js`:

```javascript
constructor() {
    this.apiBase = 'http://your-backend:8080';  // Change this
    this.equipmentId = 'Machine1';               // Your equipment ID
    // ...
}
```

---

## 🔌 API Endpoints Required

The widget relies on these backend endpoints:

### 1. Get Dynamic Capabilities
```http
GET /optimization/capabilities
```

**Response:**
```json
{
  "capabilities": {
    "ChuckSpeedRPM": {
      "current_value": 100.5,
      "min_value": 70,
      "max_value": 150,
      "unit": "RPM",
      "data_type": "float",
      "group": "Speed Control"
    },
    "AxisInfeedNip": { ... }
  }
}
```

### 2. Get Pending Suggestions
```http
GET /optimization/suggestions/pending?equipment_id=Machine1
```

**Response:**
```json
{
  "suggestions": [
    {
      "id": 42,
      "target_parameter": "ChuckSpeedRPM",
      "suggested_value": 105.5,
      "current_value": 100.0,
      "confidence": 0.85,
      "severity": "medium",
      "reason": "Increasing speed will improve throughput...",
      "analysis": "Historical data shows positive correlation...",
      "expected_reward": 8.5,
      "expires_at": "2025-12-27T15:30:00Z"
    }
  ]
}
```

### 3. Accept Suggestion
```http
POST /optimization/suggestions/{id}/accept
Content-Type: application/json

{
  "operator_comment": "Accepted via WebIQ widget"
}
```

### 4. Reject Suggestion
```http
POST /optimization/suggestions/{id}/reject
Content-Type: application/json

{
  "operator_comment": "Rejected via WebIQ widget"
}
```

### 5. Apply Setpoint (Optional)
```http
POST /optimization/setpoint
Content-Type: application/json

{
  "equipment_id": "Machine1",
  "parameter": "ChuckSpeedRPM",
  "value": 105.5
}
```

### 6. Get Optimization Status
```http
GET /optimization/status
```

**Response:**
```json
{
  "running": true,
  "episodes_run": 156,
  "mode": "bayesian"
}
```

---

## 🎨 Visual Features

### Parameter Card States

1. **Normal** - Gray border, no special indicator
2. **Can Optimize** - Orange border, ⚙️ icon (rotating)
3. **Has Suggestion** - Green border, ✨ icon (bouncing), glow effect

### Suggestion Popup

- **Header** - Parameter name, current → suggested value
- **Severity Badge** - Color-coded (green/yellow/red)
- **Confidence Meter** - Visual bar showing AI confidence
- **Expected Impact** - 4 metric cards (throughput, reward, anomaly, scrap)
- **Reason** - Text explanation
- **Analysis** - Detailed bullet points
- **Actions** - Accept (green), Reject (gray), Ask AI (blue)

### Animations

- ⚙️ Rotating icon for optimizable parameters
- ✨ Bouncing icon for suggested parameters
- Glowing border pulse for suggestions
- Smooth transitions on hover
- Slide-up animation for popup

---

## 🔗 Integration Points

### 1. History List View (To Be Created)

**When:** User clicks "📊 History" button

**Action:** Navigate to history widget showing:
- List of all accepted/rejected suggestions
- Episode history from database
- Performance metrics over time
- Filter by date, parameter, status

**Data Source:** 
```http
GET /optimization/episodes/recent?equipment_id=Machine1&limit=50
GET /optimization/statistics?equipment_id=Machine1&days=7
```

### 2. AI Chat Integration

**When:** User clicks "💬 AI Assist" or "💬 Ask AI" in popup

**Action:** Open AI chat widget with pre-filled prompt

**Context Provided:**
```javascript
// General context
buildAIContext() {
    return `I'm looking at ${paramCount} optimization parameters for ${equipmentId}. 
            There are ${suggestionCount} active suggestions. 
            Can you help me understand the optimization recommendations?`;
}

// Suggestion-specific context
buildSuggestionAIContext(suggestion) {
    return `Optimization suggestion for ${paramName}:
            Current: ${currentValue}
            Suggested: ${suggestedValue}
            Confidence: ${confidence}%
            Reason: ${reason}
            
            Should I accept this suggestion? What are the risks and benefits?`;
}
```

**Implementation:**
```javascript
handleAIChatClick() {
    const context = this.buildAIContext();
    // Option 1: Open chat widget
    window.openAIChatWidget({ prompt: context });
    
    // Option 2: Navigate to chat page
    window.location.href = `/chat?prompt=${encodeURIComponent(context)}`;
    
    // Option 3: Trigger WebIQ event
    webiq.trigger('openChat', { message: context });
}
```

---

## 📊 Database Tables Used

The widget reads from these tables (created in earlier work):

### `optimization_suggestions`
- `id` - Primary key
- `equipment_id` - Equipment identifier
- `target_parameter` - Parameter name
- `suggested_value` - Recommended value
- `current_value` - Current value
- `confidence` - AI confidence (0.0-1.0)
- `severity` - low/medium/high/critical
- `reason` - Text explanation
- `analysis` - Detailed analysis
- `status` - pending/accepted/rejected/expired
- `expected_reward` - Estimated reward improvement
- `expires_at` - Expiration timestamp

### `optimization_episodes`
- Episode history for statistics

---

## 🛠️ Customization

### Change Colors

Edit CSS in `optimization_settings.html`:

```css
/* Primary color (blue) */
.opt-btn-primary {
    background: linear-gradient(135deg, #3b82f6 0%, #2563eb 100%);
}

/* Success color (green) */
.opt-btn-success {
    background: linear-gradient(135deg, #10b981 0%, #059669 100%);
}

/* Optimization indicator (orange) */
.opt-param-card.can-optimize {
    border-color: #f59e0b;
}
```

### Change Refresh Interval

Edit `optimization_settings.ls.js`:

```javascript
startAutoRefresh() {
    // Change 10000 (10 seconds) to your desired interval
    this.refreshInterval = setInterval(() => {
        this.loadSuggestions();
        this.loadOptimizationStatus();
    }, 10000);
}
```

### Add Custom Metrics

Edit popup metrics in `optimization_details_popup.html`:

```html
<div class="opt-metric-card">
    <p class="opt-metric-label">Your Metric</p>
    <p class="opt-metric-value positive" id="opt-metric-custom">+12%</p>
</div>
```

Then populate in `optimization_settings.ls.js`:

```javascript
showSuggestionDetails(paramName) {
    // ... existing code ...
    
    document.getElementById('opt-metric-custom').textContent = 
        `+${customValue.toFixed(1)}%`;
}
```

---

## 🐛 Troubleshooting

### Parameters Not Loading

1. **Check API endpoint:**
   ```javascript
   console.log(this.apiBase); // Should point to your backend
   ```

2. **Check CORS:**
   ```python
   # In FastAPI backend
   app.add_middleware(
       CORSMiddleware,
       allow_origins=["*"],
       allow_methods=["*"],
       allow_headers=["*"],
   )
   ```

3. **Check response format:**
   ```javascript
   // Open browser console, look for:
   [OptSettings] Capabilities: { capabilities: {...} }
   ```

### Suggestions Not Showing

1. **Verify suggestions exist:**
   ```bash
   curl http://localhost:8080/optimization/suggestions/pending?equipment_id=Machine1
   ```

2. **Check suggestion status:**
   ```sql
   SELECT * FROM optimization_suggestions 
   WHERE status='pending' AND expires_at > NOW();
   ```

3. **Verify parameter names match:**
   ```javascript
   // Suggestions use target_parameter name
   // Must match parameter names from capabilities
   ```

### Popup Not Opening

1. **Check popup element exists:**
   ```javascript
   console.log(this.popup); // Should not be null
   ```

2. **Verify suggestion data:**
   ```javascript
   console.log(this.suggestions); // Should contain suggestions
   ```

3. **Check z-index:**
   ```css
   .opt-details-popup-overlay {
       z-index: 9999; /* Should be high enough */
   }
   ```

---

## 📈 Next Steps

### 1. Create History List Widget

File: `optimization_history_list.html`

**Features:**
- Table of all optimization episodes
- Filter by date range
- Sort by reward, throughput, etc.
- Click row to see details
- Export to CSV

**API:**
```javascript
GET /optimization/episodes/recent?limit=100&equipment_id=Machine1
GET /optimization/statistics?days=30
```

### 2. Implement AI Chat Integration

File: `optimization_ai_chat.html`

**Features:**
- Chat interface with message history
- Pre-filled prompts from optimization context
- Suggestions highlighted in chat
- Quick actions (accept/reject from chat)
- Export conversation

**Integration:**
```javascript
// From settings widget
window.openOptimizationChat({
    suggestion: currentSuggestion,
    parameters: parameters,
    context: buildAIContext()
});
```

### 3. Add Notification System

**Features:**
- Toast notifications for new suggestions
- Desktop notifications (with permission)
- Suggestion counter badge
- Sound alerts (optional)

**Implementation:**
```javascript
class NotificationService {
    notify(title, message, type) {
        // Show toast
        this.showToast(title, message, type);
        
        // Desktop notification
        if (Notification.permission === 'granted') {
            new Notification(title, { body: message });
        }
    }
}
```

### 4. Create Mobile-Responsive Version

**Considerations:**
- Stack parameter cards vertically
- Full-screen popup on mobile
- Touch-friendly button sizes
- Swipe gestures for actions

---

## 📝 License

Part of the Beijer Electronics Student Project.

---

## 👥 Contributors

- WebIQ Widget Development
- Backend API Integration
- Database Schema Design
- AI Optimization System

---

## 🔄 Version History

- **v1.0** (2025-12-27) - Initial release
  - Dynamic parameter discovery
  - Suggestion management
  - Detailed popup view
  - Accept/reject actions
  - AI chat placeholders

---

## 📞 Support

For issues or questions:
1. Check console logs (`[OptSettings]` prefix)
2. Verify API endpoints are accessible
3. Check database tables have data
4. Review network tab in browser DevTools
