"""Backend control-client conformance using literal responses and a raw TCP peer."""

import asyncio

import pytest

from synqaro_protocol.client import LocalFailure
from synqaro_protocol.codec import NumericToken, parse_response, parse_request
from synqaro_dummy.profiles.fictitious_backend import (
    create_control_client, refresh_usable, validate_status,
)
from test_backend_profile import DESCRIPTOR

BOOT = "11111111111111111111111111111111"
ACQUISITION = "3c14736f-b03b-40ab-b445-1c0515145d1d"
GENERAL = f'#ok <id=2>: health=ok, activity=idle, fault_codes=[], boot_id="{BOOT}"\n'.encode()


def response(fields):
    return parse_response(f'#ok <id=9>: {fields}\n'.encode())


@pytest.mark.parametrize("fields", [
    f'health=ok, activity=idle, fault_codes=[], boot_id="{BOOT}"',
    f'health=fault, activity=acquiring_single, fault_codes=[CLOCK_UNTRUSTED], boot_id="{BOOT}"',
    f'health=unknown, activity=unknown, fault_codes=[], boot_id="{BOOT}"',
    f'health=ok, activity=idle, fault_codes=[], boot_id="{BOOT}", booted_at=2026-12-03T12:00:00.123456789Z',
])
def test_general_status(fields):
    validate_status(response(fields))


@pytest.mark.parametrize("fields", [
    'health=ok, activity=idle, fault_codes=[]',
    f'health=fault, activity=idle, fault_codes=[], boot_id="{BOOT}"',
    f'health=ok, activity=idle, fault_codes=[CLOCK_UNTRUSTED], boot_id="{BOOT}"',
    f'health=ok, activity=scanning, fault_codes=[], boot_id="{BOOT}"',
    'health=ok, activity=idle, fault_codes=[], boot_id=invalid',
    f'health=fault, activity=idle, fault_codes=[CLOCK_UNTRUSTED,CLOCK_UNTRUSTED], boot_id="{BOOT}"',
    f'health=ok, activity=idle, fault_codes=[], boot_id="{BOOT}", booted_at=2026-02-30T12:00:00Z',
])
def test_invalid_general_status(fields):
    with pytest.raises(LocalFailure, match="UNUSABLE_STATUS"):
        validate_status(response(fields))


@pytest.mark.parametrize("target,fields", [
    (("get", "bandwidth"), "name=bandwidth, value=500, unit=MHz"),
    (("get", "channels"), "name=channels, value=4096"),
    (("get", "integration_time"), "name=integration_time, value=100, unit=ms"),
    (("status", "acquire_single"), "name=acquire_single, state=unknown"),
    (("status", "acquire_continuous"), "name=acquire_continuous, state=never_started"),
    (("status", "acquire_single"), f'name=acquire_single, state=succeeded, acquisition_id="{ACQUISITION}", progress=100'),
    (("status", "acquire_single"), f'name=acquire_single, state=cancelling, acquisition_id="{ACQUISITION}", progress=3.5'),
    (("status", "acquire_continuous"), f'name=acquire_continuous, state=failed, acquisition_id="{ACQUISITION}", spectra_completed=2, error_code=ACQUISITION_TIMEOUT'),
])
def test_valid_refresh(target, fields):
    assert refresh_usable(target, response(fields))


@pytest.mark.parametrize("target,fields", [
    (("get", "bandwidth"), "name=bandwidth, value=5e2, unit=MHz"),
    (("get", "bandwidth"), "name=bandwidth, value=501, unit=MHz"),
    (("get", "bandwidth"), "name=bandwidth, value=500, unit=GHz"),
    (("get", "channels"), "name=channels, value=128, unit=MHz"),
    (("get", "channels"), "name=channels, value=129"),
    (("get", "integration_time"), "name=bandwidth, value=100, unit=ms"),
    (("status", "acquire_single"), "name=acquire_single, state=running, progress=20"),
    (("status", "acquire_single"), f'name=acquire_single, state=running, acquisition_id="{ACQUISITION}", progress=101'),
    (("status", "acquire_single"), f'name=acquire_single, state=succeeded, acquisition_id="{ACQUISITION}", progress=99'),
    (("status", "acquire_single"), f'name=acquire_single, state=failed, acquisition_id="{ACQUISITION}", progress=10'),
    (("status", "acquire_continuous"), f'name=acquire_continuous, state=succeeded, acquisition_id="{ACQUISITION}", spectra_completed=1'),
    (("status", "acquire_continuous"), f'name=acquire_continuous, state=running, acquisition_id="{ACQUISITION}", spectra_completed=1.0'),
    (("status", "acquire_continuous"), f'name=acquire_continuous, state=running, acquisition_id="{ACQUISITION}", spectra_completed=0, finished_at=2026-12-03T12:00:00Z'),
])
def test_invalid_refresh(target, fields):
    with pytest.raises(LocalFailure, match="UNUSABLE_REFRESH"):
        refresh_usable(target, response(fields))


class Peer:
    """Independent wire oracle: no simulator or backend encoder is used."""

    def __init__(self, mode="normal"):
        self.mode = mode
        self.requests = []
        self.tasks = set()
        self.port = None
        self.bandwidth = 500

    async def handle(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            while wire := await reader.readline():
                request = parse_request(wire)
                verb, fields, rid = request.verb, request.fields, request.request_id
                self.requests.append((verb, dict(fields)))
                name = fields.get("name")
                if (verb, name) == ("get", "configuration"):
                    reply = DESCRIPTOR.replace(b'<id=1>', f'<id={rid}>'.encode())
                    if self.mode == "wrong_identity":
                        reply = reply.replace(b'"backend-a"', b'"backend-b"')
                    if self.mode == "same_port":
                        reply = reply.replace(b'data_port=9003', f'data_port={self.port}'.encode())
                elif verb == "status" and name is None:
                    reply = GENERAL.replace(b'<id=2>', f'<id={rid}>'.encode())
                    if self.mode == "bad_status":
                        reply = reply.replace(b'health=ok', b'health=fault')
                elif verb == "set" and name == "bandwidth":
                    self.bandwidth = int(fields["value"].text)
                    if self.mode in ("lost_set", "bad_refresh"):
                        continue  # Effect applied, reply deliberately absent.
                    reply = f'#ok <id={rid}>: name=bandwidth, value={self.bandwidth}, unit=MHz\n'.encode()
                elif verb == "get" and name == "bandwidth":
                    value = '5e2' if self.mode == "bad_refresh" else str(self.bandwidth)
                    reply = f'#ok <id={rid}>: name=bandwidth, value={value}, unit=MHz\n'.encode()
                elif verb == "run" and name == "acquire_single":
                    if self.mode == "lost_run":
                        continue
                    reply = f'#accepted <id={rid}>\n'.encode()
                elif verb == "cancel" and name == "acquire_single":
                    reply = f'#accepted <id={rid}>\n'.encode()
                elif verb == "reboot":
                    reply = f'#accepted <id={rid}>\n'.encode()
                elif verb == "status" and name == "acquire_single":
                    reply = f'#ok <id={rid}>: name=acquire_single, state=running, acquisition_id="{ACQUISITION}", progress=20\n'.encode()
                else:
                    raise AssertionError(f"Unexpected request: {wire!r}")
                writer.write(reply)
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
            self.tasks.discard(task)

    async def __aenter__(self):
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *args):
        self.server.close()
        await self.server.wait_closed()
        await asyncio.wait_for(asyncio.gather(*self.tasks), 2)

    def client(self, **kwargs):
        return create_control_client("127.0.0.1", self.port, expected_hardware_id="backend-a", **kwargs)


def test_control_client_bootstrap_and_requests():
    async def exercise():
        async with Peer() as peer:
            client = peer.client()
            try:
                await client.connect()
                assert client.ready and client.writes_enabled
                assert client.descriptor.fields["data_port"].text == "9003"
                assert client.general.fields["boot_id"] == BOOT
                result = await client.request("set", {"name": "bandwidth", "value": NumericToken("600"), "unit": "MHz"})
                assert result.fields["value"].text == "600"
                assert refresh_usable(("get", "bandwidth"), result)
                assert (await client.request("run", {"name": "acquire_single"})).verb == "accepted"
                status = await client.request("status", {"name": "acquire_single"})
                assert refresh_usable(("status", "acquire_single"), status)
                assert status.fields["acquisition_id"] == ACQUISITION
                assert (await client.request("cancel", {"name": "acquire_single"})).verb == "accepted"
                assert (await client.request("reboot")).verb == "accepted"
            finally:
                await client.close()
    asyncio.run(exercise())


@pytest.mark.parametrize("mode,code", [("wrong_identity", "INCOMPATIBLE_DESCRIPTOR"),
                                       ("same_port", "INCOMPATIBLE_DESCRIPTOR"),
                                       ("bad_status", "UNUSABLE_STATUS")])
def test_incompatible_bootstrap_blocks_writes(mode, code):
    async def exercise():
        async with Peer(mode) as peer:
            client = peer.client()
            try:
                with pytest.raises(LocalFailure, match=code):
                    await client.connect()
                assert not client.writes_enabled
                with pytest.raises(LocalFailure, match="WRITES_DISABLED"):
                    await client.request("run", {"name": "acquire_single"})
                assert not any(verb == "run" for verb, _ in peer.requests)
            finally:
                await client.close()
    asyncio.run(exercise())


def test_read_only_client():
    async def exercise():
        async with Peer() as peer:
            client = peer.client(read_only=True)
            try:
                await client.connect()
                assert client.ready and not client.writes_enabled
                with pytest.raises(LocalFailure, match="READ_ONLY_CLIENT"):
                    await client.request("reboot")
                assert [verb for verb, _ in peer.requests] == ["get", "status"]
            finally:
                await client.close()
    asyncio.run(exercise())


@pytest.mark.parametrize("mode,usable", [("lost_set", True), ("bad_refresh", False)])
def test_uncertain_set_is_not_replayed(mode, usable):
    async def exercise():
        async with Peer(mode) as peer:
            client = peer.client()
            try:
                await client.connect()
                with pytest.raises(LocalFailure, match="RESPONSE_TIMEOUT") as exc:
                    await client.request("set", {"name": "bandwidth", "value": NumericToken("600"), "unit": "MHz"})
                assert exc.value.uncertain
                await asyncio.wait_for(asyncio.shield(client._recovery), 5)
                assert client.writes_enabled is usable
                assert peer.bandwidth == 600
                assert sum(verb == "set" for verb, _ in peer.requests) == 1
                assert (("get", "bandwidth") in client.refreshed) is usable
                if not usable:
                    with pytest.raises(LocalFailure, match="WRITES_DISABLED"):
                        await client.request("run", {"name": "acquire_single"})
            finally:
                await client.close()
    asyncio.run(exercise())


def test_uncertain_run_refreshes_procedure_without_replay():
    async def exercise():
        async with Peer("lost_run") as peer:
            client = peer.client()
            try:
                await client.connect()
                with pytest.raises(LocalFailure, match="RESPONSE_TIMEOUT") as exc:
                    await client.request("run", {"name": "acquire_single"})
                assert exc.value.uncertain
                await asyncio.wait_for(asyncio.shield(client._recovery), 5)
                assert client.writes_enabled
                assert sum(verb == "run" for verb, _ in peer.requests) == 1
                assert client.refreshed[("status", "acquire_single")].fields["state"] == "running"
            finally:
                await client.close()
    asyncio.run(exercise())
