"""Protocol round trips on the loopback interface."""
import asyncio
import socket
from datetime import datetime

import pytest

from ahu_sim.points import build_points
from ahu_sim.simulator import Simulator

START = datetime(2026, 1, 5, 11, 0)


def free_port(kind=socket.SOCK_STREAM) -> int:
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_modbus_read_write_and_override():
    pytest.importorskip("pymodbus")
    from pymodbus.client import AsyncModbusTcpClient

    from ahu_sim.points import modbus_map
    from ahu_sim.servers import f32, from_f32, serve_modbus

    async def scenario():
        sim = Simulator(START)
        sim.step(600)
        points = build_points(3)
        inputs, holding = modbus_map(points)
        addr = {p.name: a for a, p in inputs.items()}
        hr = {v: k for k, v in holding.items()}
        port = free_port()
        task = asyncio.create_task(serve_modbus(sim, points, "127.0.0.1", port))
        await asyncio.sleep(0.8)
        c = AsyncModbusTcpClient("127.0.0.1", port=port)
        await c.connect()
        try:
            r = await c.read_input_registers(addr["SAT"], count=2, device_id=1)
            assert abs(from_f32(r.registers) - sim.measured["SAT"]) < 1e-3
            await c.write_registers(hr["ZN_SP"], f32(23.0), device_id=1)
            assert sim.zone_setpoint == 23.0
            await c.write_registers(hr["HC_VLV_OVR"], f32(80.0), device_id=1)
            assert sim.overrides["HC_VLV"][0] == pytest.approx(0.8)
            r = await c.read_holding_registers(hr["HC_VLV_OVR"], count=2, device_id=1)
            assert from_f32(r.registers) == pytest.approx(80.0)
            r = await c.read_input_registers(addr["HC_VLV"], count=2, device_id=1)
            assert from_f32(r.registers) == pytest.approx(80.0)
            await c.write_registers(hr["HC_VLV_OVR"], f32(-1.0), device_id=1)
            assert "HC_VLV" not in sim.overrides
            bad = await c.write_registers(hr["ZN_SP"], f32(80.0), device_id=1)
            assert bad.isError() and sim.zone_setpoint == 23.0
        finally:
            c.close()
            task.cancel()
            from pymodbus.server import ServerAsyncStop
            try:
                await ServerAsyncStop()
            except Exception:
                pass

    asyncio.run(scenario())


def test_bacnet_read_write_and_priority_override():
    pytest.importorskip("bacpypes3")
    from bacpypes3.app import Application
    from bacpypes3.argparse import SimpleArgumentParser
    from bacpypes3.pdu import Address
    from bacpypes3.primitivedata import Null, ObjectIdentifier

    from ahu_sim.servers import BacnetServer

    async def scenario():
        sim = Simulator(START)
        sim.step(600)
        points = build_points(3)
        sport, cport = free_port(socket.SOCK_DGRAM), free_port(socket.SOCK_DGRAM)
        srv = BacnetServer(sim, points, address=f"127.0.0.1/8:{sport}", instance=599)
        cli = Application.from_args(SimpleArgumentParser().parse_args(["--name", "client", "--instance", "600", "--address", f"127.0.0.1/8:{cport}"]))
        a = Address(f"127.0.0.1:{sport}")
        try:
            await asyncio.sleep(0.3)
            srv.sync()
            v = await cli.read_property(a, ObjectIdentifier("analog-input,4"), "present-value")
            assert abs(v - sim.measured["SAT"]) < 1e-3
            name = await cli.read_property(a, ObjectIdentifier("analog-input,4"), "object-name")
            assert name == "SAT"
            await cli.write_property(a, ObjectIdentifier("analog-value,2"), "present-value", 22.0, None, 8)
            srv.sync()
            assert sim.zone_setpoint == 22.0
            await cli.write_property(a, ObjectIdentifier("analog-output,2"), "present-value", 100.0, None, 8)
            srv.sync()
            assert sim.overrides["HC_VLV"] == (1.0, "bacnet")
            sim.step(60)
            srv.sync()
            assert await cli.read_property(a, ObjectIdentifier("analog-output,2"), "present-value") == pytest.approx(100.0)
            await cli.write_property(a, ObjectIdentifier("analog-output,2"), "present-value", Null(()), None, 8)
            srv.sync()
            assert "HC_VLV" not in sim.overrides
        finally:
            srv.close()
            cli.close()

    asyncio.run(scenario())
