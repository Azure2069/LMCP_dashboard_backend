"""Threaded serial transport for the LMCP ground-station board."""

from __future__ import annotations

import time
from queue import Empty, Queue
from threading import Event, Lock, Thread, current_thread
from typing import Optional

import serial


class SerialLink:
    """Read and write newline-delimited LMCP application-link lines.

    The reader runs on a background thread so synchronous pyserial reads do not
    block FastAPI's event loop. Lines are available through :meth:`read_line`.
    """

    BAUDRATE = 115200
    READ_TIMEOUT_SECONDS = 0.1
    WRITE_TIMEOUT_SECONDS = 2
    WRITE_CHUNK_BYTES = 64
    WRITE_CHUNK_PAUSE_SECONDS = 0.02
    MAX_LINE_BYTES = 4096

    def __init__(self, port: str) -> None:
        self.port = port
        self._connection = serial.Serial()
        self._connection.port = port
        self._connection.baudrate = self.BAUDRATE
        self._connection.timeout = self.READ_TIMEOUT_SECONDS
        self._connection.write_timeout = self.WRITE_TIMEOUT_SECONDS
        self._connection.open()

        # ESP32 USB serial lines can reset the board. Match the LMCP host tool's
        # order: lower RTS first, then DTR.
        for line in ("rts", "dtr"):
            try:
                setattr(self._connection, line, False)
            except (serial.SerialException, OSError, ValueError):
                # Some USB serial adapters do not expose these control lines.
                pass

        self._lines: Queue[Optional[str]] = Queue()
        self._stop_reader = Event()
        self._write_lock = Lock()
        self._error: Optional[BaseException] = None
        self._reader = Thread(target=self._read_loop, name="lmcp-serial-reader", daemon=True)
        self._reader.start()

    @property
    def error(self) -> Optional[BaseException]:
        """The serial read error, if the reader stopped because of one."""
        return self._error

    @property
    def is_open(self) -> bool:
        return self._connection.is_open

    def send_line(self, line: str) -> None:
        """Write one ASCII command line to the board."""
        if not line or "\n" in line or "\r" in line:
            raise ValueError("expected one non-empty line without a line ending")
        try:
            data = (line + "\n").encode("ascii")
        except UnicodeEncodeError as error:
            raise ValueError("LMCP serial commands must contain ASCII text") from error

        with self._write_lock:
            if not self._connection.is_open:
                raise RuntimeError("the LMCP serial port is closed")
            try:
                for offset in range(0, len(data), self.WRITE_CHUNK_BYTES):
                    if offset:
                        time.sleep(self.WRITE_CHUNK_PAUSE_SECONDS)
                    self._connection.write(data[offset:offset + self.WRITE_CHUNK_BYTES])
            except (serial.SerialException, OSError) as error:
                self._error = error
                raise

    def read_line(self, timeout: Optional[float] = None) -> Optional[str]:
        """Return the next decoded line, or ``None`` if no line arrives in time.

        A ``None`` value can also be received after the reader stops; inspect
        :attr:`error` and :attr:`is_open` to distinguish that from a timeout.
        """
        try:
            return self._lines.get(timeout=timeout)
        except Empty:
            return None

    def close(self) -> None:
        """Stop the reader and close the serial port."""
        self._stop_reader.set()
        if self._connection.is_open:
            self._connection.close()
        if self._reader.is_alive() and current_thread() is not self._reader:
            self._reader.join(timeout=1)

    def _read_loop(self) -> None:
        buffer = bytearray()
        try:
            while not self._stop_reader.is_set():
                chunk = self._connection.read(256)
                if not chunk:
                    continue
                buffer.extend(chunk)

                while True:
                    newline = buffer.find(b"\n")
                    if newline < 0:
                        if len(buffer) > self.MAX_LINE_BYTES:
                            # Discard an oversized unterminated line so a
                            # corrupted stream cannot grow memory indefinitely.
                            buffer.clear()
                        break
                    raw_line = bytes(buffer[:newline])
                    del buffer[:newline + 1]
                    if len(raw_line) <= self.MAX_LINE_BYTES:
                        self._lines.put(raw_line.decode("ascii", errors="replace").strip())
        except (serial.SerialException, OSError) as error:
            if not self._stop_reader.is_set():
                self._error = error
        finally:
            self._lines.put(None)

    def __enter__(self) -> SerialLink:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
