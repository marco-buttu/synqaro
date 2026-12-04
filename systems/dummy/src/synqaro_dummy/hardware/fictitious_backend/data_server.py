"""Independent bounded SQDP listener and per-connection cursors."""

import asyncio
from dataclasses import fields
import logging
from uuid import uuid4

from simquaro.faults import FaultContext

from .sqdp import (Frame, Kind, SQDPError, send_frame, read_frame, encode_frame,
                   HEADER, FRAME_TIMEOUT, SEND_TIMEOUT, MAX_METADATA, MAX_PAYLOAD)

LOG = logging.getLogger(__name__)
MAX_CLIENTS = 4


class DataServer:
    def __init__(self, model, host, port):
        self.model, self.host, self.port = model, host, port
        self._listener = None
        self._clients = {}  # task -> writer, including handshakes
        self._subscribed = set()
        self._rejection = None
        self._rejection_writer = None
        self._changed = asyncio.Event()

    @property
    def data_clients(self):
        return len(self._subscribed)

    @property
    def listening(self):
        return self._listener is not None and self._listener.is_serving()

    async def start(self):
        if self._listener is None:
            self._listener = await asyncio.start_server(self._connect, self.host, self.port,
                                                       limit=MAX_METADATA + MAX_PAYLOAD + 16)
        return self

    def notify_spectrum(self):
        event, self._changed = self._changed, asyncio.Event()
        event.set()

    def _connect(self, reader, writer):
        if not self.listening:
            writer.transport.abort()
            return
        # A drain waits until the asyncio transport buffer is empty, not until
        # remote application receipt. The kernel's TCP buffers remain bounded.
        writer.transport.set_write_buffer_limits(high=0, low=0)
        if len(self._clients) >= MAX_CLIENTS:
            # At most one bounded rejection at a time; no admission queue.
            if self._rejection is None:
                self._rejection_writer = writer
                self._rejection = asyncio.create_task(self._reject(writer))
            else:
                writer.transport.abort()
            return
        deadline = asyncio.get_running_loop().time() + FRAME_TIMEOUT
        task = asyncio.create_task(self._serve(reader, writer, deadline))
        self._clients[task] = writer
        task.add_done_callback(self._client_done)

    def _client_done(self, task):
        writer = self._clients.pop(task, None)
        self._subscribed.discard(task)
        if writer is not None and not writer.is_closing():
            writer.transport.abort()
        if not task.cancelled() and task.exception() is not None:
            LOG.error("SQDP session failed: %s", task.exception())

    async def _reject(self, writer):
        try:
            await send_frame(writer, Frame(Kind.ERROR, {"code": "MAX_DATA_CLIENTS", "limit": MAX_CLIENTS}))
            await self._finish_writer(writer)
        except (TimeoutError, OSError):
            writer.transport.abort()
        finally:
            writer.transport.abort()
            self._rejection = None
            self._rejection_writer = None

    @staticmethod
    async def _finish_writer(writer):
        writer.close()
        try:
            async with asyncio.timeout(1):
                await writer.wait_closed()
        except (TimeoutError, OSError):
            writer.transport.abort()

    def _window(self):
        retained = self.model.spectra
        next_sequence = self.model.next_sequence
        oldest = retained[0].sequence if retained else next_sequence
        return retained, oldest, next_sequence

    def _accept(self, metadata):
        _, oldest, next_sequence = self._window()
        mode = metadata["mode"]
        if mode == "live":
            return next_sequence
        if mode == "earliest":
            return oldest
        if metadata["boot_id"] != self.model.boot_id:
            raise SQDPError("BOOT_MISMATCH", boot_id=self.model.boot_id)
        if metadata["sequence"] > next_sequence:
            raise SQDPError("SEQUENCE_AHEAD", next_sequence=next_sequence)
        return metadata["sequence"]

    async def _deliver(self, writer, frame, session_id):
        event = "sqdp_subscribed_ready" if frame.kind == Kind.SUBSCRIBED else "sqdp_data_ready"
        effects = self.model.faults.emit(FaultContext(event, session_id,
                                                      target=frame.kind.name.lower()))
        if not effects:
            await send_frame(writer, frame)
            return
        # The controller admits at most one custom effect at this event.
        name = effects[0].name
        if name == "sqdp_disconnect":
            writer.transport.abort()
        elif name in ("sqdp_partial_frame", "sqdp_malformed_frame"):
            encoded = encode_frame(frame)
            if name == "sqdp_partial_frame":
                encoded = encoded[:HEADER.size + 1]
            else:
                # Preserve header, lengths and payload. The first metadata byte
                # cannot start a JSON object after this replacement.
                encoded = encoded[:HEADER.size] + b"!" + encoded[HEADER.size + 1:]
            async with asyncio.timeout(SEND_TIMEOUT):
                writer.write(encoded)
                await writer.drain()
            await self._finish_writer(writer)
        else:
            raise ValueError("Unexpected SQDP delivery effect")
        # Deliberate failure is never normal delivery or cursor advancement.
        raise ConnectionError("Injected SQDP delivery fault")

    async def _stream(self, writer, cursor, boot_id, session_id):
        while True:
            changed = self._changed
            retained, oldest, next_sequence = self._window()
            if cursor < oldest:
                frame = Frame(Kind.GAP, {"boot_id": boot_id, "first_sequence": cursor,
                                         "last_sequence": oldest - 1})
                next_cursor = oldest
            elif cursor < next_sequence:
                spectrum = retained[cursor - oldest]
                frame = Frame(Kind.SPECTRUM, {field.name: getattr(spectrum, field.name)
                                             for field in fields(spectrum) if field.name != "payload"},
                              spectrum.payload)
                next_cursor = cursor + 1
                del spectrum
            else:
                del retained
                await changed.wait()
                continue
            # Keep only the selected immutable frame, never a per-client ring copy.
            del retained
            await self._deliver(writer, frame, session_id)
            cursor = next_cursor
            del frame
            await asyncio.sleep(0)

    async def _serve(self, reader, writer, deadline):
        task = asyncio.current_task()
        session_id = uuid4().hex
        watcher = stream = None
        graceful = False
        try:
            async with asyncio.timeout_at(deadline):
                frame = await read_frame(reader, allowed={Kind.SUBSCRIBE})
            cursor = self._accept(frame.metadata)
            boot_id = self.model.boot_id
            self._subscribed.add(task)
            await self._deliver(writer, Frame(Kind.SUBSCRIBED, {"hardware_id": self.model.config.hardware_id,
                                                               "boot_id": boot_id, "start_sequence": cursor}),
                                session_id)
            watcher = asyncio.create_task(reader.read(1))
            stream = asyncio.create_task(self._stream(writer, cursor, boot_id, session_id))
            done, _ = await asyncio.wait((watcher, stream), return_when=asyncio.FIRST_COMPLETED)
            if watcher in done:
                extra = watcher.result()
                stream.cancel()
                await asyncio.gather(stream, return_exceptions=True)
                if extra:
                    # A cancelled send may have left a partial/queued frame;
                    # only send an error when the transport is still usable.
                    if writer.transport.get_write_buffer_size():
                        raise SQDPError(None)
                    raise SQDPError("INVALID_SUBSCRIPTION")
                graceful = True
            else:
                stream.result()
        except SQDPError as error:
            if error.code is not None and not writer.is_closing():
                try:
                    await send_frame(writer, Frame(Kind.ERROR, {"code": error.code, **error.context}))
                    graceful = True
                except (TimeoutError, OSError):
                    pass
        except (asyncio.IncompleteReadError, TimeoutError, OSError):
            pass
        finally:
            self._subscribed.discard(task)
            for child in (watcher, stream):
                if child is not None:
                    child.cancel()
            if not graceful:
                writer.transport.abort()
            await asyncio.gather(*(child for child in (watcher, stream) if child is not None),
                                 return_exceptions=True)
            if graceful:
                await self._finish_writer(writer)

    async def close(self):
        listener, self._listener = self._listener, None
        if listener is not None:
            listener.close()
        clients = tuple(self._clients.items())
        for task, writer in clients:
            writer.transport.abort()
            task.cancel()
        rejection = self._rejection
        if rejection is not None:
            self._rejection_writer.transport.abort()
            rejection.cancel()
        await asyncio.gather(*(task for task, _ in clients),
                             *((rejection,) if rejection is not None else ()), return_exceptions=True)
        self._clients.clear()
        self._subscribed.clear()
        self._rejection = None
        self._rejection_writer = None
        if listener is not None:
            await listener.wait_closed()
