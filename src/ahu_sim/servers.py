"""BACnet/IP and Modbus TCP servers in front of the simulator. Serveurs BACnet/IP et Modbus TCP.

Both servers read the simulator at each tick and pass writes back to it. An override written in
BACnet (priority 1 to 15 of an output) or in Modbus (an `*_OVR` holding register) replaces the
controller output until it is released; the controller keeps computing underneath, as on site.
"""
from __future__ import annotations

import struct
from typing import Any

from .points import Point, modbus_map, override_value_to_sim, write_point
from .simulator import Simulator


def f32(v: float) -> list[int]:
    return list(struct.unpack(">HH", struct.pack(">f", float(v))))


def from_f32(regs: list[int]) -> float:
    return struct.unpack(">f", struct.pack(">HH", regs[0], regs[1]))[0]


# ------------------------------------------------------------------ Modbus TCP
async def serve_modbus(sim: Simulator, points: list[Point], host: str = "0.0.0.0", port: int = 5020) -> None:
    """Run a Modbus TCP server until cancelled. Any unit identifier is answered."""
    from pymodbus.constants import ExcCodes
    from pymodbus.server import StartAsyncTcpServer
    from pymodbus.simulator import DataType, SimData, SimDevice

    inputs, holding = modbus_map(points)
    by_name = {p.name: p for p in points}

    def holding_value(name: str) -> float:
        if name.endswith("_OVR"):
            base = name[:-4]
            if base not in sim.overrides:
                return -1.0
            v = sim.overrides[base][0]
            return v if base == "SF_CMD" else 100.0 * v
        return by_name[name].read(sim)

    async def action(fc: int, start: int, address: int, count: int, regs: list[int], set_values: Any) -> Any:
        if fc == 4:
            for a, p in inputs.items():
                i = a - start
                if 0 <= i < len(regs) - 1:
                    regs[i:i + 2] = f32(p.read(sim))
            return None
        if fc == 3:
            for a, name in holding.items():
                i = a - start
                if 0 <= i < len(regs) - 1:
                    regs[i:i + 2] = f32(holding_value(name))
            return None
        if fc in (6, 16) and set_values is not None:
            vals = list(set_values)
            if address % 2 or len(vals) % 2:
                return ExcCodes.ILLEGAL_ADDRESS  # float32 values are written as aligned register pairs
            for k in range(0, len(vals), 2):
                name = holding.get(address + k)
                if name is None:
                    return ExcCodes.ILLEGAL_ADDRESS
                value = from_f32(vals[k:k + 2])
                try:
                    if name.endswith("_OVR"):
                        base = name[:-4]
                        sim.set_override(base, None if value < 0 else override_value_to_sim(base, value), source="modbus")
                    else:
                        write_point(sim, name, value)
                except (ValueError, KeyError):
                    return ExcCodes.ILLEGAL_VALUE
            return None
        return None

    n_in, n_hr = 2 * len(inputs), 2 * len(holding)
    device = SimDevice(
        id=0,
        simdata=(
            [SimData(0, count=1, values=False, datatype=DataType.BITS)],
            [SimData(0, count=1, values=False, datatype=DataType.BITS)],
            [SimData(0, count=n_hr, values=0, datatype=DataType.REGISTERS)],
            [SimData(0, count=n_in, values=0, datatype=DataType.REGISTERS)],
        ),
        action=action,
    )
    await StartAsyncTcpServer(device, address=(host, port))


# ------------------------------------------------------------------ BACnet/IP
class BacnetServer:
    """A BACnet/IP device whose objects mirror the simulator points."""

    def __init__(self, sim: Simulator, points: list[Point], address: str = "host", instance: int = 599,
                 name: str = "ahu-sim", vendor_identifier: int = 999, lang: str = "fr") -> None:
        from bacpypes3.app import Application
        from bacpypes3.argparse import SimpleArgumentParser
        from bacpypes3.local.analog import AnalogInputObject, AnalogOutputObject, AnalogValueObject, AnalogValueObjectCmd
        from bacpypes3.local.binary import BinaryInputObject, BinaryOutputObject, BinaryValueObject
        from bacpypes3.local.multistate import MultiStateValueObject

        self.sim, self.points = sim, points
        args = SimpleArgumentParser().parse_args(
            ["--name", name, "--instance", str(instance), "--address", address, "--vendoridentifier", str(vendor_identifier)])
        self.app = Application.from_args(args)
        self.objects: dict[str, Any] = {}
        self.last_seen: dict[str, Any] = {}
        common = dict(statusFlags=[0, 0, 0, 0], eventState="normal", outOfService=False)
        for p in points:
            oid, desc, v = f"{p.bacnet_type},{p.instance}", (p.fr if lang == "fr" else p.en), p.read(sim)
            if p.bacnet_type == "analog-input":
                o = AnalogInputObject(objectIdentifier=oid, objectName=p.name, description=desc, presentValue=v, units=p.unit, **common)
            elif p.bacnet_type == "analog-output":
                o = AnalogOutputObject(objectIdentifier=oid, objectName=p.name, description=desc, presentValue=v, relinquishDefault=0.0, units=p.unit, **common)
            elif p.bacnet_type == "analog-value" and p.writable:
                o = AnalogValueObjectCmd(objectIdentifier=oid, objectName=p.name, description=desc, presentValue=v, relinquishDefault=v, units=p.unit, **common)
            elif p.bacnet_type == "analog-value":
                o = AnalogValueObject(objectIdentifier=oid, objectName=p.name, description=desc, presentValue=v, units=p.unit, **common)
            elif p.bacnet_type == "binary-input":
                o = BinaryInputObject(objectIdentifier=oid, objectName=p.name, description=desc, presentValue=self._b(v), polarity="normal", **common)
            elif p.bacnet_type == "binary-output":
                o = BinaryOutputObject(objectIdentifier=oid, objectName=p.name, description=desc, presentValue=self._b(v), relinquishDefault="inactive", polarity="normal", **common)
            elif p.bacnet_type == "binary-value":
                o = BinaryValueObject(objectIdentifier=oid, objectName=p.name, description=desc, presentValue=self._b(v), **common)
            elif p.bacnet_type == "multi-state-value":
                labels = ["Automatique", "Marche forcée", "Arrêt forcé"] if lang == "fr" else ["Auto", "Forced on", "Forced off"]
                o = MultiStateValueObject(objectIdentifier=oid, objectName=p.name, description=desc, presentValue=int(v), numberOfStates=3, stateText=labels, **common)
            else:  # pragma: no cover
                raise ValueError(p.bacnet_type)
            self.app.add_object(o)
            self.objects[p.name] = o
            self.last_seen[p.name] = o.presentValue

    @staticmethod
    def _b(v: float) -> str:
        return "active" if v >= 0.5 else "inactive"

    @staticmethod
    def _client_override(obj: Any) -> float | None:
        """Highest priority value written by a client (priorities 1 to 15), or None."""
        arr = obj.priorityArray
        if arr is None:
            return None
        for i in range(min(15, len(arr))):  # bacpypes3 arrays have a fixed length: index, do not slice
            pv = arr[i]
            if pv is None:
                continue
            for attr in ("real", "enumerated", "unsigned", "integer", "boolean"):
                val = getattr(pv, attr, None)
                if val is not None:
                    return 1.0 if str(val) == "active" else (0.0 if str(val) == "inactive" else float(val))
        return None

    def sync(self) -> None:
        """Called after each simulation tick."""
        sim = self.sim
        for p in self.points:
            o = self.objects[p.name]
            if p.overridable:
                ov = self._client_override(o)
                sim.set_override(p.name, None if ov is None else override_value_to_sim(p.name, ov), source="bacnet")
                eff = p.read(sim)
                o.presentValue = self._b(eff) if p.bacnet_type.startswith("binary") else eff  # priority 16
            elif p.writable:
                pv = o.presentValue
                if pv != self.last_seen[p.name]:
                    try:
                        write_point(sim, p.name, float(pv))
                    except (ValueError, KeyError):
                        pass
                v = p.read(sim)
                if (int(v) if p.bacnet_type == "multi-state-value" else v) != o.presentValue:
                    o.presentValue = int(v) if p.bacnet_type == "multi-state-value" else v
                self.last_seen[p.name] = o.presentValue
            else:
                v = p.read(sim)
                o.presentValue = self._b(v) if p.bacnet_type.startswith("binary") else v

    def close(self) -> None:
        self.app.close()
