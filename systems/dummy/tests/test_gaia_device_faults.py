"""Adversarial real UDP delivery, operation evidence and Device recovery."""

import asyncio
from contextlib import ExitStack
import errno
import os
from pathlib import Path
import re
import signal
import socket
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx

from gaia_device_test_support import ManualClock, device_http, requests, routed_simulator, wait_ready
from gaia_test_support import UdpPeer
from synqaro_dummy.devices.gaia_receiver.config import ConfigurationStore, Settings


def channel_path(channel, group="drain_code"):
    return f"/channels/{channel}/{group}"


def write_body(value=250):
    return {"operation_id": str(uuid4()), "value": value}


def op_path(body):
    return f"/operations/{body['operation_id']}"


def request_id(packet, command):
    """Check a complete literal request independently of the wire codec."""
    match = re.fullmatch(rb"#" + re.escape(command) + rb" ([0-9a-f]{32})\n", packet.data)
    if match is None:
        raise AssertionError(f"Unexpected request {packet.data!r}, expected {command!r}")
    return match[1]


def response_id(packet, payload):
    match = re.fullmatch(rb"#" + re.escape(payload) + rb" ([0-9a-f]{32})\n", packet.data)
    if match is None:
        raise AssertionError(f"Unexpected reply {packet.data!r}, expected {payload!r}")
    return match[1]


async def raw_read(simulator, channel):
    """Get actual simulator state from a separate peer, never Device cache."""
    async with UdpPeer() as peer:
        rid = uuid4().hex.encode("ascii")
        await peer.send(f"#GETVD {channel} ".encode("ascii") + rid + b"\n", simulator.endpoint)
        data, source = await peer.receive()
        if source != simulator.endpoint:
            raise AssertionError(f"Unexpected peer {source!r}")
        match = re.fullmatch(rb"#(0|[1-9][0-9]*) " + rid + rb"\n", data)
        if match is None:
            raise AssertionError(f"Unexpected raw read reply {data!r}")
        return int(match[1])


async def wait_operation(http, body, status):
    async with asyncio.timeout(2):
        while True:
            r = await http.get(op_path(body))
            if r.status_code == 200 and r.json()["status"] == status:
                return r.json()
            await asyncio.sleep(0.005)


async def stop_task(task):
    if task is not None:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


class GaiaFaults(unittest.IsolatedAsyncioTestCase):
    def assert_unknown(self, response, body, wire_id, code):
        self.assertEqual(response.status_code, 502, response.text)
        record = response.json()
        self.assertEqual(record["operation_id"], body["operation_id"])
        self.assertEqual(record["status"], "unknown")
        self.assertIsNone(record["result"])
        self.assertFalse(record["cancellable"])
        self.assertEqual(record["error"]["code"], code)
        self.assertEqual(record["error"]["details"]["write_outcome"], "unknown")
        self.assertEqual(record["error"]["details"]["wire_request_id"], wire_id.decode("ascii"))
        self.assertIsNotNone(record["completed_at"])
        return record

    async def assert_quarantine(self, http, route, body, original, *, channel=1):
        state = (await http.get("/state")).json()
        self.assertIn(channel, state["status"]["write_inhibited_channels"])
        self.assertEqual(state["status"]["unresolved_operation_ids"][str(channel)], body["operation_id"])
        before = requests(route)
        for group, value in (("drain_code", 250), ("gate_code", 31), ("enabled", True)):
            candidate = write_body(value)
            blocked = await http.put(channel_path(channel, group), json=candidate)
            self.assertEqual(blocked.status_code, 409, blocked.text)
            self.assertEqual(blocked.json()["error"]["code"], "WRITE_OUTCOME_UNKNOWN")
            self.assertEqual((await http.get(op_path(candidate))).status_code, 404)
        self.assertEqual(requests(route), before)
        self.assertEqual((await http.get(op_path(body))).json(), original)

    async def test_lost_request_vs_lost_response(self):
        for direction, expected in (("request", 0), ("response", 250)):
            with self.subTest(lost=direction):
                async with routed_simulator() as (sim, route), device_http(
                        route.endpoint, udp_timeout_ms=300) as (_, http):
                    await wait_ready(http)
                    self.assertEqual((await http.get(channel_path(1))).json()["value"], 0)
                    payload = write_body()
                    barrier = route.hold_next(direction)
                    task = asyncio.create_task(http.put(channel_path(1), json=payload))
                    try:
                        packet = await route.held(barrier)
                        if direction == "request":
                            rid = request_id(packet, b"SETD 1 250")
                        else:
                            rid = response_id(packet, b"1")
                            actual_request = [p for p in route.received if p.direction == "request"][-1]
                            self.assertEqual(request_id(actual_request, b"SETD 1 250"), rid)
                        # Never release the selected datagram. Only the
                        # independent read distinguishes the physical effects.
                        self.assertEqual(await raw_read(sim, 1), expected)
                        record = self.assert_unknown(await task, payload, rid, "GAIA_TIMEOUT")
                        state = (await http.get("/state")).json()
                        self.assertIsNone(state["drain_code"][0]["value"])
                        self.assertEqual(state["drain_code"][0]["quality"], "unavailable")
                        self.assertFalse((await http.get("/health")).json()["device"]["ready"])
                        await wait_ready(http)
                        self.assertEqual((await http.get(channel_path(1))).json()["value"], expected)
                        await self.assert_quarantine(http, route, payload, record)
                        other = await http.put(channel_path(2), json=write_body(19))
                        self.assertEqual(other.status_code, 200, other.text)
                        self.assertEqual(await raw_read(sim, 2), 19)
                        self.assertEqual(requests(route).count("SETD 1 250"), 1)
                        self.assertEqual(requests(route).count("*IDN?"), 2)
                        self.assertEqual(requests(route).count("NAME?"), 2)
                    finally:
                        await stop_task(task)

    async def test_delayed_request_after_fresh_read(self):
        async with routed_simulator() as (sim, route), device_http(
                route.endpoint, udp_timeout_ms=300,
                drain_code={"acquisition_period_ms": 600000, "cache_ttl_ms": 10000}) as (_, http):
            await wait_ready(http)
            payload = write_body()
            held = route.hold_next("request")
            task = asyncio.create_task(http.put(channel_path(1), json=payload))
            try:
                old_request = await route.held(held)
                rid = request_id(old_request, b"SETD 1 250")
                record = self.assert_unknown(await task, payload, rid, "GAIA_TIMEOUT")
                await wait_ready(http)
                initial = await http.get(channel_path(1), params={"fresh": True})
                self.assertEqual(initial.json()["value"], 0)
                self.assertEqual(await raw_read(sim, 1), 0)
                # Only now deliver the original, never a retry. The response
                # proves the held datagram reached the unchanged simulator.
                late_barrier = route.hold_next("response")
                route.release(old_request)
                late_ack = await route.held(late_barrier)
                self.assertEqual(response_id(late_ack, b"1"), rid)
                self.assertEqual(await raw_read(sim, 1), 250)
                # Deliver the old ACK while a DIFFERENT actual read is active.
                read_barrier = route.hold_next("response")
                read = asyncio.create_task(http.get(channel_path(1)))
                try:
                    genuine = await route.held(read_barrier)
                    new_id = response_id(genuine, b"250")
                    self.assertNotEqual(new_id, rid)
                    route.release(late_ack)
                    await asyncio.sleep(0.03)
                    self.assertFalse(read.done())
                    route.release(genuine)
                    self.assertEqual((await read).json()["value"], 250)
                finally:
                    await stop_task(read)
                before = requests(route).count("GETVD 1")
                self.assertEqual((await http.get(channel_path(1))).json()["value"], 250)
                self.assertEqual(requests(route).count("GETVD 1"), before + 1)
                await self.assert_quarantine(http, route, payload, record)
                self.assertEqual(requests(route).count("SETD 1 250"), 1)
            finally:
                await stop_task(task)

    async def test_wrong_peer_id_malformed_and_duplicate(self):
        async with routed_simulator() as (sim, route), device_http(
                route.endpoint, udp_timeout_ms=400) as (_, http):
            await wait_ready(http)
            self.assertEqual((await http.get(channel_path(2))).json()["value"], 0)
            duplicate = [p for p in route.received if p.direction == "response"][-1]
            barrier = route.hold_next("response")
            read = asyncio.create_task(http.get(channel_path(1), params={"fresh": True}))
            try:
                genuine = await route.held(barrier)
                rid = response_id(genuine, b"0")
                spoof = b"#999 " + rid + b"\n"
                async with UdpPeer() as outsider:
                    await outsider.send(spoof, genuine.target)
                route.inject(b"#888 " + uuid4().hex.encode("ascii") + b"\n", genuine.target)
                route.inject(b"#777 " + rid + b"\r\n", genuine.target)
                route.release(duplicate)
                await asyncio.sleep(0.06)
                self.assertFalse(read.done())
                route.release(genuine)
                self.assertEqual((await read).json()["value"], 0)
            finally:
                await stop_task(read)

            # Continuing noise cannot reset the one absolute exchange deadline.
            self.assertEqual((await http.get(channel_path(3))).json()["quality"], "valid")
            held = route.hold_next("response")
            read = asyncio.create_task(http.get(channel_path(3), params={"fresh": True}))
            noise = None
            try:
                genuine = await route.held(held)
                rid = response_id(genuine, b"0")
                loop = asyncio.get_running_loop()
                started = loop.time()
                async def flood():
                    while True:
                        route.inject(b"#222 " + uuid4().hex.encode("ascii") + b"\n", genuine.target)
                        route.inject(b"#222 " + rid + b"\r\n", genuine.target)
                        await asyncio.sleep(0.02)
                noise = asyncio.create_task(flood())
                result = await asyncio.wait_for(read, 0.9)
                self.assertLess(loop.time() - started, 0.85)
                self.assertEqual(result.status_code, 502)
                self.assertEqual(result.json()["error"]["code"], "GAIA_TIMEOUT")
                self.assertEqual(result.json()["error"]["details"]["wire_request_id"], rid.decode("ascii"))
                self.assertFalse((await http.get("/health")).json()["device"]["ready"])
                sample = (await http.get("/state")).json()["drain_code"][2]
                self.assertIsNone(sample["value"])
                self.assertEqual(sample["quality"], "unavailable")
            finally:
                await stop_task(noise)
                await stop_task(read)
            await wait_ready(http)
            # A matching malformed payload in a well-framed ACK is a protocol
            # error, not ignored noise or a successful write.
            self.assertEqual((await http.get(channel_path(1))).json()["quality"], "valid")
            held = route.hold_next("response")
            payload = write_body()
            write = asyncio.create_task(http.put(channel_path(1), json=payload))
            try:
                ack = await route.held(held)
                rid = response_id(ack, b"1")
                route.release(ack, data=b"#2 " + rid + b"\n")
                record = self.assert_unknown(await write, payload, rid, "GAIA_PROTOCOL_ERROR")
                sample = (await http.get("/state")).json()["drain_code"][0]
                self.assertIsNone(sample["value"])
                self.assertEqual(sample["quality"], "unavailable")
                self.assertEqual(await raw_read(sim, 1), 250)
                self.assertFalse((await http.get("/health")).json()["device"]["ready"])
                await wait_ready(http)
                self.assertEqual((await http.get(channel_path(1), params={"fresh": True})).json()["value"], 250)
                await self.assert_quarantine(http, route, payload, record)
            finally:
                await stop_task(write)

    async def test_socket_reopen_and_identity_revalidation(self):
        clock = ManualClock()
        async with routed_simulator() as (sim, route), device_http(
                route.endpoint, clock=clock, udp_timeout_ms=400) as (_, http):
            await wait_ready(http)
            loop = asyncio.get_running_loop()
            send = loop.sock_sendto
            failed = []
            ack_hold = route.hold_next("response")

            async def fail_after_real_send(sock, data, target):
                sent = await send(sock, data, target)
                if target == route.endpoint and data.startswith(b"#SETD 1 250 ") and not failed:
                    failed.append((sock, data))
                    raise OSError(errno.EIO, "Injected post-send socket failure")
                return sent

            payload = write_body()
            with patch.object(loop, "sock_sendto", new=fail_after_real_send):
                result = await http.put(channel_path(1), json=payload)
            ack = await route.held(ack_hold)
            rid = response_id(ack, b"1")
            record = self.assert_unknown(result, payload, rid, "GAIA_SOCKET_ERROR")
            self.assertEqual(failed[0][0].fileno(), -1)
            self.assertEqual(await raw_read(sim, 1), 250)
            self.assertFalse((await http.get("/health")).json()["device"]["ready"])
            before = requests(route)
            self.assertEqual((await http.put(channel_path(2), json=write_body())).status_code, 503)
            self.assertEqual((await http.get("/description")).status_code, 200)
            self.assertEqual(requests(route), before)

            async def advance(seconds, revision, period):
                clock.advance(seconds)
                r = await http.patch("/configuration", json={"configuration_revision": revision,
                                     "health_publication_period_ms": period})
                self.assertEqual(r.status_code, 200)

            await advance(0.9, 1, 800)
            await asyncio.sleep(0.06)
            self.assertEqual(requests(route), before)
            # Drop the first revalidation response entirely. This proves
            # recovery stays closed to admission when the peer is unavailable.
            silent = route.hold_next("response")
            await advance(0.11, 2, 801)
            missing = await route.held(silent)
            response_id(missing, b"GAIA-INSPIRED RECEIVER 1")
            async with asyncio.timeout(1.5):
                while (await http.get("/state")).json()["status"]["identity"]["reason"] != "GAIA_TIMEOUT":
                    await asyncio.sleep(0.005)
            self.assertFalse((await http.get("/health")).json()["device"]["ready"])
            self.assertEqual((await http.get("/description")).status_code, 200)
            before = requests(route)
            candidate = write_body(5)
            self.assertEqual((await http.put(channel_path(2), json=candidate)).status_code, 503)
            self.assertEqual((await http.get(op_path(candidate))).status_code, 404)
            await advance(0.9, 3, 802)
            await asyncio.sleep(0.06)
            self.assertEqual(requests(route), before)
            wrong_hold = route.hold_next("response")
            await advance(0.11, 4, 803)
            identity = await route.held(wrong_hold)
            identity_id = response_id(identity, b"GAIA-INSPIRED RECEIVER 1")
            self.assertNotEqual(identity_id, rid)
            route.release(identity, data=b"#WRONG-DEVICE " + identity_id + b"\n")
            async with asyncio.timeout(1):
                while (await http.get("/state")).json()["status"]["identity"]["reason"] != "GAIA_PROTOCOL_ERROR":
                    await asyncio.sleep(0.005)
            before = requests(route)
            candidate = write_body(5)
            self.assertEqual((await http.put(channel_path(2), json=candidate)).status_code, 503)
            self.assertEqual((await http.get(op_path(candidate))).status_code, 404)
            await advance(0.9, 5, 804)
            await asyncio.sleep(0.06)
            self.assertEqual(requests(route), before)
            await advance(0.11, 6, 805)
            await wait_ready(http)
            self.assertEqual(requests(route)[-2:], ["*IDN?", "NAME?"])
            valid_requests = [p for p in route.received if p.direction == "request"]
            fresh_ids = [p.data.rsplit(b" ", 1)[-1].strip() for p in valid_requests]
            self.assertEqual(len(set(fresh_ids)), len(fresh_ids))
            await self.assert_quarantine(http, route, payload, record)
            self.assertEqual((await http.put(channel_path(2), json=write_body(5))).status_code, 200)
            self.assertEqual(requests(route).count("SETD 1 250"), 1)

    async def test_remote_channel_fault_isolation(self):
        async with routed_simulator() as (sim, route), device_http(
                route.endpoint, udp_timeout_ms=300) as (_, http):
            await wait_ready(http)
            payload = write_body()
            held = route.hold_next("response")
            task = asyncio.create_task(http.put(channel_path(1), json=payload))
            try:
                ack = await route.held(held)
                rid = response_id(ack, b"1")
                unknown = self.assert_unknown(await task, payload, rid, "GAIA_TIMEOUT")
            finally:
                await stop_task(task)
            await wait_ready(http)
            groups = ("drain_code", "gate_code", "enabled", "drain_current")
            for channel in (1, 2, 3):
                for group in groups:
                    r = await http.get(channel_path(channel, group), params={"fresh": True})
                    self.assertEqual(r.status_code, 200, r.text)
            for channel in (1, 2):
                sim.model.set_channel_fault(channel, True)
                r = await http.get(channel_path(channel), params={"fresh": True})
                self.assertEqual(r.status_code, 502)
                error = r.json()["error"]
                self.assertEqual(error["code"], "HARDWARE_FAULT")
                self.assertEqual(error["details"]["remote_code"], 1100)
                self.assertEqual(error["details"]["remote_symbol"], "ERROR_HARDWARE_FAULT")
            state = (await http.get("/state")).json()
            self.assertEqual(state["status"]["current_fault_channels"], [1, 2])
            for group in groups:
                self.assertEqual([(item["quality"], item["value"]) for item in state[group][:2]],
                                 [("unavailable", None), ("unavailable", None)])
                self.assertEqual(state[group][2]["quality"], "valid")
            before = requests(route)
            blocked = await http.put(channel_path(2, "gate_code"), json=write_body(8))
            self.assertEqual(blocked.status_code, 409)
            self.assertEqual(blocked.json()["error"]["code"], "HARDWARE_FAULT")
            self.assertEqual(requests(route), before)
            self.assertEqual((await http.put(channel_path(3), json=write_body(9))).status_code, 200)

            # Link loss turns current fault evidence into last-known evidence,
            # not permission to write after revalidation.
            held = route.hold_next("response")
            read = asyncio.create_task(http.get("/reference_voltage/1", params={"fresh": True}))
            try:
                await route.held(held)
                self.assertEqual((await read).status_code, 502)
            finally:
                await stop_task(read)
            state = (await http.get("/state")).json()
            self.assertEqual(state["status"]["current_fault_channels"], [])
            self.assertEqual(state["status"]["last_known_fault_channels"], [1, 2])
            self.assertEqual((await http.get("/health")).json()["hardware"]["health"], "unknown")
            await wait_ready(http)
            before = requests(route)
            self.assertEqual((await http.put(channel_path(2), json=write_body(4))).json()["error"]["code"],
                             "HARDWARE_FAULT")
            self.assertEqual(requests(route), before)
            for channel in (1, 2):
                sim.model.set_channel_fault(channel, False)
                self.assertEqual((await http.get(channel_path(channel), params={"fresh": True})).status_code, 200)
            state = (await http.get("/state")).json()
            self.assertEqual(state["status"]["last_known_fault_channels"], [])
            self.assertEqual(state["status"]["write_inhibited_channels"], [1])
            self.assertIsNone(state["gate_code"][1]["value"])
            await self.assert_quarantine(http, route, payload, unknown)
            self.assertEqual((await http.put(channel_path(2), json=write_body(6))).status_code, 200)

    async def test_failed_read_before_reserved_write(self):
        async with routed_simulator() as (sim, route), device_http(
                route.endpoint, udp_timeout_ms=400) as (_, http):
            await wait_ready(http)
            held = route.hold_next("response")
            read = asyncio.create_task(http.get(channel_path(1), params={"fresh": True}))
            write = None
            try:
                response = await route.held(held)
                read_rid = response_id(response, b"0")
                payload = write_body(83)
                write = asyncio.create_task(http.put(channel_path(2), json=payload))
                await wait_operation(http, payload, "accepted")
                result = await read
                self.assertEqual(result.status_code, 502)
                self.assertEqual(result.json()["error"]["details"]["wire_request_id"], read_rid.decode("ascii"))
                result = await write
                self.assertEqual(result.status_code, 502, result.text)
                record = result.json()
                self.assertEqual(record["status"], "failed")
                self.assertIsNone(record["started_at"])
                self.assertEqual(record["error"]["details"]["write_outcome"], "not_sent")
                self.assertNotIn("wire_request_id", record["error"]["details"])
                await wait_ready(http)
                self.assertNotIn("SETD 2 83", requests(route))
                self.assertEqual(await raw_read(sim, 2), 0)
                self.assertEqual((await http.get(op_path(payload))).json(), record)
                replacement = await http.put(channel_path(2), json=write_body(84))
                self.assertEqual(replacement.status_code, 200)
                self.assertEqual(await raw_read(sim, 2), 84)
            finally:
                await stop_task(read)
                await stop_task(write)

    async def test_close_and_cancellation_outcomes(self):
        for boundary in ("reserved", "send", "response", "validated_ack"):
            with self.subTest(boundary=boundary):
                async with routed_simulator() as (sim, route), device_http(
                        route.endpoint, udp_timeout_ms=60000) as (device, http):
                    await wait_ready(http)
                    # Record the actual local UDP port to verify release.
                    client_address = [p.source for p in route.received if p.direction == "request"][-1]
                    payload = write_body()
                    read = write = close = None
                    unblock = asyncio.Event()
                    reached = asyncio.Event()
                    original_send = asyncio.get_running_loop().sock_sendto
                    original_write = device.client.set_drain_code
                    loop = asyncio.get_running_loop()

                    async def suspended_send(sock, data, target):
                        sent = await original_send(sock, data, target)
                        if target == route.endpoint and data.startswith(b"#SETD 1 250 "):
                            reached.set()
                            await unblock.wait()
                        return sent

                    async def validated_write(channel, code):
                        result = await original_write(channel, code)
                        reached.set()
                        await unblock.wait()
                        return result

                    try:
                        with ExitStack() as stack:
                            if boundary == "reserved":
                                held = route.hold_next("response")
                                read = asyncio.create_task(http.get(channel_path(2), params={"fresh": True}))
                                await route.held(held)
                            elif boundary == "send":
                                held = route.hold_next("response")
                                stack.enter_context(patch.object(loop, "sock_sendto", new=suspended_send))
                            elif boundary == "response":
                                held = route.hold_next("response")
                            else:
                                stack.enter_context(patch.object(device.client, "set_drain_code", new=validated_write))

                            write = asyncio.create_task(http.put(channel_path(1), json=payload))
                            if boundary == "reserved":
                                await wait_operation(http, payload, "accepted")
                            elif boundary in ("send", "validated_ack"):
                                await asyncio.wait_for(reached.wait(), 1)
                                if boundary == "send":
                                    ack = await route.held(held)
                                    rid = response_id(ack, b"1")
                            else:
                                ack = await route.held(held)
                                rid = response_id(ack, b"1")
                            started = loop.time()
                            close = asyncio.create_task(device.close())
                            if boundary == "validated_ack":
                                async with asyncio.timeout(1):
                                    while (await http.get("/health")).json()["device"]["ready"]:
                                        await asyncio.sleep(0.005)
                                unblock.set()
                            await asyncio.wait_for(close, 2.5)
                            self.assertLess(loop.time() - started, 2.5)
                            result = await asyncio.wait_for(write, 1)
                            record = result.json()
                            if boundary == "reserved":
                                self.assertEqual((await read).status_code, 502)
                                self.assertEqual(record["status"], "failed")
                                self.assertEqual(record["error"]["details"]["write_outcome"], "not_sent")
                                self.assertEqual(await raw_read(sim, 1), 0)
                                self.assertNotIn("SETD 1 250", requests(route))
                            elif boundary == "validated_ack":
                                self.assertEqual(result.status_code, 200)
                                self.assertEqual(record["status"], "succeeded")
                                self.assertEqual(record["result"], {"channel": 1, "value": 250})
                                self.assertEqual(await raw_read(sim, 1), 250)
                            else:
                                self.assertEqual(result.status_code, 502)
                                self.assertEqual(record["status"], "unknown")
                                self.assertEqual(record["error"]["details"]["write_outcome"], "unknown")
                                self.assertEqual(record["error"]["details"]["wire_request_id"], rid.decode("ascii"))
                                self.assertEqual(await raw_read(sim, 1), 250)
                                self.assertEqual((await http.get("/state")).json()["status"]
                                                 ["write_inhibited_channels"], [1])
                            self.assertEqual((await http.get(op_path(payload))).json(), record)
                            self.assertLessEqual(requests(route).count("SETD 1 250"), 1)
                            self.assertFalse((await http.get("/health")).json()["device"]["ready"])
                            before = requests(route)
                            self.assertEqual((await http.put(channel_path(3), json=write_body())).status_code, 503)
                            self.assertEqual(requests(route), before)
                            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                                sock.bind(("0.0.0.0", client_address[1]))
                    finally:
                        unblock.set()
                        for pending in (close, read, write):
                            await stop_task(pending)

    async def test_cancelled_exchange_metadata_and_latch(self):
        async with routed_simulator() as (sim, route), device_http(
                route.endpoint, udp_timeout_ms=60000) as (device, http):
            await wait_ready(http)
            payload = write_body()
            held = route.hold_next("response")
            write = asyncio.create_task(http.put(channel_path(1), json=payload))
            try:
                ack = await route.held(held)
                rid = response_id(ack, b"1")
                # Act at the retained execution task, not the shielded HTTP
                # awaiter. No public operation-cancellation API is introduced.
                device.operations._task.cancel()
                result = await asyncio.wait_for(write, 2)
                record = self.assert_unknown(result, payload, rid, "GAIA_CLOSED")
                self.assertEqual(await raw_read(sim, 1), 250)
                self.assertFalse((await http.get("/health")).json()["device"]["ready"])
                await wait_ready(http)
                await self.assert_quarantine(http, route, payload, record)
                self.assertEqual((await http.put(channel_path(2), json=write_body(7))).status_code, 200)
                self.assertEqual(requests(route).count("SETD 1 250"), 1)
            finally:
                await stop_task(write)

    async def test_unexpected_validated_remote_rejection(self):
        async with UdpPeer() as peer, device_http(peer.endpoint) as (_, http):
            async def answer(command, value):
                data, source = await peer.receive()
                match = re.fullmatch(rb"#" + re.escape(command) + rb" ([0-9a-f]{32})\n", data)
                self.assertIsNotNone(match, data)
                rid = match[1]
                await peer.send(b"#" + value + b" " + rid + b"\n", source)
                return rid.decode("ascii")

            await answer(b"*IDN?", b"GAIA-INSPIRED RECEIVER 1")
            await answer(b"NAME?", b"DUMMY-GAIA-RECEIVER")
            await wait_ready(http)
            read = asyncio.create_task(http.get(channel_path(1)))
            try:
                await answer(b"GETVD 1", b"31")
                sample = (await read).json()
            finally:
                await stop_task(read)
            payload = write_body()
            write = asyncio.create_task(http.put(channel_path(1), json=payload))
            try:
                rid = await answer(b"SETD 1 250", b"ERROR(1000)[ERROR_ARGS_NOT_VALID]")
                result = await write
                self.assertEqual(result.status_code, 502)
                record = result.json()
                self.assertEqual(record["status"], "failed")
                self.assertIsNone(record["result"])
                error = record["error"]
                self.assertEqual(error["category"], "PROTOCOL")
                self.assertEqual(error["code"], "GAIA_REMOTE_REJECTION")
                self.assertEqual(error["details"]["remote_code"], 1000)
                self.assertEqual(error["details"]["remote_symbol"], "ERROR_ARGS_NOT_VALID")
                self.assertEqual(error["details"]["write_outcome"], "rejected")
                self.assertEqual(error["details"]["wire_request_id"], rid)
                state = (await http.get("/state")).json()
                self.assertEqual(state["drain_code"][0], {"index": 1, **sample})
                self.assertEqual(state["status"]["write_inhibited_channels"], [])
                self.assertEqual((await http.get(op_path(payload))).json(), record)
                self.assertTrue((await http.get("/health")).json()["device"]["ready"])
            finally:
                await stop_task(write)
            read = asyncio.create_task(http.get(channel_path(1), params={"fresh": True}))
            try:
                rid = await answer(b"GETVD 1", b"ERROR(1000)[ERROR_ARGS_NOT_VALID]")
                result = await read
                self.assertEqual(result.status_code, 502)
                error = result.json()["error"]
                self.assertEqual(error["category"], "PROTOCOL")
                self.assertEqual(error["code"], "GAIA_REMOTE_REJECTION")
                self.assertEqual(error["details"]["remote_code"], 1000)
                self.assertEqual(error["details"]["remote_symbol"], "ERROR_ARGS_NOT_VALID")
                self.assertEqual(error["details"]["wire_request_id"], rid)
                self.assertIsNone((await http.get("/state")).json()["drain_code"][0]["value"])
                self.assertTrue((await http.get("/health")).json()["device"]["ready"])
            finally:
                await stop_task(read)

    async def test_fresh_isolated_recovery_session(self):
        # Never restart a Device against an old endpoint with an unresolved
        # write. A new session cannot recover the old operation's evidence.
        async with routed_simulator() as (old_sim, old_route), device_http(
                old_route.endpoint, udp_timeout_ms=300) as (_, old_http):
            await wait_ready(old_http)
            old_session = (await old_http.get("/description")).json()["session_id"]
            payload = write_body()
            held = old_route.hold_next("request")
            write = asyncio.create_task(old_http.put(channel_path(1), json=payload))
            try:
                packet = await old_route.held(held)
                rid = request_id(packet, b"SETD 1 250")
                record = self.assert_unknown(await write, payload, rid, "GAIA_TIMEOUT")
                self.assertEqual(await raw_read(old_sim, 1), 0)
                old_endpoints = (old_route.endpoint, old_sim.endpoint)
                # Deliberately leave the old request held and destroy its
                # route and simulator before launching the replacement.
            finally:
                await stop_task(write)
        with ExitStack() as isolated:
            for endpoint in old_endpoints:
                sock = isolated.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                sock.bind(endpoint)
            async with routed_simulator() as (sim, route):
                self.assertNotIn(route.endpoint, old_endpoints)
                self.assertNotIn(sim.endpoint, old_endpoints)
                with TemporaryDirectory() as directory, socket.socket() as offline_broker:
                    offline_broker.bind(("127.0.0.1", 0))
                    path = Path(directory) / "device.json"
                    with socket.socket() as reserved:
                        reserved.bind(("127.0.0.1", 0))
                        port = reserved.getsockname()[1]
                    store = ConfigurationStore(path, "gaia-a")
                    with store.locked():
                        store.initialize(Settings.model_validate({
                            "name": "gaia-a", "udp_host": route.endpoint[0],
                            "udp_port": route.endpoint[1], "http_port": port,
                            "nats_url": f"nats://127.0.0.1:{offline_broker.getsockname()[1]}",
                            **{group: {"acquisition_period_ms": 600000} for group in (
                                "drain_code", "gate_code", "enabled", "drain_current",
                                "reference_voltage", "adc_temperature", "status")},
                        }))
                    root = Path(__file__).resolve().parents[3]
                    env = {**os.environ, "HOME": directory, "XDG_CONFIG_HOME": directory,
                           "PYTHONPATH": os.pathsep.join(str(root / part) for part in ("src", "systems/dummy/src"))}
                    process = await asyncio.create_subprocess_exec(
                        sys.executable, "-m", "synqaro_dummy.devices.gaia_receiver", "run", "gaia-a",
                        "--device-config", str(path), cwd=directory, env=env,
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                    try:
                        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}",
                                                     timeout=0.5, trust_env=False) as http:
                            async with asyncio.timeout(8):
                                while True:
                                    try:
                                        await wait_ready(http, timeout=0.5)
                                        break
                                    except (httpx.TransportError, TimeoutError):
                                        self.assertIsNone(process.returncode)
                                        await asyncio.sleep(0.05)
                            self.assertNotEqual((await http.get("/description")).json()["session_id"], old_session)
                            self.assertEqual((await http.get(op_path(payload))).status_code, 404)
                            state = (await http.get("/state")).json()
                            self.assertEqual(state["status"]["write_inhibited_channels"], [])
                            self.assertIsNone(state["drain_code"][0]["value"])
                            self.assertEqual((await http.get(channel_path(1), params={"fresh": True})).json()["value"], 0)
                            self.assertEqual(await raw_read(sim, 1), 0)
                            self.assertEqual(record["status"], "unknown")
                            with self.assertRaises(ValueError):
                                with ConfigurationStore(path, "gaia-a").locked():
                                    self.fail("Foreground Device did not hold its lifetime lock")
                        process.send_signal(signal.SIGINT)
                        stdout, stderr = await asyncio.wait_for(process.communicate(), 8)
                        self.assertIn(process.returncode, (0, -signal.SIGINT), stdout + stderr)
                    finally:
                        if process.returncode is None:
                            process.kill()
                            await process.communicate()
                    with ConfigurationStore(path, "gaia-a").locked() as loaded:
                        loaded.load()
                    self.assertEqual(await raw_read(sim, 1), 0)
                    self.assertEqual(requests(route).count("SETD 1 250"), 0)
