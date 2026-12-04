"""Combined library checks against independent TCP peers and the simulator."""

import asyncio

import pytest

from synqaro_protocol.client import LocalFailure
from synqaro_protocol.codec import NumericToken
from synqaro_dummy.hardware.fictitious_backend.client import BackendClient, DataEndpoint
from synqaro_dummy.hardware.fictitious_backend.sqdp import SQDPError
from test_backend_control_client import Peer, BOOT
from test_backend_data_server import RunningBackend, eventually


async def connect(port, **kwargs):
    return await BackendClient.connect("127.0.0.1", port,
                                       expected_hardware_id="backend-a", **kwargs)


@pytest.mark.parametrize("mode,code", [("wrong_identity", "INCOMPATIBLE_DESCRIPTOR"),
                                       ("same_port", "INCOMPATIBLE_DESCRIPTOR"),
                                       ("bad_status", "UNUSABLE_STATUS")])
def test_failed_bootstrap_closes_control(mode, code):
    async def exercise():
        async with Peer(mode) as peer:
            with pytest.raises(LocalFailure, match=code):
                await connect(peer.port)
            await eventually(lambda: not peer.tasks)
    asyncio.run(exercise())


@pytest.mark.parametrize("mode,code", [("wrong_identity", "INCOMPATIBLE_DESCRIPTOR"),
                                       ("same_port", "INCOMPATIBLE_DESCRIPTOR"),
                                       ("bad_status", "UNUSABLE_STATUS")])
def test_new_subscription_requires_fresh_valid_control_evidence(mode, code):
    async def exercise():
        async with Peer() as peer:
            client = await connect(peer.port)
            try:
                endpoint = await client.discover_data_endpoint()
                assert endpoint == DataEndpoint("127.0.0.1", 9003, "backend-a", BOOT)
                peer.mode = mode
                with pytest.raises(LocalFailure, match=code):
                    await client.subscribe()
                assert not client._subscriptions
            finally:
                await client.close()
    asyncio.run(exercise())


@pytest.mark.parametrize("options", [dict(mode="unknown"), dict(sequence=1),
                                      dict(mode="resume", sequence=1),
                                      dict(mode="resume", boot_id=BOOT, sequence=True),
                                      dict(mode="resume", boot_id=BOOT, sequence=0)])
def test_invalid_resume_token_rejected_before_io(options):
    async def exercise():
        async with Peer() as peer:
            client = await connect(peer.port)
            try:
                with pytest.raises(ValueError):
                    await client.subscribe(**options)
                assert len(peer.requests) == 2
            finally:
                await client.close()
    asyncio.run(exercise())


def test_resume_cannot_rebind_old_boot():
    async def exercise():
        async with Peer() as peer:
            client = await connect(peer.port)
            try:
                with pytest.raises(SQDPError) as caught:
                    await client.subscribe(mode="resume", boot_id="2" * 32, sequence=1)
                assert caught.value.code == "BOOT_MISMATCH"
                assert caught.value.context == {"boot_id": BOOT}
                assert not client._subscriptions
            finally:
                await client.close()
    asyncio.run(exercise())


def test_read_only_and_closed_control_lifecycle():
    async def exercise():
        async with Peer() as peer:
            client = await connect(peer.port, read_only=True)
            assert client.ready and not client.writes_enabled
            subscription = await client.subscribe()
            with pytest.raises(LocalFailure, match="READ_ONLY_CLIENT"):
                await client.request("reboot")
            await asyncio.gather(client.close(), client.close())
            assert client.closed and subscription.closed and not client.ready
            await eventually(lambda: not peer.tasks)
            with pytest.raises(LocalFailure, match="CLOSED"):
                await client.request("status")
            with pytest.raises(LocalFailure, match="CLOSED"):
                await client.subscribe()
            assert all(verb in ("get", "status") for verb, _ in peer.requests)
    asyncio.run(exercise())


def test_real_backend_control_data_and_independent_close():
    async def exercise():
        async with RunningBackend() as h:
            client = await connect(h.control.port)
            observer = await connect(h.control.port, read_only=True)
            try:
                endpoint = await client.discover_data_endpoint()
                assert endpoint.port == h.model.config.data_port
                assert endpoint.boot_id == h.model.boot_id
                assert (await client.request("set", {"name": "integration_time", "value": NumericToken("100"), "unit": "ms"})).verb == "ok"
                assert (await client.request("run", {"name": "acquire_continuous"})).verb == "accepted"
                await h.clock.advance(0)
                first = await client.subscribe(mode="earliest")
                second = await client.subscribe(mode="resume", boot_id=endpoint.boot_id, sequence=1)
                assert h.server.data_clients == 0  # No hidden data I/O.
                pending1 = asyncio.create_task(first.receive())
                pending2 = asyncio.create_task(second.receive())
                await eventually(lambda: h.server.data_clients == 2)
                await h.produce(1)
                a, b = await asyncio.wait_for(asyncio.gather(pending1, pending2), 2)
                assert a == b and a.sequence == 1 and a.boot_id == endpoint.boot_id
                first.close()
                await eventually(lambda: h.server.data_clients == 1)
                idle = asyncio.create_task(second.receive())
                await asyncio.sleep(0)
                await client.close()
                with pytest.raises(ConnectionError):
                    await asyncio.wait_for(idle, 2)
                await eventually(lambda: h.server.data_clients == 0)
                general = await observer.request("status")
                assert general.fields["activity"] == "acquiring_continuous"
                await h.produce(1)
                received = await observer.request("get", {"name": "spectra_produced"})
                assert received.fields["value"].text == "2"
            finally:
                await client.close()
                await observer.close()
    asyncio.run(exercise())


def test_data_recovery_does_not_depend_on_control_connection():
    async def exercise():
        async with RunningBackend() as h:
            client = await connect(h.control.port)
            try:
                await h.acquisition()
                subscription = await client.subscribe(mode="earliest")
                pending = asyncio.create_task(subscription.receive())
                await eventually(lambda: h.server.data_clients == 1)
                await h.produce(1)
                assert (await asyncio.wait_for(pending, 2)).sequence == 1
                await h.control.close()
                await eventually(lambda: not client.ready)
                # Abort only the data transport, leaving acquisition running.
                for writer in tuple(h.server._clients.values()):
                    writer.transport.abort()
                await eventually(lambda: h.server.data_clients == 0)
                await h.produce(1)
                assert (await asyncio.wait_for(subscription.receive(), 2)).sequence == 2
                assert not subscription.closed and not client.ready
                with pytest.raises(LocalFailure, match="DISCONNECTED"):
                    await client.subscribe()
            finally:
                await client.close()
    asyncio.run(exercise())


def test_close_during_endpoint_discovery():
    async def exercise():
        async with Peer() as peer:
            client = await connect(peer.port)
            # Yield at the next status request to race discovery with close.
            # A partially discovered endpoint must never create a subscription.
            reached = asyncio.Event()
            release = asyncio.Event()
            original = client._control.request

            async def request(verb, fields=None):
                if verb == "status":
                    reached.set()
                    await release.wait()
                return await original(verb, fields)

            client._control.request = request
            pending = asyncio.create_task(client.subscribe())
            await asyncio.wait_for(reached.wait(), 2)
            await client.close()
            release.set()
            with pytest.raises(LocalFailure):
                await asyncio.wait_for(pending, 2)
            assert not client._subscriptions
            await eventually(lambda: not peer.tasks)
    asyncio.run(exercise())


def test_new_boot_requires_explicit_new_subscription():
    async def exercise():
        async with RunningBackend() as h:
            client = await connect(h.control.port)
            try:
                endpoint = await client.discover_data_endpoint()
                old = await client.subscribe(mode="earliest")
                await h.control.reboot()
                await eventually(lambda: client.ready and h.model.boot_id != endpoint.boot_id)
                new_endpoint = await client.discover_data_endpoint()
                assert new_endpoint.boot_id == h.model.boot_id
                with pytest.raises(SQDPError, match="BOOT_MISMATCH"):
                    await client.subscribe(mode="resume", boot_id=endpoint.boot_id, sequence=1)
                with pytest.raises(SQDPError, match="BOOT_MISMATCH"):
                    await asyncio.wait_for(old.receive(), 2)
                new = await client.subscribe(mode="resume", boot_id=new_endpoint.boot_id, sequence=1)
                assert not new.closed
                assert old.closed
            finally:
                await client.close()
    asyncio.run(exercise())


def test_cancelled_bootstrap_releases_socket():
    async def exercise():
        received = asyncio.Event()
        released = asyncio.Event()

        async def handler(reader, writer):
            try:
                assert await reader.readline() == b'#get <id=1>: name="configuration"\n'
                received.set()
                assert await reader.read() == b''
            finally:
                writer.close()
                await writer.wait_closed()
                released.set()

        server = await asyncio.start_server(handler, "127.0.0.1", 0)
        try:
            task = asyncio.create_task(connect(server.sockets[0].getsockname()[1]))
            await asyncio.wait_for(received.wait(), 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            await asyncio.wait_for(released.wait(), 2)
        finally:
            server.close()
            await server.wait_closed()
    asyncio.run(exercise())
