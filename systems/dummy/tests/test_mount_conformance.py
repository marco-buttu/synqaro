"""Contract 0.2 acceptance through real TCP, with deterministic model time."""

import asyncio
from decimal import Decimal
import unittest

from simquaro.server import HardwareServer
from synqaro_protocol.client import LocalFailure
from synqaro_protocol.codec import NumericToken, parse_response
from synqaro_dummy.hardware.fictitious_mount.client import MountClient
from synqaro_dummy.hardware.fictitious_mount.config import MountConfig
from synqaro_dummy.hardware.fictitious_mount.model import FictitiousMountSimulator
from synqaro_dummy.profiles.fictitious_mount import decode_position
from test_mount_simulator import ManualClock
from test_mount_client import wait_until


def move_fields(azimuth="20", elevation="55"):
    return {"name": "move", "azimuth": NumericToken(azimuth),
            "elevation": NumericToken(elevation), "unit": "deg"}


class MountConformanceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.clock = ManualClock()
        self.model, self.server = await self.mount("acceptance-mount")

    async def mount(self, identity):
        model = FictitiousMountSimulator(MountConfig(hardware_id=identity), clock=self.clock)
        self.addAsyncCleanup(model.close)
        server = HardwareServer(model, "127.0.0.1", 0)
        await server.start()
        self.addAsyncCleanup(server.close)
        return model, server

    async def client(self, server=None, identity="acceptance-mount"):
        server = server or self.server
        client = await MountClient.connect("127.0.0.1", server.port, expected_hardware_id=identity)
        self.addAsyncCleanup(client.close)
        return client

    async def raw(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.server.port)
        self.addAsyncCleanup(self.close_writer, writer)
        return reader, writer

    @staticmethod
    async def close_writer(writer):
        writer.close()
        await writer.wait_closed()

    @staticmethod
    async def response(reader):
        return parse_response(await asyncio.wait_for(reader.readline(), 3))

    async def position(self, client):
        return decode_position(await client.request("get", {"name": "position"}))

    async def status(self, client):
        return (await client.request("status", {"name": "move"})).fields

    async def test_frequent_reads_do_not_change_motion_or_sample_coherence(self):
        # Both models start together. Only the first is polled between checkpoints.
        _, other_server = await self.mount("sparse-mount")
        frequent = await self.client()
        sparse = await self.client(other_server, "sparse-mount")
        for client in (frequent, sparse):
            self.assertEqual((await client.request("run", move_fields())).verb, "accepted")

        for checkpoint, expected in [(0.5, (5, 50)), (1, (10, 55)), (2, (20, 55))]:
            while self.clock.now < checkpoint:
                step = min(0.05, checkpoint - self.clock.now)
                await self.clock.advance(step)
                sample = await self.position(frequent)
                self.assertEqual(sample.elevation, min(Decimal(55), Decimal(45) + sample.azimuth))
            for client in (frequent, sparse):
                sample = await self.position(client)
                self.assertEqual((sample.azimuth, sample.elevation), expected)
                self.assertIsNotNone(sample.sampled_at)
            self.assertEqual(await self.position(frequent), await self.position(sparse))
        for client in (frequent, sparse):
            self.assertEqual((await self.status(client))["state"], "succeeded")

    async def test_cancel_on_each_side_of_completion(self):
        client = await self.client()
        other = await self.client()
        self.assertEqual((await client.request("run", move_fields("10", "55"))).verb, "accepted")
        await self.clock.advance(0.999)
        self.assertEqual((await other.request("cancel", {"name": "move"})).verb, "accepted")
        self.assertEqual((await self.status(client))["state"], "cancelled")
        stopped = await self.position(client)
        self.assertEqual((stopped.azimuth, stopped.elevation), (Decimal("9.99"), Decimal("54.99")))
        await self.clock.advance(0.1)
        sample = await self.position(other)
        self.assertEqual((sample.azimuth, sample.elevation), (stopped.azimuth, stopped.elevation))
        self.assertEqual((await other.request("run", move_fields("10", "55"))).verb, "accepted")
        await self.clock.advance(0.002)
        result = await client.request("cancel", {"name": "move"})
        self.assertEqual((result.verb, result.fields["code"]), ("error", "NOT_RUNNING"))
        self.assertEqual((await self.status(other))["state"], "succeeded")

    async def test_wire_rejections_do_not_move_either_axis(self):
        reader, writer = await self.raw()
        writer.write(b"#get <id=1>: name=pos")
        await writer.drain()
        writer.write(b"ition\n#status <id=2>: name=move\n")
        await writer.drain()
        responses = {(reply := await self.response(reader)).request_id: reply for _ in range(2)}
        sample = decode_position(responses[1])
        self.assertEqual((sample.azimuth, sample.elevation), (0, 45))
        self.assertEqual(responses[2].fields["state"], "never_started")

        cases = [
            (b"#get <id=x>: name=position", None, "INVALID_ID"),
            (b"#run <id=2>: name=move, azimuth=10, elevation=55, unit=deg", 2, "ID_NOT_INCREASING"),
            (b"#run <id=1>: name=move, azimuth=10, elevation=55, unit=deg", 1, "ID_NOT_INCREASING"),
            (b"#run <id=3>: name=move, azimuth=10, azimuth=20, elevation=55, unit=deg", 3,
             "DUPLICATE_PARAMETER"),
            (b"#run <id=4>: name=move, azimuth=, elevation=55, unit=deg", 4, "MALFORMED_REQUEST"),
            (b"#set <id=5>: name=position, value=[20,55], unit=deg", 5, "READ_ONLY_PROPERTY"),
            (b"#get <id=6>: name=tracking", 6, "UNKNOWN_PROPERTY"),
            (b"#run <id=7>: name=tracking", 7, "UNKNOWN_PROCEDURE"),
        ]
        for frame, request_id, code in cases:
            with self.subTest(frame=frame):
                writer.write(frame + b"\n")
                await writer.drain()
                result = await self.response(reader)
                self.assertEqual((result.request_id, result.verb, result.fields["code"]),
                                 (request_id, "error", code))

        writer.write(b"#get <id=8>: name=position\n#status <id=9>: name=move\n")
        await writer.drain()
        responses = {(reply := await self.response(reader)).request_id: reply for _ in range(2)}
        sample = decode_position(responses[8])
        self.assertEqual((sample.azimuth, sample.elevation), (0, 45))
        self.assertEqual(responses[9].fields["state"], "never_started")

    async def test_fifth_outstanding_request_is_rejected_without_motion(self):
        reader, writer = await self.raw()
        self.model.faults.schedule("delay_response", when="response_ready", times=4,
                                   parameters={"delay_ms": 500})
        writer.write(b"".join(f"#get <id={i}>: name=position\n".encode() for i in range(1, 5))
                     + b"#run <id=5>: name=move, azimuth=20, elevation=55, unit=deg\n")
        await writer.drain()
        responses = {(reply := await self.response(reader)).request_id: reply for _ in range(5)}
        self.assertEqual(set(responses), {1, 2, 3, 4, 5})
        self.assertEqual(responses[5].fields["code"], "TOO_MANY_PENDING_REQUESTS")
        for i in range(1, 5):
            sample = decode_position(responses[i])
            self.assertEqual((sample.azimuth, sample.elevation), (0, 45))
        client = await self.client()
        self.assertEqual((await self.status(client))["state"], "never_started")
        sample = await self.position(client)
        self.assertEqual((sample.azimuth, sample.elevation), (0, 45))

    async def test_oversized_and_incomplete_frames_close_without_motion(self):
        for frame in (b"#run <id=1>: " + b"x" * 4096, b"#run <id=1>: name=move"):
            reader, writer = await self.raw()
            writer.write(frame)
            await writer.drain()
            self.assertEqual(await asyncio.wait_for(reader.read(), 3), b"")
        client = await self.client()
        sample = await self.position(client)
        self.assertEqual((sample.azimuth, sample.elevation), (0, 45))
        self.assertEqual((await self.status(client))["state"], "never_started")

    async def test_lost_acceptance_does_not_replay_or_interrupt_motion(self):
        client = await self.client()
        boot = client.general.fields["boot_id"]
        self.model.faults.schedule("drop_response", when="response_ready")
        with self.assertRaisesRegex(LocalFailure, "RESPONSE_TIMEOUT") as error:
            await client.request("run", move_fields())
        self.assertTrue(error.exception.uncertain)
        await self.clock.advance(0.5)
        await wait_until(lambda: client.writes_enabled)
        self.assertEqual(client.general.fields["boot_id"], boot)
        self.assertEqual((await self.status(client))["state"], "running")
        sample = await self.position(client)
        self.assertEqual((sample.azimuth, sample.elevation), (5, 50))
        await self.clock.advance(1.5)
        self.assertEqual((await self.status(client))["state"], "succeeded")
        self.assertEqual(sum(e.kind == "tx" and e.verb == "run" for e in client.evidence), 1)

    async def test_late_acceptance_is_ignored_without_replay(self):
        client = await self.client()
        self.model.faults.schedule("delay_response", when="response_ready",
                                   parameters={"delay_ms": 2300})
        with self.assertRaisesRegex(LocalFailure, "RESPONSE_TIMEOUT") as error:
            await client.request("run", move_fields())
        self.assertTrue(error.exception.uncertain)
        await wait_until(lambda: client.writes_enabled)
        await self.clock.advance(2)
        self.assertEqual((await self.status(client))["state"], "succeeded")
        await wait_until(lambda: any(e.kind == "late" and e.request_id == error.exception.request_id
                                     for e in client.evidence))
        self.assertEqual((await self.status(client))["state"], "succeeded")
        self.assertEqual(sum(e.kind == "tx" and e.verb == "run" for e in client.evidence), 1)

    async def test_malformed_acceptance_requires_fresh_observation(self):
        client = await self.client()
        self.model.faults.schedule("malformed_response", when="response_ready")
        with self.assertRaisesRegex(LocalFailure, "MALFORMED_RESPONSE") as error:
            await client.request("run", move_fields())
        self.assertTrue(error.exception.uncertain)
        await wait_until(lambda: client.writes_enabled)
        self.assertEqual(client.refreshed[("status", "move")].fields["state"], "running")
        self.assertEqual(sum(e.kind == "tx" and e.verb == "run" for e in client.evidence), 1)
        await self.clock.advance(2)
        self.assertEqual((await self.status(client))["state"], "succeeded")

    async def test_incomplete_response_reconnects_without_replaying_move(self):
        client = await self.client()
        boot = client.general.fields["boot_id"]
        self.model.faults.schedule("omit_lf", when="response_ready")
        with self.assertRaises(LocalFailure) as error:
            await client.request("run", move_fields())
        self.assertTrue(error.exception.uncertain)
        await wait_until(lambda: client.writes_enabled and
                         sum(e.kind == "tx" and e.target == "configuration" for e in client.evidence) >= 2,
                         timeout=10)
        self.assertTrue(any(e.kind in ("framing", "malformed", "unattributed_malformed")
                            for e in client.evidence))
        self.assertEqual(client.general.fields["boot_id"], boot)
        self.assertEqual(sum(e.kind == "tx" and e.verb == "run" for e in client.evidence), 1)
        await self.clock.advance(2)
        self.assertEqual((await self.status(client))["state"], "succeeded")

    async def test_model_faults_cross_the_real_client_boundary(self):
        client = await self.client()
        self.assertEqual((await client.request("run", move_fields())).verb, "accepted")
        await self.clock.advance(0.5)
        self.model.faults.activate("position_read_failure")
        self.model.faults.activate("clock_untrusted")
        response = await client.request("get", {"name": "position"})
        self.assertEqual((response.verb, response.fields["code"]), ("error", "POSITION_READ_FAILED"))
        self.assertNotIn("value", response.fields)
        self.assertEqual((await self.status(client))["state"], "running")
        self.model.faults.clear("position_read_failure")
        await self.clock.advance(0.5)
        sample = await self.position(client)
        self.assertEqual((sample.azimuth, sample.elevation), (10, 55))
        self.assertIsNone(sample.sampled_at)
        self.model.faults.activate("movement_failure")
        self.assertEqual((await self.status(client))["error_code"], "MOVE_FAILED")
        self.assertEqual(set((await client.request("status")).fields["fault_codes"]),
                         {"MOVE_FAILED", "CLOCK_UNTRUSTED"})
        await self.clock.advance(10)
        stopped = await self.position(client)
        self.assertEqual((stopped.azimuth, stopped.elevation), (10, 55))
        response = await client.request("run", move_fields())
        self.assertEqual((response.verb, response.fields["code"]), ("error", "HARDWARE_FAULT"))
        self.model.faults.clear("movement_failure")
        self.model.faults.clear("clock_untrusted")
        self.assertIsNotNone((await self.position(client)).sampled_at)
        self.assertEqual((await client.request("run", move_fields())).verb, "accepted")

    async def test_unconfirmed_completion_is_failed_not_succeeded(self):
        client = await self.client()
        self.model.faults.activate("completion_unconfirmed")
        self.assertEqual((await client.request("run", move_fields("1", "45"))).verb, "accepted")
        await self.clock.advance(39.99)
        self.assertEqual((await self.status(client))["state"], "running")
        await self.clock.advance(0.02)
        status = await self.status(client)
        self.assertEqual((status["state"], status["error_code"]), ("failed", "MOVE_TIMEOUT"))
        self.assertEqual((await client.request("status")).fields["fault_codes"], [])
        sample = await self.position(client)
        self.assertEqual((sample.azimuth, sample.elevation), (1, 45))


if __name__ == "__main__":
    unittest.main()
