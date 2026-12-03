#!/usr/bin/env python3
"""Headless self-test and screenshot pass for Zen Station."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame  # noqa: E402

from launcher.config import load_config  # noqa: E402
from launcher.controllers import ACT_CONFIRM, ACT_RIGHT, ACT_UPDATE, ControllerHub  # noqa: E402
from launcher.main import main as launcher_main  # noqa: E402
from launcher.ui import HomeScreen  # noqa: E402
from launcher.updates import UpdateService  # noqa: E402


def shot_dir() -> Path:
    env = os.environ.get("ZENSTATION_SHOTS")
    if env:
        p = Path(env)
    elif Path("/workspace").is_dir():
        p = Path("/workspace/zenstation_shots")
    else:
        p = ROOT / "shots"
    p.mkdir(parents=True, exist_ok=True)
    return p


def base_games(games_dir: Path) -> dict:
    raw = json.loads((ROOT / "games.json").read_text())
    raw["settings"]["games_dir"] = str(games_dir)
    return raw


def write_config(
    path: Path,
    games_dir: Path,
    *,
    extras: list | None = None,
    system: bool = False,
    width: int = 1280,
    height: int = 720,
) -> None:
    """Write a games.json. Normal shots: 4 games only. system=True adds TV/Power/Exit via UI always —
    the UI always appends system tiles, so for '4 games only' screenshots we use a HomeScreen
    subclass... Actually UI always adds system tiles. For shots that should show only 4 game
    tiles, pass games and set env ZENSTATION_NO_SYSTEM=1 handled in ui.
    """
    raw = base_games(games_dir)
    if extras:
        raw["games"] = list(raw["games"]) + extras
    raw["settings"]["include_system_tiles"] = system
    # Pin an explicit size so auto-detect cannot change self-test shots.
    raw["settings"]["width"] = width
    raw["settings"]["height"] = height
    path.write_text(json.dumps(raw, indent=2), encoding="utf-8")


def run_shot(name: str, cfg_path: Path, extra: list[str]) -> Path:
    dest = shot_dir() / name
    argv = [
        "--windowed",
        "--no-updates",
        "--config",
        str(cfg_path),
        "--screenshot",
        str(dest),
        *extra,
    ]
    rc = launcher_main(argv)
    assert rc == 0, f"launcher failed for {name}: {rc}"
    assert dest.is_file() and dest.stat().st_size > 1000, dest
    print("wrote", dest, dest.stat().st_size)
    return dest


def test_navigation(cfg_path: Path) -> None:
    if pygame.get_init():
        pygame.quit()
    pygame.init()
    pygame.font.init()
    pygame.display.set_mode((1280, 720))
    cfg = load_config(cfg_path)
    ui = HomeScreen(cfg)
    assert len(ui.tiles) >= 4, len(ui.tiles)
    start = ui.state.selected
    ui.move(1)
    assert ui.state.selected == start + 1
    ui.move(-1)
    assert ui.state.selected == start
    ui.state.selected = len(ui.tiles) - 1
    ui.move(1)
    assert ui.state.selected == 0
    hub = ControllerHub()
    hub.force_family("xbox")
    assert hub.hints.family == "xbox"
    assert "A" in hub.hints.confirm
    ev = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT)
    assert ACT_RIGHT in hub.handle_event(ev)
    ev = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_u)
    assert ACT_UPDATE in hub.handle_event(ev)
    ev = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)
    assert ACT_CONFIRM in hub.handle_event(ev)
    print("navigation ok; tiles =", len(ui.tiles))
    pygame.quit()


def test_update_check_local(games_dir: Path) -> None:
    cfg = load_config(ROOT / "games.json")
    cfg.settings.games_dir = games_dir
    svc = UpdateService(cfg)
    svc.check_all()
    print(
        "update check:",
        "offline=" + str(svc.status.offline),
        "avail=" + str(svc.status.available),
        "msg=" + repr(svc.status.message),
    )


def test_cec_tv(tmp_path: Path) -> None:
    from tools import cec_tv

    assert cec_tv.parse_phys_addr("Physical Address           : 1.0.0.0") == "1.0.0.0"
    assert cec_tv.parse_phys_addr("  Physical Address : f.f.f.f") is None
    assert cec_tv.parse_phys_addr("2.0.0.0") == "2.0.0.0"
    assert cec_tv.parse_phys_addr("0.0.0.0") is None
    assert cec_tv.parse_phys_addr("") is None

    cfg = load_config(ROOT / "games.json")
    assert cfg.settings.cec_tv_control is True

    off = tmp_path / "cec-off.json"
    off.write_text('{"settings": {"cec_tv_control": false, "games_dir": "/tmp"}}', encoding="utf-8")
    assert cec_tv.config_enabled(off) is False
    on = tmp_path / "cec-on.json"
    on.write_text('{"settings": {}}', encoding="utf-8")
    assert cec_tv.config_enabled(on) is True

    stamp = tmp_path / "cec.stamp"
    cec_tv.STAMP_PATH = stamp
    orig_list = cec_tv.list_cec_devices
    orig_run = cec_tv.run_cec_ctl
    orig_bin = cec_tv.cec_ctl_bin
    calls: list[tuple] = []

    def fake_run(dev, *args, timeout=4.0, bin_path=None):
        calls.append((str(dev), args))
        if "--phys-addr" in args or args == ():
            name = str(dev)
            if name.endswith("cec1"):
                return 0, "Physical Address           : f.f.f.f"
            return 0, "Physical Address           : 1.0.0.0"
        return 0, "ok"

    cec_tv.list_cec_devices = lambda: [Path("/dev/cec0"), Path("/dev/cec1")]
    cec_tv.run_cec_ctl = fake_run
    cec_tv.cec_ctl_bin = lambda: "/usr/bin/cec-ctl"
    try:
        assert cec_tv.wake(off, force=True) is False
        assert calls == []
        assert cec_tv.wake(on, force=True) is True
        joined = " ".join(a for _, args in calls for a in args)
        assert "--image-view-on" in joined
        assert "phys-addr=1.0.0.0" in joined
        assert any(dev.endswith("cec0") for dev, _ in calls)
        n_after_wake = len(calls)
        assert cec_tv.wake(on, force=False) is False  # debounced
        assert len(calls) == n_after_wake
        assert cec_tv.standby(on) is True
        assert any("--standby" in args for _, args in calls)
        # No adapters: fail soft
        cec_tv.list_cec_devices = lambda: []
        assert cec_tv.wake(on, force=True) is False
        # Missing binary: fail soft
        cec_tv.list_cec_devices = lambda: [Path("/dev/cec0")]
        cec_tv.cec_ctl_bin = lambda: None
        assert cec_tv.standby(on) is False
        # CLI must not raise
        assert cec_tv.main(["status", "--config", str(on)]) == 0
    finally:
        cec_tv.list_cec_devices = orig_list
        cec_tv.run_cec_ctl = orig_run
        cec_tv.cec_ctl_bin = orig_bin
    print("cec tv ok")


def test_setup_field() -> None:
    cfg = load_config(ROOT / "games.json")
    hs = [g for g in cfg.games if g.id == "hide-and-seek"]
    assert hs and hs[0].name == "Hide and Seek (Beta)", hs
    assert hs[0].setup == ["zenbuild.py", "--background"], hs[0].setup
    assert all(g.setup == [] for g in cfg.games if g.id != "hide-and-seek")
    print("setup field ok")


def main() -> int:
    out = shot_dir()
    print("shots ->", out)
    with tempfile.TemporaryDirectory(prefix="zenstation-") as tmp:
        tmp_path = Path(tmp)
        games_dir = tmp_path / "games"
        games_dir.mkdir()
        for name, src in [
            ("Daleks-in-Hedges", Path("/workspace/Daleks-in-Hedges")),
            ("Haunted-Mansion", Path("/workspace/Haunted-Mansion")),
            ("Moon-Sweeper", Path("/tmp/ms-check")),
            ("Courtyard", Path("/tmp/ct-check")),
            ("Hide-and-Seek", Path("/workspace/hs-zen")),
        ]:
            if src.is_dir():
                link = games_dir / name
                if not link.exists():
                    link.symlink_to(src)

        extras = [
            {"id": "robo-rally", "name": "Robo Rally", "repo": "", "branch": "main", "entry": "game.py", "folder": "Robo-Rally"},
            {"id": "hedgerow", "name": "Hedgerow Heroes", "repo": "", "branch": "main", "entry": "game.py", "folder": "Hedgerow"},
            {"id": "lantern", "name": "Lantern Run", "repo": "", "branch": "main", "entry": "game.py", "folder": "Lantern-Run"},
            {"id": "starferry", "name": "Star Ferry", "repo": "", "branch": "main", "entry": "game.py", "folder": "Star-Ferry"},
        ]

        # Normal: 4 games only, no system tiles (via settings flag)
        cfg_normal = tmp_path / "games_normal.json"
        write_config(cfg_normal, games_dir, system=False)

        # Many games
        cfg_many = tmp_path / "games_many.json"
        write_config(cfg_many, games_dir, extras=extras, system=False)

        # Full (with system tiles) for power-off
        cfg_full = tmp_path / "games_full.json"
        write_config(cfg_full, games_dir, system=True)

        run_shot("v2_01_home_daleks.png", cfg_normal, ["--select", "0"])
        run_shot(
            "v2_02_home_haunted_update.png",
            cfg_normal,
            ["--select", "1", "--fake-update", "haunted"],
        )
        # Power off is the first system tile after games when system=True
        # and the TV tile is hidden: indices 0..4 games, 5 Power off, 6 Shut down Pi.
        run_shot("v2_03_power_confirm.png", cfg_full, ["--select", "5", "--confirm-power"])
        run_shot("v2_04_scroll_many_games.png", cfg_many, ["--select", "6"])
        run_shot(
            "v2_05_xbox_hints.png",
            cfg_normal,
            ["--select", "0", "--fake-pad", "xbox"],
        )

        shot_720 = run_shot("zen_hs_launcher_tile.png", cfg_normal, ["--select", "4", "--fake-pad", "xbox"])
        im = pygame.image.load(str(shot_720))
        assert im.get_size() == (1280, 720), im.get_size()

        cfg_1080 = tmp_path / "games_1080.json"
        write_config(cfg_1080, games_dir, system=False, width=1920, height=1080)
        shot_1080 = run_shot("zen_launcher_1080.png", cfg_1080, ["--select", "4", "--fake-pad", "xbox"])
        im = pygame.image.load(str(shot_1080))
        assert im.get_size() == (1920, 1080), im.get_size()
        print("1080 layout shot ok")

        test_cec_tv(tmp_path)
        test_setup_field()

        test_navigation(cfg_many)
        test_update_check_local(games_dir)
    print("selftest OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
