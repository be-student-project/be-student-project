"""
Measurement backend for optimization episodes.

Provides integration with the OPC UA simulator and anomaly detection engine
to apply setpoints, collect telemetry, and compute episode metrics.

Uses the same OPC UA patterns as the Streamer and Advisor components for
consistency with the rest of the codebase.
"""

from __future__ import annotations

import logging
import os
import socket
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from opcua import Client, ua

try:
    from config import (
        OPCUA_ENDPOINT,
        OPCUA_NS_INDEX,
        OPCUA_EQUIPMENT,
        FEATURES,
    )
except ImportError:
    # Fallback for standalone usage
    OPCUA_ENDPOINT = os.getenv("OPCUA_ENDPOINT", "opc.tcp://localhost:4840")
    OPCUA_NS_INDEX = int(os.getenv("OPCUA_NS_INDEX", "2"))
    OPCUA_EQUIPMENT = ["Machine1"]
    FEATURES = []

from .models import EpisodeMetrics, EpisodeResult
from .reward import compute_reward

logger = logging.getLogger("insight.optimization.backend")


# Default baseline setpoints for the simulator
DEFAULT_BASELINE_SETPOINTS: Dict[str, float] = {
    "ChuckSpeedRPM": 100.0,
    "AxisInfeedNip": 50.0,
    "AxisSeparationNip": 50.0,
    "AxisWindingBelt": 50.0,
    "Web1": 100.0,
    "Web2": 100.0,
    "DualMode": 1.0,  # 0=single lane, 1=dual lane
    "LayOn": 1.0,     # 0=off, 1=on
    "TapeLength": 100.0,  # mm
    "WaitOffset": 50.0,   # mm
}

# Default safety limits for setpoints
DEFAULT_SAFETY_LIMITS: Dict[str, Dict[str, float]] = {
    "ChuckSpeedRPM": {"min": 50.0, "max": 200.0},
    "AxisInfeedNip": {"min": 20.0, "max": 100.0},
    "AxisSeparationNip": {"min": 20.0, "max": 100.0},
    "AxisWindingBelt": {"min": 20.0, "max": 100.0},
    "Web1": {"min": 50.0, "max": 150.0},
    "Web2": {"min": 50.0, "max": 150.0},
    "DualMode": {"min": 0.0, "max": 1.0},     # Boolean-like: 0 or 1
    "LayOn": {"min": 0.0, "max": 1.0},        # Boolean-like: 0 or 1
    "TapeLength": {"min": 50.0, "max": 200.0},  # Tape length in mm
    "WaitOffset": {"min": 0.0, "max": 100.0},   # Wait offset in mm
}

# Mapping from setpoint names to their OPC UA group
# Format: tag_name -> (group, variant_type)
TAG_GROUP_MAP: Dict[str, tuple[str, Any]] = {
    # Winding group
    "ChuckSpeedRPM": ("Winding", ua.VariantType.Double),
    "OnRollPosMM": ("Winding", ua.VariantType.Double),
    # Axes group
    "AxisInfeedNip": ("Axes", ua.VariantType.Double),
    "AxisInfeedNipLeft": ("Axes", ua.VariantType.Double),
    "AxisInfeedNipRight": ("Axes", ua.VariantType.Double),
    "AxisSeparationNip": ("Axes", ua.VariantType.Double),
    "AxisWindingBelt": ("Axes", ua.VariantType.Double),
    "AxisWindingBeltLeft": ("Axes", ua.VariantType.Double),
    "AxisWindingBeltRight": ("Axes", ua.VariantType.Double),
    # Sensors group
    "Web1": ("Sensors", ua.VariantType.Int32),
    "Web2": ("Sensors", ua.VariantType.Int32),
    "DiffBetwLanes": ("Sensors", ua.VariantType.Int16),
    # Production group
    "DualMode": ("Production", ua.VariantType.Boolean),
    "LayOn": ("Production", ua.VariantType.Boolean),
    "SpeedOffset": ("Production", ua.VariantType.Double),
    # Recipe group
    "TapeLength": ("Recipe", ua.VariantType.Double),
    "WaitOffset": ("Recipe", ua.VariantType.Double),
    "PrepareTapeMs": ("Recipe", ua.VariantType.Double),
}

# Tags to read for telemetry (tag_name -> group)
TELEMETRY_TAGS: Dict[str, str] = {
    # Production
    "MachineRunning": "Production",
    "BagCount": "Production",
    "AxisMaster": "Production",
    "MasterProdPhaseError": "Production",
    "DualMode": "Production",
    "LayOn": "Production",
    # Axes
    "AxisInfeedNip": "Axes",
    "AxisInfeedNipLeft": "Axes",
    "AxisInfeedNipRight": "Axes",
    "AxisSeparationNip": "Axes",
    "AxisWindingBelt": "Axes",
    # Winding
    "ChuckSpeedRPM": "Winding",
    "OnRollPosMM": "Winding",
    "OnRollPosMMs": "Winding",
    "ChuckSpeedMMs": "Winding",
    # Sensors
    "Web1": "Sensors",
    "Web2": "Sensors",
    "DiffBetwLanes": "Sensors",
    "MissingRegMarks": "Sensors",
    "IonizationStatus": "Sensors",
    "GuideBelts": "Sensors",
    # Recipe
    "TapeLength": "Recipe",
    "WaitOffset": "Recipe",
    # Alarms
    "AlarmsActive": "Alarms",
    "AlarmsUnacknowledged": "Alarms",
}


def _parse_endpoint(url: str) -> Tuple[str, int]:
    """Parse an OPC UA endpoint URL into host and port."""
    u = urlparse(url)
    host = u.hostname or ""
    port = u.port or 4840
    return host, port


def _host_resolves(host: str, port: int) -> bool:
    """Check whether a host:port is DNS-resolvable."""
    try:
        socket.getaddrinfo(host, port)
        return True
    except OSError:
        return False


class OpcuaEpisodeBackend:
    """
    Backend for running optimization episodes against an OPC UA simulator.

    Connects to the simulator, applies setpoints, collects telemetry during
    the episode window, and computes aggregated metrics including anomaly
    scores from the provided engine.

    Uses browse path traversal consistent with Streamer and Advisor:
        Objects/Machines/MachineN/<Group>/<TagName>
    """

    def __init__(
        self,
        endpoint: Optional[str] = None,
        engine: Any = None,
        equipment_id: Optional[str] = None,
        ns_index: Optional[int] = None,
        baseline_setpoints: Optional[Dict[str, float]] = None,
        safety_limits: Optional[Dict[str, Dict[str, float]]] = None,
        use_discovered_params: bool = True, # Whether to discover writable params from OPC UA server VERY IMPORTANT
    ):
        """
        Initialize the backend.

        Parameters
        ----------
        endpoint :
            OPC UA server endpoint URL. Defaults to OPCUA_ENDPOINT from config.
        engine :
            Anomaly detection engine with score_batch() method, or None.
        equipment_id :
            Equipment identifier in the simulator. Defaults to first in OPCUA_EQUIPMENT.
        ns_index :
            OPC UA namespace index. Defaults to OPCUA_NS_INDEX from config.
        baseline_setpoints :
            Reference setpoints for computing change penalties.
        safety_limits :
            Per-variable min/max bounds for clipping setpoints.
        use_discovered_params :
            If True, attempt to discover writable parameters from OPC UA server
            and merge with hardcoded defaults. If False, use only hardcoded values.
        """
        self.endpoint = endpoint or OPCUA_ENDPOINT
        self.engine = engine
        self.equipment_id = equipment_id or (OPCUA_EQUIPMENT[0] if OPCUA_EQUIPMENT else "Machine1")
        self.ns_index = ns_index if ns_index is not None else OPCUA_NS_INDEX
        self.baseline_setpoints = baseline_setpoints or DEFAULT_BASELINE_SETPOINTS
        self.safety_limits = safety_limits or DEFAULT_SAFETY_LIMITS
        self.use_discovered_params = use_discovered_params
        self._client: Optional[Client] = None
        self._connected = False
        # Cache for discovered nodes: (group, tag_name) -> node
        self._node_cache: Dict[Tuple[str, str], Any] = {}
        self._machines_folder: Optional[Any] = None
        self._equipment_node: Optional[Any] = None

    def is_endpoint_available(self) -> bool:
        """Check if the OPC UA endpoint is DNS-resolvable."""
        host, port = _parse_endpoint(self.endpoint)
        return _host_resolves(host, port)

    def wait_for_endpoint(self, timeout_s: float = 60.0, poll_interval_s: float = 2.0) -> bool:
        """
        Wait for the OPC UA endpoint to become available.

        Parameters
        ----------
        timeout_s :
            Maximum time to wait in seconds.
        poll_interval_s :
            Interval between availability checks.

        Returns
        -------
        bool
            True if endpoint became available, False if timeout.
        """
        start = time.monotonic()
        host, port = _parse_endpoint(self.endpoint)

        while time.monotonic() - start < timeout_s:
            if _host_resolves(host, port):
                logger.info("OPC UA endpoint available: %s", self.endpoint)
                return True
            logger.debug("Waiting for OPC UA endpoint: %s", self.endpoint)
            time.sleep(poll_interval_s)

        logger.warning("Timeout waiting for OPC UA endpoint: %s", self.endpoint)
        return False

    def connect(self, wait_for_available: bool = True) -> None:
        """
        Connect to the OPC UA server and discover nodes.

        Parameters
        ----------
        wait_for_available :
            If True, wait for the endpoint to become DNS-resolvable before
            attempting to connect (like Advisor behavior).
        """
        # Always attempt to connect, even if already connected
        # This handles cases where the connection was broken
        if self._connected and self._client:
            try:
                # Try a simple operation to check if connection is alive
                self._client.get_root_node()
                return  # Connection is still good
            except Exception:
                # Connection is broken, disconnect and reconnect
                self.disconnect()

        if wait_for_available and not self.is_endpoint_available():
            if not self.wait_for_endpoint():
                raise ConnectionError(f"OPC UA endpoint not available: {self.endpoint}")

        self._client = Client(self.endpoint)
        try:
            self._client.connect()
            self._connected = True
            logger.info("Connected to OPC UA server: %s", self.endpoint)
            # Discover and cache the equipment node
            self._discover_nodes()
            # Attempt to discover and merge writable parameters
            self.merge_discovered_with_defaults()
        except Exception as e:
            logger.error("Failed to connect to OPC UA server: %s", e)
            raise

    def _discover_nodes(self) -> None:
        """Discover Machines folder and equipment node using browse path."""
        if not self._client:
            return

        try:
            root = self._client.get_root_node()
            self._machines_folder = root.get_child(
                ["0:Objects", f"{self.ns_index}:Machines"]
            )
            self._equipment_node = self._machines_folder.get_child(
                [f"{self.ns_index}:{self.equipment_id}"]
            )
            logger.info("Discovered equipment node: %s", self.equipment_id)
        except Exception as e:
            logger.warning("Failed to discover equipment node: %s", e)
            self._machines_folder = None
            self._equipment_node = None

    def discover_writable_parameters(self) -> Dict[str, Dict[str, Any]]:
        """
        Browse the equipment node tree and discover all writable variables.
        
        Returns
        -------
        Dict[str, Dict[str, Any]]
            Mapping of tag names to metadata:
            {
                "tag_name": {
                    "group": "GroupName",
                    "data_type": ua.VariantType,
                    "current_value": value,
                    "writable": True,
                    "node_id": "ns=2;s=Machine1.Group.Tag"
                }
            }
        """
        if not self._client or not self._equipment_node:
            logger.warning("Cannot discover parameters: not connected or equipment node not found")
            return {}

        writable_params = {}
        
        try:
            # Browse all child nodes (groups) of the equipment
            for group_node in self._equipment_node.get_children():
                try:
                    group_name = group_node.get_browse_name().Name
                    
                    # Skip special nodes like Advisor, Optimizer, Anomalies
                    if group_name in ("Advisor", "Optimizer", "Anomalies", "Suggestions"):
                        continue
                    
                    # Browse variables within this group
                    for var_node in group_node.get_children():
                        try:
                            tag_name = var_node.get_browse_name().Name
                            
                            # Check AccessLevel attribute (bit 1 = CurrentWrite)
                            access_level_attr = var_node.get_attribute(ua.AttributeIds.AccessLevel)
                            access_level = access_level_attr.Value.Value if access_level_attr.Value else 0
                            
                            is_writable = bool(access_level & 0x02)  # Check writable bit
                            
                            if is_writable:
                                # Get data type
                                data_type_node = var_node.get_data_type()
                                data_type = var_node.get_data_type_as_variant_type()
                                
                                # Get current value
                                try:
                                    current_value = var_node.get_value()
                                except Exception:
                                    current_value = None
                                
                                writable_params[tag_name] = {
                                    "group": group_name,
                                    "data_type": data_type,
                                    "data_type_name": str(data_type),
                                    "current_value": current_value,
                                    "writable": is_writable,
                                    "node_id": str(var_node.nodeid)
                                }
                                
                                logger.debug(
                                    "Discovered writable parameter: %s.%s (type=%s, value=%s)",
                                    group_name, tag_name, data_type, current_value
                                )
                                
                        except Exception as e:
                            logger.debug("Failed to inspect variable %s: %s", tag_name if 'tag_name' in locals() else '?', e)
                            continue
                            
                except Exception as e:
                    logger.debug("Failed to inspect group %s: %s", group_name if 'group_name' in locals() else '?', e)
                    continue
                    
        except Exception as e:
            logger.error("Failed to discover writable parameters: %s", e)
            
        logger.info("Discovered %d writable parameters", len(writable_params))
        return writable_params

    def infer_safety_limits_from_discovered(
        self, 
        discovered_params: Dict[str, Dict[str, Any]], 
        default_margin: float = 0.5
    ) -> Dict[str, Dict[str, float]]:
        """
        Infer safety limits from discovered parameters.
        
        Parameters
        ----------
        discovered_params :
            Output from discover_writable_parameters()
        default_margin :
            Percentage margin for numeric types (0.5 = ±50% of current value)
            
        Returns
        -------
        Dict[str, Dict[str, float]]
            Safety limits in format: {"tag_name": {"min": x, "max": y}}
        """
        limits = {}
        
        for tag_name, metadata in discovered_params.items():
            data_type = metadata.get("data_type")
            current_value = metadata.get("current_value")
            
            if data_type == ua.VariantType.Boolean:
                limits[tag_name] = {"min": 0.0, "max": 1.0}
                
            elif data_type in (ua.VariantType.Double, ua.VariantType.Float):
                if current_value is not None and current_value > 0:
                    limits[tag_name] = {
                        "min": max(0.0, current_value * (1 - default_margin)),
                        "max": current_value * (1 + default_margin)
                    }
                else:
                    # Fallback for zero or negative values
                    limits[tag_name] = {"min": 0.0, "max": 200.0}
                    
            elif data_type in (ua.VariantType.Int16, ua.VariantType.Int32, ua.VariantType.Int64):
                if current_value is not None:
                    margin = int(abs(current_value) * default_margin)
                    limits[tag_name] = {
                        "min": float(max(0, current_value - margin)),
                        "max": float(current_value + margin)
                    }
                else:
                    limits[tag_name] = {"min": 0.0, "max": 200.0}
                    
        return limits

    def merge_discovered_with_defaults(self) -> None:
        """
        Discover writable parameters and merge with hardcoded defaults.
        
        This provides backward compatibility while enabling dynamic discovery.
        Discovered parameters are merged into baseline_setpoints and safety_limits.
        """
        if not self.use_discovered_params or not self._connected:
            logger.info("Skipping parameter discovery (disabled or not connected)")
            return
            
        try:
            discovered = self.discover_writable_parameters()
            
            if not discovered:
                logger.info("No writable parameters discovered, using defaults only")
                return
                
            # Merge discovered safety limits with defaults
            discovered_limits = self.infer_safety_limits_from_discovered(discovered)
            
            for tag_name, limits in discovered_limits.items():
                if tag_name not in self.safety_limits:
                    self.safety_limits[tag_name] = limits
                    logger.info("Added discovered parameter: %s (limits: %s)", tag_name, limits)
                    
            # Merge discovered baseline setpoints with defaults
            for tag_name, metadata in discovered.items():
                if tag_name not in self.baseline_setpoints:
                    current_value = metadata.get("current_value")
                    if current_value is not None:
                        self.baseline_setpoints[tag_name] = float(current_value)
                        logger.info("Added discovered baseline: %s = %s", tag_name, current_value)
                        
            # Update TAG_GROUP_MAP for discovered parameters
            for tag_name, metadata in discovered.items():
                if tag_name not in TAG_GROUP_MAP:
                    TAG_GROUP_MAP[tag_name] = (metadata["group"], metadata["data_type"])
                    
            logger.info(
                "Merged discovered parameters: %d total setpoints, %d total limits",
                len(self.baseline_setpoints),
                len(self.safety_limits)
            )
            
        except Exception as e:
            logger.warning("Failed to discover and merge parameters: %s", e)

    def disconnect(self) -> None:
        """Disconnect from the OPC UA server."""
        if self._client and self._connected:
            try:
                self._client.disconnect()
            except Exception:
                pass
            self._connected = False
            self._node_cache.clear()
            self._machines_folder = None
            self._equipment_node = None
            logger.info("Disconnected from OPC UA server")

    def set_parameter_value(self, parameter: str, value: float) -> bool:
        """
        Set a parameter value via OPC UA using dynamic node discovery.
        
        This method dynamically finds the parameter in the OPC UA tree
        rather than relying on hardcoded mappings. Supports:
        - Regular machine parameters (in any group folder)
        - Special Optimizer parameters like OptimizationEnabled
        
        Args:
            parameter: Parameter name to set
            value: Value to set (will be converted to appropriate type)
            
        Returns:
            True if successful, False otherwise
        """
        if not self._connected:
            logger.error("Cannot set parameter: not connected to OPC UA server")
            return False

        try:
            # Check if it's an Optimizer parameter (special folder)
            if parameter in ("OptimizationEnabled", "SuggestionAvailable", "TargetTag", 
                            "TargetID", "SuggestedValue", "SuggestionMessage"):
                return self._set_optimizer_parameter(parameter, value)
            
            # Dynamic discovery: search for the parameter in all groups
            node, data_type = self._find_parameter_node(parameter)
            
            if node is None:
                # Fallback to TAG_GROUP_MAP if dynamic discovery fails
                if parameter in TAG_GROUP_MAP:
                    group, variant_type = TAG_GROUP_MAP[parameter]
                    node = self._get_node(group, parameter)
                    data_type = variant_type
                
                if node is None:
                    logger.error(f"Could not find node for parameter {parameter}")
                    return False
            
            # Convert value to appropriate type based on discovered data type
            typed_value = self._convert_value(value, data_type)
            
            node.set_value(ua.Variant(typed_value, data_type))
            logger.info(f"Set {parameter} = {typed_value} (type={data_type})")
            return True
                
        except Exception as e:
            logger.exception(f"Failed to set parameter {parameter}: {e}")
            return False

    def _find_parameter_node(self, parameter: str) -> Tuple[Any, Any]:
        """
        Dynamically find a parameter node by browsing the OPC UA tree.
        
        Returns:
            Tuple of (node, data_type) or (None, None) if not found
        """
        if not self._equipment_node:
            return None, None
            
        try:
            # Browse all group folders under the equipment
            for group_node in self._equipment_node.get_children():
                group_name = group_node.get_browse_name().Name
                
                # Skip special folders
                if group_name in ("Advisor", "Optimizer", "Anomalies", "Suggestions"):
                    continue
                
                # Search for the parameter in this group
                for var_node in group_node.get_children():
                    tag_name = var_node.get_browse_name().Name
                    
                    if tag_name == parameter:
                        # Found it! Get its data type
                        data_type = var_node.get_data_type_as_variant_type()
                        logger.debug(f"Found {parameter} in {group_name} (type={data_type})")
                        return var_node, data_type
                        
        except Exception as e:
            logger.debug(f"Error during dynamic parameter search: {e}")
            
        return None, None

    def _convert_value(self, value: float, data_type: Any) -> Any:
        """Convert a float value to the appropriate type for OPC UA."""
        if data_type == ua.VariantType.Boolean:
            return bool(value)
        elif data_type in (ua.VariantType.Int16, ua.VariantType.Int32, ua.VariantType.Int64,
                          ua.VariantType.UInt16, ua.VariantType.UInt32, ua.VariantType.UInt64):
            return int(value)
        elif data_type in (ua.VariantType.Float, ua.VariantType.Double):
            return float(value)
        else:
            # Default to float for unknown types
            return float(value)

    def _set_optimizer_parameter(self, parameter: str, value: Any) -> bool:
        """
        Set a parameter in the Optimizer folder.
        
        Dynamically determines the correct data type from the OPC UA node.
        """
        if not self._equipment_node:
            logger.error("Cannot set Optimizer parameter: equipment node not found")
            return False
        
        try:
            optimizer = self._find_child_by_name(self._equipment_node, "Optimizer")
            param_node = self._find_child_by_name(optimizer, parameter)
            
            # Get the actual data type from the node
            data_type = param_node.get_data_type_as_variant_type()
            typed_value = self._convert_value(float(value) if not isinstance(value, bool) else value, data_type)
            
            param_node.set_value(ua.Variant(typed_value, data_type))
            logger.info(f"Set Optimizer.{parameter} = {typed_value} (type={data_type})")
            return True
            
        except KeyError as e:
            logger.error(f"Could not find Optimizer parameter {parameter}: {e}")
            return False
        except Exception as e:
            logger.exception(f"Failed to set Optimizer parameter {parameter}: {e}")
            return False

    def _clip_setpoints(self, setpoints: Dict[str, float]) -> Dict[str, float]:
        """Clip setpoints to safety limits."""
        clipped = {}
        for name, value in setpoints.items():
            if name in self.safety_limits:
                limits = self.safety_limits[name]
                value = max(limits["min"], min(limits["max"], value))
            clipped[name] = value
        return clipped

    def _find_child_by_name(self, parent: Any, name: str) -> Any:
        """
        Find a direct child node of parent by its BrowseName.Name.
        Same pattern as Streamer and Advisor.
        """
        for child in parent.get_children():
            try:
                bname = child.get_browse_name().Name
            except Exception:
                continue
            if bname == name:
                return child
        raise KeyError(f"Child node not found: {name}")

    def _get_node(self, group: str, tag_name: str) -> Any:
        """
        Get an OPC UA node by group and tag name using browse path traversal.

        Uses caching for performance. Falls back to string NodeIds if browse
        path fails.
        """
        cache_key = (group, tag_name)
        if cache_key in self._node_cache:
            return self._node_cache[cache_key]

        if not self._client:
            raise RuntimeError("Not connected to OPC UA server")

        node = None

        # Try browse path first (consistent with Streamer/Advisor)
        if self._equipment_node is not None:
            try:
                group_node = self._find_child_by_name(self._equipment_node, group)
                node = self._find_child_by_name(group_node, tag_name)
            except Exception:
                pass

        # Fallback to string NodeId (for compatibility)
        if node is None:
            try:
                node_id_str = f"{self.equipment_id}.{group}.{tag_name}"
                node_id = ua.NodeId(node_id_str, self.ns_index)
                node = self._client.get_node(node_id)
                # Verify node exists
                node.get_value()
            except Exception as e:
                logger.debug("Node not found: %s.%s - %s", group, tag_name, e)
                raise

        self._node_cache[cache_key] = node
        return node

    def _write_setpoints(self, setpoints: Dict[str, float]) -> None:
        """Write setpoints to OPC UA nodes."""
        if not self._client:
            raise RuntimeError("Not connected to OPC UA server")

        max_retries = 10
        for name, value in setpoints.items():
            if name not in TAG_GROUP_MAP:
                logger.warning("Unknown setpoint tag: %s", name)
                continue

            group, vtype = TAG_GROUP_MAP[name]
            retry_count = 0
            while retry_count < max_retries:
                try:
                    node = self._get_node(group, name)
                    # Convert value to appropriate type
                    if vtype == ua.VariantType.Boolean:
                        typed_value = bool(value > 0.5)  # Treat > 0.5 as True
                    elif vtype in (ua.VariantType.Int16, ua.VariantType.Int32):
                        typed_value = int(value)
                    else:
                        typed_value = float(value)
                    node.set_value(ua.Variant(typed_value, vtype))
                    logger.debug("Set %s.%s = %s", group, name, typed_value)
                    break  # Success, exit retry loop
                except (BrokenPipeError, ConnectionError, OSError) as e:
                    retry_count += 1
                    if retry_count >= max_retries:
                        logger.error("Failed to write setpoint %s after %d retries: %s", name, max_retries, e)
                        break
                    # Exponential backoff: 1s, 2s, 4s
                    backoff_time = 2 ** (retry_count - 1)
                    logger.warning("Connection error writing setpoint %s (attempt %d/%d): %s. Retrying in %d seconds", 
                                 name, retry_count, max_retries, e, backoff_time)
                    time.sleep(backoff_time)
                    # Try to reconnect
                    try:
                        self.disconnect()
                        self.connect(wait_for_available=False)
                    except Exception as reconn_e:
                        logger.warning("Failed to reconnect: %s", reconn_e)
                except Exception as e:
                    logger.warning("Failed to write setpoint %s: %s", name, e)
                    break  # Don't retry for other types of errors

    def _read_telemetry(self) -> Dict[str, float]:
        """Read current telemetry values from the simulator."""
        if not self._client:
            raise RuntimeError("Not connected to OPC UA server")

        values: Dict[str, float] = {}

        for tag_name, group in TELEMETRY_TAGS.items():
            try:
                node = self._get_node(group, tag_name)
                val = node.get_value()
                if isinstance(val, (int, float)):
                    values[tag_name] = float(val)
                elif isinstance(val, bool):
                    values[tag_name] = 1.0 if val else 0.0
            except Exception as e:
                logger.debug("Failed to read %s.%s: %s", group, tag_name, e)
                continue

        return values

    def _compute_change_penalty(self, setpoints: Dict[str, float]) -> float:
        """Compute penalty for deviation from baseline setpoints."""
        penalty = 0.0
        for name, baseline in self.baseline_setpoints.items():
            if name in setpoints:
                # Normalize by the baseline value to make penalty scale-invariant
                if baseline != 0:
                    penalty += abs(setpoints[name] - baseline) / abs(baseline)
                else:
                    penalty += abs(setpoints[name] - baseline)
        return penalty

    def run_episode(
        self,
        setpoints: Dict[str, float],
        episode_duration_s: float = 30.0,
        sample_period_s: float = 1.0,
        warmup_s: float = 5.0,
        throughput_ref: float = 100.0,
        anomaly_threshold: float = 1.0,
    ) -> EpisodeResult:
        """
        Execute one optimization episode.

        Parameters
        ----------
        setpoints :
            Target setpoint values to apply.
        episode_duration_s :
            Duration of measurement window in seconds.
        sample_period_s :
            Sampling period for telemetry collection.
        warmup_s :
            Warmup time after applying setpoints before measuring.
        throughput_ref :
            Reference throughput for reward normalization.
        anomaly_threshold :
            Anomaly threshold for reward normalization.

        Returns
        -------
        EpisodeResult
            Aggregated episode result with metrics and reward.
        """
        episode_id = str(uuid.uuid4())[:8]
        clipped_setpoints = self._clip_setpoints(setpoints)

        # Connect if needed
        self.connect()

        # Apply setpoints
        self._write_setpoints(clipped_setpoints)

        # Wait for warmup
        time.sleep(warmup_s)

        # Collect samples
        samples: List[Dict[str, float]] = []
        start_time = time.monotonic()
        initial_bag_count: Optional[float] = None

        while time.monotonic() - start_time < episode_duration_s:
            telemetry = self._read_telemetry()
            if telemetry:
                samples.append(telemetry)
                if initial_bag_count is None:
                    initial_bag_count = telemetry.get("BagCount", 0.0)
            time.sleep(sample_period_s)

        # Compute metrics
        if not samples:
            # No data collected - return worst case metrics
            metrics = EpisodeMetrics(
                throughput_per_minute=0.0,
                avg_anomaly_score=float("inf"),
                max_anomaly_score=float("inf"),
                alarm_fraction=1.0,
                scrap_fraction=1.0,
                setpoint_change_penalty=self._compute_change_penalty(clipped_setpoints),
            )
            return EpisodeResult(
                episode_id=episode_id,
                setpoints=clipped_setpoints,
                metrics=metrics,
                reward=-float("inf"),
                raw_trace=samples,
            )

        # Throughput: bags produced per minute
        final_bag_count = samples[-1].get("BagCount", 0.0)
        bags_produced = final_bag_count - (initial_bag_count or 0.0)
        duration_minutes = episode_duration_s / 60.0
        throughput_per_minute = bags_produced / duration_minutes if duration_minutes > 0 else 0.0

        # Anomaly scores from engine
        anomaly_scores: List[float] = []
        if self.engine is not None:
            try:
                # Filter samples to only include features the engine expects
                engine_features = set(self.engine.features)
                filtered_samples = []
                for s in samples:
                    filtered = {k: v for k, v in s.items() if k in engine_features}
                    # Fill missing features with 0
                    for f in engine_features:
                        if f not in filtered:
                            filtered[f] = 0.0
                    filtered_samples.append(filtered)

                result = self.engine.score_batch(filtered_samples)
                anomaly_scores = [result.get("score", 0.0)]
            except Exception as e:
                logger.warning("Anomaly scoring failed: %s", e)

        avg_anomaly = sum(anomaly_scores) / len(anomaly_scores) if anomaly_scores else 0.0
        max_anomaly = max(anomaly_scores) if anomaly_scores else 0.0

        # Alarm fraction
        alarm_samples = [s.get("AlarmsActive", 0) for s in samples]
        alarm_fraction = sum(1 for a in alarm_samples if a > 0) / len(samples)

        # Scrap fraction (estimated from high anomaly scores)
        scrap_fraction = sum(1 for s in anomaly_scores if s > anomaly_threshold) / max(len(anomaly_scores), 1)

        metrics = EpisodeMetrics(
            throughput_per_minute=throughput_per_minute,
            avg_anomaly_score=avg_anomaly,
            max_anomaly_score=max_anomaly,
            alarm_fraction=alarm_fraction,
            scrap_fraction=scrap_fraction,
            setpoint_change_penalty=self._compute_change_penalty(clipped_setpoints),
            extra={
                "bags_produced": bags_produced,
                "sample_count": len(samples),
            },
        )

        # Compute reward
        reward = compute_reward(
            metrics=metrics,
            throughput_ref=throughput_ref,
            anomaly_threshold=anomaly_threshold,
            baseline_setpoints=self.baseline_setpoints,
            setpoints=clipped_setpoints,
        )

        return EpisodeResult(
            episode_id=episode_id,
            setpoints=clipped_setpoints,
            metrics=metrics,
            reward=reward,
            raw_trace=samples,
        )


class MockEpisodeBackend:
    """
    Mock backend for testing optimization without a real simulator.

    Generates synthetic metrics based on setpoint values for development
    and unit testing.
    """

    def __init__(
        self,
        baseline_setpoints: Optional[Dict[str, float]] = None,
    ):
        self.baseline_setpoints = baseline_setpoints or DEFAULT_BASELINE_SETPOINTS

    def run_episode(
        self,
        setpoints: Dict[str, float],
        episode_duration_s: float = 30.0,
        sample_period_s: float = 1.0,
        warmup_s: float = 5.0,
        throughput_ref: float = 100.0,
        anomaly_threshold: float = 1.0,
    ) -> EpisodeResult:
        """Generate synthetic episode result for testing."""
        import random

        episode_id = str(uuid.uuid4())[:8]

        # Simulate throughput based on ChuckSpeedRPM
        speed = setpoints.get("ChuckSpeedRPM", 100.0)
        base_throughput = speed * 0.8 + random.gauss(0, 5)

        # Simulate anomaly score - higher deviation = higher anomaly
        change_penalty = 0.0
        for name, baseline in self.baseline_setpoints.items():
            if name in setpoints and baseline != 0:
                change_penalty += abs(setpoints[name] - baseline) / abs(baseline)

        avg_anomaly = 0.1 + change_penalty * 0.2 + random.gauss(0, 0.05)
        avg_anomaly = max(0, avg_anomaly)

        metrics = EpisodeMetrics(
            throughput_per_minute=max(0, base_throughput),
            avg_anomaly_score=avg_anomaly,
            max_anomaly_score=avg_anomaly * 1.5,
            alarm_fraction=0.05 if avg_anomaly > 0.5 else 0.0,
            scrap_fraction=0.02 if avg_anomaly > 0.8 else 0.0,
            setpoint_change_penalty=change_penalty,
        )

        reward = compute_reward(
            metrics=metrics,
            throughput_ref=throughput_ref,
            anomaly_threshold=anomaly_threshold,
            baseline_setpoints=self.baseline_setpoints,
            setpoints=setpoints,
        )

        return EpisodeResult(
            episode_id=episode_id,
            setpoints=setpoints,
            metrics=metrics,
            reward=reward,
            raw_trace=None,
        )
