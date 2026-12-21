"""Independent wire-oracle and real simulator tests for the mount client."""

import asyncio
from decimal import Decimal
import unittest

from simquaro.server import HardwareServer
from synqaro_protocol.client import LocalFailure
from synqaro_protocol.codec import NumericToken, parse_request, parse_response


# Literal independent profile: never built by the simulator or client under test.
DESCRIPTOR = (
    'name=configuration, protocol_version=1, hardware_id="mount-a", '
    'hardware_model=fictitious_mount, firmware_version="0.1.0", firmware_build="test-build", '
    'readonly_properties=[configuration,position], readwrite_properties=[], '
    'supported_procedures=[move], sampled_at_properties=[position], utc_clock_supported=true, '
    'position_unit=deg, azimuth_min=-180, azimuth_max=180, elevation_min=0, elevation_max=90, '
    'position_resolution=0.001, azimuth_speed=10, elevation_speed=10, max_message_bytes=4096, '
    'incomplete_message_timeout_ms=2000, max_pending_requests=4, move_timeout_ms=40000, '
    'move_cancellation=always'
)
BOOT = "mount-boot-example"
GENERAL = f'health=ok, activity=idle, fault_codes=[], boot_id="{BOOT}"'
POSITION = "value=[-12.345,67.891], unit=deg, sampled_at=2026-12-21T02:00:00.123456789Z"


def ok(fields):
    return parse_response(f"#ok <id=9>: {fields}\n".encode())


class MountProfileTests(unittest.TestCase):
    def test_descriptor_requires_exact_profile_and_identity(self):
        from synqaro_dummy.profiles.fictitious_mount import validate_descriptor

        validate_descriptor(ok(DESCRIPTOR), "mount-a")
        validate_descriptor(ok(DESCRIPTOR.replace("[configuration,position]", "[position,configuration]")), "mount-a")
        cases = [
            DESCRIPTOR.replace('hardware_id="mount-a"', 'hardware_id="mount-b"'),
            DESCRIPTOR.replace("hardware_model=fictitious_mount", "hardware_model=fictitious_receiver"),
            DESCRIPTOR.replace("protocol_version=1", "protocol_version=2"),
            DESCRIPTOR.replace("protocol_version=1", "protocol_version=1.0"),
            DESCRIPTOR.replace("azimuth_min=-180", "azimuth_min=-179.999"),
            DESCRIPTOR.replace("position_resolution=0.001", "position_resolution=0.01"),
            DESCRIPTOR.replace("position_resolution=0.001", 'position_resolution="0.001"'),
            DESCRIPTOR.replace("[configuration,position]", "[position,position]"),
            DESCRIPTOR.replace("readwrite_properties=[]", "readwrite_properties=[position]"),
            DESCRIPTOR.replace(", sampled_at_properties=[position]", ""),
            DESCRIPTOR + ", invented=1",
        ]
        for fields in cases:
            with self.subTest(fields=fields):
                with self.assertRaisesRegex(LocalFailure, "INCOMPATIBLE_DESCRIPTOR"):
                    validate_descriptor(ok(fields), "mount-a")

    def test_general_status_preserves_distinct_health_and_activity(self):
        from synqaro_dummy.profiles.fictitious_mount import validate_status

        for fields in (GENERAL, GENERAL.replace("activity=idle", "activity=moving"),
                       GENERAL.replace("health=ok", "health=fault").replace("fault_codes=[]", "fault_codes=[CLOCK_UNTRUSTED]"),
                       GENERAL.replace("health=ok", "health=unknown").replace("activity=idle", "activity=unknown"),
                       GENERAL + ", booted_at=2026-12-21T02:00:00.123456789Z"):
            validate_status(ok(fields))
        for fields in (GENERAL.replace("health=ok", "health=fault"),
                       GENERAL.replace("fault_codes=[]", "fault_codes=[MOVE_FAILED]"),
                       GENERAL.replace("activity=idle", "activity=scanning"),
                       GENERAL.replace(f', boot_id="{BOOT}"', ""),
                       GENERAL.replace('boot_id="mount-boot-example"', "boot_id=123"),
                       GENERAL.replace("health=ok", "health=fault").replace("fault_codes=[]", "fault_codes=[MOVE_FAILED,MOVE_FAILED]"),
                       GENERAL + ", booted_at=2026-02-30T02:00:00Z"):
            with self.subTest(fields=fields):
                with self.assertRaisesRegex(LocalFailure, "UNUSABLE_STATUS"):
                    validate_status(ok(fields))

    def test_position_is_exact_coherent_and_timestamp_is_not_rewritten(self):
        from synqaro_dummy.profiles.fictitious_mount import decode_position

        sample = decode_position(ok(POSITION))
        self.assertEqual((sample.azimuth, sample.elevation), (Decimal("-12.345"), Decimal("67.891")))
        self.assertEqual(sample.sampled_at, "2026-12-21T02:00:00.123456789Z")
        self.assertIsNone(decode_position(ok("value=[180,0], unit=deg")).sampled_at)
        for fields in ("value=[-180.001,45], unit=deg", "value=[0,90.001], unit=deg",
                       "value=[0.0001,45], unit=deg", "value=[1e-1000,45], unit=deg",
                       'value=["0",45], unit=deg', "value=[0], unit=deg",
                       "value=[0,45,1], unit=deg", "value=[0,45], unit=rad",
                       "value=[0,45]", "value=[0,45], unit=deg, sampled_at=bad",
                       "value=[0,45], unit=deg, extra=1"):
            with self.subTest(fields=fields):
                with self.assertRaisesRegex(LocalFailure, "UNUSABLE_POSITION"):
                    decode_position(ok(fields))

    def test_named_status_requires_only_applicable_fields(self):
        from synqaro_dummy.profiles.fictitious_mount import refresh_usable

        target = ("status", "move")
        for fields in ("name=move, state=never_started", "name=move, state=unknown",
                       "name=move, state=running", "name=move, state=cancelling",
                       "name=move, state=succeeded, finished_at=2026-12-21T02:00:00Z",
                       "name=move, state=cancelled", "name=move, state=failed, error_code=MOVE_TIMEOUT",
                       "name=move, state=failed, error_code=FUTURE_ERROR"):
            self.assertTrue(refresh_usable(target, ok(fields)))
        for fields in ("name=move, state=failed", "name=scan, state=running",
                       "name=move, state=running, error_code=MOVE_FAILED",
                       "name=move, state=running, finished_at=2026-12-21T02:00:00Z",
                       "name=move, state=unknown, started_at=2026-12-21T02:00:00Z",
                       "name=move, state=finished", "name=move, state=running, progress=100"):
            with self.subTest(fields=fields):
                with self.assertRaisesRegex(LocalFailure, "UNUSABLE_REFRESH"):
                    refresh_usable(target, ok(fields))


class Peer:
    """Literal control peer, with independently recorded requests and failures."""

    def __init__(self, mode="normal"):
        self.mode = mode
        self.requests = []
        self.tasks = set()
        self.writers = set()
        self.connections = 0

    async def start(self):
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def close(self):
        self.server.close()
        await self.server.wait_closed()
        for writer in tuple(self.writers):
            writer.close()
        if self.tasks:
            await asyncio.wait_for(asyncio.gather(*tuple(self.tasks)), 2)

    async def handle(self, reader, writer):
        self.connections += 1
        connection = self.connections
        task = asyncio.current_task()
        self.tasks.add(task)
        self.writers.add(writer)
        try:
            while wire := await reader.readline():
                request = parse_request(wire)
                verb, fields, rid = request.verb, request.fields, request.request_id
                self.requests.append((connection, verb, dict(fields)))
                name = fields.get("name")
                kind = "ok"
                if (verb, name) == ("get", "configuration"):
                    body = DESCRIPTOR
                    if self.mode == "wrong_identity" or (self.mode == "wrong_reconnect" and connection > 1):
                        body = body.replace('hardware_id="mount-a"', 'hardware_id="mount-b"')
                elif verb == "status" and name is None:
                    body = GENERAL.replace("health=ok", "health=fault") if self.mode == "bad_status" else GENERAL
                elif verb == "get" and name == "position":
                    body = POSITION
                    if self.mode == "bad_position":
                        body = "value=[0,91], unit=deg"
                    elif self.mode == "read_error":
                        kind, body = "error", "code=POSITION_READ_FAILED"
                elif verb == "run" and name == "move":
                    if self.mode in ("lost_run", "bad_refresh"):
                        continue  # No reply; execution outcome is uncertain.
                    if self.mode in ("disconnect", "wrong_reconnect"):
                        return
                    kind, body = "accepted", ""
                elif verb == "cancel" and name == "move":
                    kind, body = "accepted", "name=move"
                elif verb == "status" and name == "move":
                    body = "name=move, state=running"
                    if self.mode == "bad_refresh":
                        body += ", finished_at=2026-12-21T02:00:00Z"
                elif verb == "reboot":
                    kind, body = "accepted", ""
                else:
                    raise AssertionError(f"Unexpected request: {wire!r}")
                suffix = ": " + body if body else ""
                writer.write(f"#{kind} <id={rid}>{suffix}\n".encode())
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
            self.writers.discard(writer)
            self.tasks.discard(task)


async def wait_until(predicate, timeout=5):
    async def poll():
        while not predicate():
            await asyncio.sleep(0.01)
    await asyncio.wait_for(poll(), timeout)


class MountClientTests(unittest.IsolatedAsyncioTestCase):
    async def peer(self, mode="normal", *, read_only=False):
        from synqaro_dummy.hardware.fictitious_mount.client import MountClient

        peer = Peer(mode)
        await peer.start()
        self.addAsyncCleanup(peer.close)
        client = await MountClient.connect("127.0.0.1", peer.port,
                                           expected_hardware_id="mount-a", read_only=read_only)
        self.addAsyncCleanup(client.close)
        return peer, client

    @staticmethod
    async def move(client):
        return await client.request("run", {"name": "move", "azimuth": NumericToken("12.345"),
                                            "elevation": NumericToken("55"), "unit": "deg"})

    async def test_normal_profile_and_hardware_errors(self):
        peer, client = await self.peer()
        self.assertTrue(client.ready)
        self.assertTrue(client.writes_enabled)
        self.assertEqual(client.descriptor.fields["hardware_id"], "mount-a")
        response = await client.request("get", {"name": "position"})
        self.assertEqual(response.fields["sampled_at"], "2026-12-21T02:00:00.123456789Z")
        self.assertEqual((await self.move(client)).verb, "accepted")
        self.assertEqual((await client.request("status", {"name": "move"})).fields["state"], "running")
        self.assertEqual((await client.request("cancel", {"name": "move"})).verb, "accepted")
        peer.mode = "read_error"
        response = await client.request("get", {"name": "position"})
        self.assertEqual((response.verb, response.fields["code"]), ("error", "POSITION_READ_FAILED"))
        self.assertTrue(client.ready)

    async def test_incompatible_bootstrap_and_read_only_client_send_no_move(self):
        from synqaro_dummy.hardware.fictitious_mount.client import MountClient

        for mode, code in (("wrong_identity", "INCOMPATIBLE_DESCRIPTOR"), ("bad_status", "UNUSABLE_STATUS")):
            peer = Peer(mode)
            await peer.start()
            self.addAsyncCleanup(peer.close)
            with self.assertRaisesRegex(LocalFailure, code):
                await MountClient.connect("127.0.0.1", peer.port, expected_hardware_id="mount-a")
            self.assertFalse(any(verb == "run" for _, verb, _ in peer.requests))
        peer, client = await self.peer(read_only=True)
        with self.assertRaisesRegex(LocalFailure, "READ_ONLY_CLIENT"):
            await self.move(client)
        self.assertFalse(any(verb == "run" for _, verb, _ in peer.requests))

    async def test_ordinary_malformed_position_is_not_exposed_as_valid(self):
        peer, client = await self.peer("bad_position")
        with self.assertRaisesRegex(LocalFailure, "UNUSABLE_POSITION"):
            await client.request("get", {"name": "position"})
        self.assertTrue(client.ready)
        peer.mode = "normal"
        self.assertEqual((await client.request("get", {"name": "position"})).verb, "ok")

    async def test_malformed_ordinary_status_is_not_exposed_as_valid(self):
        peer, client = await self.peer()
        peer.mode = "bad_status"
        with self.assertRaisesRegex(LocalFailure, "UNUSABLE_STATUS"):
            await client.request("status")
        peer.mode = "bad_refresh"
        with self.assertRaisesRegex(LocalFailure, "UNUSABLE_MOVE_STATUS"):
            await client.request("status", {"name": "move"})
        self.assertTrue(client.ready)
        peer.mode = "normal"
        self.assertEqual((await client.request("status", {"name": "move"})).fields["state"], "running")

    async def test_uncertain_move_refreshes_without_replay(self):
        peer, client = await self.peer("lost_run")
        with self.assertRaisesRegex(LocalFailure, "RESPONSE_TIMEOUT") as error:
            await self.move(client)
        self.assertTrue(error.exception.uncertain)
        await wait_until(lambda: client.writes_enabled)
        self.assertEqual(sum(verb == "run" for _, verb, _ in peer.requests), 1)
        self.assertEqual(client.refreshed[("status", "move")].fields["state"], "running")
        self.assertEqual(peer.connections, 1)
        self.assertTrue(client.uncertainties)

    async def test_invalid_refresh_keeps_writes_disabled(self):
        peer, client = await self.peer("bad_refresh")
        with self.assertRaisesRegex(LocalFailure, "RESPONSE_TIMEOUT"):
            await self.move(client)
        await wait_until(lambda: any(e.kind == "unusable_refresh" for e in client.evidence))
        self.assertFalse(client.writes_enabled)
        with self.assertRaisesRegex(LocalFailure, "WRITES_DISABLED"):
            await self.move(client)
        self.assertEqual(sum(verb == "run" for _, verb, _ in peer.requests), 1)
        peer.mode = "normal"
        await client.request("status", {"name": "move"})
        self.assertTrue(client.writes_enabled)

    async def test_disconnect_rechecks_descriptor_and_observed_state_without_replay(self):
        peer, client = await self.peer("disconnect")
        with self.assertRaises(LocalFailure) as error:
            await self.move(client)
        self.assertTrue(error.exception.uncertain)
        await wait_until(lambda: client.writes_enabled and peer.connections >= 2)
        self.assertEqual(sum(verb == "run" for _, verb, _ in peer.requests), 1)
        self.assertEqual(client.refreshed[("status", "move")].fields["state"], "running")
        reconnect = [(verb, fields.get("name")) for connection, verb, fields in peer.requests if connection == 2]
        self.assertEqual(reconnect[:3], [("get", "configuration"), ("status", None), ("status", "move")])

    async def test_wrong_identity_on_reconnect_never_enables_writes(self):
        peer, client = await self.peer("wrong_reconnect")
        with self.assertRaises(LocalFailure):
            await self.move(client)
        await wait_until(lambda: any(e.kind == "reconnect_failed" and "INCOMPATIBLE_DESCRIPTOR" in e.message
                                     for e in client.evidence))
        self.assertFalse(client.writes_enabled)
        self.assertEqual(sum(verb == "run" for _, verb, _ in peer.requests), 1)


class MountEndToEndTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from synqaro_dummy.hardware.fictitious_mount.client import MountClient
        from synqaro_dummy.hardware.fictitious_mount.config import MountConfig
        from synqaro_dummy.hardware.fictitious_mount.model import FictitiousMountSimulator
        from test_mount_simulator import ManualClock

        self.clock = ManualClock()
        self.model = FictitiousMountSimulator(MountConfig(hardware_id="mount-a"), clock=self.clock)
        self.addAsyncCleanup(self.model.close)
        self.server = HardwareServer(self.model, "127.0.0.1", 0)
        await self.server.start()
        self.addAsyncCleanup(self.server.close)
        self.client = await MountClient.connect("127.0.0.1", self.server.port, expected_hardware_id="mount-a")
        self.addAsyncCleanup(self.client.close)

    async def test_direct_control_two_clients_and_coherent_position(self):
        from synqaro_dummy.hardware.fictitious_mount.client import MountClient
        from synqaro_dummy.profiles.fictitious_mount import decode_position

        other = await MountClient.connect("127.0.0.1", self.server.port, expected_hardware_id="mount-a")
        self.addAsyncCleanup(other.close)
        fields = {"name": "move", "azimuth": NumericToken("20"), "elevation": NumericToken("55"), "unit": "deg"}
        self.assertEqual((await self.client.request("run", fields)).verb, "accepted")
        self.assertEqual((await other.request("run", fields)).fields["code"], "BUSY")
        await self.clock.advance(1)
        sample = decode_position(await other.request("get", {"name": "position"}))
        self.assertEqual((sample.azimuth, sample.elevation), (10, 55))
        self.assertEqual(sample.sampled_at, "2026-01-01T00:00:01.000000Z")
        await self.client.close()
        await self.clock.advance(0.5)
        sample = decode_position(await other.request("get", {"name": "position"}))
        self.assertEqual((sample.azimuth, sample.elevation), (15, 55))
        self.assertEqual((await other.request("cancel", {"name": "move"})).verb, "accepted")
        self.assertEqual((await other.request("status", {"name": "move"})).fields["state"], "cancelled")

    async def test_managed_reboot_reconnects_and_reports_new_boot(self):
        from synqaro_dummy.profiles.fictitious_mount import decode_position

        old_boot = self.client.general.fields["boot_id"]
        fields = {"name": "move", "azimuth": NumericToken("20"), "elevation": NumericToken("55"), "unit": "deg"}
        self.assertEqual((await self.client.request("run", fields)).verb, "accepted")
        await self.clock.advance(0.5)
        self.assertEqual((await self.client.request("reboot")).verb, "accepted")
        await wait_until(lambda: self.client.writes_enabled and self.client.general.fields["boot_id"] != old_boot)
        result = decode_position(await self.client.request("get", {"name": "position"}))
        self.assertEqual((result.azimuth, result.elevation), (5, 50))
        self.assertEqual((await self.client.request("status", {"name": "move"})).fields["state"], "unknown")
        tx = [item for item in self.client.evidence if item.kind == "tx" and item.verb == "reboot"]
        self.assertEqual(len(tx), 1)


if __name__ == "__main__":
    unittest.main()
