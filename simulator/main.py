"""
Core simulation logic for the production machine OPC UA demo.

This module defines:

- ProductionState: an enum describing high-level machine states.
- MachineSimulator: a class that creates OPC UA nodes for a single machine
  and updates them using a physically and logically coherent model.
- SimulationController: a class that runs the simulation loop in a background
  thread for one or more machines, optionally logging to CSV.
"""

import math
import random
import threading
import time
from enum import Enum
from typing import List, Optional

from opcua import ua


class ProductionState(Enum):
    """
    High-level production state for a simulated machine.

    Members
    -------
    STOPPED :
        Machine is idle and not moving.
    STARTING :
        Machine is accelerating to running speed.
    RUNNING :
        Machine is at operational speed and producing.
    STOPPING :
        Machine is decelerating towards a stop.
    ERROR :
        Machine has detected a fault condition and is in error state.
    """

    STOPPED = 0
    STARTING = 1
    RUNNING = 2
    STOPPING = 3
    ERROR = 4


class MachineSimulator:
    """
    Simulates one converting/winding machine with an OPC UA tag set.

    The machine node contains sub-objects for:

    - Production: run/stop flags, phase error, bag counts, modes, speed offsets.
    - Axes: infeed nips, separation nip, winding belts and master axis reference.
    - Winding: roll position and speeds, chuck speed in RPM and mm/s.
    - Sensors: web counters, lane difference, ionization status, registration marks.
    - Recipe: recipe and timing parameters relevant to production.
    - Alarms: active and unacknowledged alarms.
    - System: HMI-related system tags such as screen id and QR code.

    Internal state models realistic dynamics and several anomaly scenarios,
    including lane drift, registration issues, stuck sensors, ionization faults
    and winder slip, which can be used for anomaly detection and LLM-based
    explanation of system behavior.
    """

    def __init__(self, machine_node, ns_idx: int, name: str = "Machine"):
        """
        Initialize the machine simulator and create OPC UA variables.

        Parameters
        ----------
        machine_node :
            The OPC UA node representing this machine under Objects.
        ns_idx : int
            The namespace index used for all variables created here.
        name : str
            Logical name of this machine instance, used in logs and CSV output.
        """
        self.name = name
        self.ns_idx = ns_idx
        self.machine_node = machine_node

        prod = machine_node.add_object(ns_idx, "Production")

        self.machine_running = prod.add_variable(ns_idx, "MachineRunning", False)
        self.machine_running.set_writable()

        self.master_phase_error = prod.add_variable(
            ns_idx, "MasterProdPhaseError", 0
        )
        self.master_phase_error.set_writable()

        self.bag_count = prod.add_variable(ns_idx, "BagCount", 0)
        self.bag_count.set_writable()

        self.bags_per_roll = prod.add_variable(ns_idx, "BagsPerRoll", 100)
        self.bags_per_roll.set_writable()

        self.axis_master = prod.add_variable(ns_idx, "AxisMaster", 0)
        self.axis_master.set_writable()

        self.product_reg_mode = prod.add_variable(ns_idx, "ProductRegMode", 1)
        self.product_reg_mode.set_writable()

        self.dual_mode = prod.add_variable(ns_idx, "DualMode", 1)
        self.dual_mode.set_writable()

        self.lay_on = prod.add_variable(ns_idx, "LayOn", 1)
        self.lay_on.set_writable()

        self.speed_offset = prod.add_variable(ns_idx, "SpeedOffset", 0.0)
        self.speed_offset.set_writable()

        axes = machine_node.add_object(ns_idx, "Axes")

        self.axis_infeed_left = axes.add_variable(
            ns_idx, "AxisInfeedNipLeft", 0.0
        )
        self.axis_infeed_left.set_writable()

        self.axis_infeed_right = axes.add_variable(
            ns_idx, "AxisInfeedNipRight", 0.0
        )
        self.axis_infeed_right.set_writable()

        self.axis_infeed_avg = axes.add_variable(
            ns_idx, "AxisInfeedNip", 0.0
        )
        self.axis_infeed_avg.set_writable()

        self.axis_sep_nip = axes.add_variable(ns_idx, "AxisSeparationNip", 0.0)
        self.axis_sep_nip.set_writable()

        self.axis_winding_left = axes.add_variable(
            ns_idx, "AxisWindingBeltLeft", 0.0
        )
        self.axis_winding_left.set_writable()

        self.axis_winding_right = axes.add_variable(
            ns_idx, "AxisWindingBeltRight", 0.0
        )
        self.axis_winding_right.set_writable()

        self.axis_winding_avg = axes.add_variable(ns_idx, "AxisWindingBelt", 0.0)
        self.axis_winding_avg.set_writable()

        winding = machine_node.add_object(ns_idx, "Winding")

        self.on_roll_pos_mm = winding.add_variable(ns_idx, "OnRollPosMM", 0.0)
        self.on_roll_pos_mm.set_writable()

        self.on_roll_speed_mms = winding.add_variable(
            ns_idx, "OnRollPosMMs", 0.0
        )
        self.on_roll_speed_mms.set_writable()

        self.chuck_speed_rpm = winding.add_variable(ns_idx, "ChuckSpeedRPM", 0.0)
        self.chuck_speed_rpm.set_writable()

        self.chuck_speed_mms = winding.add_variable(ns_idx, "ChuckSpeedMMs", 0.0)
        self.chuck_speed_mms.set_writable()

        sensors = machine_node.add_object(ns_idx, "Sensors")

        self.web1 = sensors.add_variable(ns_idx, "Web1", 0)
        self.web1.set_writable()

        self.web2 = sensors.add_variable(ns_idx, "Web2", 0)
        self.web2.set_writable()

        self.diff_lanes = sensors.add_variable(ns_idx, "DiffBetwLanes", 0)
        self.diff_lanes.set_writable()

        self.missing_marks = sensors.add_variable(ns_idx, "MissingRegMarks", 0)
        self.missing_marks.set_writable()

        self.ion_status = sensors.add_variable(ns_idx, "IonizationStatus", 0)
        self.ion_status.set_writable()

        self.spark_sens = sensors.add_variable(ns_idx, "SparkSensitivity", 50)
        self.spark_sens.set_writable()

        self.guide_belts = sensors.add_variable(ns_idx, "GuideBelts", 1)
        self.guide_belts.set_writable()

        recipe = machine_node.add_object(ns_idx, "Recipe")

        self.tape_length = recipe.add_variable(ns_idx, "TapeLength", 100.0)
        self.tape_length.set_writable()

        self.wait_offset = recipe.add_variable(ns_idx, "WaitOffset", 0.0)
        self.wait_offset.set_writable()

        self.prepare_tape_ms = recipe.add_variable(
            ns_idx, "PrepareTapeMs", 3000.0
        )
        self.prepare_tape_ms.set_writable()

        alarms = machine_node.add_object(ns_idx, "Alarms")

        self.alarms_active = alarms.add_variable(ns_idx, "AlarmsActive", False)
        self.alarms_active.set_writable()

        self.alarms_unack = alarms.add_variable(
            ns_idx, "AlarmsUnacknowledged", False
        )
        self.alarms_unack.set_writable()

        system = machine_node.add_object(ns_idx, "System")

        self.screen_id = system.add_variable(
            ns_idx, "SystemTagCurrentScreenId", 0
        )

        self.notification = system.add_variable(ns_idx, "Notification", 0)
        self.notification.set_writable()

        self.qrcode = system.add_variable(ns_idx, "QrCodeTag", 0)
        self.qrcode.set_writable()

        self.state = ProductionState.STOPPED
        self.master_speed_pct = 0.0

        self.mm_per_sec_at_100pct = 1000.0
        self.bag_length_mm = 1000.0
        self.roll_diameter_base_m = 0.25
        self.roll_diameter_per_bag_m = 0.001

        self.roll_count = 0
        self.last_web1_pos = 0.0
        self.last_web2_pos = 0.0

        self.diff_threshold_mm = 500.0
        self.missing_marks_threshold = 80

        self.current_anomaly_label: str = "normal"

        self.scenario_events = [
            ("lane_drift", 300.0, 900.0),
            ("registration_issue", 1500.0, 1620.0),
            ("sensor_stuck", 2400.0, 2520.0),
            ("ion_fault", 3300.0, 3360.0),
            ("winder_slip", 4200.0, 4320.0),
        ]

        self.error_reason: Optional[str] = None

    def _read_control_values(self) -> bool:
        """
        Read operator-configurable values from OPC UA nodes.

        Returns
        -------
        running_cmd : bool
            The commanded machine running state derived from MachineRunning.
        """
        running_cmd = bool(self.machine_running.get_value())

        bpr = int(self.bags_per_roll.get_value())
        if bpr > 0:
            self._bags_per_roll_val = bpr
        else:
            self._bags_per_roll_val = 100

        self._dual_mode = bool(self.dual_mode.get_value())
        self._lay_on = bool(self.lay_on.get_value())

        try:
            self._speed_offset_pct = float(self.speed_offset.get_value())
        except (TypeError, ValueError):
            self._speed_offset_pct = 0.0

        return running_cmd

    def _update_production_state(self, running_cmd: bool) -> None:
        """
        Update the high-level production state based on commands and speed.

        Parameters
        ----------
        running_cmd : bool
            External run command derived from MachineRunning.
        """
        if self.state == ProductionState.STOPPED:
            if running_cmd:
                self.state = ProductionState.STARTING
                self.error_reason = None

        elif self.state == ProductionState.STARTING:
            if not running_cmd:
                self.state = ProductionState.STOPPING
            elif self.master_speed_pct >= (40.0 if not self._lay_on else 80.0):
                self.state = ProductionState.RUNNING

        elif self.state == ProductionState.RUNNING:
            if not running_cmd:
                self.state = ProductionState.STOPPING

        elif self.state == ProductionState.STOPPING:
            if running_cmd and self.master_speed_pct < 5.0:
                self.state = ProductionState.STARTING
            elif self.master_speed_pct <= 0.0:
                self.state = ProductionState.STOPPED

        elif self.state == ProductionState.ERROR:
            if not running_cmd and self.master_speed_pct <= 0.0:
                self.state = ProductionState.STOPPED
                self.error_reason = None
                self.master_phase_error.set_value(0)
                self.alarms_active.set_value(False)
                self.alarms_unack.set_value(False)

    def _update_master_speed(self, dt: float) -> None:
        """
        Ramp master speed up or down depending on state and LayOn setting.

        Parameters
        ----------
        dt : float
            Simulation time step in seconds.
        """
        max_speed_limit = 50.0 if not self._lay_on else 100.0

        if self.state == ProductionState.STARTING:
            self.master_speed_pct = min(
                self.master_speed_pct + 1.5, max_speed_limit
            )
        elif self.state in (ProductionState.STOPPING, ProductionState.ERROR):
            decel = 5.0 if self.state == ProductionState.ERROR else 2.5
            self.master_speed_pct = max(self.master_speed_pct - decel, 0.0)
        elif self.state == ProductionState.RUNNING:
            target_running = max_speed_limit - 5.0
            self.master_speed_pct += random.uniform(-0.5, 0.5)
            self.master_speed_pct = max(
                target_running - 5.0,
                min(max_speed_limit, self.master_speed_pct),
            )

        self.master_speed_pct = max(0.0, min(max_speed_limit, self.master_speed_pct))

    def _mm_per_sec(self) -> float:
        """
        Convert current master speed percentage to linear web speed in mm/s.

        Returns
        -------
        speed_mmps : float
            Web speed in millimeters per second for the current master speed.
        """
        return (self.master_speed_pct / 100.0) * self.mm_per_sec_at_100pct

    def update(self, dt: float, sim_time_s: float) -> None:
        """
        Advance the machine simulation by one time step.

        Parameters
        ----------
        dt : float
            Time step in seconds for this update.
        sim_time_s : float
            Cumulative simulation time in seconds since start.
        """
        running_cmd = self._read_control_values()

        if self.state != ProductionState.ERROR:
            self._update_production_state(running_cmd)
        else:
            self._update_production_state(False)

        self._update_master_speed(dt)
        self.axis_master.set_value(int(self.master_speed_pct))

        self._update_axes_and_web(dt)
        self._apply_scenarios(sim_time_s, dt)
        self._update_alarms_flags()

        self.screen_id.set_value(1)
        if self.roll_count % 5 == 0:
            self.qrcode.set_value(100 + self.roll_count)

    def _update_axes_and_web(self, dt: float) -> None:
        """
        Update axis speeds, web positions, chuck speeds and bag counter.

        Parameters
        ----------
        dt : float
            Time step in seconds for this update.
        """
        mmps = self._mm_per_sec()
        mmps += (self._speed_offset_pct / 100.0) * mmps

        if self.state in (ProductionState.RUNNING, ProductionState.STARTING):
            if self._dual_mode:
                infeed_left = max(0.0, mmps * 0.12 + random.uniform(-5.0, 5.0))
                infeed_right = max(0.0, mmps * 0.13 + random.uniform(-5.0, 5.0))
            else:
                infeed_left = max(0.0, mmps * 0.13 + random.uniform(-5.0, 5.0))
                infeed_right = 0.0

            self.axis_infeed_left.set_value(infeed_left)
            self.axis_infeed_right.set_value(infeed_right)
            self.axis_infeed_avg.set_value(
                (infeed_left + infeed_right) / 2.0 if self._dual_mode else infeed_left
            )

            sep_target = mmps * 0.24 if mmps > 0 else 0.0
            sep_val = max(0.0, sep_target + random.uniform(-5.0, 5.0))
            self.axis_sep_nip.set_value(sep_val)

            wind_left = max(0.0, mmps * 0.15 + random.uniform(-3.0, 3.0))
            wind_right = max(0.0, mmps * 0.14 + random.uniform(-3.0, 3.0))
            self.axis_winding_left.set_value(wind_left)
            self.axis_winding_right.set_value(wind_right)
            self.axis_winding_avg.set_value((wind_left + wind_right) / 2.0)

            chuck_linear = mmps * (1.0 + random.uniform(-0.01, 0.01))
            radius_m = (
                self.roll_diameter_base_m
                + self.roll_diameter_per_bag_m * self.bag_count.get_value()
            )
            circ_mm = 2.0 * math.pi * max(radius_m, 0.01) * 1000.0
            if circ_mm > 0:
                rpm = (chuck_linear / circ_mm) * 60.0
            else:
                rpm = 0.0

            self.chuck_speed_mms.set_value(chuck_linear)
            self.chuck_speed_rpm.set_value(rpm)
            self.on_roll_speed_mms.set_value(chuck_linear)

            self.on_roll_pos_mm.set_value(
                self.on_roll_pos_mm.get_value() + chuck_linear * dt
            )

            if self._dual_mode:
                new_web1 = self.web1.get_value() + int(infeed_left * dt)
                new_web2 = self.web2.get_value() + int(infeed_right * dt)
            else:
                new_web1 = self.web1.get_value() + int(infeed_left * dt)
                new_web2 = 0

            self.web1.set_value(new_web1)
            self.web2.set_value(new_web2)
        else:
            decay = 0.8
            for node in (
                self.axis_infeed_left,
                self.axis_infeed_right,
                self.axis_infeed_avg,
                self.axis_sep_nip,
                self.axis_winding_left,
                self.axis_winding_right,
                self.axis_winding_avg,
                self.chuck_speed_mms,
                self.chuck_speed_rpm,
                self.on_roll_speed_mms,
            ):
                node.set_value(node.get_value() * decay)

        diff = self.web1.get_value() - self.web2.get_value()
        self.diff_lanes.set_value(diff)

        web1_now = self.web1.get_value()
        delta_len = web1_now - self.last_web1_pos
        self.last_web1_pos = web1_now

        if delta_len > 0 and self.state == ProductionState.RUNNING:
            new_bags = int(delta_len / self.bag_length_mm)
            if new_bags > 0:
                self.bag_count.set_value(self.bag_count.get_value() + new_bags)

        if self.bag_count.get_value() >= self._bags_per_roll_val:
            self.bag_count.set_value(0)
            self.roll_count += 1
            self.on_roll_pos_mm.set_value(0.0)
            self.notification.set_value(1)

        if self.state in (ProductionState.RUNNING, ProductionState.STARTING):
            if self.ion_status.get_value() == 0:
                self.ion_status.set_value(1)
        elif self.state == ProductionState.STOPPED and self.ion_status.get_value() != 0:
            self.ion_status.set_value(0)

        if self.state == ProductionState.RUNNING and random.random() < 0.0005:
            self.missing_marks.set_value(self.missing_marks.get_value() + 1)

    def _current_scenario_type(self, sim_time_s: float) -> Optional[str]:
        """
        Determine which anomaly scenario is active at the given simulation time.

        Parameters
        ----------
        sim_time_s : float
            Simulation time in seconds since start.

        Returns
        -------
        scenario_type : str or None
            Name of the active scenario, or None if no scenario is active.
        """
        for scenario_type, start, end in self.scenario_events:
            if start <= sim_time_s < end:
                return scenario_type
        return None

    def _apply_scenarios(self, sim_time_s: float, dt: float) -> None:
        """
        Apply anomaly scenarios on top of the baseline behavior.

        Parameters
        ----------
        sim_time_s : float
            Simulation time in seconds since start.
        dt : float
            Time step in seconds for this update.
        """
        scenario_type = self._current_scenario_type(sim_time_s)
        self.current_anomaly_label = "normal" if scenario_type is None else scenario_type

        if scenario_type is None and self.state != ProductionState.ERROR:
            if self.master_phase_error.get_value() != 0 and self.error_reason is None:
                self.master_phase_error.set_value(0)

        if scenario_type == "lane_drift" and self.state == ProductionState.RUNNING:
            base = self.axis_infeed_right.get_value()
            self.axis_infeed_right.set_value(base * 1.02)
            self.axis_infeed_avg.set_value(
                (self.axis_infeed_left.get_value() + self.axis_infeed_right.get_value())
                / 2.0
            )
            extra = int(self.axis_infeed_right.get_value() * dt * 0.5)
            self.web2.set_value(self.web2.get_value() + extra)
            diff = self.web1.get_value() - self.web2.get_value()
            self.diff_lanes.set_value(diff)

            if abs(diff) > self.diff_threshold_mm and self.state != ProductionState.ERROR:
                self.state = ProductionState.ERROR
                self.error_reason = "lane drift"
                self.master_phase_error.set_value(101)
                self.alarms_active.set_value(True)
                self.alarms_unack.set_value(True)

        if scenario_type == "registration_issue" and self.state == ProductionState.RUNNING:
            if random.random() < 0.3:
                self.missing_marks.set_value(self.missing_marks.get_value() + 1)

            if (
                self.missing_marks.get_value() > self.missing_marks_threshold
                and self.state != ProductionState.ERROR
            ):
                self.state = ProductionState.ERROR
                self.error_reason = "excessive missing registration marks"
                self.master_phase_error.set_value(102)
                self.alarms_active.set_value(True)
                self.alarms_unack.set_value(True)

        if scenario_type == "sensor_stuck" and self.state == ProductionState.RUNNING:
            self.web1.set_value(self.last_web1_pos)
            diff = self.web1.get_value() - self.web2.get_value()
            self.diff_lanes.set_value(diff)
            if abs(diff) > self.diff_threshold_mm and self.state != ProductionState.ERROR:
                self.state = ProductionState.ERROR
                self.error_reason = "web1 sensor stuck causing lane drift"
                self.master_phase_error.set_value(103)
                self.alarms_active.set_value(True)
                self.alarms_unack.set_value(True)

        if scenario_type == "ion_fault":
            if self.ion_status.get_value() != 2:
                self.ion_status.set_value(2)
            if self.state != ProductionState.ERROR:
                self.state = ProductionState.ERROR
                self.error_reason = "ionization fault"
                self.master_phase_error.set_value(201)
                self.alarms_active.set_value(True)
                self.alarms_unack.set_value(True)

        if scenario_type == "winder_slip" and self.state == ProductionState.RUNNING:
            chuck_linear = self.chuck_speed_mms.get_value()
            self.on_roll_speed_mms.set_value(chuck_linear * 0.4)
            self.on_roll_pos_mm.set_value(
                self.on_roll_pos_mm.get_value()
                + self.on_roll_speed_mms.get_value() * dt
            )

            if (
                abs(self.on_roll_speed_mms.get_value() - chuck_linear)
                > 0.5 * self.mm_per_sec_at_100pct
                and self.state != ProductionState.ERROR
            ):
                self.state = ProductionState.ERROR
                self.error_reason = "winder slip / tension loss"
                self.master_phase_error.set_value(301)
                self.alarms_active.set_value(True)
                self.alarms_unack.set_value(True)

    def _update_alarms_flags(self) -> None:
        """
        Update alarm and acknowledgment flags based on current state and errors.
        """
        if self.state == ProductionState.ERROR:
            self.alarms_active.set_value(True)
            if not self.alarms_unack.get_value():
                self.alarms_unack.set_value(True)
        else:
            if self.state == ProductionState.STOPPED and self.error_reason is None:
                self.alarms_active.set_value(False)
                self.alarms_unack.set_value(False)

    def get_state_snapshot(self) -> dict:
        """
        Capture a flat snapshot of all tag values for logging.

        Returns
        -------
        state : dict
            Mapping from tag name to current value, including AnomalyLabel.
        """
        return {
            "MachineRunning": bool(self.machine_running.get_value()),
            "MasterProdPhaseError": int(self.master_phase_error.get_value()),
            "BagsPerRoll": int(self.bags_per_roll.get_value()),
            "BagCount": int(self.bag_count.get_value()),
            "AxisMaster": int(self.axis_master.get_value()),
            "ProductRegMode": int(self.product_reg_mode.get_value()),
            "DualMode": int(self.dual_mode.get_value()),
            "LayOn": int(self.lay_on.get_value()),
            "SpeedOffset": float(self.speed_offset.get_value()),
            "Web1": int(self.web1.get_value()),
            "Web2": int(self.web2.get_value()),
            "DiffBetwLanes": int(self.diff_lanes.get_value()),
            "AxisInfeedNipLeft": float(self.axis_infeed_left.get_value()),
            "AxisInfeedNipRight": float(self.axis_infeed_right.get_value()),
            "AxisInfeedNip": float(self.axis_infeed_avg.get_value()),
            "AxisSeparationNip": float(self.axis_sep_nip.get_value()),
            "AxisWindingBeltLeft": float(self.axis_winding_left.get_value()),
            "AxisWindingBeltRight": float(self.axis_winding_right.get_value()),
            "AxisWindingBelt": float(self.axis_winding_avg.get_value()),
            "OnRollPosMM": float(self.on_roll_pos_mm.get_value()),
            "OnRollPosMMs": float(self.on_roll_speed_mms.get_value()),
            "ChuckSpeedRPM": float(self.chuck_speed_rpm.get_value()),
            "ChuckSpeedMMs": float(self.chuck_speed_mms.get_value()),
            "MissingRegMarks": int(self.missing_marks.get_value()),
            "IonizationStatus": int(self.ion_status.get_value()),
            "SparkSensitivity": int(self.spark_sens.get_value()),
            "GuideBelts": int(self.guide_belts.get_value()),
            "TapeLength": float(self.tape_length.get_value()),
            "WaitOffset": float(self.wait_offset.get_value()),
            "PrepareTapeMs": float(self.prepare_tape_ms.get_value()),
            "AlarmsActive": bool(self.alarms_active.get_value()),
            "AlarmsUnacknowledged": bool(self.alarms_unack.get_value()),
            "SystemTagCurrentScreenId": int(self.screen_id.get_value()),
            "Notification": int(self.notification.get_value()),
            "QrCodeTag": int(self.qrcode.get_value()),
            "AnomalyLabel": self.current_anomaly_label,
        }


class SimulationController:
    """
    Run the simulation loop for one or more machines in a background thread.

    The controller repeatedly calls MachineSimulator.update for each machine,
    advances a simulation time counter, and optionally sends state snapshots
    to a DataLogger instance for CSV logging.
    """

    def __init__(
        self, machines: List[MachineSimulator], interval: float = 1.0, logger=None
    ):
        """
        Initialize a SimulationController.

        Parameters
        ----------
        machines : list[MachineSimulator]
            Machines to update in each simulation cycle.
        interval : float
            Simulation time step in seconds.
        logger : DataLogger or None
            Optional logger used to persist time-series data to disk.
        """
        self.machines = machines
        self.interval = float(interval)
        self.logger = logger
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        """
        Start the simulation loop in a daemon thread if not already running.
        """
        if self._thread is None or not self._thread.is_alive():
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop, name="SimulationController", daemon=True
            )
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """
        Signal the simulation loop to stop and wait for the thread to terminate.

        Parameters
        ----------
        timeout : float
            Maximum time in seconds to wait for thread termination.
        """
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None

    def _run_loop(self) -> None:
        """
        Internal worker that advances simulation time and logs data.

        This method is not intended to be called directly; use start/stop.
        """
        sim_time_s = 0.0
        dt = self.interval
        while not self._stop_event.is_set():
            start_real = time.time()
            for m in self.machines:
                m.update(dt, sim_time_s)
            if self.logger is not None:
                self.logger.write_rows(sim_time_s, self.machines)

            sim_time_s += dt
            elapsed = time.time() - start_real
            sleep_time = max(0.0, dt - elapsed)
            time.sleep(sleep_time)
