import threading
import time
import random
from enum import Enum

class ProductionState(Enum):
    """Production states for the manufacturing machine"""
    STOPPED = 0
    STARTING = 1
    RUNNING = 2
    STOPPING = 3
    ERROR = 4
    MAINTENANCE = 5

class ManufacturingSimulator:
    def __init__(self, manufacturing_data, update_interval=0.5):
        self.manufacturing_data = manufacturing_data
        self.update_interval = update_interval
        self._stop_event = threading.Event()
        self.thread = None
        
        # State variables
        self.production_state = ProductionState.STOPPED
        self.machine_running = False
        self.master_speed = 0.0
        self.target_speed = 0.0
        self.bags_produced = 0
        self.web1_pos = 0
        self.web2_pos = 0
        self.roll_pos = 0.0
        
        # Production parameters
        self.bags_per_roll = 100
        self.current_roll_bags = 0
        self.speed_offset_percent = 0  # -100 to +100 %
        self.guide_belts_percent = 65  # 0-100 %
        self.dual_mode = False
        self.lay_on = False
        
        # Process control parameters
        self.spark_sensitivity = 23  # 0-100 scale
        self.tape_length = 22.0  # mm
        self.wait_offset = 11.0  # mm
        self.prepare_tape_ms = 3000.0  # ms (3 seconds)
        self.product_reg_mode = 1  # 0=Off, 1=Auto, 2=On
        self.reaction_missing_marks = 2  # 0=Stop Separation, 1=Stop Machine, 2=Alarm Only
        
        # Quality/Error tracking
        self.missing_reg_marks_count = 0
        self.ionization_fault_counter = 0
        # Default IonizationStatus is 0 (off)
        self.manufacturing_data["IonizationStatus"].set_value(0)
        self.lane_sync_error_counter = 0
        self.last_bag_time = time.time()
        
        # Chart tracking (for Master phase error and lane difference)
        self.master_phase_error_mm = 0.0  # Range: -35 to +35 mm
        self.lane_difference_mm = 0.0  # Range: -35 to +35 mm
        self.expected_bag_rate = 0.0  # bags per second
        
        # Error simulation parameters
        self.error_probability = 0.0005  # 0.05% chance per cycle
        self.quality_issue_probability = 0.01  # 1% chance
        self.ionization_fault_probability = 0.02  # 2% chance
        
    def _simulation_loop(self):
        """Main simulation loop."""
        while not self._stop_event.is_set():
            var_dict = self.manufacturing_data
            
            # Read control parameters from OPC UA tags
            machine_running_value = var_dict["MachineRunning"].get_value()
            
            # Read configuration parameters
            bags_per_roll_value = var_dict["BagsPerRoll"].get_value()
            if bags_per_roll_value > 0:
                self.bags_per_roll = bags_per_roll_value
            
            # Reset counters if BagCount is set to zero
            if var_dict["BagCount"].get_value() == 0:
                self.bags_produced = 0
                self.current_roll_bags = 0
                self.web1_pos = 0
                self.web2_pos = 0
                self.roll_pos = 0.0
                self.missing_reg_marks_count = 0
            
            # State machine logic
            self._update_production_state(machine_running_value)
            
            # Update all simulation aspects
            self._update_speeds()
            self._update_production_counters(var_dict)
            self._update_axis_values(var_dict)
            self._update_web_tracking(var_dict)
            self._update_process_parameters(var_dict)
            self._update_quality_monitoring(var_dict)
            self._check_for_errors(var_dict)
            
            time.sleep(self.update_interval)
    
    def _update_production_state(self, machine_running_cmd):
        """Update the production state machine."""
        current_state = self.production_state
        
        # Handle state transitions
        if current_state == ProductionState.STOPPED:
            if machine_running_cmd:
                self.production_state = ProductionState.STARTING
                self.machine_running = True
                self.target_speed = 100.0
                print("Machine STARTING...")
                
        elif current_state == ProductionState.STARTING:
            if not machine_running_cmd:
                self.production_state = ProductionState.STOPPING
                self.target_speed = 0.0
            elif self.master_speed >= (45.0 if not self.lay_on else 95.0):
                self.production_state = ProductionState.RUNNING
                print("Machine RUNNING at full speed")
                
        elif current_state == ProductionState.RUNNING:
            if not machine_running_cmd:
                self.production_state = ProductionState.STOPPING
                self.target_speed = 0.0
                print("Machine STOPPING...")
                
        elif current_state == ProductionState.STOPPING:
            if machine_running_cmd and self.master_speed < 10.0:
                # Restart requested
                self.production_state = ProductionState.STARTING
                self.target_speed = 100.0
            elif self.master_speed <= 0.0:
                self.production_state = ProductionState.STOPPED
                self.machine_running = False
                print("Machine STOPPED")
                
        elif current_state == ProductionState.ERROR:
            # Clear error if speed is zero and command is off
            if not machine_running_cmd and self.master_speed <= 0.0:
                self.production_state = ProductionState.STOPPED
                self.machine_running = False
                print("Error cleared, machine STOPPED")
    
    def _update_speeds(self):
        """Update speed ramping and control."""
        # LayOn OFF limits maximum speed (safety feature)
        max_speed_limit = 50.0 if not self.lay_on else 100.0
        
        # Smooth speed ramping
        if self.production_state == ProductionState.STARTING:
            # Slower ramp up for realistic startup
            self.master_speed = min(self.master_speed + 1.5, min(self.target_speed, max_speed_limit))
        elif self.production_state == ProductionState.STOPPING or self.production_state == ProductionState.ERROR:
            # Faster emergency stop for errors
            ramp_rate = 5.0 if self.production_state == ProductionState.ERROR else 2.5
            self.master_speed = max(self.master_speed - ramp_rate, 0.0)
        elif self.production_state == ProductionState.RUNNING:
            # Normal operation with slight variations
            target_running_speed = max_speed_limit - 5.0  # Run 5% below limit
            self.master_speed += random.uniform(-0.5, 0.5)
            self.master_speed = max(target_running_speed - 5.0, min(max_speed_limit, self.master_speed))
        
        # Clamp speed (respecting LayOn limit)
        self.master_speed = max(0.0, min(max_speed_limit, self.master_speed))
    
    def _update_production_counters(self, var_dict):
        """Update bag production and roll tracking."""
        var_dict["AxisMaster"].set_value(int(self.master_speed))
        
        # Production only happens when running at good speed
        # Adjusted threshold for LayOn OFF (45% vs 90%)
        speed_threshold = 40.0 if not self.lay_on else 90.0
        if self.production_state == ProductionState.RUNNING and self.master_speed > speed_threshold:
            # Calculate expected bag rate (bags per second based on speed)
            # Assume 100% speed = 1 bag per second (60 bags/min) per lane
            base_bag_rate = (self.master_speed / 100.0) * 1.0
            
            # Dual mode doubles production capacity
            self.expected_bag_rate = base_bag_rate * (2 if self.dual_mode else 1)
            
            # Probabilistic bag production based on speed and interval
            bag_probability = self.expected_bag_rate * self.update_interval
            
            if random.random() < bag_probability:
                self.bags_produced += 1
                self.current_roll_bags += 1
                self.last_bag_time = time.time()
                var_dict["BagCount"].set_value(self.bags_produced)
                
                # Check if roll is complete
                if self.current_roll_bags >= self.bags_per_roll:
                    print(f"Roll complete! {self.current_roll_bags} bags produced")
                    self.current_roll_bags = 0
    
    def _update_axis_values(self, var_dict):
        """Update all axis speeds with realistic synchronization."""
        base_speed = self.master_speed
        
        # Read speed offset percentage from OPC UA (user can adjust)
        speed_offset_value = var_dict["SpeedOffset"].get_value()
        if isinstance(speed_offset_value, (int, float)):
            self.speed_offset_percent = speed_offset_value
        
        # Apply speed offset as percentage
        speed_adjustment = (self.speed_offset_percent / 100.0) * base_speed
        effective_speed = base_speed + speed_adjustment
        
        # Separation nip - slightly ahead of master (around 24% in your UI)
        separation_target = effective_speed * 0.24 if base_speed > 0 else 0
        separation_variation = random.uniform(-0.5, 0.5) if base_speed > 0 else 0
        var_dict["AxisSeparationNip"].set_value(
            max(0, separation_target + separation_variation)
        )
        
        # Infeed nips - behavior depends on DualMode
        # In dual mode: both lanes operate independently
        # In single mode: only left lane operates
        infeed_variation_left = random.uniform(-0.3, 0.3) if base_speed > 0 else 0
        infeed_variation_right = random.uniform(-0.3, 0.3) if base_speed > 0 else 0
        
        if self.dual_mode:
            # Dual mode: both lanes active
            infeed_left = max(0, (effective_speed * 0.12) + infeed_variation_left)
            infeed_right = max(0, (effective_speed * 0.14) + infeed_variation_right)
        else:
            # Single mode: only left lane active
            infeed_left = max(0, (effective_speed * 0.13) + infeed_variation_left)
            infeed_right = 0.0
        
        var_dict["AxisInfeedNipLeft"].set_value(infeed_left)
        var_dict["AxisInfeedNipRight"].set_value(infeed_right)
        var_dict["AxisInfeedNip"].set_value((infeed_left + infeed_right) / 2 if self.dual_mode else infeed_left)
        
        # Calculate lane difference in mm (for chart: -35 to +35 mm range)
        # Only matters in dual mode
        if self.dual_mode:
            lane_diff_raw = infeed_left - infeed_right
            # Scale to mm representation
            self.lane_difference_mm = lane_diff_raw * 2.0  # Scale factor for realistic mm values
            self.lane_difference_mm = max(-35.0, min(35.0, self.lane_difference_mm))
            
            var_dict["DiffBetwLanes"].set_value(int(abs(lane_diff_raw) * 10) / 10.0)
            
            # Track excessive lane difference (only in dual mode)
            if abs(lane_diff_raw) > 2.0 and base_speed > 50:
                self.lane_sync_error_counter += 1
            else:
                self.lane_sync_error_counter = max(0, self.lane_sync_error_counter - 1)
        else:
            # Single mode: no lane difference
            self.lane_difference_mm = 0.0
            var_dict["DiffBetwLanes"].set_value(0.0)
            self.lane_sync_error_counter = 0
        
        # Winding belts - percentage of master (around 20% and 15-14% in your UI)
        winding_variation_left = random.uniform(-0.2, 0.2) if base_speed > 0 else 0
        winding_variation_right = random.uniform(-0.2, 0.2) if base_speed > 0 else 0
        
        winding_left = max(0, (effective_speed * 0.15) + winding_variation_left)
        winding_right = max(0, (effective_speed * 0.14) + winding_variation_right)
        
        var_dict["AxisWindingBeltLeft"].set_value(winding_left)
        var_dict["AxisWindingBeltRight"].set_value(winding_right)
        var_dict["AxisWindingBelt"].set_value((winding_left + winding_right) / 2)
    
    def _update_web_tracking(self, var_dict):
        """Update web position counters and roll tracking."""
        if self.master_speed > 10:
            # Web speed in mm per update cycle
            # Assume 100% speed = 1000 mm/s
            web_increment = (self.master_speed / 100.0) * 1000.0 * self.update_interval
            
            # LayOn affects web tracking accuracy
            # When LayOn is OFF, webs drift more and tracking is less accurate
            if self.lay_on:
                # LayOn engaged: normal tracking
                web1_variation = random.uniform(-5, 5)
                web2_variation = random.uniform(-5, 5)
            else:
                # LayOn disengaged: more drift and variation
                web1_variation = random.uniform(-15, 15)
                web2_variation = random.uniform(-15, 15)
            
            # In dual mode, both webs track independently
            # In single mode, only web1 is active
            if self.dual_mode:
                self.web1_pos += int(web_increment + web1_variation)
                self.web2_pos += int(web_increment + web2_variation)
            else:
                self.web1_pos += int(web_increment + web1_variation)
                # Web2 not active in single mode
            
            var_dict["Web1"].set_value(self.web1_pos)
            var_dict["Web2"].set_value(self.web2_pos if self.dual_mode else 0)
            
            # Roll position tracking (in mm)
            self.roll_pos += web_increment
            var_dict["OnRollPosMM"].set_value(int(self.roll_pos))
            
            # Roll speed in mm/s
            current_speed_mms = (self.master_speed / 100.0) * 1000.0
            var_dict["OnRollPosMMs"].set_value(int(current_speed_mms))
            
            # Chuck speeds (rotational)
            # Scale appropriately based on speed (40 RPM at 100% from your UI)
            chuck_rpm = (self.master_speed / 100.0) * 40.0
            var_dict["ChuckSpeedRPM"].set_value(int(chuck_rpm))
            var_dict["ChuckSpeedMMs"].set_value(int(current_speed_mms / 100.0))  # Scaled down for mm/s
        else:
            var_dict["OnRollPosMMs"].set_value(0)
            var_dict["ChuckSpeedRPM"].set_value(0)
            var_dict["ChuckSpeedMMs"].set_value(0)
    
    def _update_process_parameters(self, var_dict):
        """Update process control parameters."""
        
        # Read user-configurable parameters from OPC UA
        dual_mode_value = var_dict["DualMode"].get_value()
        self.dual_mode = bool(dual_mode_value)
        
        lay_on_value = var_dict["LayOn"].get_value()
        self.lay_on = bool(lay_on_value)
        
        guide_belts_value = var_dict["GuideBelts"].get_value()
        if isinstance(guide_belts_value, (int, float)):
            self.guide_belts_percent = int(guide_belts_value)
        
        spark_sens_value = var_dict["SparkSensitivity"].get_value()
        if isinstance(spark_sens_value, (int, float)):
            self.spark_sensitivity = int(max(0, min(100, spark_sens_value)))
        
        tape_length_value = var_dict["TapeLength"].get_value()
        if isinstance(tape_length_value, (int, float)) and tape_length_value > 0:
            self.tape_length = float(tape_length_value)
        
        wait_offset_value = var_dict["WaitOffset"].get_value()
        if isinstance(wait_offset_value, (int, float)):
            self.wait_offset = float(wait_offset_value)
        
        prepare_tape_value = var_dict["PrepareTapeMs"].get_value()
        if isinstance(prepare_tape_value, (int, float)) and prepare_tape_value > 0:
            self.prepare_tape_ms = float(prepare_tape_value)
        
        product_reg_value = var_dict["ProductRegMode"].get_value()
        if isinstance(product_reg_value, (int, float)):
            self.product_reg_mode = int(product_reg_value)  # 0=Off, 1=Auto, 2=On
        
        # IonizationStatus is only updated by user, do not overwrite unless changed
        user_ionization_status = var_dict["IonizationStatus"].get_value()
        # Accept only 0 or 1
        new_status = 1 if bool(user_ionization_status) else 0
        current_status = var_dict["IonizationStatus"].get_value()
        if current_status != new_status:
            var_dict["IonizationStatus"].set_value(new_status)
            if new_status == 0:
                self.ionization_fault_counter = 0
        
        # Always update these values (write back to OPC UA)
        var_dict["SparkSensitivity"].set_value(self.spark_sensitivity)
        var_dict["TapeLength"].set_value(self.tape_length)
        var_dict["WaitOffset"].set_value(self.wait_offset)
        var_dict["PrepareTapeMs"].set_value(self.prepare_tape_ms)
        var_dict["GuideBelts"].set_value(self.guide_belts_percent)
        var_dict["SpeedOffset"].set_value(self.speed_offset_percent)
        
        # Calculate and update master product phase error for chart (range: -35 to +35 mm)
        # This represents phase/timing error in the production process
        if self.production_state == ProductionState.RUNNING:
            # Small random drift with occasional spikes
            phase_drift = random.uniform(-0.5, 0.5)
            if random.random() < 0.05:  # 5% chance of spike
                phase_drift += random.uniform(-5, 5)
            
            self.master_phase_error_mm += phase_drift
            self.master_phase_error_mm = max(-35.0, min(35.0, self.master_phase_error_mm))
            
            # Gradually return to zero
            if abs(self.master_phase_error_mm) > 0.1:
                self.master_phase_error_mm *= 0.95
        else:
            # Reset when stopped
            self.master_phase_error_mm = 0.0
        
        var_dict["MasterProdPhaseError"].set_value(int(self.master_phase_error_mm))
    
    def _update_quality_monitoring(self, var_dict):
        """Monitor quality metrics and detect issues."""
        if self.production_state == ProductionState.RUNNING:
            # Missing registration marks detection
            # LayOn OFF increases quality issues significantly
            quality_issue_rate = self.quality_issue_probability
            if not self.lay_on:
                quality_issue_rate *= 5  # 5x more quality issues when LayOn is OFF
            
            if random.random() < quality_issue_rate:
                self.missing_reg_marks_count += 1
                var_dict["MissingRegMarks"].set_value(self.missing_reg_marks_count)
                if self.missing_reg_marks_count % 10 == 0:
                    print(f"Quality Alert: {self.missing_reg_marks_count} missing registration marks")
        
        var_dict["MissingRegMarks"].set_value(self.missing_reg_marks_count)
    
    def _check_for_errors(self, var_dict):
        """Check for error conditions and trigger alarms."""
        error_detected = False
        error_reason = ""
        
        # Check for critical errors during running
        if self.production_state == ProductionState.RUNNING:
            # Random system error
            if random.random() < self.error_probability:
                error_detected = True
                error_reason = "Random system fault"
            
            # Lane synchronization error (only in dual mode)
            if self.dual_mode and self.lane_sync_error_counter > 50:
                error_detected = True
                error_reason = "Lane synchronization lost"
            
            # Ionization critical fault
            if self.ionization_fault_counter > 20:
                error_detected = True
                error_reason = "Ionization system failure"
            
            # Missing marks threshold (more sensitive when LayOn is OFF)
            missing_marks_threshold = 50 if not self.lay_on else 100
            if self.missing_reg_marks_count > missing_marks_threshold:
                error_detected = True
                error_reason = "Excessive missing registration marks"
        
        # Set error state and alarms
        if error_detected:
            self.production_state = ProductionState.ERROR
            self.target_speed = 0.0
            var_dict["MasterProdPhaseError"].set_value(1)
            var_dict["AlarmsActive"].set_value(True)
            var_dict["AlarmsUnacknowledged"].set_value(True)
            print(f"ERROR DETECTED: {error_reason}")
        else:
            # Clear phase error if no issues
            if self.production_state != ProductionState.ERROR:
                var_dict["MasterProdPhaseError"].set_value(0)
        
        # Clear alarms if acknowledged (speed is zero and no errors)
        if self.master_speed <= 0.0 and not error_detected:
            if random.random() < 0.1:  # Simulate operator acknowledgment
                var_dict["AlarmsActive"].set_value(False)
                var_dict["AlarmsUnacknowledged"].set_value(False)
    
    def start(self):
        """Start the simulation thread."""
        if self.thread is None or not self.thread.is_alive():
            self._stop_event.clear()
            self.thread = threading.Thread(target=self._simulation_loop, daemon=True)
            self.thread.start()
            print(f"ManufacturingSimulator started (updating every {self.update_interval}s)")
    
    def stop(self, timeout=5.0):
        """Stop the simulation thread."""
        self._stop_event.set()
        if self.thread is not None:
            self.thread.join(timeout=timeout)
            print("ManufacturingSimulator stopped")
            self.thread = None
