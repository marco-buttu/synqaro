"""Exercise both backend endpoints through the ordinary Linux worker lifecycle."""

import asyncio
import json
import signal
import socket
import struct
from pathlib import Path
import tempfile

import pytest

from simquaro.config import InstanceConfig
from simquaro.runtime import Runtime
from synqaro_protocol.codec import parse_response
from synqaro_dummy.hardware.fictitious_backend.config import BackendConfig


# Independent byte fixtures, not the SQDP codec being tested.
async def subscribe(host, port, writers):
    reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 2)
    writers.append(writer)
    metadata = b'{"mode":"earliest"}'
    writer.write(struct.pack(">4sHHII", b"SQDP", 1, 1, len(metadata), 0) + metadata)
    await writer.drain()
    async with asyncio.timeout(2):
        magic, version, kind, length, payload = struct.unpack(">4sHHII", await reader.readexactly(16))
        assert (magic, version, kind, payload) == (b"SQDP", 1, 2, 0)
        assert 1 <= length <= 4096
        result = json.loads(await reader.readexactly(length))
    return reader, result


async def command(reader, writer, frame):
    writer.write(frame)
    await writer.drain()
    return parse_response(await asyncio.wait_for(reader.readline(), 2))


def reserve(host):
    sock = socket.socket()
    sock.bind((host, 0))
    sock.listen()
    return sock


def assert_bindable(host, port):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        sock.listen()


async def cleanup(runtime, result, writers):
    try:
        for writer in writers:
            writer.transport.abort()
        if result is not None and result.child is not None and result.child.returncode is None:
            stopped = await runtime.stop("backend-a")
            assert stopped["ok"], stopped
    finally:
        if result is not None and result.child is not None and result.child.returncode is None:
            result.child.signal(signal.SIGKILL)
            await result.child.wait()


def test_worker_start_reboot_and_stop_both_endpoints():
    async def run():
        # Non-default loopback address proves the model uses the instance host.
        host = "127.0.0.2"
        with reserve(host) as control, reserve(host) as data:
            control_port, data_port = control.getsockname()[1], data.getsockname()[1]
        config = InstanceConfig("backend-a", "fictitious_backend", host, control_port,
                                BackendConfig(hardware_id="worker-backend", data_port=data_port))
        with tempfile.TemporaryDirectory(prefix="sq-backend-") as directory:
            runtime = Runtime(Path(directory) / "run")
            result, writers = None, []
            try:
                result = await runtime.start(config)
                assert result.outcome["ok"], result.outcome
                assert result.outcome["outcome"] == "started"
                reader, writer = await asyncio.open_connection(host, control_port)
                writers.append(writer)
                descriptor = await command(reader, writer, b"#get <id=1>: name=configuration\n")
                assert descriptor.verb == "ok"
                assert descriptor.fields["hardware_id"] == "worker-backend"
                assert int(str(descriptor.fields["data_port"])) == data_port
                status = await command(reader, writer, b"#status <id=2>\n")
                boot = status.fields["boot_id"]
                dr, subscribed = await subscribe(host, data_port, writers)
                assert subscribed == {"hardware_id": "worker-backend", "boot_id": boot, "start_sequence": 1}
                assert (await command(reader, writer, b"#run <id=3>: name=acquire_single\n")).verb == "accepted"
                async with asyncio.timeout(3):
                    magic, version, kind, length, payload = struct.unpack(">4sHHII", await dr.readexactly(16))
                    assert (magic, version, kind, payload) == (b"SQDP", 1, 3, 4096)
                    assert 1 <= length <= 4096
                    spectrum = json.loads(await dr.readexactly(length))
                    assert spectrum["sequence"] == 1 and spectrum["boot_id"] == boot
                    await dr.readexactly(payload)
                # A committed single spectrum precedes the terminal state; wait
                # for the explicit retained success before requesting reboot.
                async with asyncio.timeout(2):
                    request_id = 4
                    while True:
                        status = await command(reader, writer, f"#status <id={request_id}>: name=acquire_single\n".encode())
                        if status.fields["state"] == "succeeded":
                            break
                        request_id += 1
                        await asyncio.sleep(.02)
                assert (await command(reader, writer, f"#reboot <id={request_id + 1}>\n".encode())).verb == "accepted"
                assert await asyncio.wait_for(dr.read(), 2) == b""
                assert await asyncio.wait_for(reader.read(), 2) == b""
                async with asyncio.timeout(3):
                    while True:
                        try:
                            reader, writer = await asyncio.open_connection(host, control_port)
                            writers.append(writer)
                            status = await command(reader, writer, b"#status <id=1>\n")
                            break
                        except (OSError, ValueError):
                            await asyncio.sleep(.02)
                assert status.fields["boot_id"] != boot
                dr, subscribed = await subscribe(host, data_port, writers)
                assert subscribed["boot_id"] == status.fields["boot_id"]
                assert subscribed["start_sequence"] == 1
                stopped = await runtime.stop(config.name)
                assert stopped["ok"], stopped
                await asyncio.wait_for(result.child.wait(), 2)
                assert result.child.returncode == 0
                assert await asyncio.wait_for(dr.read(), 2) == b""
                assert await asyncio.wait_for(reader.read(), 2) == b""
                assert_bindable(host, control_port)
                assert_bindable(host, data_port)
            finally:
                await cleanup(runtime, result, writers)
    asyncio.run(run())


@pytest.mark.parametrize("failure", ["same_port", "occupied_data", "occupied_control"])
def test_worker_startup_failure_releases_owned_resources(failure):
    async def run():
        host = "127.0.0.1"
        control, data = reserve(host), reserve(host)
        control_port, data_port = control.getsockname()[1], data.getsockname()[1]
        try:
            if failure == "same_port":
                data_port = control_port
            if failure != "occupied_control":
                control.close()
            if failure != "occupied_data":
                data.close()
            config = InstanceConfig("backend-a", "fictitious_backend", host, control_port,
                                    BackendConfig(data_port=data_port))
            with tempfile.TemporaryDirectory(prefix="sq-backend-") as directory:
                runtime = Runtime(Path(directory) / "run")
                result = None
                try:
                    result = await runtime.start(config)
                    assert not result.outcome["ok"], result.outcome
                    assert result.outcome["error"]["code"] == "WORKER_EXITED", result.outcome
                    assert result.child is not None
                    assert await asyncio.wait_for(result.child.wait(), 2) == 1
                    assert not (runtime.root / "backend-a.json").exists()
                    assert not (runtime.root / "backend-a.sock").exists()
                    if failure != "occupied_control":
                        assert_bindable(host, control_port)
                    if failure != "occupied_data":
                        assert_bindable(host, data_port)
                    # Release the conflicting external socket and retry normally.
                    control.close()
                    data.close()
                    if failure == "same_port":
                        with reserve(host) as replacement_control, reserve(host) as replacement_data:
                            control_port = replacement_control.getsockname()[1]
                            data_port = replacement_data.getsockname()[1]
                        config = InstanceConfig("backend-a", "fictitious_backend", host, control_port,
                                                BackendConfig(data_port=data_port))
                    result = await runtime.start(config)
                    assert result.outcome["ok"], result.outcome
                finally:
                    await cleanup(runtime, result, [])
        finally:
            control.close()
            data.close()
    asyncio.run(run())
