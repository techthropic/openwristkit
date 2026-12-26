# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Techthropic
"""Configuration (config.example.toml) and the lock that keeps one program at a time on the watch."""

import fcntl
import os
import re
import time
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from .auth import parse_key
from .client import Watch

__all__ = ["Config", "ConfigError", "Lock", "write_private"]


class ConfigError(Exception):
    pass


def default_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or "~/.config").expanduser()
    return Path(os.environ.get("OWK_CONFIG") or base / "openwristkit/config.toml")


def write_private(path: Path, text: str) -> None:
    """Never readable by others, not even for a moment."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".partial")
    tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(text)
    tmp.replace(path)


def read_secret(path: Path) -> str:
    try:
        lines = path.read_text().splitlines()
    except FileNotFoundError:
        raise ConfigError(f"{path} does not exist") from None
    for line in lines:
        if line.strip() and not line.startswith("#"):
            return line.strip()
    raise ConfigError(f"{path} is empty")


@dataclass
class Config:
    path: Path
    mac: str = ""
    adapter: str = "hci0"
    key_file: Path = Path()
    zepp_user_id: str = ""
    data: Path = Path()
    on_workout: list[str] = field(default_factory=list)
    first_days: int = 30
    audiobookshelf: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        path = path or default_path()
        try:
            c = tomllib.loads(path.read_text())
        except FileNotFoundError:
            raise ConfigError(f"no configuration at {path}: copy config.example.toml there and fill it in") from None
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"{path}: {e}") from None
        known = {"watch": {"mac", "adapter", "key_file", "zepp_user_id"}, "data": {"dir"},
                 "sync": {"on_workout", "first_days"},
                 "audiobookshelf": {"url", "token_file", "library", "podcasts", "per_podcast", "listener", "max_per_run",
                                    "kbps", "min_free_mb"}}
        for section, values in c.items():
            if section not in known or not isinstance(values, dict):
                raise ConfigError(f"{path}: unknown section [{section}]")
            if extra := set(values) - known[section]:
                raise ConfigError(f"{path}: unknown option in [{section}]: {', '.join(sorted(extra))}")
        w, sync = c.get("watch", {}), c.get("sync", {})
        mac = str(w.get("mac", "")).upper()
        if not re.fullmatch(r"([0-9A-F]{2}:){5}[0-9A-F]{2}", mac) or mac == "AA:BB:CC:DD:EE:FF":
            raise ConfigError(f"{path}: set watch.mac to the Bluetooth address of your watch")
        on_workout = sync.get("on_workout", [])
        if not isinstance(on_workout, list) or not all(isinstance(x, str) for x in on_workout):
            raise ConfigError(f"{path}: sync.on_workout is a list, like [\"python3\", \"/path/to/script.py\"]")

        def where(value: str) -> Path:
            return path.parent / Path(value).expanduser()  # relative paths start at the configuration

        abs_ = dict(c.get("audiobookshelf", {}))
        if "token_file" in abs_:
            abs_["token_file"] = where(abs_["token_file"])
        return cls(path, mac, w.get("adapter", "hci0"), where(w.get("key_file", "auth-key")),
                   str(w.get("zepp_user_id", "")), where(c.get("data", {}).get("dir", "~/.local/share/openwristkit")),
                   on_workout, int(sync.get("first_days", 30)), abs_)

    def watch(self, **options) -> Watch:
        try:
            key = parse_key(read_secret(self.key_file))
        except ValueError as e:
            raise ConfigError(f"{self.key_file}: {e}") from None
        return Watch(self.mac, key, adapter=self.adapter, **options)

    def lock(self, wait: float | None = 300) -> "Lock":
        return Lock(self.data / "watch.lock", wait)


class Busy(Exception):
    pass


@contextmanager
def Lock(path: Path, wait: float | None):
    """The watch accepts one client. `wait`: seconds, or None for as long as it takes."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(path, "w") as f:
        end = None if wait is None else time.monotonic() + wait
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if end is not None and time.monotonic() >= end:
                    raise Busy("another openwristkit command is using the watch; try again in a few minutes") from None
                time.sleep(1)
        yield
