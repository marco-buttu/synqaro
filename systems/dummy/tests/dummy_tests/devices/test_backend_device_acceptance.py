"""Cross-plane acceptance checks for backend Device issue #49."""

import asyncio
from uuid import uuid4

from synqaro_dummy.hardware.fictitious_backend.data_client import DataSubscription, ReceivedSpectrum
from test_backend_data_server import RunningBackend
from .test_backend_acquisition_operations import admit, configure, operation
from .test_backend_acquisition_operations import running_device as operation_device
from .test_backend_publication import FakeBroker, SETTINGS, OPERATIONS, until
from .test_backend_publication import running_device as publication_device


def test_clock_fault_and_acquisition_timeout(tmp_path):
    async def exercise():
        async with RunningBackend() as hardware:
            await configure(hardware)
            async with operation_device(tmp_path, hardware) as (device, http):
                hardware.model.faults.activate("clock_untrusted")
                oid = await admit(device, http, "acquire_single")
                await hardware.clock.advance(0)
                await hardware.produce(1)
                await device.operations.poll()
                completed = await operation(http, oid)
                assert completed["status"] == "succeeded" and completed["cessation_verified"]
                assert completed["result"]["started_at"] is None
                assert completed["result"]["finished_at"] is None
                spectrum, = hardware.model.spectra
                assert spectrum.acquisition_id == completed["result"]["acquisition_id"]
                assert spectrum.started_at is None and spectrum.finished_at is None
                assert "CLOCK_UNTRUSTED" in (await http.get("/state")).json()["status"]["general"]["value"]["fault_codes"]
                hardware.model.faults.clear("clock_untrusted")

                hardware.model.faults.activate("acquisition_stall")
                stalled = await admit(device, http, "acquire_single")
                await hardware.clock.advance(0)
                # The approved per-spectrum budget is integration_time + 500 ms.
                await hardware.clock.advance(.601)
                await hardware.clock.advance(.02)
                await device.operations.poll()
                failed = await operation(http, stalled)
                assert failed["status"] == "failed" and failed["cessation_verified"], failed
                assert failed["error"]["code"] == "ACQUISITION_TIMEOUT"
                assert failed["result"]["error_code"] == "ACQUISITION_TIMEOUT"
                assert len(hardware.model.spectra) == 1
                hardware.model.faults.clear("acquisition_stall")
    asyncio.run(exercise())


def test_scientific_stream_survives_control_and_broker_outages(tmp_path):
    async def exercise():
        broker = FakeBroker()
        broker.available = True
        async with publication_device(tmp_path, connector=broker.connect) as (device, http, hardware):
            await until(lambda: broker.connections and broker.connections[-1].on(SETTINGS))
            for name, value in (("channels", 128), ("integration_time", 100)):
                response = await http.put("/" + name, json={"operation_id": str(uuid4()), "value": value})
                assert response.status_code == 200, response.text
            endpoint = (await http.get("/data_endpoint")).json()
            assert (await http.get("/data_clients?fresh=true")).json()["value"] == 0
            subscription = DataSubscription(endpoint["host"], endpoint["port"],
                expected_hardware_id=endpoint["hardware_id"], expected_boot_id=endpoint["boot_id"],
                mode="earliest")
            try:
                oid = await admit(device, http, "acquire_continuous")
                started = await operation(http, oid)
                acquisition_id = started["acquisition"]["acquisition_id"]
                await hardware.clock.advance(0)
                await hardware.produce(1)
                first = await asyncio.wait_for(subscription.receive(), 3)
                assert isinstance(first, ReceivedSpectrum)
                assert first.acquisition_id == acquisition_id and first.sequence == 1
                assert (await http.get("/data_clients?fresh=true")).json()["value"] == 1
                old_broker = broker.connections[-1]
                broker.available = False
                await old_broker.lose()
                # Close only the TCP control listener and its sessions, not the
                # simulator or the separate SQDP server. No reboot is performed.
                await hardware.control.close()
                await until(lambda: not device._connected())
                health = (await http.get("/health")).json()
                assert not health["hardware"]["connected"]
                assert health["nats"]["status"] == "disconnected"
                assert not health["device"]["ready"]
                await device.operations.poll()
                assert (await operation(http, oid))["status"] == "unknown"
                await hardware.produce(1)
                second = await asyncio.wait_for(subscription.receive(), 3)
                assert isinstance(second, ReceivedSpectrum)
                assert (second.boot_id, second.acquisition_id, second.sequence) == (first.boot_id, acquisition_id, 2)
                assert (await http.post("/acquire_single", json={"operation_id": str(uuid4())})).status_code == 409

                await hardware.control.start()
                async with asyncio.timeout(10):
                    while True:
                        await device.operations.poll()
                        current = await operation(http, oid)
                        if current["status"] == "running":
                            break
                        await asyncio.sleep(.05)
                assert current["acquisition"]["acquisition_id"] == acquisition_id
                assert current["boot_id"] == first.boot_id
                assert current["acquisition"]["spectra_completed"] == 2
                assert current["uncertainty"] is not None
                await device.acquire_group("settings")
                await device.acquire_group("status")
                assert (await http.get("/health")).json()["nats"]["status"] == "disconnected"
                broker.available = True
                await until(lambda: len(broker.connections) >= 2 and broker.connections[-1].on(SETTINGS))
                recovered_broker = broker.connections[-1]
                # Missed operation changes are available via HTTP, not replayed.
                assert not recovered_broker.on(OPERATIONS)
                assert recovered_broker.on(SETTINGS)[0]["session_id"] == device.session_id
                assert recovered_broker.on(SETTINGS)[0]["sequence"] > old_broker.on(SETTINGS)[-1]["sequence"]
                await hardware.produce(1)
                third = await asyncio.wait_for(subscription.receive(), 3)
                assert isinstance(third, ReceivedSpectrum)
                assert (third.boot_id, third.acquisition_id, third.sequence) == (first.boot_id, acquisition_id, 3)
                assert (await http.post(f"/operations/{oid}/cancel")).status_code == 202
                await hardware.clock.advance(.02)
                await device.operations.poll()
                cancelled = await operation(http, oid)
                assert cancelled["status"] == "cancelled" and cancelled["cessation_verified"]
            finally:
                subscription.close()
    asyncio.run(exercise())
