# /// script
# requires-python = ">=3.11"
# ///
"""Minimal Python client for Kyuhachi's local control socket."""

from __future__ import annotations

import base64
import json
import socket
import sys
from pathlib import Path

DEFAULT_SOCKET = Path.home() / "Library/Application Support/Kyuhachi/control.sock"


class KyuhachiClient:
    def __init__(self, socket_path: Path = DEFAULT_SOCKET) -> None:
        self.socket_path = Path(socket_path)
        self._sock: socket.socket | None = None
        self._file = None

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(str(self.socket_path))
        self._sock = sock
        self._file = sock.makefile("rwb")

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None
        if self._sock is not None:
            self._sock.close()
            self._sock = None

    def __enter__(self) -> KyuhachiClient:
        self.connect()
        return self

    def __exit__(self, *args) -> None:
        self.close()

    def call(self, cmd: str, **kwargs) -> dict:
        if self._file is None:
            raise RuntimeError("not connected")
        payload = {"cmd": cmd, **kwargs}
        self._file.write((json.dumps(payload) + "\n").encode("utf-8"))
        self._file.flush()
        line = self._file.readline()
        if not line:
            raise ConnectionError("control socket closed")
        return json.loads(line.decode("utf-8"))

    def status(self) -> dict:
        return self.call("status")

    def read_mem(self, addr: int, length: int) -> bytes:
        res = self.call("read_mem", addr=addr, len=length, encoding="base64")
        if not res.get("ok"):
            raise RuntimeError(f"read_mem failed: {res}")
        return base64.b64decode(res["data_b64"])

    def key_tap(self, code: int, hold: int = 3, wait: int = 3) -> dict:
        return self.call("key_tap", code=code, hold=hold, wait=wait)

    def wait_frames(self, count: int = 1) -> dict:
        return self.call("wait_frames", count=count)

    def set_turbo(self, enabled: bool) -> dict:
        return self.call("set_turbo", enabled=enabled)

    def save_state(self, path: str | Path) -> dict:
        return self.call("save_state", path=str(path))

    def load_state(self, path: str | Path) -> dict:
        return self.call("load_state", path=str(path))

    def screenshot(self, path: str | Path) -> dict:
        return self.call("screenshot", path=str(path))


def main() -> None:
    with KyuhachiClient() as client:
        print(json.dumps(client.status(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
