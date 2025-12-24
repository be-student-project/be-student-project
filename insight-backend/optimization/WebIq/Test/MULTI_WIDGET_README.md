# Multi-Parameter Optimization Widgets

## Overview
This solution allows you to have **7 separate optimization widgets** in WebIQ, one for each parameter. Each widget automatically filters and displays only suggestions for its specific parameter.

## Files
- **opt_multi.ls.js** - Smart LocalScript that manages multiple widget instances
- **opt_widget_template.html** - HTML template for each parameter widget

## Setup Instructions

### 1. Deploy the LocalScript
Copy `opt_multi.ls.js` to your WebIQ project's LocalScripts folder.

### 2. Create 7 HTML Widgets

For **each parameter**, create a separate HTML file with a unique ID and data-param attribute:

#### ChuckSpeed Widget
```html
<div id="opt-root-ChuckSpeed" class="opt-root" data-param="ChuckSpeed">
    <!-- Copy all content from opt_widget_template.html -->
    <div class="param-title">ChuckSpeed Optimization</div>
    <!-- ... rest of template ... -->
</div>
```

#### DualMode Widget
```html
<div id="opt-root-DualMode" class="opt-root" data-param="DualMode">
    <div class="param-title">DualMode Optimization</div>
    <!-- ... rest of template ... -->
</div>
```

#### LayOn Widget
```html
<div id="opt-root-LayOn" class="opt-root" data-param="LayOn">
    <div class="param-title">LayOn Optimization</div>
    <!-- ... rest of template ... -->
</div>
```

#### TapeLength Widget
```html
<div id="opt-root-TapeLength" class="opt-root" data-param="TapeLength">
    <div class="param-title">TapeLength Optimization</div>
    <!-- ... rest of template ... -->
</div>
```

#### WaitOffset Widget
```html
<div id="opt-root-WaitOffset" class="opt-root" data-param="WaitOffset">
    <div class="param-title">WaitOffset Optimization</div>
    <!-- ... rest of template ... -->
</div>
```

#### OnRollPosition Widget
```html
<div id="opt-root-OnRollPosition" class="opt-root" data-param="OnRollPosition">
    <div class="param-title">OnRollPosition Optimization</div>
    <!-- ... rest of template ... -->
</div>
```

#### PrepareTape Widget
```html
<div id="opt-root-PrepareTape" class="opt-root" data-param="PrepareTape">
    <div class="param-title">PrepareTape Optimization</div>
    <!-- ... rest of template ... -->
</div>
```

### 3. Update LocalScript References

At the bottom of each HTML file, make sure it references the multi-widget script:

```html
<script type="text/html" data-name="LocalScript" style="display:none">
  opt_multi.ls
</script>
```

## How It Works

1. **Single LocalScript**: `opt_multi.ls` manages all widgets simultaneously
2. **Unique IDs**: Each widget has a unique ID like `opt-root-ChuckSpeed`
3. **Data Attribute**: `data-param="ChuckSpeed"` tells the widget which parameter to display
4. **Class Selectors**: All internal elements use classes (`.opt-value`) instead of IDs
5. **Smart Filtering**: Each widget only displays suggestions matching its parameter
6. **Polling**: All widgets poll `/optimization/tags` every 2 seconds
7. **Parameter Matching**: The script normalizes parameter names (e.g., "ChuckSpeedRPM" → "ChuckSpeed")

## Key Features

✅ **7 independent widgets** - Each parameter has its own display  
✅ **Automatic filtering** - Widgets only show relevant suggestions  
✅ **Class-based selectors** - No ID conflicts  
✅ **Shared polling** - Efficient backend requests  
✅ **Individual accept buttons** - Each widget can accept its suggestion  
✅ **Parameter mapping** - Handles backend name variations  

## Console Logs

Each widget logs with its parameter name:
```
[ChuckSpeed] Initializing widget for parameter: ChuckSpeed
[ChuckSpeed] Widget ready
[ChuckSpeed] Displaying suggestion: {...}
[LayOn] No suggestion available
```

## Backend Requirements

The backend must return suggestions via `/optimization/tags` with:
- `available` (boolean)
- `targetTag` (string) - Parameter name like "ChuckSpeedRPM"
- `targetId` (number)
- `suggestedValue` (number)
- `confidence` (number)
- `severity` (string)
- `episodeCount` (number)
- `bestReward` (number)

## Troubleshooting

**Widget not updating?**
- Check console for initialization logs
- Verify `data-param` attribute matches parameter name
- Check that widget ID starts with `opt-root-`

**All widgets showing same data?**
- Ensure each widget has a **unique ID**
- Verify `data-param` is set correctly
- Check console logs for parameter matching

**No suggestions showing?**
- Widget is working correctly - just no suggestions for that parameter yet
- Check backend `/optimization/tags` endpoint
- Verify `targetTag` in response matches widget's parameter

## Layout Recommendation

Place widgets in a grid or tab layout:

```
┌────────────┬────────────┐
│ ChuckSpeed │  DualMode  │
├────────────┼────────────┤
│   LayOn    │ TapeLength │
├────────────┼────────────┤
│ WaitOffset │OnRollPos.. │
├────────────┴────────────┤
│      PrepareTape        │
└─────────────────────────┘
```

Or use tabs to switch between parameters while showing only active suggestions.
