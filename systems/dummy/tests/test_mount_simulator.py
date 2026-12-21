"""Independent behavior checks for the approved mount hardware contract 0.2."""

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import unittest

from simquaro.server import HardwareServer
from synqaro_protocol.codec import parse_request, parse_response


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
            await self.changed.wait()

    async def advance(self, seconds):
        self.now += seconds
        event, self.changed = self.changed, asyncio.Event()
        event.set()
        for _ in range(4):
            await asyncio.sleep(0)


class MountContractDataTests(unittest.TestCase):
    def test_generated_contract_data_is_current(self):
        from pathlib import Path
        import subprocess
        import sys

        dummy = Path(__file__).resolve().parents[1]
        result = subprocess.run(
            [sys.executable, str(dummy / "tools/generate_mount_contract.py"), "--check"],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class MountSimulatorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from synqaro_dummy.hardware.fictitious_mount.config import MountConfig
        from synqaro_dummy.hardware.fictitious_mount.model import FictitiousMountSimulator
        self.clock = ManualClock()
        self.model = FictitiousMountSimulator(MountConfig(), clock=self.clock)
        self.addAsyncCleanup(self.model.close)
        self.request_id = 0

    async def command(self, verb, fields="", session="one"):
        self.request_id += 1
        suffix = ": " + fields if fields else ""
        request = parse_request(f"#{verb} <id={self.request_id}>{suffix}\n".encode())
        return (await self.model.handle(request, session_id=session)).response

    async def position(self):
        response = await self.command("get", "name=position")
        self.assertEqual(response.verb, "ok")
        self.assertEqual(response.fields["unit"], "deg")
        self.assertEqual(len(response.fields["value"]), 2)
        return tuple(Decimal(str(value)) for value in response.fields["value"])

    async def status(self):
        response = await self.command("status", "name=move")
        self.assertEqual(response.verb, "ok")
        return response.fields

    async def move(self, azimuth, elevation):
        return await self.command("run", f"name=move, azimuth={azimuth}, elevation={elevation}, unit=deg")

    async def test_registered_model_and_instance_round_trip(self):
        from simquaro.config import InstanceConfig, instance_from_record, instance_record
        from simquaro.registry import MODELS, get_model
        from synqaro_dummy.registration import initialize
        from synqaro_dummy.hardware.fictitious_mount.config import MountConfig
        from synqaro_dummy.hardware.fictitious_mount.model import FictitiousMountSimulator

        # Pytest's Dummy association fixture initializes the registry; the
        # standalone unittest invocation initializes the same real registry.
        if not MODELS:
            initialize()
        definition = get_model("fictitious_mount")
        self.assertIs(definition.factory, FictitiousMountSimulator)
        config = InstanceConfig("mount-a", "fictitious_mount", "127.0.0.1", 9004,
                                MountConfig(hardware_id="mount-a"))
        self.assertEqual(instance_from_record(instance_record(config)), config)
        self.assertIn("movement_failure", {item["name"] for item in definition.fault_factory().catalog()})

    async def test_configuration_rejects_invalid_identity_and_oversized_descriptor(self):
        from synqaro_dummy.hardware.fictitious_mount.config import MountConfig

        for invalid in ("", "  ", "bad\nidentity", "non-ASCII \u00e9", "a" * 4096):
            with self.subTest(identity=invalid[:20]):
                with self.assertRaises(ValueError):
                    MountConfig(hardware_id=invalid)

    async def test_initial_descriptor_and_position(self):
        fields = (await self.command("get", "name=configuration")).fields
        self.assertEqual(fields["hardware_model"], "fictitious_mount")
        self.assertEqual(set(fields["readonly_properties"]), {"configuration", "position"})
        self.assertEqual(fields["readwrite_properties"], [])
        self.assertEqual(fields["supported_procedures"], ["move"])
        self.assertEqual(fields["sampled_at_properties"], ["position"])
        self.assertEqual(str(fields["azimuth_min"]), "-180")
        self.assertEqual(str(fields["elevation_max"]), "90")
        self.assertEqual(str(fields["position_resolution"]), "0.001")
        self.assertEqual(await self.position(), (0, 45))
        self.assertEqual((await self.status())["state"], "never_started")
        general = (await self.command("status")).fields
        self.assertEqual((general["health"], general["activity"], general["fault_codes"]), ("ok", "idle", []))
        self.assertEqual((await self.command("set", "name=position, value=[1,2], unit=deg")).fields["code"],
                         "READ_ONLY_PROPERTY")

    async def test_independent_axes_and_reads_do_not_advance_time(self):
        self.assertEqual((await self.move(20, 55)).verb, "accepted")
        await self.clock.advance(0.5)
        for _ in range(3):
            self.assertEqual(await self.position(), (5, 50))
        await self.clock.advance(0.5)
        self.assertEqual(await self.position(), (10, 55))
        self.assertEqual((await self.status())["state"], "running")
        await self.clock.advance(1)
        self.assertEqual(await self.position(), (20, 55))
        self.assertEqual((await self.status())["state"], "succeeded")
        await self.clock.advance(5)
        self.assertEqual(await self.position(), (20, 55))

    async def test_exact_input_validation_is_atomic(self):
        cases = [
            ("azimuth=180.001, elevation=40, unit=deg", "OUT_OF_RANGE"),
            ("azimuth=10, elevation=-0.001, unit=deg", "OUT_OF_RANGE"),
            ("azimuth=10.0000000000000000000000000000001, elevation=40, unit=deg", "INVALID_PARAMETER"),
            ("azimuth=1e-1000, elevation=40, unit=deg", "INVALID_PARAMETER"),
            ('azimuth="1", elevation=40, unit=deg', "INVALID_TYPE"),
            ("azimuth=1, elevation=40, unit=rad", "UNSUPPORTED_UNIT"),
            ("azimuth=1, elevation=40", "MISSING_PARAMETER"),
            ("azimuth=1, elevation=40, unit=deg, speed=1", "UNKNOWN_PARAMETER"),
        ]
        for fields, code in cases:
            with self.subTest(fields=fields):
                response = await self.command("run", "name=move, " + fields)
                self.assertEqual((response.verb, response.fields["code"]), ("error", code))
                self.assertEqual(await self.position(), (0, 45))
                self.assertEqual((await self.status())["state"], "never_started")
        self.assertEqual((await self.move("-1e-3", "45.000")).verb, "accepted")
        await self.clock.advance(0.1)
        self.assertEqual(await self.position(), (Decimal("-0.001"), 45))

    async def test_mechanical_limits_no_wrap_and_zero_distance(self):
        self.assertEqual((await self.move(0, 45)).verb, "accepted")
        self.assertEqual((await self.status())["state"], "succeeded")
        self.assertEqual((await self.move(180, 90)).verb, "accepted")
        await self.clock.advance(18)
        self.assertEqual(await self.position(), (180, 90))
        self.assertEqual((await self.move(-180, 0)).verb, "accepted")
        await self.clock.advance(1)
        self.assertEqual(await self.position(), (170, 80))
        await self.clock.advance(35)
        self.assertEqual(await self.position(), (-180, 0))
        self.assertEqual((await self.status())["state"], "succeeded")

    async def test_rounding_ties_toward_positive_infinity(self):
        self.assertEqual((await self.move("-1", "46")).verb, "accepted")
        await self.clock.advance(0.00005)
        self.assertEqual(await self.position(), (0, Decimal("45.001")))
        self.assertEqual((await self.status())["state"], "running")

    async def test_rounded_target_does_not_establish_completion(self):
        self.assertEqual((await self.move("0.001", 45)).verb, "accepted")
        await self.clock.advance(0.00006)
        self.assertEqual(await self.position(), (Decimal("0.001"), 45))
        self.assertEqual((await self.status())["state"], "running")
        await self.clock.advance(0.00005)
        self.assertEqual((await self.status())["state"], "succeeded")

    async def test_conflict_and_cancellation_from_another_session(self):
        self.assertEqual((await self.move(30, 60)).verb, "accepted")
        await self.clock.advance(0.35)
        self.assertEqual((await self.move(10, 30)).fields["code"], "BUSY")
        self.assertEqual((await self.command("cancel", "name=move", session="other")).verb, "accepted")
        self.assertEqual((await self.status())["state"], "cancelled")
        self.assertEqual(await self.position(), (Decimal("3.5"), Decimal("48.5")))
        await self.clock.advance(10)
        self.assertEqual(await self.position(), (Decimal("3.5"), Decimal("48.5")))
        self.assertEqual((await self.command("cancel", "name=move")).fields["code"], "NOT_RUNNING")
        self.assertEqual((await self.move(0, 45)).verb, "accepted")
        await self.clock.advance(1)
        self.assertEqual(await self.position(), (0, 45))

    async def test_fault_stops_motion_and_blocks_new_move_until_clear(self):
        await self.move(30, 60)
        await self.clock.advance(0.5)
        self.model.faults.activate("movement_failure")
        await self.clock.advance(0)
        self.assertEqual((await self.status())["error_code"], "MOVE_FAILED")
        stopped = await self.position()
        await self.clock.advance(2)
        self.assertEqual(await self.position(), stopped)
        self.assertEqual((await self.move(0, 45)).fields["code"], "HARDWARE_FAULT")
        self.assertIn("MOVE_FAILED", (await self.command("status")).fields["fault_codes"])
        self.model.faults.clear("movement_failure")
        self.assertEqual((await self.move(0, 45)).verb, "accepted")

    async def test_fault_detection_during_motion_without_client_reads(self):
        await self.move(30, 60)
        await self.clock.advance(0.5)
        self.model.faults.activate("movement_failure")
        await self.clock.advance(0.02)
        self.model.faults.clear("movement_failure")
        await self.clock.advance(1)
        self.assertEqual((await self.status())["error_code"], "MOVE_FAILED")
        self.assertEqual(await self.position(), (Decimal("5.2"), Decimal("50.2")))
        self.assertEqual((await self.command("status")).fields["fault_codes"], [])

    async def test_position_and_clock_faults_do_not_stop_motion(self):
        await self.move(30, 60)
        initial = await self.status()
        self.model.faults.activate("position_read_failure")
        self.model.faults.activate("clock_untrusted")
        await self.clock.advance(1)
        response = await self.command("get", "name=position")
        self.assertEqual(response.fields["code"], "POSITION_READ_FAILED")
        self.assertNotIn("value", response.fields)
        self.assertEqual((await self.status())["state"], "running")
        self.assertEqual(set((await self.command("status")).fields["fault_codes"]),
                         {"POSITION_READ_FAILED", "CLOCK_UNTRUSTED"})
        self.model.faults.clear("position_read_failure")
        response = await self.command("get", "name=position")
        self.assertNotIn("sampled_at", response.fields)
        self.assertEqual(await self.position(), (10, 55))
        await self.clock.advance(2)
        final = await self.status()
        self.assertEqual(final["state"], "succeeded")
        self.assertEqual(final["started_at"], initial["started_at"])
        self.assertNotIn("finished_at", final)
        self.model.faults.clear("clock_untrusted")
        self.assertIn("sampled_at", (await self.command("get", "name=position")).fields)

    async def test_timeout_is_terminal_without_inventing_active_fault(self):
        self.model.faults.activate("completion_unconfirmed")
        await self.move(1, 45)
        await self.clock.advance(1)
        self.assertEqual(await self.position(), (1, 45))
        self.assertEqual((await self.status())["state"], "running")
        await self.clock.advance(39)
        self.assertEqual((await self.status())["error_code"], "MOVE_TIMEOUT")
        self.assertEqual((await self.status())["state"], "failed")
        self.assertNotIn("MOVE_TIMEOUT", (await self.command("status")).fields["fault_codes"])

    async def test_late_verification_cannot_turn_timeout_into_success(self):
        self.model.faults.activate("completion_unconfirmed")
        await self.move(1, 45)
        await self.clock.advance(1)
        self.assertEqual((await self.status())["state"], "running")
        # Advance past the absolute deadline before the model can run again.
        self.clock.now = 40.1
        self.model.faults.clear("completion_unconfirmed")
        self.assertEqual((await self.status())["state"], "failed")
        self.assertEqual((await self.status())["error_code"], "MOVE_TIMEOUT")

    async def test_backwards_utc_is_not_used_as_a_motion_clock(self):
        await self.move(30, 60)
        await self.clock.advance(0.5)
        first = await self.command("get", "name=position")
        self.assertIn("sampled_at", first.fields)
        self.clock.utc_offset = -100
        await self.clock.advance(0.5)
        self.assertNotIn("sampled_at", (await self.command("get", "name=position")).fields)
        self.assertEqual(await self.position(), (10, 55))
        self.assertIn("CLOCK_UNTRUSTED", (await self.command("status")).fields["fault_codes"])
        self.clock.utc_offset = 0
        self.assertIn("sampled_at", (await self.command("get", "name=position")).fields)
        self.assertNotIn("CLOCK_UNTRUSTED", (await self.command("status")).fields["fault_codes"])

    async def test_reboot_preserves_position_and_active_fault(self):
        old_boot = self.model.boot_id
        await self.move(30, 60)
        await self.clock.advance(0.5)
        self.model.faults.activate("clock_untrusted")
        self.assertEqual((await self.command("reboot")).verb, "accepted")
        await self.clock.advance(2)
        await self.model.reboot()
        self.assertNotEqual(self.model.boot_id, old_boot)
        self.assertEqual(await self.position(), (5, 50))
        self.assertEqual((await self.status())["state"], "unknown")
        self.assertIn("CLOCK_UNTRUSTED", (await self.command("status")).fields["fault_codes"])
        await self.clock.advance(10)
        self.assertEqual(await self.position(), (5, 50))

    async def test_real_tcp_accepted_reboot_preserves_position(self):
        server = HardwareServer(self.model, "127.0.0.1", 0)
        await server.start()
        self.addAsyncCleanup(server.close)
        reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
        async def close_writer(writer):
            writer.close()
            await writer.wait_closed()
        self.addAsyncCleanup(close_writer, writer)

        async def request(line):
            writer.write(line.encode() + b"\n")
            await writer.drain()
            return parse_response(await asyncio.wait_for(reader.readline(), 1))

        old_boot = (await request("#status <id=1>")).fields["boot_id"]
        self.assertEqual((await request("#run <id=2>: name=move, azimuth=20, elevation=55, unit=deg")).verb,
                         "accepted")
        await self.clock.advance(0.5)
        self.assertEqual((await request("#reboot <id=3>")).verb, "accepted")
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
        writer.close()
        await writer.wait_closed()

        async def reconnect():
            while not server.listening:
                await asyncio.sleep(0.01)
            return await asyncio.open_connection("127.0.0.1", server.port)

        reader, writer = await asyncio.wait_for(reconnect(), 2)
        try:
            self.assertNotEqual((await request("#status <id=1>")).fields["boot_id"], old_boot)
            position = (await request("#get <id=2>: name=position")).fields["value"]
            self.assertEqual(tuple(Decimal(str(item)) for item in position), (5, 50))
            self.assertEqual((await request("#status <id=3>: name=move")).fields["state"], "unknown")
        finally:
            writer.close()
            await writer.wait_closed()

    async def test_real_tcp_disconnect_does_not_cancel_move(self):
        server = HardwareServer(self.model, "127.0.0.1", 0)
        await server.start()
        self.addAsyncCleanup(server.close)

        async def session():
            reader, writer = await asyncio.open_connection("127.0.0.1", server.port)

            async def request(line):
                writer.write(line.encode() + b"\n")
                await writer.drain()
                return parse_response(await asyncio.wait_for(reader.readline(), 1))
            return request, writer

        request, writer = await session()
        try:
            result = await request("#run <id=1>: name=move, azimuth=20, elevation=55, unit=deg")
            self.assertEqual(result.verb, "accepted")
        finally:
            writer.close()
            await writer.wait_closed()
        await self.clock.advance(1)
        request, writer = await session()
        try:
            result = await request("#get <id=1>: name=position")
            self.assertEqual(tuple(Decimal(str(v)) for v in result.fields["value"]), (10, 55))
            self.assertEqual((await request("#status <id=2>: name=move")).fields["state"], "running")
            self.assertEqual((await request("#cancel <id=3>: name=move")).verb, "accepted")
        finally:
            writer.close()
            await writer.wait_closed()


if __name__ == "__main__":
    unittest.main()
