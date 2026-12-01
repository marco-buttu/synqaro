"""HTTP operation behavior against the actual TCP simulator; no mocked success."""

import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest

from simquaro.config import InstanceConfig
from simquaro.configuration import InventoryEntry
from simquaro.server import HardwareServer
from synqaro_dummy.devices.receiver.api import create_app
from synqaro_dummy.devices.receiver.config import ConfigurationStore, Settings
from synqaro_dummy.devices.receiver.state import ReceiverState
from synqaro_dummy.hardware.fictitious_receiver.config import ReceiverConfig
from synqaro_dummy.hardware.fictitious_receiver.model import FictitiousReceiverSimulator


@asynccontextmanager
async def receiver(tmp_path, *, config=None, **settings):
    config = config or ReceiverConfig(tuning_duration_ms=20, stop_duration_ms=120,
        calibrate_preparation_ms=50, calibrate_measurement_ms=180, calibrate_finalization_ms=100)
    model = FictitiousReceiverSimulator(config)
    server = HardwareServer(model, '127.0.0.1', 0)
    await server.start()
    store = ConfigurationStore(tmp_path / 'pippo.json', 'pippo')
    with store.locked():
        store.initialize(Settings(name='pippo', target='receiver-a', **settings))
        entry = InventoryEntry(InstanceConfig('receiver-a', 'fictitious_receiver', '127.0.0.1', server.port, config))
        device = ReceiverState(store, entry)
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(device)), base_url='http://test') as http:
                yield device, model, server, http
        finally:
            await device.close()
            await server.close()
            await model.close()


def identity():
    return str(uuid4())


async def wait_record(device, http, oid, predicate, timeout=8):
    async with asyncio.timeout(timeout):
        while True:
            await device.operations.poll()
            result = (await http.get('/operations/' + oid)).json()
            if predicate(result):
                return result
            await asyncio.sleep(.025)


def test_set_rounding_exact_bounds_and_duplicate(tmp_path):
    async def scenario():
        async with receiver(tmp_path) as (device, model, _, http):
            oid = identity()
            for raw in ('10.0000000000000000000001', '0.9999999999999999999999', 'true', '"5"'):
                response = await http.put('/frequency', content=f'{{"operation_id":"{oid}","value":{raw}}}',
                                          headers={'content-type': 'application/json'})
                assert response.status_code == 422, response.text
                assert (await http.get('/operations/' + oid)).status_code == 404
            response = await http.put('/frequency', content=f'{{"operation_id":"{oid}","value":5.1234565}}',
                                      headers={'content-type': 'application/json'})
            assert response.status_code == 200, response.text
            op = response.json()
            assert op['status'] == 'succeeded' and op['result']['value'] == 5.123457
            assert op['result']['acquired_at'] is None
            assert (await http.get('/operations/' + oid)).json() == op
            assert (await http.get('/frequency')).json()['value'] == 5.123457
            assert (await http.get('/health')).json()['device']['ready']
            response = await http.put('/frequency', json={'operation_id': oid, 'value': 8})
            assert response.status_code == 409 and response.json()['error']['code'] == 'DUPLICATE_OPERATION_ID'
            assert model.snapshot()['actual']['frequency'] == '5.123457'
            assert len([e for e in device.client.evidence if e.kind == 'tx' and e.verb == 'set']) == 1
            assert (await http.post('/operations/' + oid + '/cancel')).status_code == 409
    asyncio.run(scenario())


def test_atomic_admission_and_busy_uuid_reusable(tmp_path):
    async def scenario():
        config = ReceiverConfig(tuning_duration_ms=200, calibrate_finalization_ms=200)
        async with receiver(tmp_path, config=config) as (device, _, _, http):
            oid, other = identity(), identity()
            first = asyncio.create_task(http.put('/frequency', json={'operation_id': oid, 'value': 7}))
            async with asyncio.timeout(3):
                while device.operations.active is None:
                    await asyncio.sleep(.001)
            duplicate = await http.put('/frequency', json={'operation_id': oid, 'value': 9})
            assert duplicate.status_code == 409 and duplicate.json()['error']['code'] == 'DUPLICATE_OPERATION_ID'
            busy = await http.put('/frequency', json={'operation_id': other, 'value': 8})
            assert busy.status_code == 409 and busy.json()['error']['code'] == 'BUSY'
            assert (await http.get('/operations/' + other)).status_code == 404
            assert (await first).status_code == 200
            assert (await http.put('/frequency', json={'operation_id': other, 'value': 8})).status_code == 200
    asyncio.run(scenario())


def test_calibrate_and_scan_with_contract_constraints(tmp_path):
    async def scenario():
        async with receiver(tmp_path) as (device, model, _, http):
            oid = identity()
            response = await http.post('/calibrate', json={'operation_id': oid})
            assert response.status_code == 202 and response.json()['status'] == 'accepted'
            record = await wait_record(device, http, oid, lambda op: op['cessation_verified'])
            assert record['status'] == 'succeeded', record
            assert model.snapshot()['reported']['general']['calibrated'] is True
            assert (await http.get('/frequency?fresh=true')).json()['value'] == 5
            oid = identity()
            for stop, dwell in [(5.000008, 5), (6, 0), (6, 1001), (6, 1.5)]:
                invalid = await http.post('/scan', json={'operation_id': oid, 'start': 5, 'stop': stop, 'dwell_ms': dwell})
                assert invalid.status_code == 422, invalid.text
                assert (await http.get('/operations/' + oid)).status_code == 404
            response = await http.post('/scan', json={'operation_id': oid, 'start': 5.0000005, 'stop': 5.1000005, 'dwell_ms': 2})
            assert response.status_code == 202, response.text
            record = await wait_record(device, http, oid, lambda op: op['cessation_verified'])
            assert record['status'] == 'succeeded', record
            assert model.snapshot()['actual']['procedures']['scan']['points_completed'] == 10
            assert (await http.get('/frequency?fresh=true')).json()['value'] == 5.100001
            assert model.snapshot()['reported']['general']['calibrated'] is False
    asyncio.run(scenario())


def test_repeated_cancel_sends_one_command(tmp_path):
    async def scenario():
        async with receiver(tmp_path) as (device, model, _, http):
            oid = identity()
            assert (await http.post('/scan', json={'operation_id': oid, 'start': 5, 'stop': 6, 'dwell_ms': 300})).status_code == 202
            await wait_record(device, http, oid, lambda op: op['status'] == 'running' and op['cancellable'])
            model.faults.activate('stop_unconfirmed')
            path = '/operations/' + oid + '/cancel'
            first, second = await asyncio.gather(http.post(path), http.post(path))
            assert first.status_code == second.status_code == 202, (first.text, second.text)
            assert len([e for e in device.client.evidence if e.kind == 'tx' and e.verb == 'cancel']) == 1
            assert (await http.post('/calibrate', json={'operation_id': identity()})).status_code == 409
            model.faults.clear('stop_unconfirmed')
            record = await wait_record(device, http, oid, lambda op: op['cessation_verified'])
            assert record['status'] == 'cancelled', record
            assert (await http.post(path)).status_code == 200
            assert (await http.post('/operations/' + identity() + '/cancel')).status_code == 404
    asyncio.run(scenario())


def test_lost_set_reply_stays_unknown_no_replay(tmp_path):
    async def scenario():
        async with receiver(tmp_path) as (device, model, _, http):
            model.faults.schedule('drop_response', when='frequency_set_verified')
            oid = identity()
            result = await http.put('/frequency', json={'operation_id': oid, 'value': 6})
            assert result.status_code == 502, result.text
            assert result.json()['status'] == 'unknown' and not result.json()['cessation_verified']
            assert (await http.post('/calibrate', json={'operation_id': identity()})).status_code == 409
            record = await wait_record(device, http, oid, lambda op: op['cessation_verified'])
            assert record['status'] == 'unknown' and record['result'] is None
            assert (await http.get('/frequency?fresh=true')).json()['value'] == 6
            assert len([e for e in device.client.evidence if e.kind == 'tx' and e.verb == 'set']) == 1
    asyncio.run(scenario())


def test_reboot_requires_ack_and_rediscovery(tmp_path):
    async def scenario():
        async with receiver(tmp_path) as (device, model, _, http):
            await device.acquire('status')
            original_boot = model.boot_id
            oid = identity()
            response = await http.post('/reboot', json={'operation_id': oid})
            assert response.status_code == 202, response.text
            record = await wait_record(device, http, oid, lambda op: op['cessation_verified'])
            assert record['status'] == 'succeeded', record
            assert model.boot_id != original_boot and device.boot_id == model.boot_id
            assert (await http.get('/description')).json()['session_id'] == device.session_id
            assert (await http.post('/operations/' + oid + '/cancel')).status_code == 409
    asyncio.run(scenario())


def test_retention_evicts_only_terminated(tmp_path):
    async def scenario():
        async with receiver(tmp_path, operation_retention_count=1) as (device, _, _, http):
            first, second = identity(), identity()
            assert (await http.put('/frequency', json={'operation_id': first, 'value': 6})).status_code == 200
            assert (await http.post('/scan', json={'operation_id': second, 'start': 5, 'stop': 6, 'dwell_ms': 50})).status_code == 202
            assert (await http.get('/operations/' + first)).status_code == 200
            assert (await http.get('/operations/' + second)).status_code == 200
            record = await wait_record(device, http, second, lambda op: op['cessation_verified'])
            assert record['status'] == 'succeeded'
            assert (await http.get('/operations/' + first)).status_code == 404
    asyncio.run(scenario())


def test_lost_procedure_ack_does_not_claim_old_success(tmp_path):
    async def scenario():
        async with receiver(tmp_path) as (device, model, _, http):
            first = identity()
            assert (await http.post('/calibrate', json={'operation_id': first})).status_code == 202
            assert (await wait_record(device, http, first, lambda op: op['cessation_verified']))['status'] == 'succeeded'
            # Install the fault only when the new run frame is transmitted, not
            # on the admission status read.
            previous = device.client.observe
            def observe(event):
                previous(event)
                if event.kind == 'tx' and event.verb == 'run':
                    model.faults.schedule('drop_response', when='response_ready')
            device.client.observe = observe
            second = identity()
            assert (await http.post('/calibrate', json={'operation_id': second})).status_code == 202
            record = await wait_record(device, http, second, lambda op: op['cessation_verified'])
            assert record['status'] == 'unknown', record
            assert len([e for e in device.client.evidence if e.kind == 'tx' and e.verb == 'run']) == 2
    asyncio.run(scenario())


def test_cancellation_rejected_in_calibration_finalization(tmp_path):
    async def scenario():
        config = ReceiverConfig(tuning_duration_ms=20, calibrate_preparation_ms=50,
            calibrate_measurement_ms=100, calibrate_finalization_ms=400)
        async with receiver(tmp_path, config=config) as (device, model, _, http):
            oid = identity()
            assert (await http.post('/calibrate', json={'operation_id': oid})).status_code == 202
            await wait_record(device, http, oid, lambda op: op['status'] == 'running')
            async with asyncio.timeout(2):
                while model.snapshot()['actual']['phase'] != 'finalization':
                    await asyncio.sleep(.005)
            result = await http.post('/operations/' + oid + '/cancel')
            assert result.status_code == 409 and result.json()['error']['code'] == 'NOT_CANCELLABLE'
            assert (await wait_record(device, http, oid, lambda op: op['cessation_verified']))['status'] == 'succeeded'
    asyncio.run(scenario())


def test_stop_timeout_is_not_terminal(tmp_path):
    async def scenario():
        async with receiver(tmp_path) as (device, model, _, http):
            oid = identity()
            model.faults.activate('procedure_stall')
            model.faults.activate('stop_unconfirmed')
            assert (await http.post('/scan', json={'operation_id': oid, 'start': 5, 'stop': 6, 'dwell_ms': 200})).status_code == 202
            await wait_record(device, http, oid, lambda op: op['status'] == 'running' and op['cancellable'])
            sent = []
            previous = device.client.observe
            def observe(event):
                previous(event)
                if event.kind == 'tx' and event.verb == 'cancel':
                    sent.append(event.request_id)
            device.client.observe = observe
            path = '/operations/' + oid + '/cancel'
            assert (await http.post(path)).status_code == 202
            record = await wait_record(device, http, oid, lambda op: (op['error'] or {}).get('code') == 'STOP_TIMEOUT')
            assert record['status'] == 'cancelling' and not record['cessation_verified'] and record['completed_at'] is None
            assert (await http.put('/frequency', json={'operation_id': identity(), 'value': 8})).status_code == 409
            assert (await http.post(path)).status_code == 202
            assert len(sent) == 1
            model.faults.clear('stop_unconfirmed')
            assert (await wait_record(device, http, oid, lambda op: op['cessation_verified']))['status'] == 'cancelled'
    asyncio.run(scenario())


def test_spontaneous_restart_leaves_running_operation_unknown(tmp_path):
    async def scenario():
        async with receiver(tmp_path) as (device, model, server, http):
            oid = identity()
            model.faults.activate('procedure_stall')
            assert (await http.post('/calibrate', json={'operation_id': oid})).status_code == 202
            await wait_record(device, http, oid, lambda op: op['status'] == 'running')
            old_boot = model.boot_id
            await server.reboot()
            record = await wait_record(device, http, oid, lambda op: op['cessation_verified'])
            assert record['status'] == 'unknown' and model.boot_id != old_boot
            assert (await http.get('/state')).json()['frequency']['quality'] != 'valid'
    asyncio.run(scenario())


def test_lost_reboot_acceptance_is_not_success(tmp_path):
    async def scenario():
        async with receiver(tmp_path) as (device, model, _, http):
            await device.acquire('status')
            original_boot = model.boot_id
            previous = device.client.observe
            def observe(event):
                previous(event)
                if event.kind == 'tx' and event.verb == 'reboot':
                    model.faults.schedule('drop_response', when='response_ready')
            device.client.observe = observe
            oid = identity()
            assert (await http.post('/reboot', json={'operation_id': oid})).status_code == 202
            record = await wait_record(device, http, oid, lambda op: op['cessation_verified'])
            assert record['status'] == 'unknown' and record['result'] is None
            assert model.boot_id != original_boot
    asyncio.run(scenario())


def test_failed_set_invalidates_calibration_even_same_target(tmp_path):
    async def scenario():
        async with receiver(tmp_path) as (device, model, _, http):
            oid = identity()
            assert (await http.post('/calibrate', json={'operation_id': oid})).status_code == 202
            assert (await wait_record(device, http, oid, lambda op: op['cessation_verified']))['status'] == 'succeeded'
            assert model.snapshot()['reported']['general']['calibrated'] is True
            model.faults.activate('frequency_lock_failure')
            oid = identity()
            response = await http.put('/frequency', json={'operation_id': oid, 'value': 5})
            assert response.status_code == 502 and response.json()['status'] == 'failed', response.text
            assert response.json()['error']['code'] == 'FREQUENCY_LOCK_FAILED'
            assert model.snapshot()['reported']['general']['calibrated'] is False
            assert (await http.get('/state')).json()['frequency']['value'] is None
            assert (await http.get('/frequency?fresh=true')).json()['value'] is None
    asyncio.run(scenario())


def test_cancelled_request_then_restart_does_not_report_cancelling(tmp_path):
    async def scenario():
        async with receiver(tmp_path) as (device, model, server, http):
            model.faults.activate('procedure_stall')
            model.faults.activate('stop_unconfirmed')
            oid = identity()
            assert (await http.post('/scan', json={'operation_id': oid, 'start': 5, 'stop': 6, 'dwell_ms': 50})).status_code == 202
            await wait_record(device, http, oid, lambda op: op['status'] == 'running' and op['cancellable'])
            path = '/operations/' + oid + '/cancel'
            assert (await http.post(path)).status_code == 202
            await server.reboot()
            result = await wait_record(device, http, oid, lambda op: op['cessation_verified'])
            assert result['status'] == 'unknown'
            assert (await http.post(path)).status_code == 409
    asyncio.run(scenario())


def test_cancelled_http_waiter_does_not_cancel_admitted_set(tmp_path):
    async def scenario():
        config = ReceiverConfig(tuning_duration_ms=250, calibrate_finalization_ms=250)
        async with receiver(tmp_path, config=config) as (device, model, _, http):
            oid = identity()
            request = asyncio.create_task(http.put('/frequency', json={'operation_id': oid, 'value': 6}))
            async with asyncio.timeout(2):
                while device.operations.active is None:
                    await asyncio.sleep(.005)
            request.cancel()
            with pytest.raises(asyncio.CancelledError):
                await request
            result = await wait_record(device, http, oid, lambda op: op['cessation_verified'])
            assert result['status'] == 'succeeded'
            assert model.snapshot()['actual']['frequency'] == '6'
    asyncio.run(scenario())
