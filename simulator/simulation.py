import math
import random
import threading
import time
import logging
from enum import Enum
from idlelib import testing
from typing import List, Optional

from opcua import ua

logger = logging.getLogger("simulator")


class ProductionState(Enum):
    """
    High-level production states for the simulated machine.
    """

    STOPPED = 0
    STARTING = 1
    RUNNING = 2
    STOPPING = 3
    ERROR = 4


class MachineSimulator:
    """
    Simulates a converting/rewinding machine and exposes its process variables
    as OPC UA nodes mounted under a given machine object.

    All variables are created with deterministic string NodeIds of the form:

        <MachineName>.<Group>.<TagName>

    where:
      - MachineName is the logical machine name, typically "Machine1",
        "Machine2", and so on. The same name should be used both when
        creating the OPC UA object in the server and when constructing
        the MachineSimulator instance.
      - Group is one of: Production, Axes, Winding, Sensors, Recipe, Alarms,
        System, Anomalies, Advisor.
      - TagName is the short tag name as used in the documentation.

    The simulator also exposes two additional groups:

      - Anomalies: ground-truth information about currently active anomaly
        scenarios (type, affected tag, severity, description, error code).
      - Advisor: a generic mailbox that can be written by external services
        (such as an LSTM-based anomaly advisor) to propose parameter changes
        and provide structured operator guidance. When the operator accepts a
        suggestion via Advisor.AcceptCommand, the simulator applies the change
        to the underlying process tag.
    """

    def __init__(self, machine_node, ns_idx: int, name: str = "Machine1", testing_mode: bool = True):
        """
        Initialize all OPC UA nodes for a single machine instance.

        The machine_node parameter is the already created OPC UA object that
        represents this machine in the address space. Typical usage is that
        the server creates objects named "Machine1", "Machine2", and so on,
        and passes both the object and the matching name into this constructor
        so that browse names and NodeIds stay aligned.
        """
        self.name = name
        self.ns_idx = ns_idx
        self.machine_node = machine_node
        self.testing_mode = testing_mode

        def add_var(group_node, group_name: str, tag_name: str, initial_value, vtype):
            """
            Create a writable OPC UA variable with a deterministic string NodeId
            based on the machine name, group name and tag name.
            """
            node_id = ua.NodeId(f"{self.name}.{group_name}.{tag_name}", self.ns_idx)
            variant = ua.Variant(initial_value, vtype)
            var = group_node.add_variable(node_id, tag_name, variant)
            var.set_writable()
            return var

        prod = machine_node.add_object(ns_idx, "Production")

        self.machine_running = add_var(
            prod, "Production", "MachineRunning", False, ua.VariantType.Boolean
        )
        self.master_phase_error = add_var(
            prod, "Production", "MasterProdPhaseError", 0, ua.VariantType.Int16
        )
        self.bag_count = add_var(
            prod, "Production", "BagCount", 0, ua.VariantType.Int16
        )
        self.bags_per_roll = add_var(
            prod, "Production", "BagsPerRoll", 100, ua.VariantType.Int16
        )
        self.axis_master = add_var(
            prod, "Production", "AxisMaster", 0, ua.VariantType.Int16
        )
        self.product_reg_mode = add_var(
            prod, "Production", "ProductRegMode", 1, ua.VariantType.Int16
        )
        self.dual_mode = add_var(
            prod, "Production", "DualMode", True, ua.VariantType.Boolean
        )
        self.lay_on = add_var(
            prod, "Production", "LayOn", True, ua.VariantType.Boolean
        )
        self.speed_offset = add_var(
            prod, "Production", "SpeedOffset", 0.0, ua.VariantType.Double
        )

        axes = machine_node.add_object(ns_idx, "Axes")

        self.axis_infeed_left = add_var(
            axes, "Axes", "AxisInfeedNipLeft", 0.0, ua.VariantType.Double
        )
        self.axis_infeed_right = add_var(
            axes, "Axes", "AxisInfeedNipRight", 0.0, ua.VariantType.Double
        )
        self.axis_infeed_avg = add_var(
            axes, "Axes", "AxisInfeedNip", 0.0, ua.VariantType.Double
        )
        self.axis_sep_nip = add_var(
            axes, "Axes", "AxisSeparationNip", 0.0, ua.VariantType.Double
        )
        self.axis_winding_left = add_var(
            axes, "Axes", "AxisWindingBeltLeft", 0.0, ua.VariantType.Double
        )
        self.axis_winding_right = add_var(
            axes, "Axes", "AxisWindingBeltRight", 0.0, ua.VariantType.Double
        )
        self.axis_winding_avg = add_var(
            axes, "Axes", "AxisWindingBelt", 0.0, ua.VariantType.Double
        )

        winding = machine_node.add_object(ns_idx, "Winding")

        self.on_roll_pos_mm = add_var(
            winding, "Winding", "OnRollPosMM", 0.0, ua.VariantType.Double
        )
        self.on_roll_speed_mms = add_var(
            winding, "Winding", "OnRollPosMMs", 0.0, ua.VariantType.Double
        )
        self.chuck_speed_rpm = add_var(
            winding, "Winding", "ChuckSpeedRPM", 0.0, ua.VariantType.Double
        )
        self.chuck_speed_mms = add_var(
            winding, "Winding", "ChuckSpeedMMs", 0.0, ua.VariantType.Double
        )

        sensors = machine_node.add_object(ns_idx, "Sensors")

        self.web1 = add_var(
            sensors, "Sensors", "Web1", 0, ua.VariantType.Int32
        )
        self.web2 = add_var(
            sensors, "Sensors", "Web2", 0, ua.VariantType.Int32
        )
        self.diff_lanes = add_var(
            sensors, "Sensors", "DiffBetwLanes", 0, ua.VariantType.Int16
        )
        self.missing_marks = add_var(
            sensors, "Sensors", "MissingRegMarks", 0, ua.VariantType.Int16
        )
        self.ion_status = add_var(
            sensors, "Sensors", "IonizationStatus", 0, ua.VariantType.Int16
        )
        self.spark_sens = add_var(
            sensors, "Sensors", "SparkSensitivity", 50, ua.VariantType.Int16
        )
        self.guide_belts = add_var(
            sensors, "Sensors", "GuideBelts", 1, ua.VariantType.Int16
        )

        recipe = machine_node.add_object(ns_idx, "Recipe")

        self.tape_length = add_var(
            recipe, "Recipe", "TapeLength", 100.0, ua.VariantType.Double
        )
        self.wait_offset = add_var(
            recipe, "Recipe", "WaitOffset", 0.0, ua.VariantType.Double
        )
        self.prepare_tape_ms = add_var(
            recipe, "Recipe", "PrepareTapeMs", 3000.0, ua.VariantType.Double
        )

        alarms = machine_node.add_object(ns_idx, "Alarms")

        self.alarms_active = add_var(
            alarms, "Alarms", "AlarmsActive", False, ua.VariantType.Boolean
        )
        self.alarms_unack = add_var(
            alarms, "Alarms", "AlarmsUnacknowledged", False, ua.VariantType.Boolean
        )

        system = machine_node.add_object(ns_idx, "System")

        self.screen_id = add_var(
            system, "System", "SystemTagCurrentScreenId", 0, ua.VariantType.Int16
        )
        self.notification = add_var(
            system, "System", "Notification", 0, ua.VariantType.Int16
        )
        self.qrcode = add_var(
            system, "System", "QrCodeTag", 0, ua.VariantType.Int16
        )

        anomalies = machine_node.add_object(ns_idx, "Anomalies")

        self.anom_active = add_var(
            anomalies, "Anomalies", "Active", False, ua.VariantType.Boolean
        )
        self.anom_type = add_var(
            anomalies, "Anomalies", "Type", "", ua.VariantType.String
        )
        self.anom_affected_tag = add_var(
            anomalies, "Anomalies", "AffectedTag", "", ua.VariantType.String
        )
        self.anom_severity = add_var(
            anomalies, "Anomalies", "Severity", 0, ua.VariantType.Int16
        )
        self.anom_description = add_var(
            anomalies, "Anomalies", "Description", "", ua.VariantType.String
        )
        self.anom_error_code = add_var(
            anomalies, "Anomalies", "ErrorCode", 0, ua.VariantType.Int16
        )

        advisor = machine_node.add_object(ns_idx, "Advisor")

        self.adv_available = add_var(
            advisor, "Advisor", "SuggestionAvailable", False, ua.VariantType.Boolean
        )
        self.adv_target = add_var(
            advisor, "Advisor", "TargetTag", "", ua.VariantType.String
        )
        self.adv_target_id = add_var(
            advisor, "Advisor", "TargetID", 0, ua.VariantType.Int16
        )
        self.adv_val = add_var(
            advisor, "Advisor", "SuggestedValue", 0.0, ua.VariantType.Double
        )
        self.adv_msg = add_var(
            advisor, "Advisor", "SuggestionMessage", "", ua.VariantType.String
        )
        self.adv_accept = add_var(
            advisor, "Advisor", "AcceptCommand", False, ua.VariantType.Boolean
        )

        self.adv_title = add_var(
            advisor, "Advisor", "SuggestionTitle", "", ua.VariantType.String
        )
        self.adv_summary = add_var(
            advisor, "Advisor", "SuggestionSummary", "", ua.VariantType.String
        )
        self.adv_severity = add_var(
            advisor, "Advisor", "SuggestionSeverity", "", ua.VariantType.String
        )
        self.adv_action_count = add_var(
            advisor, "Advisor", "SuggestionActionCount", 0, ua.VariantType.Int16
        )
        self.adv_action1 = add_var(
            advisor, "Advisor", "SuggestionAction1", "", ua.VariantType.String
        )
        self.adv_action2 = add_var(
            advisor, "Advisor", "SuggestionAction2", "", ua.VariantType.String
        )
        self.adv_action3 = add_var(
            advisor, "Advisor", "SuggestionAction3", "", ua.VariantType.String
        )
        self.adv_last_updated = add_var(
            advisor, "Advisor", "SuggestionLastUpdated", "", ua.VariantType.String
        )

        # Optimization folder - separate from Advisor for optimization-specific suggestions
        optimizer = machine_node.add_object(ns_idx, "Optimizer")

        # Default to False - optimization must be explicitly enabled by operator
        self.opt_enabled = optimizer.add_variable(
            ns_idx,
            "OptimizationEnabled",
            ua.Variant(False, ua.VariantType.Boolean),
        )
        self.opt_enabled.set_writable()

        self.opt_available = optimizer.add_variable(
            ns_idx,
            "SuggestionAvailable",
            ua.Variant(False, ua.VariantType.Boolean),
        )
        self.opt_available.set_writable()

        self.opt_target = optimizer.add_variable(
            ns_idx,
            "TargetTag",
            ua.Variant("", ua.VariantType.String),
        )
        self.opt_target.set_writable()

        self.opt_target_id = optimizer.add_variable(
            ns_idx,
            "TargetID",
            ua.Variant(0, ua.VariantType.Int16),
        )
        self.opt_target_id.set_writable()

        self.opt_val = optimizer.add_variable(
            ns_idx,
            "SuggestedValue",
            ua.Variant(0.0, ua.VariantType.Double),
        )
        self.opt_val.set_writable()

        self.opt_msg = optimizer.add_variable(
            ns_idx,
            "SuggestionMessage",
            ua.Variant("", ua.VariantType.String),
        )
        self.opt_msg.set_writable()

        self.opt_confidence = optimizer.add_variable(
            ns_idx,
            "Confidence",
            ua.Variant(0.0, ua.VariantType.Double),
        )
        self.opt_confidence.set_writable()

        self.opt_severity = optimizer.add_variable(
            ns_idx,
            "Severity",
            ua.Variant("none", ua.VariantType.String),
        )
        self.opt_severity.set_writable()

        self.opt_episode_count = optimizer.add_variable(
            ns_idx,
            "EpisodeCount",
            ua.Variant(0, ua.VariantType.Int32),
        )
        self.opt_episode_count.set_writable()

        self.opt_best_reward = optimizer.add_variable(
            ns_idx,
            "BestReward",
            ua.Variant(0.0, ua.VariantType.Double),
        )
        self.opt_best_reward.set_writable()

        self.opt_accept = optimizer.add_variable(
            ns_idx,
            "AcceptCommand",
            ua.Variant(False, ua.VariantType.Boolean),
        )
        self.opt_accept.set_writable()

        self.tag_registry = {
            "WaitOffset": {"node": self.wait_offset, "id": 10},
            "TapeLength": {"node": self.tape_length, "id": 20},
            "AxisMaster": {"node": self.axis_master, "id": 30},
            "SpeedOffset": {"node": self.speed_offset, "id": 40},
            "SparkSensitivity": {"node": self.spark_sens, "id": 50},
            "PrepareTapeMs": {"node": self.prepare_tape_ms, "id": 60},
            "Dual_mode": {"node": self.dual_mode, "id": 70},
            "LayOn": {"node": self.lay_on, "id": 80},
            "OnRollPosMM": {"node": self.on_roll_pos_mm, "id": 90},
            "OnRollPosMMs": {"node": self.on_roll_speed_mms, "id": 100},
            "ChuckSpeedRPM": {"node": self.chuck_speed_rpm, "id": 110},
            "ChuckSpeedMMs": {"node": self.chuck_speed_mms, "id": 120},
            "PrepareTapeMs2": {"node": self.prepare_tape_ms, "id": 130},
        }

        self.state = ProductionState.STOPPED
        self.master_speed_pct = 0.0

        self.mm_per_sec_at_100pct = 1000.0
        self.bag_length_mm = 1000.0
        self.roll_diameter_base_m = 0.25
        self.roll_diameter_per_bag_m = 0.001

        self.roll_count = 0
        self.last_web1_pos = 0.0
        self.last_web2_pos = 0.0
        self._web1_residual_mm = 0.0
        self._web1_mm = 0.0
        self._web2_mm = 0.0
        self._lane_offset_pct = 0.0

        self.diff_threshold_mm = 500.0
        self.missing_marks_threshold = 80

        self.current_anomaly_label: str = "normal"
        self._active_scenario: Optional[str] = None
        self._scenario_time_left: float = 0.0
        self.current_anomaly_label: str = "normal"
        self._active_scenario: Optional[str] = None
        self._scenario_time_left: float = 0.0
        if (self.testing_mode):
            self.scenario_base_rate_per_hour = 20
        else:
            self.scenario_base_rate_per_hour = 0.5
        self.scenario_prob_per_sec = self.scenario_base_rate_per_hour / 3600.0

        if (self.testing_mode):
            self.scenario_durations = {
                "lane_drift": (100.0, 200.0),
                "winder_slip": (60.0, 120.0),
                "registration_issue": (100.0, 200.0),
                "sensor_stuck": (90.0, 180.0),
                "ion_fault": (60.0, 120.0),
            }
        else:
            self.scenario_durations = {
                "lane_drift": (180.0, 360.0),
                "winder_slip": (90.0, 180.0),
                "registration_issue": (100.0, 200.0),
                "sensor_stuck": (90.0, 180.0),
                "ion_fault": (60.0, 120.0),
            }

        self.scenario_weights = {
            "lane_drift": 4,
            "registration_issue": 3,
            "sensor_stuck": 2,
            "ion_fault": 1,
            "winder_slip": 2,
        }

        self.error_reason: Optional[str] = None
        self._last_running_cmd: Optional[bool] = None
        self._last_state: Optional[ProductionState] = None



    def _read_control_values(self) -> bool:
        """
        Read operator-adjustable values from OPC UA nodes and normalize them
        into internal fields. Returns the current MachineRunning command.
        """
        raw_val = self.machine_running.get_value()
        running_cmd = bool(raw_val)

        if self._last_running_cmd is None or running_cmd != self._last_running_cmd:
            logger.info(
                "[%s] MachineRunning changed -> %s (raw=%r)",
                self.name,
                running_cmd,
                raw_val,
            )
            self._last_running_cmd = running_cmd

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
        Advance the high-level production state machine based on the run
        command and current state, including transitions into and out of
        ERROR, and log all state transitions.
        """
        prev_state = self.state

        if self.state == ProductionState.STOPPED:
            if running_cmd:
                self.state = ProductionState.STARTING
                self.error_reason = None

        elif self.state == ProductionState.STARTING:
            if not running_cmd:
                self.state = ProductionState.STOPPING
            else:
                threshold = 30.0 if not self._lay_on else 60.0
                if self.master_speed_pct >= threshold:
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
                self.master_phase_error.set_value(ua.Variant(0, ua.VariantType.Int16))
                self.alarms_active.set_value(ua.Variant(False, ua.VariantType.Boolean))
                self.alarms_unack.set_value(
                    ua.Variant(False, ua.VariantType.Boolean)
                )

        if prev_state != self.state:
            logger.info(
                "[%s] State transition: %s -> %s (MachineRunning=%s, speed=%.1f%%)",
                self.name,
                prev_state.name,
                self.state.name,
                running_cmd,
                self.master_speed_pct,
            )
            self._last_state = self.state

    def _update_master_speed(self, dt: float) -> None:
        """
        Update the master speed setpoint with realistic acceleration and
        deceleration ramp profiles depending on the current production state.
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
        Compute the current line speed in mm/s based on master speed percent.
        """
        return (self.master_speed_pct / 100.0) * self.mm_per_sec_at_100pct

    def update(self, dt: float, sim_time_s: float) -> None:
        """
        Perform a single simulation step of duration dt at logical simulation
        time sim_time_s. Updates all process variables, applies active anomaly
        scenarios and writes back into OPC UA nodes. Also applies any advisor
        suggestion that has been accepted by the operator.
        """
        running_cmd = self._read_control_values()

        if self.state != ProductionState.ERROR:
            self._update_production_state(running_cmd)
        else:
            self._update_production_state(False)

        self._update_master_speed(dt)

        self.axis_master.set_value(
            ua.Variant(int(self.master_speed_pct), ua.VariantType.Int16)
        )

        self._update_axes_and_web(dt)
        self._apply_scenarios(sim_time_s, dt)
        self._update_alarms_flags()

        self.screen_id.set_value(ua.Variant(1, ua.VariantType.Int16))

        if self.roll_count % 5 == 0:
            self.qrcode.set_value(
                ua.Variant(100 + self.roll_count, ua.VariantType.Int16)
            )

        self._apply_advisor_accept_if_needed()
        self._apply_optimizer_accept_if_needed()

    def _apply_advisor_accept_if_needed(self) -> None:
        """
        If the operator has accepted an advisor suggestion via Advisor.AcceptCommand,
        apply the proposed value to the mapped process tag and clear the advisor
        mailbox variables.
        """
        try:
            accepted = bool(self.adv_accept.get_value())
        except Exception:
            accepted = False

        if not accepted:
            return

        target_name = self.adv_target.get_value() or ""
        registry_item = self.tag_registry.get(target_name)
        new_val = self.adv_val.get_value()

        if registry_item is None:
            logger.warning(
                "[%s] Advisor accept for unknown tag '%s'", self.name, target_name
            )
        else:
            target_node = registry_item["node"]
            current_value = target_node.get_value()

            if isinstance(current_value, bool):
                cast_val = bool(new_val)
                vtype = ua.VariantType.Boolean
            elif isinstance(current_value, int):
                cast_val = int(new_val)
                vtype = ua.VariantType.Int16
            else:
                cast_val = float(new_val)
                vtype = ua.VariantType.Double

            target_node.set_value(ua.Variant(cast_val, vtype))
            msg = f"Applied {target_name} = {cast_val}"
            self.adv_msg.set_value(ua.Variant(msg, ua.VariantType.String))
            logger.info("[%s] Advisor applied %s=%s", self.name, target_name, cast_val)

        self.adv_available.set_value(ua.Variant(False, ua.VariantType.Boolean))
        self.adv_accept.set_value(ua.Variant(False, ua.VariantType.Boolean))
        self.adv_target_id.set_value(ua.Variant(0, ua.VariantType.Int16))

    def _apply_optimizer_accept_if_needed(self) -> None:
        """
        If the operator has accepted an optimizer suggestion via Optimizer.AcceptCommand,
        apply the proposed value to the mapped process tag and clear the optimizer
        mailbox variables.
        """
        try:
            accepted = bool(self.opt_accept.get_value())
        except Exception:
            accepted = False

        if not accepted:
            return

        target_name = self.opt_target.get_value() or ""
        registry_item = self.tag_registry.get(target_name)
        new_val = self.opt_val.get_value()

        if registry_item is None:
            logger.warning(
                "[%s] Optimizer accept for unknown tag '%s'", self.name, target_name
            )
        else:
            target_node = registry_item["node"]
            vtype = target_node.get_data_type_as_variant_type()

            if vtype in (ua.VariantType.Int16, ua.VariantType.Int32):
                cast_val = int(new_val)
            else:
                cast_val = float(new_val)

            target_node.set_value(ua.Variant(cast_val, vtype))
            msg = f"Applied {target_name} = {cast_val}"
            self.opt_msg.set_value(ua.Variant(msg, ua.VariantType.String))
            logger.info("[%s] Optimizer applied %s=%s", self.name, target_name, cast_val)

        self.opt_available.set_value(ua.Variant(False, ua.VariantType.Boolean))
        self.opt_accept.set_value(ua.Variant(False, ua.VariantType.Boolean))
        self.opt_target_id.set_value(ua.Variant(0, ua.VariantType.Int16))

    def _update_axes_and_web(self, dt: float) -> None:
        """
        Update axis speeds, web positions, chuck speeds and bag counts based on
        current state, speed and mode settings.
        """
        mmps = self._mm_per_sec()
        mmps += (self._speed_offset_pct / 100.0) * mmps

        if self.state in (ProductionState.RUNNING, ProductionState.STARTING):
            base_infeed = mmps * 0.13

            if self._dual_mode:
                self._lane_offset_pct += random.uniform(-0.02, 0.02)
                self._lane_offset_pct = max(-2.0, min(2.0, self._lane_offset_pct))
                left_factor = 1.0 - (self._lane_offset_pct / 100.0)
                right_factor = 1.0 + (self._lane_offset_pct / 100.0)
                infeed_left = max(0.0, base_infeed * left_factor)
                infeed_right = max(0.0, base_infeed * right_factor)
            else:
                infeed_left = max(0.0, base_infeed)
                infeed_right = 0.0

            self.axis_infeed_left.set_value(
                ua.Variant(infeed_left, ua.VariantType.Double)
            )
            self.axis_infeed_right.set_value(
                ua.Variant(infeed_right, ua.VariantType.Double)
            )

            avg_infeed = (
                (infeed_left + infeed_right) / 2.0 if self._dual_mode else infeed_left
            )
            self.axis_infeed_avg.set_value(
                ua.Variant(avg_infeed, ua.VariantType.Double)
            )

            sep_target = mmps * 0.24 if mmps > 0 else 0.0
            sep_val = max(0.0, sep_target + random.uniform(-2.0, 2.0))
            self.axis_sep_nip.set_value(ua.Variant(sep_val, ua.VariantType.Double))

            wind_left = max(0.0, mmps * 0.15 + random.uniform(-2.0, 2.0))
            wind_right = max(0.0, mmps * 0.14 + random.uniform(-2.0, 2.0))
            self.axis_winding_left.set_value(
                ua.Variant(wind_left, ua.VariantType.Double)
            )
            self.axis_winding_right.set_value(
                ua.Variant(wind_right, ua.VariantType.Double)
            )
            self.axis_winding_avg.set_value(
                ua.Variant((wind_left + wind_right) / 2.0, ua.VariantType.Double)
            )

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

            self.chuck_speed_mms.set_value(
                ua.Variant(chuck_linear, ua.VariantType.Double)
            )
            self.chuck_speed_rpm.set_value(ua.Variant(rpm, ua.VariantType.Double))
            self.on_roll_speed_mms.set_value(
                ua.Variant(chuck_linear, ua.VariantType.Double)
            )

            self.on_roll_pos_mm.set_value(
                ua.Variant(
                    self.on_roll_pos_mm.get_value() + chuck_linear * dt,
                    ua.VariantType.Double,
                )
            )

            self._web1_mm += infeed_left * dt
            if self._dual_mode:
                self._web2_mm += infeed_right * dt
            else:
                self._web2_mm = 0.0

            self.web1.set_value(
                ua.Variant(int(self._web1_mm), ua.VariantType.Int32)
            )
            self.web2.set_value(
                ua.Variant(int(self._web2_mm), ua.VariantType.Int32)
            )
        else:
            decay = 0.8
            for node, vtype in (
                (self.axis_infeed_left, ua.VariantType.Double),
                (self.axis_infeed_right, ua.VariantType.Double),
                (self.axis_infeed_avg, ua.VariantType.Double),
                (self.axis_sep_nip, ua.VariantType.Double),
                (self.axis_winding_left, ua.VariantType.Double),
                (self.axis_winding_right, ua.VariantType.Double),
                (self.axis_winding_avg, ua.VariantType.Double),
                (self.chuck_speed_mms, ua.VariantType.Double),
                (self.chuck_speed_rpm, ua.VariantType.Double),
                (self.on_roll_speed_mms, ua.VariantType.Double),
            ):
                node.set_value(ua.Variant(node.get_value() * decay, vtype))

        diff_mm = self._web1_mm - self._web2_mm
        diff_clamped = max(-35, min(35, int(diff_mm)))
        self.diff_lanes.set_value(ua.Variant(diff_clamped, ua.VariantType.Int16))

        web1_now = self._web1_mm
        delta_len = web1_now - self.last_web1_pos
        self.last_web1_pos = web1_now

        if self.state == ProductionState.RUNNING and delta_len > 0:
            total_mm = self._web1_residual_mm + delta_len
            new_bags = int(total_mm / self.bag_length_mm)
            self._web1_residual_mm = total_mm - new_bags * self.bag_length_mm
            if new_bags > 0:
                new_count = self.bag_count.get_value() + new_bags
                self.bag_count.set_value(
                    ua.Variant(new_count, ua.VariantType.Int16)
                )
                logger.debug(
                    "[%s] Produced %d bag(s) this step (total=%d, residual_mm=%.1f)",
                    self.name,
                    new_bags,
                    new_count,
                    self._web1_residual_mm,
                )

        if self.bag_count.get_value() >= self._bags_per_roll_val:
            self.bag_count.set_value(ua.Variant(0, ua.VariantType.Int16))
            self.roll_count += 1
            self.on_roll_pos_mm.set_value(
                ua.Variant(0.0, ua.VariantType.Double)
            )
            self.notification.set_value(
                ua.Variant(1, ua.VariantType.Int16)
            )

        if self.state in (ProductionState.RUNNING, ProductionState.STARTING):
            if self.ion_status.get_value() == 0:
                self.ion_status.set_value(
                    ua.Variant(1, ua.VariantType.Int16)
                )
        elif self.state == ProductionState.STOPPED and self.ion_status.get_value() != 0:
            self.ion_status.set_value(ua.Variant(0, ua.VariantType.Int16))

        if self.state == ProductionState.RUNNING and random.random() < 0.0005:
            self.missing_marks.set_value(
                ua.Variant(
                    self.missing_marks.get_value() + 1,
                    ua.VariantType.Int16,
                )
            )

    def _pick_scenario_type(self) -> str:
        """
        Pick a scenario type from the configured weights.
        """
        types = list(self.scenario_weights.keys())
        weights = [self.scenario_weights[t] for t in types]
        total = float(sum(weights))
        r = random.uniform(0.0, total)
        acc = 0.0
        for t, w in zip(types, weights):
            acc += w
            if r <= acc:
                return t
        return types[-1]

    def _apply_scenarios(self, sim_time_s: float, dt: float) -> None:
        """
        Maintain and apply a single active anomaly scenario per machine.
        Scenarios are started stochastically with a low rate so that anomalies
        are rare and mostly independent between machines.
        """
        if self._active_scenario is None:
            self.current_anomaly_label = "normal"
            self.anom_active.set_value(ua.Variant(False, ua.VariantType.Boolean))
            self.anom_type.set_value(ua.Variant("", ua.VariantType.String))
            self.anom_affected_tag.set_value(ua.Variant("", ua.VariantType.String))
            self.anom_severity.set_value(ua.Variant(0, ua.VariantType.Int16))
            self.anom_description.set_value(ua.Variant("", ua.VariantType.String))
            self.anom_error_code.set_value(ua.Variant(0, ua.VariantType.Int16))

            if (
                self.state == ProductionState.RUNNING
                and random.random() < self.scenario_prob_per_sec * dt
            ):
                scenario_type = self._pick_scenario_type()
                dur_min, dur_max = self.scenario_durations[scenario_type]
                self._active_scenario = scenario_type
                self._scenario_time_left = random.uniform(dur_min, dur_max)
                self.current_anomaly_label = scenario_type

                self._update_anomaly_tags(scenario_type)

                logger.info(
                    "[%s] Starting anomaly scenario '%s' for approximately %.0fs",
                    self.name,
                    scenario_type,
                    self._scenario_time_left,
                )

        scenario_type = self._active_scenario
        if scenario_type is None:
            return

        # Clear scenario if machine is not running (stopped or in error recovery)
        if self.state not in (ProductionState.RUNNING, ProductionState.ERROR):
            logger.info(
                "[%s] Clearing anomaly scenario '%s' due to state change to %s",
                self.name,
                scenario_type,
                self.state.name,
            )
            self._active_scenario = None
            self.current_anomaly_label = "normal"
            self.anom_active.set_value(ua.Variant(False, ua.VariantType.Boolean))
            self.anom_type.set_value(ua.Variant("", ua.VariantType.String))
            self.anom_affected_tag.set_value(ua.Variant("", ua.VariantType.String))
            self.anom_severity.set_value(ua.Variant(0, ua.VariantType.Int16))
            self.anom_description.set_value(ua.Variant("", ua.VariantType.String))
            self.anom_error_code.set_value(ua.Variant(0, ua.VariantType.Int16))
            return

        self.current_anomaly_label = scenario_type

        if scenario_type == "lane_drift":
            if self.state == ProductionState.RUNNING:
                base = float(self.axis_infeed_right.get_value())
                new_val = base * 1.01
                self.axis_infeed_right.set_value(
                    ua.Variant(new_val, ua.VariantType.Double)
                )
                avg_infeed = (
                    float(self.axis_infeed_left.get_value()) + new_val
                ) / 2.0
                self.axis_infeed_avg.set_value(
                    ua.Variant(avg_infeed, ua.VariantType.Double)
                )

                self._web2_mm += new_val * dt * 0.05
                self.web2.set_value(
                    ua.Variant(int(self._web2_mm), ua.VariantType.Int32)
                )
                diff_mm = self._web1_mm - self._web2_mm
                diff_clamped = max(-35, min(35, int(diff_mm)))
                self.diff_lanes.set_value(
                    ua.Variant(diff_clamped, ua.VariantType.Int16)
                )

            # Check for error condition - use current diff_mm value
            diff_mm = self._web1_mm - self._web2_mm
            if abs(diff_mm) > self.diff_threshold_mm and self.state != ProductionState.ERROR:
                self.state = ProductionState.ERROR
                self.error_reason = "lane drift"
                self.master_phase_error.set_value(
                    ua.Variant(101, ua.VariantType.Int16)
                )
                self.alarms_active.set_value(
                    ua.Variant(True, ua.VariantType.Boolean)
                )
                self.alarms_unack.set_value(
                    ua.Variant(True, ua.VariantType.Boolean)
                )
            if random.random() < 0.3:
                self.missing_marks.set_value(
                    ua.Variant(
                        self.missing_marks.get_value() + 1,
                        ua.VariantType.Int16,
                    )
                )

            if (
                self.missing_marks.get_value() > self.missing_marks_threshold
                and self.state != ProductionState.ERROR
            ):
                self.state = ProductionState.ERROR
                self.error_reason = "excessive missing registration marks"
                self.master_phase_error.set_value(
                    ua.Variant(102, ua.VariantType.Int16)
                )
                self.alarms_active.set_value(
                    ua.Variant(True, ua.VariantType.Boolean)
                )
                self.alarms_unack.set_value(
                    ua.Variant(True, ua.VariantType.Boolean)
                )

        if scenario_type == "sensor_stuck" and self.state == ProductionState.RUNNING:
            self._web1_mm = self.last_web1_pos
            self.web1.set_value(
                ua.Variant(int(self._web1_mm), ua.VariantType.Int32)
            )
            diff_mm = self._web1_mm - self._web2_mm
            diff_clamped = max(-35, min(35, int(diff_mm)))
            self.diff_lanes.set_value(
                ua.Variant(diff_clamped, ua.VariantType.Int16)
            )
            if abs(diff_mm) > self.diff_threshold_mm and self.state != ProductionState.ERROR:
                self.state = ProductionState.ERROR
                self.error_reason = "web1 sensor stuck causing lane drift"
                self.master_phase_error.set_value(
                    ua.Variant(103, ua.VariantType.Int16)
                )
                self.alarms_active.set_value(
                    ua.Variant(True, ua.VariantType.Boolean)
                )
                self.alarms_unack.set_value(
                    ua.Variant(True, ua.VariantType.Boolean)
                )

        if scenario_type == "ion_fault":
            if self.ion_status.get_value() != 2:
                self.ion_status.set_value(
                    ua.Variant(2, ua.VariantType.Int16)
                )
            if self.state != ProductionState.ERROR:
                self.state = ProductionState.ERROR
                self.error_reason = "ionization fault"
                self.master_phase_error.set_value(
                    ua.Variant(201, ua.VariantType.Int16)
                )
                self.alarms_active.set_value(
                    ua.Variant(True, ua.VariantType.Boolean)
                )
                self.alarms_unack.set_value(
                    ua.Variant(True, ua.VariantType.Boolean)
                )

        if scenario_type == "winder_slip" and self.state == ProductionState.RUNNING:
            chuck_linear = float(self.chuck_speed_mms.get_value())
            slip_speed = chuck_linear * 0.4
            self.on_roll_speed_mms.set_value(
                ua.Variant(slip_speed, ua.VariantType.Double)
            )
            self.on_roll_pos_mm.set_value(
                ua.Variant(
                    self.on_roll_pos_mm.get_value() + slip_speed * dt,
                    ua.VariantType.Double,
                )
            )

            if (
                abs(slip_speed - chuck_linear)
                > 0.5 * self.mm_per_sec_at_100pct
                and self.state != ProductionState.ERROR
            ):
                self.state = ProductionState.ERROR
                self.error_reason = "winder slip / tension loss"
                self.master_phase_error.set_value(
                    ua.Variant(301, ua.VariantType.Int16)
                )
                self.alarms_active.set_value(
                    ua.Variant(True, ua.VariantType.Boolean)
                )
                self.alarms_unack.set_value(
                    ua.Variant(True, ua.VariantType.Boolean)
                )

        self._scenario_time_left -= dt
        if self._scenario_time_left <= 0.0:
            logger.info(
                "[%s] Ending anomaly scenario '%s'",
                self.name,
                scenario_type,
            )
            self._active_scenario = None
            if self.state != ProductionState.ERROR:
                self.current_anomaly_label = "normal"
            self.anom_active.set_value(ua.Variant(False, ua.VariantType.Boolean))
            self.anom_type.set_value(ua.Variant("", ua.VariantType.String))
            self.anom_affected_tag.set_value(ua.Variant("", ua.VariantType.String))
            self.anom_severity.set_value(ua.Variant(0, ua.VariantType.Int16))
            self.anom_description.set_value(ua.Variant("", ua.VariantType.String))
            self.anom_error_code.set_value(ua.Variant(0, ua.VariantType.Int16))

    def _update_anomaly_tags(self, scenario_type: str) -> None:
        """
        Update anomaly OPC UA tags based on the active scenario type.
        Maps each scenario to affected tags, severity, and descriptions.
        """
        anomaly_config = {
            "lane_drift": {
                "affected_tag": "DiffBetwLanes",
                "severity": 2,
                "description": "Lane drift detected - Web lanes diverging",
                "error_code": 101,
            },
            "registration_issue": {
                "affected_tag": "MissingRegMarks",
                "severity": 2,
                "description": "Registration marks missing - Quality issue",
                "error_code": 102,
            },
            "sensor_stuck": {
                "affected_tag": "Web1",
                "severity": 3,
                "description": "Sensor malfunction - Web1 encoder stuck",
                "error_code": 103,
            },
            "ion_fault": {
                "affected_tag": "IonizationStatus",
                "severity": 3,
                "description": "Ionization system fault - Static control failure",
                "error_code": 201,
            },
            "winder_slip": {
                "affected_tag": "ChuckSpeedMMs",
                "severity": 3,
                "description": "Winder slip detected - Tension loss",
                "error_code": 301,
            },
        }

        config = anomaly_config.get(scenario_type, {})
        if config:
            self.anom_active.set_value(ua.Variant(True, ua.VariantType.Boolean))
            self.anom_type.set_value(ua.Variant(scenario_type, ua.VariantType.String))
            self.anom_affected_tag.set_value(
                ua.Variant(config["affected_tag"], ua.VariantType.String)
            )
            self.anom_severity.set_value(
                ua.Variant(config["severity"], ua.VariantType.Int16)
            )
            self.anom_description.set_value(
                ua.Variant(config["description"], ua.VariantType.String)
            )
            self.anom_error_code.set_value(
                ua.Variant(config["error_code"], ua.VariantType.Int16)
            )

    def _update_alarms_flags(self) -> None:
        """
        Keep AlarmsActive and AlarmsUnacknowledged consistent with the current
        production state and any active error.
        """
        if self.state == ProductionState.ERROR:
            self.alarms_active.set_value(
                ua.Variant(True, ua.VariantType.Boolean)
            )
            if not self.alarms_unack.get_value():
                self.alarms_unack.set_value(
                    ua.Variant(True, ua.VariantType.Boolean)
                )
        else:
            if self.state == ProductionState.STOPPED and self.error_reason is None:
                self.alarms_active.set_value(
                    ua.Variant(False, ua.VariantType.Boolean)
                )
                self.alarms_unack.set_value(
                    ua.Variant(False, ua.VariantType.Boolean)
                )

    def get_state_snapshot(self) -> dict:
        """
        Capture a plain dict snapshot of the current tag values suitable for
        CSV logging and downstream ML/LLM consumption.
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

    def status_snapshot_str(self, sim_time_s: float) -> str:
        """
        Build a compact human-readable status line for this machine, suitable
        for periodic logging in container logs.
        """
        return (
            f"[{self.name}] t={sim_time_s:.1f}s "
            f"state={self.state.name} "
            f"running={bool(self.machine_running.get_value())} "
            f"speed={self.master_speed_pct:.1f}% "
            f"web1={int(self.web1.get_value())} "
            f"web2={int(self.web2.get_value())} "
            f"bags={int(self.bag_count.get_value())} "
            f"alarms={'ON' if self.alarms_active.get_value() else 'OFF'} "
            f"anomaly={self.current_anomaly_label}"
        )


class SimulationController:
    """
    Runs one or more MachineSimulator instances in a background loop with a
    fixed time step and optionally forwards snapshots to a logger at each
    iteration. Periodically logs a concise status summary for all machines.
    """

    def __init__(
        self,
        machines: List[MachineSimulator],
        interval: float = 1.0,
        logger=None,
        status_interval: float = 10.0,
    ):
        self.machines = machines
        self.interval = float(interval)
        self.logger = logger
        self.status_interval = float(status_interval)
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        """
        Start the background simulation loop if it is not already running.
        """
        if self._thread is None or not self._thread.is_alive():
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop, name="SimulationController", daemon=True
            )
            self._thread.start()
            logger.info(
                "SimulationController started with %d machine(s), interval=%.2fs, status_interval=%.2fs",
                len(self.machines),
                self.interval,
                self.status_interval,
            )

    def stop(self, timeout: float = 5.0) -> None:
        """
        Signal the background simulation loop to stop and wait for it to
        terminate, up to the given timeout.
        """
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            logger.info("SimulationController stopped")
            self._thread = None

    def _run_loop(self) -> None:
        """
        Internal loop that steps all machines with a fixed time step, invokes
        the optional logger, and periodically prints a status summary for all
        machines to the container logs.
        """
        sim_time_s = 0.0
        dt = self.interval
        last_status_time = 0.0

        while not self._stop_event.is_set():
            start_real = time.time()

            for m in self.machines:
                m.update(dt, sim_time_s)

            if self.logger is not None:
                self.logger.write_rows(sim_time_s, self.machines)

            if self.status_interval > 0.0 and (
                sim_time_s == 0.0 or sim_time_s - last_status_time >= self.status_interval
            ):
                logger.info("Status summary at t=%.1fs:", sim_time_s)
                for m in self.machines:
                    logger.info(m.status_snapshot_str(sim_time_s))
                last_status_time = sim_time_s

            sim_time_s += dt
            elapsed = time.time() - start_real
            sleep_time = max(0.0, dt - elapsed)
            time.sleep(sleep_time)
