# All-Parameters Test System

## Overview
A comprehensive test system that cycles through all 7 optimization parameters automatically, allowing you to test all widgets simultaneously.

## Files Created

### Backend
- **server.py** - Updated with `/optimization/test/all` endpoint

### Frontend
- **test_all_widget.html** - Control panel UI
- **test_all.ls.js** - LocalScript controller

## New Endpoint

### POST `/optimization/test/all`

Automatically cycles through all 7 parameters in sequence:
1. ChuckSpeedRPM
2. DualMode
3. LayOn
4. TapeLength
5. WaitOffset
6. OnRollPosition
7. PrepareTape

**Parameters:**
- `target_param` (optional) - Specify a specific parameter to test

**Response:**
```json
{
  "success": true,
  "message": "Test suggestion for ChuckSpeedRPM written to OPC UA",
  "data": {
    "available": true,
    "targetTag": "ChuckSpeedRPM",
    "targetId": 110,
    "suggestedValue": -5,
    "confidence": 0.78,
    "severity": "medium",
    "episodeCount": 999,
    "bestReward": -12.456
  }
}
```

## How It Works

### Auto-Cycle Mode
1. Enable "Auto-Cycle Mode"
2. System sends a test suggestion every 5 seconds
3. Automatically rotates through all 7 parameters
4. Each widget displays suggestions for its parameter
5. Tracks cycle rounds (how many times through all 7)

### Manual Mode
- Click "Send Single Test" to send one suggestion
- Manually cycles to the next parameter each time

## Control Panel Features

**Status Display:**
- Test Mode Status (ACTIVE/INACTIVE)
- Currently Testing Parameter
- Total Suggestions Sent
- Current Cycle Round
- Last Sent Timestamp

**Controls:**
- ✅ Enable Auto-Cycle Mode - Auto-sends every 5 seconds
- 📤 Send Single Test - Manually send one and cycle

**Parameter List:**
Shows all 7 parameters being tested

## Parameter Configuration

Each parameter has realistic test data:

| Parameter | ID | Base Value | Range |
|-----------|----|-----------:|------:|
| ChuckSpeedRPM | 110 | 110 | ±20 |
| DualMode | 120 | 1 | ±1 |
| LayOn | 130 | 50 | ±20 |
| TapeLength | 140 | 1000 | ±200 |
| WaitOffset | 150 | 100 | ±30 |
| OnRollPosition | 160 | 500 | ±100 |
| PrepareTape | 170 | 2 | ±1 |

## Testing Workflow

1. **Deploy** test_all_widget.html to WebIQ
2. **Copy** test_all.ls.js to LocalScripts folder
3. **Open** control panel in WebIQ
4. **Enable** Auto-Cycle Mode
5. **Watch** all 7 widgets update with test data
6. **Verify** each widget only shows its parameter
7. **Disable** when done testing

## Example Sequence

When auto-cycle is enabled:

```
Time 0s:  ChuckSpeedRPM → Widget 1 updates
Time 5s:  DualMode → Widget 2 updates
Time 10s: LayOn → Widget 3 updates
Time 15s: TapeLength → Widget 4 updates
Time 20s: WaitOffset → Widget 5 updates
Time 25s: OnRollPosition → Widget 6 updates
Time 30s: PrepareTape → Widget 7 updates
Time 35s: ChuckSpeedRPM → Cycle 2 begins
```

## Benefits

✅ **Test all widgets** without waiting for real optimizer  
✅ **Realistic data** with proper ranges and severities  
✅ **Auto-cycling** through all parameters  
✅ **Independent control** - doesn't interfere with real optimizer  
✅ **Visual feedback** - see which parameter is being tested  
✅ **Cycle tracking** - know how many complete cycles ran  
✅ **Single toggle** for all parameters  

## Console Output

```
[test_all.ls] Initializing test-all module...
[test_all.ls] Found #test-panel, setting up controls
[test_all.ls] Test mode: ENABLED
[test_all.ls] Test optimization sent: {success: true, message: "...", data: {...}}
```

Backend logs:
```
[TEST] Injected ChuckSpeedRPM test suggestion: +7 (high)
[TEST] Injected DualMode test suggestion: -1 (low)
[TEST] Injected LayOn test suggestion: +12 (medium)
```

## Manual Testing Specific Parameter

To test a specific parameter manually:
```bash
curl -X POST http://localhost:8088/optimization/test/all?target_param=ChuckSpeedRPM
```

## Differences from Previous Test

**Old:** Single parameter (ChuckSpeed only)  
**New:** All 7 parameters with auto-cycling

**Old:** One widget at a time  
**New:** All widgets simultaneously

**Old:** Manual parameter selection  
**New:** Automatic rotation

## Integration with Multi-Widget System

Works perfectly with `opt_multi.ls.js`:
- Each widget filters by its `data-param` attribute
- Test endpoint cycles through all parameters
- Each widget shows only its suggestions
- All widgets can be tested in one session

## Deployment Checklist

- [ ] Backend restarted with new endpoint
- [ ] test_all.ls.js copied to LocalScripts
- [ ] test_all_widget.html added to WebIQ project
- [ ] Control panel accessible in HMI
- [ ] All 7 optimization widgets deployed
- [ ] Each widget has correct `data-param`
- [ ] Tested auto-cycle mode
- [ ] Verified parameter filtering
