"""Launch games / Kodi as subprocesses and return when they exit."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from .config import GameEntry


def python_for_games() -> str:
    return os.environ.get("ZENSTATION_PYTHON", sys.executable)


def _run(cmd, cwd=None, env=None, while_waiting=None) -> int:
    """Run a child process; call while_waiting() about 10x a second until it exits."""
    proc = subprocess.Popen(cmd, cwd=cwd, env=env)
    while True:
        try:
            return int(proc.wait(timeout=0.1))
        except subprocess.TimeoutExpired:
            if while_waiting:
                while_waiting()


def native_executable(game: GameEntry) -> Path | None:
    """Resolved path of argv[0], or None if it cannot be found."""
    if not game.command:
        return None
    raw = Path(os.path.expanduser(game.command[0]))
    if raw.is_absolute():
        return raw if raw.is_file() else None
    if game.cwd is not None:
        cand = game.cwd / raw
        if cand.is_file():
            return cand
    found = shutil.which(game.command[0])
    return Path(found) if found else None


def native_available(game: GameEntry) -> bool:
    """True when the working directory (if set) and the command exist."""
    if not game.command:
        return False
    if game.cwd is not None and not game.cwd.is_dir():
        return False
    return native_executable(game) is not None


def launch_native(game: GameEntry, while_waiting=None) -> int:
    """Run a kind=native command (no Python). Blocks until it exits."""
    if not native_available(game):
        where = game.cwd or Path(".")
        cmd = " ".join(game.command) or game.id
        raise FileNotFoundError(f"Missing {cmd} (cwd={where})")
    env = os.environ.copy()
    env.pop("SDL_VIDEODRIVER", None)
    env.pop("SDL_AUDIODRIVER", None)
    env["ZENSTATION"] = "1"
    cwd = str(game.cwd) if game.cwd else None
    return _run(game.command, cwd=cwd, env=env, while_waiting=while_waiting)


def launch_game(game: GameEntry, games_dir: Path, while_waiting=None) -> int:
    path = game.path_under(games_dir)
    entry = path / game.entry
    if not entry.is_file():
        raise FileNotFoundError(f"Missing {entry}")
    env = os.environ.copy()
    # Let the game open its own display; clear dummy drivers if set by selftest
    env.pop("SDL_VIDEODRIVER", None)
    env.pop("SDL_AUDIODRIVER", None)
    env["ZENSTATION"] = "1"  # games run full screen and controller-friendly
    return _run([python_for_games(), game.entry], cwd=str(path), env=env,
                while_waiting=while_waiting)


def kodi_available() -> bool:
    return shutil.which("kodi") is not None or shutil.which("kodi-standalone") is not None


def launch_kodi(while_waiting=None) -> int:
    # Inside the kiosk display server Kodi runs as a normal window; on the
    # desktop, kodi-standalone is fine too.
    if os.environ.get("ZENSTATION_KIOSK"):
        cmd = shutil.which("kodi") or shutil.which("kodi-standalone")
    else:
        cmd = shutil.which("kodi-standalone") or shutil.which("kodi")
    if not cmd:
        raise FileNotFoundError("Kodi is not installed")
    env = os.environ.copy()
    env.pop("SDL_VIDEODRIVER", None)
    env.pop("SDL_AUDIODRIVER", None)
    return _run([cmd], env=env, while_waiting=while_waiting)


def _cec_mod():
    """Load tools/cec_tv.py without pulling pygame (or failing if it's missing)."""
    import importlib.util

    from .config import ROOT

    path = ROOT / "tools" / "cec_tv.py"
    spec = importlib.util.spec_from_file_location("zenstation_cec_tv", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tv_standby(config_path: Path | None = None) -> bool:
    """Ask the telly to go on standby. Fail-safe if CEC is missing."""
    try:
        return bool(_cec_mod().standby(Path(config_path) if config_path else None))
    except Exception as exc:  # noqa: BLE001
        print("CEC standby failed:", exc, file=sys.stderr)
        return False


def tv_wake(config_path: Path | None = None, *, force: bool = False) -> bool:
    """Turn the telly on and switch to the Pi's HDMI input. Fail-safe."""
    try:
        return bool(
            _cec_mod().wake(Path(config_path) if config_path else None, force=force)
        )
    except Exception as exc:  # noqa: BLE001
        print("CEC wake failed:", exc, file=sys.stderr)
        return False


def power_off(config_path: Path | None = None) -> None:
    """Stand the TV down (best effort), then shut the Pi down."""
    tv_standby(config_path)
    subprocess.run(["systemctl", "poweroff"], check=False)


def exit_to_desktop() -> None:
    """Caller should quit the pygame loop; this is a no-op helper."""
    return
