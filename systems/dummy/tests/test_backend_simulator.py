"""Independent control and producer behavior checks for contract 0.2.

Virtual time is controlled by tests; TCP checks use the existing raw server.
SQDP streaming is deliberately not exercised by these phase-2 tests.
"""

import asyncio
from datetime import datetime, timedelta, timezone
import math
import struct
from uuid import UUID

import pytest

from simquaro.config import InstanceConfig, instance_from_record, instance_record
from simquaro.registry import get_model
from simquaro.server import HardwareServer
from synqaro_protocol.codec import parse_request, parse_response
from synqaro_dummy.hardware.fictitious_backend.config import BackendConfig
from synqaro_dummy.hardware.fictitious_backend.model import FictitiousBackendSimulator


class ManualClock:
    def __init__(self):
        self.now = 0.0
        self.utc_offset = 0.0
        self.changed = asyncio.Event()

    def monotonic(self):
        return self.now

    def utcnow(self):
        return datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=self.now + self.utc_offset)

    async def sleep(self, seconds):
        deadline = self.now + seconds
        while self.now < deadline:
            event = self.changed
            await event.wait()

    async def advance(self, seconds):
        self.now += seconds
        event, self.changed = self.changed, asyncio.Event()
        event.set()
        for _ in range(4):
            await asyncio.sleep(0)


class Harness:
    def __init__(self):
        self.clock = ManualClock()
        self.model = FictitiousBackendSimulator(BackendConfig(), clock=self.clock)
        self.id = 0

    async def command(self, verb, fields="", *, session="first"):
        self.id += 1
        request = parse_request(f"#{verb} <id={self.id}>{': ' + fields if fields else ''}\n".encode())
        reply = await self.model.handle(request, session_id=session)
        return reply.response.verb, {key: str(value) if hasattr(value, "text") else value
                                     for key, value in reply.response.fields.items()}

    async def get(self, name):
        verb, fields = await self.command("get", f"name={name}")
        assert verb == "ok"
        return fields["value"]

    async def state(self, name="acquire_single"):
        verb, fields = await self.command("status", f"name={name}")
        assert verb == "ok"
        return fields

    async def general(self):
        verb, fields = await self.command("status")
        assert verb == "ok"
        return fields

    async def set(self, name, value, unit=None):
        return await self.command("set", f"name={name}, value={value}" + (f", unit={unit}" if unit else ""))

    async def start(self, name="acquire_single"):
        assert (await self.command("run", f"name={name}"))[0] == "accepted"
        await self.clock.advance(0)
        return (await self.state(name))["acquisition_id"]

    async def cancel(self, name="acquire_single"):
        return await self.command("cancel", f"name={name}", session="second")


@pytest.fixture
def harness():
    # Each synchronous test owns the asyncio loop via asyncio.run below.
    return Harness


def test_registration_and_instance_round_trip():
    definition = get_model("fictitious_backend")
    assert definition.factory is FictitiousBackendSimulator
    config = InstanceConfig("backend-a", "fictitious_backend", "127.0.0.1", 9002,
                            BackendConfig(hardware_id="backend-a", data_port=9003))
    assert instance_from_record(instance_record(config)) == config
    assert definition.client_factory is None  # Phase 4, not a receiver fallback.


def test_single_and_configuration(harness):
    async def exercise():
        h = harness()
        try:
            assert (await h.state())["state"] == "never_started"
            assert (await h.general())["activity"] == "idle"
            assert await h.get("bandwidth") == "500"
            assert await h.get("channels") == "1024"
            assert await h.get("integration_time") == "1000"
            assert await h.get("spectral_resolution") == "0.48828125"
            assert (await h.command("get", "name=acquisition_id"))[1]["reason"] == "NO_ACTIVE_ACQUISITION"
            assert (await h.set("channels", 128))[0] == "ok"
            assert (await h.set("integration_time", 100, "ms"))[0] == "ok"
            assert (await h.set("bandwidth", 101, "MHz"))[1]["reason"] == "OFF_GRID"
            assert (await h.set("spectral_resolution", 1, "MHz"))[1]["code"] == "READ_ONLY_PROPERTY"
            identifier = await h.start()
            assert str(UUID(identifier)) == identifier
            assert await h.get("acquisition_id") == identifier
            assert (await h.set("bandwidth", 600, "MHz"))[1]["code"] == "BUSY"
            assert (await h.command("run", "name=acquire_continuous"))[1]["code"] == "BUSY"
            assert (await h.command("reboot"))[1]["code"] == "BUSY"
            await h.clock.advance(.05)
            assert 49 <= int((await h.state())["progress"]) <= 50
            assert not h.model.spectra
            await h.clock.advance(.051)
            status = await h.state()
            assert status["state"] == "succeeded" and status["progress"] == "100"
            assert (await h.general())["activity"] == "idle"
            spectrum, = h.model.spectra
            assert (spectrum.acquisition_id, spectrum.sequence, spectrum.spectrum_index) == (identifier, 1, 1)
            assert (spectrum.bandwidth, spectrum.channels, spectrum.integration_time) == (500, 128, 100)
            assert spectrum.boot_id == h.model.boot_id
            assert spectrum.started_at == "2026-01-01T00:00:00.000000Z"
            assert spectrum.finished_at == "2026-01-01T00:00:00.101000Z"
            values = struct.unpack(">128f", spectrum.payload)
            assert all(math.isfinite(v) and v >= 0 for v in values)
            assert max(values) > 4 and min(values) < 1.1
            assert (await h.cancel())[1]["code"] == "NOT_RUNNING"
            assert (await h.state())["acquisition_id"] == identifier
            assert await h.get("spectra_produced") == "1"
        finally:
            await h.model.close()
    asyncio.run(exercise())


def test_continuous_ring_and_reboot(harness):
    async def exercise():
        h = harness()
        try:
            await h.set("integration_time", 100, "ms")
            await h.set("channels", 128)
            first = await h.start()
            await h.clock.advance(.11)
            second = await h.start("acquire_continuous")
            assert second != first
            for _ in range(104):
                await h.clock.advance(.11)
            ring = h.model.spectra
            assert len(ring) == 100
            assert [s.sequence for s in ring] == list(range(6, 106))
            assert [s.spectrum_index for s in ring] == list(range(5, 105))
            assert all(s.acquisition_id == second for s in ring)
            status = await h.state("acquire_continuous")
            assert status["spectra_completed"] == "104" and "progress" not in status
            assert await h.get("spectra_produced") == "105"
            assert await h.get("spectra_evicted") == "5"
            assert await h.get("buffer_occupancy") == "100"
            assert await h.get("data_clients") == "0"
            await h.clock.advance(.04)
            assert (await h.cancel("acquire_continuous"))[0] == "accepted"
            assert (await h.command("reboot"))[1]["code"] == "BUSY"
            await h.clock.advance(.02)
            assert (await h.state("acquire_continuous"))["state"] == "cancelled"
            assert h.model.spectra == ring
            old = h.model.boot_id
            assert (await h.command("reboot"))[0] == "accepted"
            await h.model.reboot()
            assert h.model.boot_id != old
            assert not h.model.spectra
            assert await h.get("integration_time") == "1000"
            assert await h.get("spectra_produced") == "0"
            assert await h.get("spectra_evicted") == "0"
            assert (await h.state())["state"] == "unknown"
            assert (await h.state("acquire_continuous"))["state"] == "unknown"
            assert (await h.general())["activity"] == "idle"
        finally:
            await h.model.close()
    asyncio.run(exercise())


@pytest.mark.parametrize("failure", [False, True])
def test_stop_timeout_and_late_confirmation(harness, failure):
    async def exercise():
        h = harness()
        try:
            identifier = await h.start()
            h.model.faults.activate("stop_unconfirmed")
            await h.cancel()
            deadline = h.model.snapshot()["actual"]["stop_deadline"]
            if failure:
                h.model.faults.activate("acquisition_failure")
            await h.clock.advance(2)
            assert (await h.cancel())[0] == "accepted"
            assert h.model.snapshot()["actual"]["stop_deadline"] == deadline
            await h.clock.advance(3.01)
            assert (await h.state())["state"] == "cancelling"
            assert (await h.state())["acquisition_id"] == identifier
            general = await h.general()
            assert general["activity"] == "unknown" and "STOP_TIMEOUT" in general["fault_codes"]
            assert (await h.command("run", "name=acquire_continuous"))[1]["code"] == "BUSY"
            assert (await h.set("channels", 128))[1]["code"] == "BUSY"
            h.model.faults.clear("stop_unconfirmed")
            await h.clock.advance(.02)
            state = await h.state()
            assert state["state"] == ("failed" if failure else "cancelled")
            if failure:
                assert state["error_code"] == "ACQUISITION_FAILED"
                assert (await h.command("run", "name=acquire_single"))[1]["code"] == "HARDWARE_FAULT"
                h.model.faults.clear("acquisition_failure")
            assert (await h.general())["activity"] == "idle"
            assert "STOP_TIMEOUT" not in (await h.general())["fault_codes"]
            assert not h.model.spectra
        finally:
            await h.model.close()
    asyncio.run(exercise())


def test_timeout_retains_original_failure_and_recovery_reboot(harness):
    async def exercise():
        h = harness()
        try:
            await h.set("integration_time", 100, "ms")
            h.model.faults.activate("acquisition_stall")
            h.model.faults.activate("stop_unconfirmed")
            await h.start()
            await h.clock.advance(.601)
            assert (await h.state())["state"] == "cancelling"
            await h.clock.advance(5.01)
            assert "STOP_TIMEOUT" in (await h.general())["fault_codes"]
            h.model.faults.activate("acquisition_failure")
            await h.clock.advance(.02)
            h.model.faults.clear("stop_unconfirmed")
            await h.clock.advance(.02)
            assert (await h.state())["error_code"] == "ACQUISITION_TIMEOUT"
            h.model.faults.clear("acquisition_failure")
            await h.start()
            h.model.faults.activate("stop_unconfirmed")
            await h.cancel()
            await h.clock.advance(5.01)
            assert (await h.command("reboot"))[0] == "accepted"
            old = h.model.boot_id
            await h.model.reboot()
            assert h.model.boot_id != old and (await h.state())["state"] == "unknown"
        finally:
            await h.model.close()
    asyncio.run(exercise())


def test_setting_failure_and_clock_faults(harness):
    async def exercise():
        h = harness()
        try:
            h.model.faults.activate("configuration_failure")
            assert (await h.set("bandwidth", 600, "MHz"))[1]["code"] == "CONFIGURATION_FAILED"
            assert await h.get("bandwidth") == "500"
            assert "CONFIGURATION_FAILED" in (await h.general())["fault_codes"]
            h.model.faults.clear("configuration_failure")
            assert (await h.set("bandwidth", 600, "MHz"))[0] == "ok"
            await h.set("integration_time", 100, "ms")
            await h.start("acquire_continuous")
            await h.clock.advance(.11)
            first = h.model.spectra[0]
            h.model.faults.activate("clock_untrusted")
            assert "CLOCK_UNTRUSTED" in (await h.general())["fault_codes"]
            h.model.faults.clear("clock_untrusted")  # Even a transient activation invalidates the interval.
            await h.clock.advance(.11)
            assert h.model.spectra[1].started_at is None and h.model.spectra[1].finished_at is None
            await h.clock.advance(.11)
            assert h.model.spectra[2].started_at is not None
            h.clock.utc_offset = -1
            await h.clock.advance(.04)
            assert "CLOCK_UNTRUSTED" in (await h.general())["fault_codes"]
            h.clock.utc_offset = 0
            await h.clock.advance(.07)
            assert h.model.spectra[3].started_at is None and h.model.spectra[3].finished_at is None
            assert h.model.spectra[0] == first
            assert (await h.general())["activity"] == "acquiring_continuous"
        finally:
            await h.model.close()
    asyncio.run(exercise())


def test_raw_tcp_disconnection_and_reboot():
    async def exercise():
        model = FictitiousBackendSimulator(BackendConfig())
        server = HardwareServer(model, "127.0.0.1", 0)
        writers = []
        async def connect():
            reader, writer = await asyncio.open_connection(server.host, server.port)
            writers.append(writer)
            return reader, writer
        async def exchange(reader, writer, command):
            writer.write(command)
            await writer.drain()
            return parse_response(await asyncio.wait_for(reader.readline(), 2))
        try:
            await server.start()
            reader, writer = await connect()
            descriptor = await exchange(reader, writer, b"#get <id=1>: name=configuration\n")
            assert descriptor.fields["hardware_model"] == "fictitious_backend"
            assert (await exchange(reader, writer, b"#set <id=2>: name=integration_time, value=100, unit=ms\n")).verb == "ok"
            assert (await exchange(reader, writer, b"#run <id=3>: name=acquire_continuous\n")).verb == "accepted"
            writer.close()
            await writer.wait_closed()
            reader, writer = await connect()
            for i in range(1, 31):
                status = await exchange(reader, writer, f"#status <id={i}>: name=acquire_continuous\n".encode())
                if int(str(status.fields["spectra_completed"])) >= 1:
                    break
                await asyncio.sleep(.02)
            else:
                pytest.fail("Acquisition did not survive disconnect")
            assert (await exchange(reader, writer, b"#cancel <id=40>: name=acquire_continuous\n")).verb == "accepted"
            for i in range(41, 71):
                status = await exchange(reader, writer, f"#status <id={i}>\n".encode())
                if status.fields["activity"] == "idle":
                    break
                await asyncio.sleep(.02)
            else:
                pytest.fail("Cancellation was not confirmed")
            boot = status.fields["boot_id"]
            assert (await exchange(reader, writer, b"#reboot <id=80>\n")).verb == "accepted"
            assert await asyncio.wait_for(reader.read(), 2) == b""
            for _ in range(100):
                if server.listening and model.boot_id != boot:
                    break
                await asyncio.sleep(.01)
            else:
                pytest.fail("Server did not restart")
            reader, writer = await connect()
            status = await exchange(reader, writer, b"#status <id=1>: name=acquire_continuous\n")
            assert status.fields["state"] == "unknown"
        finally:
            for writer in writers:
                writer.close()
            await server.close()
            await model.close()
    asyncio.run(exercise())
