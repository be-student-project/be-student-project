# iX Developer Anomaly Viewer Setup Guide

This guide explains how to create an Anomaly List screen in iX Developer 3.2 using the built-in Alarm Server and Alarm Viewer components, integrated with the OPC UA simulator's Anomalies group.

## Overview

The simulator now exposes a dedicated `Anomalies` group under each `MachineN` object with the following tags:

- **Active** (Boolean) - Indicates if an anomaly is currently active
- **Type** (String) - Anomaly type (lane_drift, registration_issue, sensor_stuck, ion_fault, winder_slip)
- **AffectedTag** (String) - Which tag is affected by the anomaly
- **Severity** (Int16) - Severity level (0=none, 1=low, 2=medium, 3=high)
- **Description** (String) - Human-readable description
- **ErrorCode** (Int16) - Error code matching MasterProdPhaseError (101, 102, 103, 201, 301)

## Step 1: Configure OPC UA Tags in iX Developer

1. Open your iX Developer project
2. Go to **Project Explorer** > **Controllers** > **[Your OPC UA Controller]** > **Tags**
3. Browse the OPC UA server and add tags from `Objects/Machine1/Anomalies/`:
   - `Machine1.Anomalies.Active` → Tag name: `Anomaly_Active` (BOOL)
   - `Machine1.Anomalies.Type` → Tag name: `Anomaly_Type` (STRING)
   - `Machine1.Anomalies.AffectedTag` → Tag name: `Anomaly_AffectedTag` (STRING)
   - `Machine1.Anomalies.Severity` → Tag name: `Anomaly_Severity` (INT16)
   - `Machine1.Anomalies.Description` → Tag name: `Anomaly_Description` (STRING)
   - `Machine1.Anomalies.ErrorCode` → Tag name: `Anomaly_ErrorCode` (INT16)

**Note:** Use the controller address format: `*NS2:String:Machine1.Anomalies.<TagName>` (replace NS2 with your namespace index)

## Step 2: Add Alarm Server Function

1. Go to **Insert** > **Functions** > **Alarm Server**
2. This creates an Alarm Server in the **Functions** section of Project Explorer

## Step 3: Configure Alarm Groups (Optional but Recommended)

1. Open **Project Explorer** > **Functions** > **Alarm Server** > **Alarm Groups**
2. Create three alarm groups for different severity levels:

| Group Name | Text | Active Color | Inactive Color | Acknowledged Color |
|------------|------|--------------|----------------|-------------------|
| HighSeverity | High Priority | Red | Light Red | Yellow |
| MediumSeverity | Medium Priority | Orange | Light Orange | Yellow |
| LowSeverity | Low Priority | Yellow | Light Yellow | Green |

## Step 4: Create Alarm Items

1. Open **Project Explorer** > **Functions** > **Alarm Server** > **Alarm Items**
2. Click **Add** to create alarm items for each anomaly type:

### Lane Drift Alarm
- **Name:** `LaneDriftAnomaly`
- **Text:** `"Lane Drift Detected"` (static text recommended - see Step 4a)
- **Tag:** `Anomaly_Active`
- **Trigger Value:** `1` (iX converts boolean True to 1)
- **Condition:** `RisingEdge` (triggers when tag changes from 0→1)
- **Additional Condition (optional):** Expression: `Globals.Tags.Anomaly_ErrorCode.Value == 101`
- **Alarm Group:** `MediumSeverity`

### Registration Issue Alarm
- **Name:** `RegistrationIssueAnomaly`
- **Text:** `"Registration Issue"`
- **Tag:** `Anomaly_Active`
- **Trigger Value:** `1`
- **Condition:** `RisingEdge`
- **Additional Condition:** Expression: `Globals.Tags.Anomaly_ErrorCode.Value == 102`
- **Alarm Group:** `MediumSeverity`

### Sensor Stuck Alarm
- **Name:** `SensorStuckAnomaly`
- **Text:** `"Sensor Stuck"`
- **Tag:** `Anomaly_Active`
- **Trigger Value:** `1`
- **Condition:** `RisingEdge`
- **Additional Condition:** Expression: `Globals.Tags.Anomaly_ErrorCode.Value == 103`
- **Alarm Group:** `HighSeverity`

### Ionization Fault Alarm
- **Name:** `IonFaultAnomaly`
- **Text:** `"Ionization Fault"`
- **Tag:** `Anomaly_Active`
- **Trigger Value:** `1`
- **Condition:** `RisingEdge`
- **Additional Condition:** Expression: `Globals.Tags.Anomaly_ErrorCode.Value == 201`
- **Alarm Group:** `HighSeverity`

### Winder Slip Alarm
- **Name:** `WinderSlipAnomaly`
- **Text:** `"Winder Slip"`
- **Tag:** `Anomaly_Active`
- **Trigger Value:** `1`
- **Condition:** `RisingEdge`
- **Additional Condition:** Expression: `Globals.Tags.Anomaly_ErrorCode.Value == 301`
- **Alarm Group:** `HighSeverity`

## Step 4a: Alarm Text Configuration - Dynamic Text vs Static Text

**Option 1: Static Text (Simpler, Recommended for Step 4)**
Just enter plain text directly in the **Text** field:
```
"Lane Drift Detected"
"Registration Issue"
"Sensor Stuck"
"Ionization Fault"
"Winder Slip"
```

This is the simplest approach and works great. The full anomaly description will still be visible in the Alarm Viewer properties/details panel.

**Option 2: Dynamic Text Items (Embed Description in Alarm Text)**
If you want the description embedded in the alarm text displayed in the list:
1. In the Alarm Item editor, click the **Text** field
2. Type the static part: `"Lane Drift: "`
3. Click the **Insert Dynamic Text Item** button
4. In the popup, select tag `Anomaly_Description` from the dropdown (screenshot shows this)
5. The field will show: `"Lane Drift: " + Globals.Tags.Anomaly_Description.Value`

**My Recommendation:** 
- **Start with Option 1 (static text)** - it's simpler and keeps the alarm list clean
- The Alarm Viewer will still display all details when you click/view an alarm
- You can always switch to Option 2 later if you want richer alarm text

The image you showed demonstrates the dynamic text feature working correctly with the `Anomaly_Description` tag!

## Step 5: Create Anomaly Viewer Screen

1. Create a new screen: **Insert** > **Screen** or use **Home** > **Add Screen**
2. Name it: `AnomalyViewer`

## Step 6: Add Alarm Viewer Object

1. Open the `AnomalyViewer` screen
2. Go to **Home** > **Objects** > **Alarm Viewer Object**
3. Drag and drop the Alarm Viewer onto the screen
4. Resize it to fill most of the screen area

## Step 7: Configure Alarm Viewer Settings

Select the Alarm Viewer object and configure in the **General** ribbon tab:

### Buttons (enable the ones you need):
- ✓ **Acknowledge Selected** - Acknowledge individual alarms
- ✓ **Acknowledge All** - Acknowledge all current alarms
- ✓ **Clear** - Remove inactive acknowledged alarms
- ✓ **Filter** - Filter alarms by group or status
- ✓ **Info** - Show detailed alarm information

### Display Settings:
1. Click **Configure Columns** to customize displayed columns:
   - ✓ **Active Time** - When anomaly started
   - ✓ **Alarm Text** - Description from alarm item
   - ✓ **Alarm Group** - Severity group
   - ✓ **State** - Current alarm state
   - (Optional) Add **Count** if you want to track repeated anomalies

2. Set **Max Number of Rows**: 50 (or adjust based on panel size)

3. Enable **Show Column Headers**: True

4. Enable **Show Summary**: True (displays counts at bottom)

### Filter Settings:
- Configure which alarm states to display (Active, Inactive, Acknowledged, Normal)

## Step 8: Add Custom Information Display

To show additional anomaly details, add Text Objects linked to the anomaly tags:

1. Add a **Text Object** for affected tag:
   - Text: `"Affected Tag:"`
   - Position above or beside the Alarm Viewer
   
2. Add an **Analog Numeric Object**:
   - Bind to tag: `Anomaly_AffectedTag`
   - Display format: String
   - Position next to the "Affected Tag:" label

3. Add a **Text Object** for anomaly type:
   - Text: `"Anomaly Type:"`
   
4. Add an **Analog Numeric Object**:
   - Bind to tag: `Anomaly_Type`
   - Display format: String

5. Add a severity indicator using a **Linear Meter** or **Circular Meter**:
   - Bind to tag: `Anomaly_Severity`
   - Scale: 0-3
   - Color zones: 0-1 (Green), 1-2 (Yellow), 2-3 (Orange), 3+ (Red)

## Step 9: Optional - Add Navigation Button

On your main screen, add a button to navigate to the anomaly viewer:

1. Add a **Button Object**
2. Set text: "View Anomalies"
3. Add action: **Open Screen** → Select `AnomalyViewer`
4. (Optional) Set visibility condition: `Globals.Tags.Anomaly_Active.Value == True` to only show when anomalies are present

## Step 10: Test the Implementation

1. **Build and Run** the project in simulator mode or transfer to HMI panel
2. Ensure the OPC UA simulator is running
3. Wait for anomalies to occur (they trigger stochastically during RUNNING state)
4. Verify that:
   - Alarms appear in the Alarm Viewer when anomalies start
   - Alarm text shows the correct description
   - Severity colors match the alarm group
   - Acknowledge and Clear buttons work
   - Additional detail fields update correctly

## Advanced Configuration

### Add Alarm Actions

You can configure actions when alarms trigger:

1. In **Alarm Server** > **Alarm Items**, select an alarm
2. In the **Action** column, click **...**
3. Add actions like:
   - **Play Sound** - Audio alert
   - **Open Screen** - Automatically show anomaly viewer
   - **Send Email** - Notify operators (requires Alarm Distributor setup)

### Create Severity-Based Filtering

Add filter buttons on your screen:

1. Add Button: "Show High Priority Only"
   - Action: **Alarm Viewer** > **Filter Alarms**
   - Configure to show only `HighSeverity` group

2. Add Button: "Show All"
   - Action: **Alarm Viewer** > **Filter Alarms**
   - Configure to show all groups

### Historical Alarm View

The Alarm Viewer automatically maintains alarm history. To view historical data:

1. The built-in alarm database stores all alarm events
2. Use **Filter Settings** to show inactive/acknowledged alarms
3. For long-term storage, enable **Alarm Server** database export

## Tag Mapping Reference

For multiple machines, repeat the tag configuration for each machine:

```
Machine1.Anomalies.Active     → Anomaly_Active_M1
Machine1.Anomalies.Type       → Anomaly_Type_M1
Machine2.Anomalies.Active     → Anomaly_Active_M2
Machine2.Anomalies.Type       → Anomaly_Type_M2
...
```

Then create separate alarm items for each machine, or use a single viewer with filters.

## Troubleshooting

**Alarms not appearing:**
- Verify OPC UA tags are correctly browsed and connected
- Check that Alarm Server function is added to the project
- Ensure alarm conditions match (e.g., ErrorCode expressions are correct)
- Confirm simulator is running and anomalies are generating

**Alarm text is empty:**
- Verify the expression syntax in alarm text field
- Check that `Anomaly_Description` tag is updating in the simulator
- Test with static text first, then add expressions

**Colors not showing:**
- Verify Alarm Groups are configured with colors
- Check that alarms are assigned to the correct group
- Enable "Vista Style" in Alarm Viewer properties if needed

**Cannot acknowledge alarms:**
- Ensure acknowledge buttons are enabled in Alarm Viewer settings
- Check that alarms are in "Active" or "Inactive" state (not already acknowledged)

## Summary

You now have a fully functional anomaly monitoring system that:
- Displays real-time anomalies from the OPC UA simulator
- Shows severity-based color coding
- Allows operator acknowledgment and filtering
- Provides detailed anomaly information
- Integrates seamlessly with existing alarm infrastructure

This approach leverages iX Developer's native alarm system, eliminating the need for custom parsing or complex scripting while providing a professional, production-ready interface.
