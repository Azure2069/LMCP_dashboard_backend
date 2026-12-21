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

    def __init__(this, port: str) -> None:
        this.port = port
        this._connection = serial.Serial()
        this._connection.port = port
        this._connection.baudrate = this.BAUDRATE
        this._connection.timeout = this.READ_TIMEOUT_SECONDS
        this._connection.write_timeout = this.WRITE_TIMEOUT_SECONDS
        this._connection.open()

        # ESP32 USB serial lines can reset the board. Match the LMCP host tool's
        # order: lower RTS first, then DTR.
        for line in ("rts", "dtr"):
            try:
                setattr(this._connection, line, False)
            except (serial.SerialException, OSError, ValueError):
                # Some USB serial adapters do not expose these control lines.
                pass

        this._lines: Queue[Optional[str]] = Queue()
        this._stop_reader = Event()
        this._write_lock = Lock()
        this._error: Optional[BaseException] = None
        this._reader = Thread(target=this._read_loop, name="lmcp-serial-reader", daemon=True)
        this._reader.start()

    @property
    def error(this) -> Optional[BaseException]:
        """The serial read error, if the reader stopped because of one."""
        return this._error

    @property
    def is_open(this) -> bool:
        return this._connection.is_open

    def send_line(this, line: str) -> None:
        """Write one ASCII command line to the board."""
        if not line or "\n" in line or "\r" in line:
            raise ValueError("expected one non-empty line without a line ending")
        try:
            data = (line + "\n").encode("ascii")
        except UnicodeEncodeError as error:
            raise ValueError("LMCP serial commands must contain ASCII text") from error

        with this._write_lock:
            if not this._connection.is_open:
                raise RuntimeError("the LMCP serial port is closed")
            try:
                for offset in range(0, len(data), this.WRITE_CHUNK_BYTES):
                    if offset:
                        time.sleep(this.WRITE_CHUNK_PAUSE_SECONDS)
                    this._connection.write(data[offset:offset + this.WRITE_CHUNK_BYTES])
            except (serial.SerialException, OSError) as error:
                this._error = error
                raise

    def read_line(this, timeout: Optional[float] = None) -> Optional[str]:
        """Return the next decoded line, or ``None`` if no line arrives in time.

        A ``None`` value can also be received after the reader stops; inspect
        :attr:`error` and :attr:`is_open` to distinguish that from a timeout.
        """
        try:
            return this._lines.get(timeout=timeout)
        except Empty:
            return None

    def close(this) -> None:
        """Stop the reader and close the serial port."""
        this._stop_reader.set()
        if this._connection.is_open:
            this._connection.close()
        if this._reader.is_alive() and current_thread() is not this._reader:
            this._reader.join(timeout=1)

    def _read_loop(this) -> None:
        buffer = bytearray()
        try:
            while not this._stop_reader.is_set():
                chunk = this._connection.read(256)
                if not chunk:
                    continue
                buffer.extend(chunk)

                while True:
                    newline = buffer.find(b"\n")
                    if newline < 0:
                        if len(buffer) > this.MAX_LINE_BYTES:
                            # Discard an oversized unterminated line so a
                            # corrupted stream cannot grow memory indefinitely.
                            buffer.clear()
                        break
                    raw_line = bytes(buffer[:newline])
                    del buffer[:newline + 1]
                    if len(raw_line) <= this.MAX_LINE_BYTES:
                        this._lines.put(raw_line.decode("ascii", errors="replace").strip())
        except (serial.SerialException, OSError) as error:
            if not this._stop_reader.is_set():
                this._error = error
        finally:
            this._lines.put(None)

    def __enter__(this) -> SerialLink:
        return this

    def __exit__(this, *_: object) -> None:
        this.close()
