"""Verify the shared Device log contract without a control system."""

import importlib
import io
import json
import logging
import unittest


class DeviceLoggingTests(unittest.TestCase):
    def setUp(self):
        try:
            self.component = importlib.import_module("synqaro.device.logging")
        except ModuleNotFoundError as exc:
            self.fail(f"Device logging component unavailable: {exc}")

    def test_json_format_preserves_identity_timestamp_and_diagnostics(self):
        formatter = self.component.DeviceJsonFormatter("receiver-a", "session-a")
        record = logging.LogRecord(
            "example.receiver", logging.WARNING, __file__, 1,
            "Temperature %s", ("21 \u00b0C",), None,
        )
        record.created = 1700000000.123456
        record.device_fields = {
            "operation_id": "op-a", "correlation_id": "request-a",
            "code": "UNVERIFIED",
        }

        line = formatter.format(record)
        self.assertEqual(json.loads(line), {
            "timestamp": "2023-11-14T22:13:20.123456Z",
            "level": "WARNING",
            "device_name": "receiver-a",
            "session_id": "session-a",
            "logger": "example.receiver",
            "message": "Temperature 21 \u00b0C",
            "operation_id": "op-a",
            "correlation_id": "request-a",
            "code": "UNVERIFIED",
        })
        self.assertTrue(line.isascii())

    def test_plain_record_does_not_fabricate_context(self):
        formatter = self.component.DeviceJsonFormatter("backend-a", "session-b")
        record = logging.LogRecord(
            "example.backend", logging.INFO, __file__, 1, "started", (), None,
        )
        record.created = 0.0
        self.assertEqual(json.loads(formatter.format(record)), {
            "timestamp": "1970-01-01T00:00:00.000000Z",
            "level": "INFO",
            "device_name": "backend-a",
            "session_id": "session-b",
            "logger": "example.backend",
            "message": "started",
        })

    def test_scoped_logging_emits_json_and_restores_handlers_and_level(self):
        root = logging.getLogger()
        previous_handlers, previous_level = root.handlers[:], root.level
        stream = io.StringIO()

        with self.component.device_logging(
            "backend-a", "session-b", level="INFO", stream=stream,
        ):
            root.debug("filtered")
            root.info("started")
            root.setLevel(logging.DEBUG)
            root.debug("enabled")

        records = [json.loads(line) for line in stream.getvalue().splitlines()]
        self.assertEqual([record["message"] for record in records], ["started", "enabled"])
        self.assertEqual([record["level"] for record in records], ["INFO", "DEBUG"])
        self.assertEqual([record["device_name"] for record in records], ["backend-a", "backend-a"])
        self.assertEqual([record["session_id"] for record in records], ["session-b", "session-b"])
        self.assertEqual(root.handlers, previous_handlers)
        self.assertEqual(root.level, previous_level)
        self.assertFalse(stream.closed)

    def test_scoped_logging_restores_previous_state_after_failure(self):
        root = logging.getLogger()
        previous_handlers, previous_level = root.handlers[:], root.level
        stream = io.StringIO()

        with self.assertRaisesRegex(RuntimeError, "server failed"):
            with self.component.device_logging(
                "receiver-a", "session-a", level="ERROR", stream=stream,
            ):
                root.error("start failed")
                raise RuntimeError("server failed")

        self.assertEqual(json.loads(stream.getvalue())["message"], "start failed")
        self.assertEqual(root.handlers, previous_handlers)
        self.assertEqual(root.level, previous_level)
        self.assertFalse(stream.closed)


if __name__ == "__main__":
    unittest.main()
