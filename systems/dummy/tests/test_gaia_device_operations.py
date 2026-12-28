"""Admission, retained operation evidence and channel-local write inhibition."""

import asyncio
import unittest
from uuid import uuid4

from gaia_device_test_support import ManualClock, device_http, requests, routed_simulator, wait_ready
from gaia_test_support import UdpPeer


def write_path(channel, group="drain_code"):
    return f"/channels/{channel}/{group}"


def body(value=17, rid=None):
    return {"operation_id": rid or str(uuid4()), "value": value}


def op_path(record):
    return f"/operations/{record['operation_id']}"


async def wait_status(http, record, status):
    async with asyncio.timeout(2):
        while True:
            response = await http.get(op_path(record))
            if response.status_code == 200 and response.json()["status"] == status:
                return response.json()
            await asyncio.sleep(0.005)


async def cancel_task(task):
    if not task.done():
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


class GaiaOperations(unittest.IsolatedAsyncioTestCase):
    async def test_operation_uuid_and_rejection(self):
        async with routed_simulator() as (_, route), device_http(route.endpoint) as (_, http):
            await wait_ready(http)
            payload = body()
            held = route.hold_next("request")
            task = asyncio.create_task(http.put(write_path(1), json=payload))
            try:
                packet = await route.held(held)
                self.assertTrue(packet.data.startswith(b"#SETD 1 17 "))
                record = (await http.get(op_path(payload))).json()
                self.assertEqual(record["status"], "running")
                self.assertEqual(record["parameters"], {"channel": 1, "value": 17})
                self.assertFalse(record["cancellable"])
                self.assertIsNotNone(record["accepted_at"])
                before = requests(route)
                duplicate = await http.put(write_path(2), json={**payload, "value": 21})
                self.assertEqual(duplicate.status_code, 409)
                self.assertEqual(duplicate.json()["error"]["code"], "DUPLICATE_OPERATION_ID")
                another = body(22)
                busy = await http.put(write_path(2), json=another)
                self.assertEqual(busy.status_code, 409)
                self.assertEqual(busy.json()["error"]["code"], "BUSY")
                self.assertEqual((await http.get(op_path(another))).status_code, 404)
                refused = await http.post(op_path(payload) + "/cancel")
                self.assertEqual(refused.status_code, 409)
                self.assertEqual(refused.json()["error"]["code"], "NOT_CANCELLABLE")
                self.assertEqual((await http.post(op_path(another) + "/cancel")).status_code, 404)
                self.assertEqual(requests(route), before)
                route.release(packet)
                result = await task
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.json()["status"], "succeeded")
                self.assertEqual(result.json(), (await http.get(op_path(payload))).json())
                self.assertEqual(requests(route).count("SETD 1 17"), 1)
            finally:
                await cancel_task(task)

    async def test_reserved_write_after_read(self):
        async with routed_simulator() as (_, route), device_http(route.endpoint) as (_, http):
            await wait_ready(http)
            held = route.hold_next("response")
            read = asyncio.create_task(http.get(write_path(1), params={"fresh": True}))
            write = None
            try:
                response = await route.held(held)
                self.assertEqual(requests(route)[-1], "GETVD 1")
                payload = body()
                write = asyncio.create_task(http.put(write_path(2), json=payload))
                accepted = await wait_status(http, payload, "accepted")
                self.assertIsNone(accepted["started_at"])
                before = requests(route)
                self.assertEqual((await http.put(write_path(3), json=body())).status_code, 409)
                self.assertEqual((await http.get(write_path(3), params={"fresh": True})).status_code, 409)
                self.assertEqual(requests(route), before)
                route.release(response)
                self.assertEqual((await read).status_code, 200)
                self.assertEqual((await write).status_code, 200)
                self.assertEqual(requests(route)[-2:], ["GETVD 1", "SETD 2 17"])
            finally:
                await cancel_task(read)
                if write is not None:
                    await cancel_task(write)

    async def test_reserved_write_has_priority_over_other_due_polls(self):
        clock = ManualClock()
        async with routed_simulator() as (_, route), device_http(route.endpoint, clock=clock) as (_, http):
            await wait_ready(http)
            response_hold = route.hold_next("response")
            clock.advance(0.2)
            patched = await http.patch("/configuration", json={"configuration_revision": 1,
                                       "drain_code": {"acquisition_period_ms": 100}})
            self.assertEqual(patched.status_code, 200)
            response = await route.held(response_hold)
            self.assertEqual(requests(route)[-1], "GETVD 1")
            payload = body(81)
            write = asyncio.create_task(http.put(write_path(2), json=payload))
            try:
                await wait_status(http, payload, "accepted")
                next_request = route.hold_next("request")
                route.release(response)
                effect = await route.held(next_request)
                self.assertTrue(effect.data.startswith(b"#SETD 2 81 "), effect.data)
                route.release(effect)
                self.assertEqual((await write).status_code, 200)
                self.assertEqual(requests(route)[2:4], ["GETVD 1", "SETD 2 81"])
            finally:
                await cancel_task(write)

    async def test_reserved_write_not_sent_after_failed_read(self):
        async with routed_simulator() as (_, route), device_http(route.endpoint, udp_timeout_ms=300) as (_, http):
            await wait_ready(http)
            held = route.hold_next("response")
            read = asyncio.create_task(http.get(write_path(1), params={"fresh": True}))
            write = None
            try:
                await route.held(held)
                payload = body(56)
                write = asyncio.create_task(http.put(write_path(2), json=payload))
                await wait_status(http, payload, "accepted")
                failed = await read
                self.assertEqual(failed.status_code, 502)
                self.assertEqual(failed.json()["error"]["code"], "GAIA_TIMEOUT")
                result = await write
                self.assertEqual(result.status_code, 502)
                self.assertEqual(result.json()["status"], "failed")
                self.assertEqual(result.json()["error"]["details"]["write_outcome"], "not_sent")
                self.assertIsNone(result.json()["started_at"])
                self.assertNotIn("SETD 2 56", requests(route))
                state = (await http.get("/state")).json()
                self.assertEqual(state["status"]["unresolved_operation_ids"], {})
                self.assertIsNone(state["drain_code"][0]["value"])
                await wait_ready(http)
                self.assertNotIn("SETD 2 56", requests(route))
            finally:
                await cancel_task(read)
                if write is not None:
                    await cancel_task(write)

    async def test_known_nonfault_rejection_preserves_verified_sample(self):
        async with UdpPeer() as peer, device_http(peer.endpoint) as (_, http):
            async def answer(command, value):
                packet, source = await peer.receive()
                prefix = b"#" + command + b" "
                self.assertTrue(packet.startswith(prefix), packet)
                rid = packet[len(prefix):-1]
                self.assertEqual(len(rid), 32)
                await peer.send(b"#" + value + b" " + rid + b"\n", source)
            await answer(b"*IDN?", b"GAIA-INSPIRED RECEIVER 1")
            await answer(b"NAME?", b"DUMMY-GAIA-RECEIVER")
            await wait_ready(http)
            read = asyncio.create_task(http.get(write_path(1)))
            try:
                await answer(b"GETVD 1", b"31")
                sample = (await read).json()
            finally:
                await cancel_task(read)
            payload = body(45)
            write = asyncio.create_task(http.put(write_path(1), json=payload))
            try:
                await answer(b"SETD 1 45", b"ERROR(1000)[ERROR_ARGS_NOT_VALID]")
                r = await write
                self.assertEqual(r.status_code, 502)
                self.assertEqual(r.json()["status"], "failed")
                self.assertEqual(r.json()["error"]["details"]["write_outcome"], "rejected")
                state = (await http.get("/state")).json()
                self.assertEqual(state["drain_code"][0], {"index": 1, **sample})
                self.assertEqual(state["status"]["write_inhibited_channels"], [])
                self.assertTrue((await http.get("/health")).json()["device"]["ready"])
            finally:
                await cancel_task(write)

    async def test_board_rejection_is_not_a_channel_fault(self):
        async with UdpPeer() as peer, device_http(peer.endpoint) as (_, http):
            async def answer(command, value):
                packet, source = await peer.receive()
                prefix = b"#" + command + b" "
                self.assertTrue(packet.startswith(prefix), packet)
                rid = packet[len(prefix):-1]
                await peer.send(b"#" + value + b" " + rid + b"\n", source)
            await answer(b"*IDN?", b"GAIA-INSPIRED RECEIVER 1")
            await answer(b"NAME?", b"DUMMY-GAIA-RECEIVER")
            await wait_ready(http)
            read = asyncio.create_task(http.get("/reference_voltage/1"))
            try:
                await answer(b"GETREF 1", b"ERROR(1100)[ERROR_HARDWARE_FAULT]")
                result = await read
                self.assertEqual(result.status_code, 502)
                self.assertEqual(result.json()["error"]["code"], "GAIA_REMOTE_REJECTION")
                self.assertEqual(result.json()["error"]["details"]["remote_code"], 1100)
                self.assertEqual((await http.get("/state")).json()["status"]["current_fault_channels"], [])
                self.assertTrue((await http.get("/health")).json()["device"]["ready"])
            finally:
                await cancel_task(read)

    async def test_known_ack_and_errors(self):
        async with routed_simulator() as (sim, route), device_http(route.endpoint) as (_, http):
            await wait_ready(http)
            for group in ("drain_code", "gate_code", "enabled", "drain_current"):
                self.assertEqual((await http.get(write_path(1, group))).status_code, 200)
            sim.model.set_channel_fault(1, True)
            failed = await http.put(write_path(1), json=body())
            self.assertEqual(failed.status_code, 409, failed.text)
            record = failed.json()
            self.assertEqual(record["status"], "failed")
            self.assertIsNone(record["result"])
            self.assertEqual(record["error"]["details"]["remote_code"], 1100)
            self.assertEqual(record["error"]["details"]["remote_symbol"], "ERROR_HARDWARE_FAULT")
            self.assertEqual(record["error"]["details"]["write_outcome"], "rejected")
            state = (await http.get("/state")).json()
            self.assertEqual(state["status"]["current_fault_channels"], [1])
            for group in ("drain_code", "gate_code", "enabled", "drain_current"):
                self.assertIsNone(state[group][0]["value"])
            health = (await http.get("/health")).json()
            self.assertTrue(health["device"]["ready"])
            self.assertEqual(health["hardware"]["health"], "fault")
            before = requests(route)
            self.assertEqual((await http.put(write_path(1, "gate_code"), json=body())).status_code, 409)
            self.assertEqual(requests(route), before)
            self.assertEqual((await http.put(write_path(2), json=body())).status_code, 200)
            sim.model.set_channel_fault(1, False)
            self.assertEqual((await http.get(write_path(1), params={"fresh": True})).status_code, 200)
            self.assertEqual((await http.get("/state")).json()["status"]["current_fault_channels"], [])
            self.assertEqual((await http.put(write_path(1), json=body())).status_code, 200)

    async def test_unknown_ack_safety(self):
        async with routed_simulator() as (_, route), device_http(route.endpoint, udp_timeout_ms=150) as (_, http):
            await wait_ready(http)
            self.assertEqual((await http.get(write_path(1))).status_code, 200)
            held = route.hold_next("response")
            payload = body()
            task = asyncio.create_task(http.put(write_path(1), json=payload))
            try:
                await route.held(held)
                result = await task
                self.assertEqual(result.status_code, 502, result.text)
                record = result.json()
                self.assertEqual(record["status"], "unknown")
                self.assertIsNone(record["result"])
                self.assertEqual(record["error"]["details"]["write_outcome"], "unknown")
                state = (await http.get("/state")).json()
                self.assertEqual(state["status"]["write_inhibited_channels"], [1])
                self.assertEqual(state["status"]["unresolved_operation_ids"], {"1": payload["operation_id"]})
                self.assertIsNone(state["drain_code"][0]["value"])
                await wait_ready(http)
                before = requests(route)
                blocked = await http.put(write_path(1, "enabled"), json=body(True))
                self.assertEqual(blocked.status_code, 409)
                self.assertEqual(blocked.json()["error"]["code"], "WRITE_OUTCOME_UNKNOWN")
                self.assertEqual(requests(route), before)
                for _ in range(2):
                    self.assertEqual((await http.get(write_path(1))).json()["value"], 17)
                self.assertEqual(requests(route)[-2:], ["GETVD 1", "GETVD 1"])
                self.assertEqual((await http.get(op_path(payload))).json(), record)
                self.assertEqual((await http.put(write_path(2), json=body())).status_code, 200)
                self.assertEqual(requests(route).count("SETD 1 17"), 1)
            finally:
                await cancel_task(task)

    async def test_operation_retention(self):
        clock = ManualClock()
        async with routed_simulator() as (_, route), device_http(route.endpoint, clock=clock,
                operation_retention_count=2, operation_retention_seconds=1) as (_, http):
            await wait_ready(http)
            records = [body(i) for i in (4, 5, 6)]
            for record in records:
                self.assertEqual((await http.put(write_path(1), json=record)).status_code, 200)
                clock.advance(0.1)
            self.assertEqual((await http.get(op_path(records[0]))).status_code, 404)
            self.assertEqual((await http.get(op_path(records[1]))).status_code, 200)
            clock.advance(1.1)
            self.assertEqual((await http.get(op_path(records[2]))).status_code, 404)
            # Reserve a write behind a held read; active records cannot expire.
            hold = route.hold_next("request")
            read = asyncio.create_task(http.get(write_path(1), params={"fresh": True}))
            write = None
            try:
                packet = await route.held(hold)
                active = body(77)
                write = asyncio.create_task(http.put(write_path(2), json=active))
                await wait_status(http, active, "accepted")
                clock.advance(2)
                self.assertEqual((await http.get(op_path(active))).json()["status"], "accepted")
                route.release(packet)
                self.assertEqual((await read).status_code, 200)
                self.assertEqual((await write).status_code, 200)
            finally:
                await cancel_task(read)
                if write is not None:
                    await cancel_task(write)

    async def test_unknown_record_survives_age_and_count_limits(self):
        clock = ManualClock()
        # Delivery is controlled by a packet barrier, not a short wall-clock
        # deadline. Leave margin for the subsequent genuine UDP response.
        async with routed_simulator() as (_, route), device_http(route.endpoint, clock=clock,
                udp_timeout_ms=400, operation_retention_count=1, operation_retention_seconds=1) as (_, http):
            await wait_ready(http)
            held = route.hold_next("response")
            payload = body(16)
            write = asyncio.create_task(http.put(write_path(1), json=payload))
            try:
                await route.held(held)
                result = (await write).json()
                self.assertEqual(result["status"], "unknown")
                clock.advance(2)
                self.assertEqual((await http.get(op_path(payload))).json(), result)
                patched = await http.patch("/configuration", json={"configuration_revision": 1,
                                           "health_publication_period_ms": 700})
                self.assertEqual(patched.status_code, 200)
                await wait_ready(http)
                # A new known result cannot evict the unknown record even
                # when the configured count is exhausted.
                success = await http.put(write_path(2), json=body(33))
                self.assertEqual(success.status_code, 200)
                clock.advance(2)
                self.assertEqual((await http.get(op_path(payload))).json(), result)
                self.assertEqual((await http.get("/state")).json()["status"]["write_inhibited_channels"], [1])
            finally:
                await cancel_task(write)

    async def test_caller_disconnect_preserves_record(self):
        async with routed_simulator() as (_, route), device_http(route.endpoint) as (_, http):
            await wait_ready(http)
            payload = body(29)
            held = route.hold_next("response")
            task = asyncio.create_task(http.put(write_path(1), json=payload))
            try:
                packet = await route.held(held)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                route.release(packet)
                record = await wait_status(http, payload, "succeeded")
                self.assertEqual(record["result"], {"channel": 1, "value": 29})
                self.assertEqual(requests(route).count("SETD 1 29"), 1)
            finally:
                await cancel_task(task)
