"""Cross-plane contract 0.2 checks with literal control requests and raw SQDP.

The simulator clock is controlled by the test, but the oracle uses only TCP
responses and received spectra, not the model's settings, counters or ring.
"""

import asyncio
from contextlib import asynccontextmanager
import math
import re
import struct
from uuid import UUID

import pytest

from test_backend_data_server import RunningBackend, raw, receive


@asynccontextmanager
async def raw_control(harness):
    reader, writer = await asyncio.open_connection(harness.control.host, harness.control.port)
    request_id = 0

    async def exchange(command, fields="", *, outcome="ok"):
        nonlocal request_id
        request_id += 1
        suffix = f": {fields}" if fields else ""
        writer.write(f"#{command} <id={request_id}>{suffix}\n".encode("ascii"))
        await writer.drain()
        response = await asyncio.wait_for(reader.readline(), 2)
        prefix = f"#{outcome} <id={request_id}>".encode("ascii")
        assert response == prefix + b"\n" or response.startswith(prefix + b": "), response
        assert response.endswith(b"\n")
        return response.decode("ascii").rstrip("\n")

    try:
        yield exchange
    finally:
        writer.close()
        await writer.wait_closed()


def field(response, name):
    """Read a simple scalar from a literal response; no production control decoder."""
    match = re.search(rf"(?:>: |, ){re.escape(name)}=([^, ]+)(?=, |$)", response)
    assert match is not None, (name, response)
    return match.group(1).strip('"')


async def read_value(exchange, name):
    return field(await exchange("get", f"name={name}"), "value")


@pytest.mark.parametrize("name,unit,valid_values,invalid_value,code", [
    ("bandwidth", "MHz", tuple(range(100, 1001, 100)), "101", "INVALID_PARAMETER"),
    ("channels", None, (128, 256, 512, 1024, 2048, 4096), "129", "INVALID_PARAMETER"),
    ("integration_time", "ms", (100, 101, 10000), "100.5", "INVALID_TYPE"),
])
def test_literal_setting_boundaries_and_rejected_requests(name, unit, valid_values, invalid_value, code):
    async def exercise():
        async with RunningBackend() as h, raw_control(h) as exchange:
            suffix = f", unit={unit}" if unit else ""
            for value in valid_values:
                reply = await exchange("set", f"name={name}, value={value}{suffix}")
                assert field(reply, "value") == str(value)
                assert await read_value(exchange, name) == str(value)
                assert "sampled_at=" not in reply
                if unit:
                    assert field(reply, "unit") == unit
                else:
                    assert "unit=" not in reply
            invalid = (
                (f"name={name}, value={invalid_value}{suffix}", code),
                (f"name={name}, value=1{suffix}", "OUT_OF_RANGE"),
                (f"name={name}, value=true{suffix}", "INVALID_TYPE"),
                (f"name={name}, value=128, value=128{suffix}", "DUPLICATE_PARAMETER"),
                (f"name={name}, value=128{suffix}, extra=1", "UNKNOWN_PARAMETER"),
            )
            for args, expected in invalid:
                reply = await exchange("set", args, outcome="error")
                assert field(reply, "code") == expected
                assert await read_value(exchange, name) == str(valid_values[-1])
            bad_unit = f"name={name}, value={valid_values[0]}, unit=Hz"
            reply = await exchange("set", bad_unit, outcome="error")
            assert field(reply, "code") == ("UNSUPPORTED_UNIT" if unit else "UNKNOWN_PARAMETER")
            assert await read_value(exchange, name) == str(valid_values[-1])
            reply = await exchange("unknown_command", outcome="error")
            assert field(reply, "code") == "UNKNOWN_VERB"
            assert field(await exchange("status"), "activity") == "idle"
    asyncio.run(exercise())


def test_cross_acquisition_wire_snapshot_and_cancel_ordering():
    async def exercise():
        async with RunningBackend() as h, raw_control(h) as first, raw_control(h) as second:
            descriptor = await first("get", "name=configuration")
            assert field(descriptor, "hardware_model") == "fictitious_backend"
            assert field(descriptor, "hardware_id") == "backend-a"
            port = int(field(descriptor, "data_port"))
            assert port != h.control.port
            boot = field(await first("status"), "boot_id")
            assert re.fullmatch(r"[0-9a-f]{32}", boot)
            await first("set", "name=bandwidth, value=400, unit=MHz")
            await first("set", "name=channels, value=128")
            await first("set", "name=integration_time, value=100, unit=ms")
            assert await read_value(first, "spectral_resolution") == "3.125"
            await first("run", "name=acquire_single", outcome="accepted")
            await h.clock.advance(0)
            first_id = await read_value(second, "acquisition_id")
            assert str(UUID(first_id)) == first_id
            await h.clock.advance(.05)
            assert 49 <= int(field(await second("status", "name=acquire_single"), "progress")) <= 50
            assert await read_value(first, "spectra_produced") == "0"
            await h.clock.advance(.06)
            done = await second("status", "name=acquire_single")
            assert field(done, "state") == "succeeded"
            assert field(done, "acquisition_id") == first_id
            reply = await second("cancel", "name=acquire_single", outcome="error")
            assert field(reply, "code") == "NOT_RUNNING"
            assert await read_value(first, "spectra_produced") == "1"

            # Another acquisition changes settings; earlier retained data must
            # still carry the original immutable settings and global sequence.
            await second("set", "name=bandwidth, value=1000, unit=MHz")
            await second("set", "name=channels, value=4096")
            await second("set", "name=integration_time, value=200, unit=ms")
            await second("run", "name=acquire_continuous", outcome="accepted")
            await h.clock.advance(0)
            second_id = await read_value(first, "acquisition_id")
            assert str(UUID(second_id)) == second_id and second_id != first_id
            reply = await first("run", "name=acquire_single", outcome="error")
            assert field(reply, "code") == "BUSY"
            assert field(await first("status", "name=acquire_single"), "acquisition_id") == first_id
            await h.clock.advance(.21)
            await h.clock.advance(.21)
            await h.clock.advance(.05)
            await first("cancel", "name=acquire_continuous", outcome="accepted")
            await h.clock.advance(.02)
            stopped = await second("status", "name=acquire_continuous")
            assert field(stopped, "state") == "cancelled"
            assert field(stopped, "spectra_completed") == "2"
            assert "progress=" not in stopped
            assert field(await first("status"), "activity") == "idle"
            assert await read_value(first, "spectra_produced") == "3"
            assert await read_value(first, "spectra_evicted") == "0"
            assert await read_value(first, "buffer_occupancy") == "3"

            reader, writer = await asyncio.open_connection(h.control.host, port)
            try:
                writer.write(raw(1, {"mode": "earliest"}))
                await writer.drain()
                assert await receive(reader) == (2, {"hardware_id": "backend-a", "boot_id": boot,
                                                     "start_sequence": 1}, b"")
                for sequence, acquisition, index, settings in (
                    (1, first_id, 1, (400, 128, 100)),
                    (2, second_id, 1, (1000, 4096, 200)),
                    (3, second_id, 2, (1000, 4096, 200)),
                ):
                    kind, metadata, payload = await receive(reader)
                    assert kind == 3
                    assert (metadata["boot_id"], metadata["sequence"], metadata["acquisition_id"],
                            metadata["spectrum_index"]) == (boot, sequence, acquisition, index)
                    assert tuple(metadata[key] for key in ("bandwidth", "channels", "integration_time")) == settings
                    assert metadata["started_at"] < metadata["finished_at"]
                    assert len(payload) == settings[1] * 4
                    values = struct.unpack(f">{settings[1]}f", payload)
                    assert all(math.isfinite(value) and value >= 0 for value in values)
                assert await read_value(first, "buffer_occupancy") == "3"
                assert await read_value(first, "data_clients") == "1"
                # A fresh live cursor skips retained data and does not start work.
                live, live_writer = await asyncio.open_connection(h.control.host, port)
                try:
                    live_writer.write(raw(1, {"mode": "live"}))
                    await live_writer.drain()
                    assert (await receive(live))[1]["start_sequence"] == 4
                    assert await read_value(second, "data_clients") == "2"
                    assert field(await second("status"), "activity") == "idle"
                finally:
                    live_writer.close()
                    await live_writer.wait_closed()
            finally:
                writer.close()
                await writer.wait_closed()
    asyncio.run(exercise())


def test_stop_deadline_failure_and_explicit_retry_over_wire():
    from test_backend_fault_control import fault_control

    async def exercise():
        async with RunningBackend() as h, raw_control(h) as first, raw_control(h) as second, fault_control(h) as action:
            await first("set", "name=integration_time, value=100, unit=ms")
            await first("run", "name=acquire_continuous", outcome="accepted")
            await h.clock.advance(0)
            await h.clock.advance(.11)
            assert await read_value(second, "spectra_produced") == "1"
            await action("fault.activate", name="acquisition_stall")
            await action("fault.activate", name="stop_unconfirmed")
            # No complete second spectrum before its 100 + 500 ms deadline.
            await h.clock.advance(.59)
            assert field(await second("status", "name=acquire_continuous"), "state") == "running"
            await h.clock.advance(.02)
            assert field(await second("status", "name=acquire_continuous"), "state") == "cancelling"
            await h.clock.advance(2)
            await first("cancel", "name=acquire_continuous", outcome="accepted")
            await h.clock.advance(2.99)
            assert "STOP_TIMEOUT" not in await second("status")
            await h.clock.advance(.02)
            general = await second("status")
            assert "STOP_TIMEOUT" in general
            assert field(general, "activity") == "unknown"
            assert field(await second("status", "name=acquire_continuous"), "state") == "cancelling"
            assert field(await first("set", "name=channels, value=128", outcome="error"), "code") == "BUSY"
            assert field(await first("run", "name=acquire_single", outcome="error"), "code") == "BUSY"
            await action("fault.activate", name="acquisition_failure")
            await h.clock.advance(.02)
            await action("fault.clear", name="stop_unconfirmed")
            await h.clock.advance(.02)
            stopped = await second("status", "name=acquire_continuous")
            assert field(stopped, "state") == "failed"
            assert field(stopped, "error_code") == "ACQUISITION_TIMEOUT"
            assert field(stopped, "spectra_completed") == "1"
            assert field(await first("run", "name=acquire_single", outcome="error"), "code") == "HARDWARE_FAULT"
            await action("fault.clear", name="acquisition_stall")
            await action("fault.clear", name="acquisition_failure")
            await h.clock.advance(.5)
            assert await read_value(second, "spectra_produced") == "1"
            assert field(await second("status"), "activity") == "idle"
            assert field(await second("status"), "health") == "ok"
            await first("run", "name=acquire_single", outcome="accepted")
            await h.clock.advance(0)
            await h.clock.advance(.11)
            assert field(await second("status", "name=acquire_single"), "state") == "succeeded"
            assert await read_value(second, "spectra_produced") == "2"
            reader, _, hello = await h.subscribe({"mode": "earliest"})
            assert hello[1]["start_sequence"] == 1
            for sequence in (1, 2):
                kind, meta, _ = await receive(reader)
                assert kind == 3 and meta["sequence"] == sequence and meta["spectrum_index"] == 1
    asyncio.run(exercise())


def test_utc_trust_and_no_backlog_over_wire():
    from test_backend_fault_control import fault_control

    async def exercise():
        async with RunningBackend() as h, raw_control(h) as exchange, fault_control(h) as action:
            await exchange("set", "name=integration_time, value=100, unit=ms")
            await exchange("run", "name=acquire_continuous", outcome="accepted")
            await h.clock.advance(0)
            reader, _, hello = await h.subscribe({"mode": "earliest"})
            assert hello[1]["start_sequence"] == 1
            await h.clock.advance(.11)
            first = await receive(reader)
            assert first[0] == 3
            assert first[1]["started_at"] == "2026-01-01T00:00:00.000000Z"
            assert first[1]["finished_at"] == "2026-01-01T00:00:00.110000Z"
            await action("fault.activate", name="clock_untrusted")
            assert "CLOCK_UNTRUSTED" in await exchange("status")
            await action("fault.clear", name="clock_untrusted")
            await h.clock.advance(.11)
            kind, metadata, _ = await receive(reader)
            assert kind == 3 and metadata["sequence"] == 2
            assert metadata["started_at"] is None and metadata["finished_at"] is None
            await h.clock.advance(.11)
            kind, metadata, _ = await receive(reader)
            assert kind == 3 and metadata["sequence"] == 3
            assert metadata["started_at"] is not None and metadata["finished_at"] is not None
            h.clock.utc_offset = -1
            await h.clock.advance(.04)
            assert "CLOCK_UNTRUSTED" in await exchange("status")
            h.clock.utc_offset = 0
            await h.clock.advance(.07)
            kind, metadata, _ = await receive(reader)
            assert kind == 3 and metadata["sequence"] == 4
            assert metadata["started_at"] is None and metadata["finished_at"] is None
            # A scheduling delay inside the per-spectrum completion budget
            # must not manufacture three integrations from the elapsed time.
            await h.clock.advance(.35)
            kind, metadata, _ = await receive(reader)
            assert kind == 3 and metadata["sequence"] == 5
            assert await read_value(exchange, "spectra_produced") == "5"
            assert field(await exchange("status"), "activity") == "acquiring_continuous"
            replay, _, _ = await h.subscribe({"mode": "earliest"})
            assert await receive(replay) == first
    asyncio.run(exercise())
