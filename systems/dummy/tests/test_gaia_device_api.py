"""Typed Device HTTP behavior over independently observed loopback UDP."""

import asyncio
import unittest
from unittest.mock import patch
from uuid import uuid4

from gaia_device_test_support import ManualClock, device_http, requests, routed_simulator, wait_ready


GROUPS = {"drain_code": 10, "gate_code": 10, "enabled": 10, "drain_current": 10,
          "reference_voltage": 2, "adc_temperature": 2}


def channel_path(channel, group):
    return f"/channels/{channel}/{group}"


def entry(snapshot, group, index):
    return next(item for item in snapshot[group] if item["index"] == index)


class GaiaAPI(unittest.IsolatedAsyncioTestCase):
    async def test_public_schema_and_passive_state(self):
        async with routed_simulator() as (_, route):
            held = route.hold_next("request")
            async with device_http(route.endpoint, udp_timeout_ms=60000) as (_, http):
                await route.held(held)
                state = (await http.get("/state")).json()
                for group, count in GROUPS.items():
                    self.assertEqual(len(state[group]), count)
                    self.assertEqual([item["index"] for item in state[group]], list(range(1, count+1)))
                    for item in state[group]:
                        self.assertEqual((item["value"], item["quality"], item["acquired_at"],
                                          item["received_at"]), (None, "unavailable", None, None))
                self.assertIsNone(state["status"]["identity"]["value"])
                self.assertIsNone(state["status"]["board_name"]["value"])
                self.assertEqual(requests(route), ["*IDN?"])
                unavailable = await http.get(channel_path(1, "drain_code"))
                self.assertEqual(unavailable.status_code, 503)
                self.assertEqual(unavailable.json()["error"]["code"], "DEVICE_NOT_READY")
                schema = (await http.get("/openapi.json")).json()
                paths = schema["paths"]
                expected = {"/description": {"get"}, "/configuration": {"get", "patch"},
                            "/health": {"get"}, "/state": {"get"},
                            "/operations/{operation_id}": {"get"},
                            "/operations/{operation_id}/cancel": {"post"}}
                for group in GROUPS:
                    if GROUPS[group] == 10:
                        expected[f"/channels/{{channel}}/{group}"] = (
                            {"get", "put"} if group != "drain_current" else {"get"})
                    else:
                        expected[f"/{group}/{{index}}"] = {"get"}
                self.assertEqual({path: set(methods) for path, methods in paths.items()}, expected)
                schemas = schema["components"]["schemas"]
                def resolve(model):
                    return schemas[model["$ref"].split("/")[-1]] if "$ref" in model else model
                snapshot_schema = resolve(paths["/state"]["get"]["responses"]["200"]["content"]["application/json"]["schema"])
                for group, unit in (("drain_current", "mA"), ("reference_voltage", "V"),
                                    ("adc_temperature", "Cel"), ("drain_code", None),
                                    ("gate_code", None), ("enabled", None)):
                    path = channel_path("{channel}", group) if GROUPS[group] == 10 else f"/{group}/{{index}}"
                    response = resolve(paths[path]["get"]["responses"]["200"]["content"]["application/json"]["schema"])
                    self.assertEqual(response["properties"]["value"].get("x-unit"), unit)
                    indexed = resolve(snapshot_schema["properties"][group]["items"])
                    self.assertEqual(indexed["properties"]["value"].get("x-unit"), unit)
                self.assertEqual(requests(route), ["*IDN?"])

    async def test_indexed_reads_and_writes(self):
        async with routed_simulator() as (_, route), device_http(route.endpoint) as (_, http):
            await wait_ready(http)
            async def read(group, index, value):
                path = channel_path(index, group) if GROUPS[group] == 10 else f"/{group}/{index}"
                response = await http.get(path, params={"fresh": "true"})
                self.assertEqual(response.status_code, 200, response.text)
                obs = response.json()
                self.assertEqual(obs["value"], value)
                self.assertIs(type(obs["value"]), type(value))
                self.assertEqual(obs["quality"], "valid")
                self.assertIsNone(obs["acquired_at"])
                return obs
            async def write(group, channel, value):
                response = await http.put(channel_path(channel, group),
                                          json={"operation_id": str(uuid4()), "value": value})
                self.assertEqual(response.status_code, 200, response.text)
                op = response.json()
                self.assertEqual(op["status"], "succeeded")
                self.assertEqual(op["result"], {"channel": channel, "value": value})
                self.assertIs(type(op["result"]["value"]), type(value))
                state = (await http.get("/state")).json()
                self.assertIsNone(entry(state, group, channel)["value"])
                if group == "enabled":
                    self.assertIsNone(entry(state, "drain_current", channel)["value"])
                return op
            unaffected = await read("gate_code", 1, 0)
            await read("drain_code", 1, 0)
            for code in (250, 0, 1023):
                await write("drain_code", 1, code)
                await read("drain_code", 1, code)
            self.assertEqual(entry((await http.get("/state")).json(), "gate_code", 1)["received_at"],
                             unaffected["received_at"])
            await read("drain_code", 2, 0)
            await read("gate_code", 10, 0)
            for code in (1023, 0):
                await write("gate_code", 10, code)
                await read("gate_code", 10, code)
            await read("enabled", 1, False)
            await read("drain_current", 1, 0)
            await write("enabled", 1, True)
            await read("enabled", 1, True)
            await read("drain_current", 1, 25)
            await write("drain_code", 1, 333)
            await read("drain_code", 1, 333)
            await write("enabled", 1, False)
            await read("enabled", 1, False)
            await read("drain_current", 1, 0)
            await read("drain_code", 1, 333)
            for index, voltage, temp in ((1, 2.5, 32), (2, 5.0, 34)):
                await read("reference_voltage", index, voltage)
                await read("adc_temperature", index, temp)
            actual = requests(route)
            self.assertIn("SETD 1 250", actual)
            self.assertIn("SETD 1 1023", actual)
            self.assertIn("SETG 10 0", actual)
            self.assertIn("ENABLE 1", actual)
            self.assertIn("DISABLE 1", actual)
            self.assertIn("GETREF 2", actual)
            self.assertIn("GETEMP 2", actual)

    async def test_strict_input_no_effect(self):
        async with routed_simulator() as (_, route), device_http(route.endpoint) as (_, http):
            await wait_ready(http)
            before = requests(route)
            for path in ("/channels/0/drain_code", "/channels/11/drain_code", "/channels/01/drain_code",
                         "/channels/+1/drain_code", "/reference_voltage/0", "/adc_temperature/3"):
                r = await http.get(path)
                self.assertEqual(r.status_code, 422, (path, r.text))
            rid = str(uuid4())
            for group, value in (("drain_code", "2"), ("drain_code", True), ("drain_code", 1.5),
                                 ("drain_code", 1.0), ("drain_code", -1), ("gate_code", 1024),
                                 ("enabled", 1), ("enabled", "true"), ("enabled", None)):
                r = await http.put(channel_path(1, group), json={"operation_id": rid, "value": value})
                self.assertEqual(r.status_code, 422, (group, value, r.text))
            for body in ({"operation_id": "bad", "value": 2},
                         {"operation_id": rid, "value": 2, "private": "do-not-reflect"}):
                r = await http.put(channel_path(1, "drain_code"), json=body)
                self.assertEqual(r.status_code, 422)
                self.assertNotIn("do-not-reflect", r.text)
            duplicate = await http.put(channel_path(1, "drain_code"),
                content=f'{{"operation_id":"{rid}","value":1,"value":2}}',
                headers={"Content-Type": "application/json"})
            self.assertEqual(duplicate.status_code, 422)
            invalid_utf8 = await http.put(channel_path(1, "drain_code"), content=b'{"value":"\xff"}',
                                         headers={"Content-Type": "application/json"})
            self.assertEqual(invalid_utf8.status_code, 422)
            self.assertEqual((await http.get(f"/operations/{rid}")).status_code, 404)
            self.assertEqual(requests(route), before)

    async def test_fresh_cache_and_stale_individually(self):
        clock = ManualClock()
        async with routed_simulator() as (_, route), device_http(route.endpoint, clock=clock,
                drain_code={"acquisition_period_ms": 60000, "cache_ttl_ms": 500, "stale_after_ms": 1000}) as (_, http):
            await wait_ready(http)
            first = (await http.get(channel_path(1, "drain_code"))).json()
            clock.advance(0.2)
            second = (await http.get(channel_path(2, "drain_code"))).json()
            self.assertNotEqual(first["received_at"], second["received_at"])
            before = requests(route)
            self.assertEqual((await http.get(channel_path(1, "drain_code"))).json(), first)
            self.assertEqual(requests(route), before)
            current = (await http.get(channel_path(1, "drain_code"), params={"fresh": True})).json()
            self.assertNotEqual(current["received_at"], first["received_at"])
            self.assertEqual(requests(route)[-1], "GETVD 1")
            clock.advance(1.1)
            before = requests(route)
            state = (await http.get("/state")).json()
            self.assertEqual(entry(state, "drain_code", 1)["quality"], "stale")
            self.assertEqual(entry(state, "drain_code", 1)["value"], 0)
            self.assertEqual(entry(state, "drain_code", 1)["received_at"], current["received_at"])
            self.assertEqual(requests(route), before)
            patched = await http.patch("/configuration", json={"configuration_revision": 1,
                                       "drain_code": {"cache_ttl_ms": 0}})
            self.assertEqual(patched.status_code, 200)
            for _ in range(2):
                self.assertEqual((await http.get(channel_path(1, "drain_code"))).status_code, 200)
            self.assertEqual(requests(route)[-2:], ["GETVD 1", "GETVD 1"])

    async def test_scheduler_fairness_and_hot_policy(self):
        clock = ManualClock()
        async with routed_simulator() as (_, route), device_http(route.endpoint, clock=clock) as (_, http):
            await wait_ready(http)
            cache = (await http.get(channel_path(10, "gate_code"))).json()
            request_barrier = route.hold_next("request")
            active = asyncio.create_task(http.get(channel_path(1, "drain_code"), params={"fresh": True}))
            try:
                request = await route.held(request_barrier)
                self.assertIn(b"#GETVD 1 ", request.data)
                clock.advance(0.2)
                patch = await http.patch("/configuration", json={"configuration_revision": 1,
                              "drain_code": {"acquisition_period_ms": 100}})
                self.assertEqual(patch.status_code, 200)
                before = requests(route)
                self.assertEqual((await http.get(channel_path(10, "gate_code"))).json(), cache)
                busy = await http.get(channel_path(2, "gate_code"), params={"fresh": True})
                self.assertEqual(busy.status_code, 409)
                self.assertEqual(busy.json()["error"]["code"], "BUSY")
                self.assertEqual(requests(route), before)
                # Hold the next periodic request; one exchange must finish before it starts.
                periodic_barrier = route.hold_next("request")
                route.release(request)
                self.assertEqual((await active).status_code, 200)
                periodic = await route.held(periodic_barrier)
                self.assertTrue(periodic.data.startswith(b"#GETVD "))
                busy = await http.get(channel_path(3, "gate_code"), params={"fresh": True})
                self.assertEqual(busy.status_code, 409)
                route.release(periodic)
                async with asyncio.timeout(2):
                    while len(set(requests(route)[2:]) & {f"GETVD {i}" for i in range(1, 11)}) < 10:
                        await asyncio.sleep(0.005)
                self.assertEqual(len([c for c in requests(route)[4:] if c.startswith("GETVD ")]),
                                 len(set(c for c in requests(route)[4:] if c.startswith("GETVD "))))
            finally:
                if not active.done():
                    active.cancel()
                    await asyncio.gather(active, return_exceptions=True)

    async def test_http_can_claim_between_overdue_polls(self):
        # Use a test-only scheduling barrier at the actual exchange release:
        # both the periodic and competing HTTP-style acquire use the real
        # client and UDP simulator, not a mocked read or a fake result.
        clock = ManualClock()
        async with routed_simulator() as (_, route), device_http(route.endpoint, clock=clock) as (device, http):
            await wait_ready(http)
            held = route.hold_next("response")
            clock.advance(0.2)
            patched = await http.patch("/configuration", json={"configuration_revision": 1,
                                       "drain_code": {"acquisition_period_ms": 100}})
            self.assertEqual(patched.status_code, 200)
            response = await route.held(held)
            self.assertEqual(requests(route)[-1], "GETVD 1")
            scheduled = asyncio.Event()
            contenders = []
            original_release = device.release_exchange

            def observe_release(*args, **kwargs):
                original_release(*args, **kwargs)
                if not contenders:
                    contenders.append(asyncio.create_task(device.acquire("gate_code", 7, fresh=True)))
                    scheduled.set()

            try:
                with patch.object(device, "release_exchange", new=observe_release):
                    route.release(response)
                    await asyncio.wait_for(scheduled.wait(), 1)
                    value = await asyncio.wait_for(contenders[0], 1)
                    self.assertEqual(value.value, 0)
                    self.assertEqual(requests(route)[2:4], ["GETVD 1", "GETVG 7"])
            finally:
                for task in contenders:
                    if not task.done():
                        task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
