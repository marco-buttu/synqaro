import unittest
from simquaro.config import instance_record, instance_from_record


class ReceiverRecordsTests(unittest.IsolatedAsyncioTestCase):
    async def test_receiver_records_keep_the_original_json_shape(self):
        from simquaro.instances import load_inventory
        config = load_inventory()["receiver-a"]
        record = instance_record(config)
        self.assertEqual(set(record), {"name", "model", "host", "port", "receiver"})
        self.assertEqual(record["receiver"]["initial_frequency"], 5)
        self.assertEqual(instance_from_record(record), config)
