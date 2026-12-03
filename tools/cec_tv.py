#!/usr/bin/env python3
"""HDMI-CEC TV wake / standby for Zen Station.

Stdlib only, so systemd and udev can run it without the launcher venv.
Fails soft: missing cec-ctl, no /dev/cec*, or a disconnected port is a
logged no-op, never an error exit that would crash the launcher.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

LOG_NAME = "zen-station-cec"
DEBOUNCE_S = 10.0
CEC_TIMEOUT_S = 4.0
STAMP_PATH = Path(os.environ.get("ZENSTATION_CEC_STAMP", "/tmp/zen-station-cec-wake.stamp"))
OSD_NAME = "ZenStation"
# TV is always logical address 0.
TV_ADDR = "0"

# Invalid / unallocated physical addresses
_BAD_PHYS = frozenset({"f.f.f.f", "F.F.F.F", "ffff", "0.0.0.0"})


_syslog_opened = False


def log(msg: str) -> None:
    global _syslog_opened
    line = f"{LOG_NAME}: {msg}"
    print(line, flush=True)
    try:
        import syslog

        if not _syslog_opened:
            syslog.openlog(LOG_NAME, syslog.LOG_PID, syslog.LOG_USER)
            _syslog_opened = True
        syslog.syslog(syslog.LOG_INFO, line)
    except Exception:
        pass


def repo_root(explicit: Path | None = None) -> Path:
    if explicit is not None:
        return explicit
    env = os.environ.get("ZENSTATION_ROOT")
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent


def parse_bool(value, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def config_enabled(config_path: Path | None = None, root: Path | None = None) -> bool:
    path = config_path or (repo_root(root) / "games.json")
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return parse_bool(raw.get("settings", {}).get("cec_tv_control"), True)
    except (OSError, json.JSONDecodeError, TypeError):
        return True


def cec_ctl_bin() -> str | None:
    for candidate in ("/usr/bin/cec-ctl", "/usr/sbin/cec-ctl", "cec-ctl"):
        if os.path.sep in candidate:
            if os.access(candidate, os.X_OK):
                return candidate
        else:
            from shutil import which

            found = which(candidate)
            if found:
                return found
    return None


def list_cec_devices() -> list[Path]:
    dev = Path("/dev")
    if not dev.is_dir():
        return []
    return sorted(p for p in dev.glob("cec*") if p.exists())


def parse_phys_addr(text: str) -> str | None:
    """Extract a valid CEC physical address from cec-ctl output, or None."""
    import re

    if not text:
        return None
    matches = re.findall(
        r"(?:Physical Address\s*:\s*)?(\d+\.\d+\.\d+\.\d+|f\.f\.f\.f)",
        text,
        flags=re.IGNORECASE,
    )
    # Prefer a line that was explicitly labelled if present
    labelled = re.findall(
        r"Physical Address\s*:\s*([0-9a-f.]+)",
        text,
        flags=re.IGNORECASE,
    )
    for addr in labelled + matches:
        addr = addr.strip().lower()
        if addr and addr not in {a.lower() for a in _BAD_PHYS}:
            return addr
    stripped = text.strip().lower()
    if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", stripped) and stripped not in _BAD_PHYS:
        return stripped
    return None


def run_cec_ctl(
    dev: Path,
    *args: str,
    timeout: float = CEC_TIMEOUT_S,
    bin_path: str | None = None,
) -> tuple[int, str]:
    binary = bin_path or cec_ctl_bin()
    if not binary:
        return 127, "cec-ctl not found"
    cmd = [binary, "-d", str(dev), *args]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return 127, "cec-ctl not found"
    except subprocess.TimeoutExpired:
        return 124, f"timed out: {' '.join(cmd)}"
    except OSError as exc:
        return 1, str(exc)
    out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return int(proc.returncode), out


def get_phys_addr(dev: Path, bin_path: str | None = None) -> str | None:
    # Some builds print just the address; others need a full dump.
    for extra in (("--phys-addr",), ()):
        code, out = run_cec_ctl(dev, *extra, bin_path=bin_path)
        addr = parse_phys_addr(out)
        if addr:
            return addr
        if code == 127:
            return None
    return None


def pick_device(bin_path: str | None = None) -> tuple[Path, str] | None:
    """Return (device, phys-addr) for the first connected CEC adapter."""
    for dev in list_cec_devices():
        addr = get_phys_addr(dev, bin_path=bin_path)
        if addr:
            return dev, addr
    return None


def _debounced(now: float | None = None) -> bool:
    try:
        age = (now or time.time()) - STAMP_PATH.stat().st_mtime
    except OSError:
        return False
    return 0 <= age < DEBOUNCE_S


def _touch_stamp() -> None:
    try:
        STAMP_PATH.parent.mkdir(parents=True, exist_ok=True)
        STAMP_PATH.touch()
    except OSError as exc:
        log(f"could not write debounce stamp: {exc}")


def _playback_args() -> tuple[str, ...]:
    return ("--playback", "-o", OSD_NAME)


def wake(
    config_path: Path | None = None,
    root: Path | None = None,
    *,
    force: bool = False,
) -> bool:
    """Turn the telly on and switch it to the Pi's HDMI input."""
    if not config_enabled(config_path, root):
        log("cec_tv_control is off — skipping wake")
        return False
    if not force and _debounced():
        log(f"wake debounced (within {DEBOUNCE_S:.0f}s)")
        return False
    binary = cec_ctl_bin()
    if not binary:
        log("cec-ctl not installed (apt package v4l-utils)")
        return False
    picked = pick_device(bin_path=binary)
    if picked is None:
        log("no CEC adapter with a valid physical address")
        return False
    dev, phys = picked
    log(f"waking TV on {dev} (phys-addr {phys})")
    # Register as a playback device, then Image View On + Active Source.
    steps = [
        (*_playback_args(),),
        (*_playback_args(), "--to", TV_ADDR, "--image-view-on"),
        (*_playback_args(), "--active-source", f"phys-addr={phys}"),
    ]
    ok = True
    for args in steps:
        code, out = run_cec_ctl(dev, *args, bin_path=binary)
        if code != 0:
            log(f"cec-ctl {' '.join(args)} failed ({code}): {out}")
            ok = False
    _touch_stamp()
    if ok:
        log("wake sent")
    return ok


def standby(
    config_path: Path | None = None,
    root: Path | None = None,
) -> bool:
    """Ask the telly to go on standby. The Pi stays on."""
    if not config_enabled(config_path, root):
        log("cec_tv_control is off — skipping standby")
        return False
    binary = cec_ctl_bin()
    if not binary:
        log("cec-ctl not installed (apt package v4l-utils)")
        return False
    picked = pick_device(bin_path=binary)
    if picked is None:
        log("no CEC adapter with a valid physical address")
        return False
    dev, phys = picked
    log(f"standby TV on {dev} (phys-addr {phys})")
    code, out = run_cec_ctl(
        dev, *_playback_args(), "--to", TV_ADDR, "--standby", bin_path=binary
    )
    if code != 0:
        log(f"cec-ctl --standby failed ({code}): {out}")
        return False
    log("standby sent")
    return True


def status(root: Path | None = None, config_path: Path | None = None) -> int:
    enabled = config_enabled(config_path, root)
    binary = cec_ctl_bin()
    print(f"cec_tv_control: {enabled}")
    print(f"cec-ctl: {binary or 'not found'}")
    devs = list_cec_devices()
    if not devs:
        print("devices: none")
        return 0
    for dev in devs:
        addr = get_phys_addr(dev, bin_path=binary) if binary else None
        print(f"{dev}: phys-addr={addr or 'none / not connected'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Zen Station HDMI-CEC TV control")
    p.add_argument("action", choices=("wake", "standby", "status"))
    p.add_argument("--config", type=Path, default=None, help="Path to games.json")
    p.add_argument("--root", type=Path, default=None, help="Zen Station repo root")
    p.add_argument("--force", action="store_true", help="Ignore the wake debounce")
    args = p.parse_args(argv)
    try:
        if args.action == "wake":
            wake(args.config, args.root, force=args.force)
        elif args.action == "standby":
            standby(args.config, args.root)
        else:
            return status(args.root, args.config)
    except Exception as exc:  # noqa: BLE001 — never crash a udev hook
        log(f"unhandled error: {exc}")
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
