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
from launcher.controllers import ACT_BACK, ACT_CONFIRM, ACT_RIGHT, ACT_UPDATE, ControllerHub  # noqa: E402
from launcher.main import main as launcher_main  # noqa: E402
from launcher.thumbnails import developing_folder_card, load_image_file, load_tile_image  # noqa: E402
from launcher.ui import DEVELOPING_ID, HomeScreen  # noqa: E402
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


APPROVED_DEV_TILE = Path("/workspace/modern-game-studio/shots/developing-tile.png")
CONFIGURED_DEV_TILE = Path(os.path.expanduser("~/modern-game-studio/shots/developing-tile.png"))


def install_dev_tile_standin() -> Path | None:
    """Copy the approved folder art to the configured ~ path. Returns the
    new file so the caller can delete it; None if we should leave ~ alone."""
    import shutil

    if not APPROVED_DEV_TILE.is_file():
        print("no approved developing-tile.png; folder shot will use collage")
        return None
    dest = CONFIGURED_DEV_TILE
    if dest.is_file():
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(APPROVED_DEV_TILE, dest)
    return dest


def remove_dev_tile_standin(created: Path | None) -> None:
    if created is None:
        return
    try:
        if created.is_file():
            created.unlink()
    except OSError:
        pass
    for parent in (created.parent, created.parent.parent):
        try:
            parent.rmdir()
        except OSError:
            break


def _surf_bytes(sfc: pygame.Surface) -> bytes:
    return pygame.image.tostring(sfc, "RGB")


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
    developing: bool = False,
) -> None:
    """Write a games.json. Normal shots: 4 games only. system=True adds TV/Power/Exit via UI always —
    the UI always appends system tiles, so for '4 games only' screenshots we use a HomeScreen
    subclass... Actually UI always adds system tiles. For shots that should show only 4 game
    tiles, pass games and set env ZENSTATION_NO_SYSTEM=1 handled in ui.
    """
    raw = base_games(games_dir)
    if not developing:
        raw["games"] = [g for g in raw["games"] if g.get("section", "main") != "developing"]
    else:
        studio = Path("/workspace/modern-game-studio")
        bundled_vale = ROOT / "assets" / "thumbnails" / "vale.png"
        for g in raw["games"]:
            if g.get("section") != "developing":
                continue
            if studio.is_dir():
                g["cwd"] = str(studio)
            by_id = ROOT / "assets" / "thumbnails" / f"{g.get('id')}.png"
            if by_id.is_file():
                g["thumbnail"] = str(by_id)
            elif bundled_vale.is_file() and g.get("id") == "vale":
                # Prefer the HUD-free bundled crop for Vale.
                g["thumbnail"] = str(bundled_vale)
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
    # Avoid pygame.quit()+reinit: after a 1080p dummy-driver session that
    # can segfault. Reusing the running display is enough here.
    if not pygame.get_init():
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


def test_native_and_sections(tmp_path: Path) -> None:
    from launcher.config import GameEntry, load_config, parse_command, parse_section
    from launcher.launch import launch_native, native_available
    from launcher.thumbnails import load_tile
    from launcher.ui import DEVELOPING_ID, POWER_ID, HomeScreen

    cfg = load_config(ROOT / "games.json")
    vale = next(g for g in cfg.games if g.id == "vale")
    assert vale.kind == "native"
    assert vale.section == "developing"
    assert vale.command == ["tools/play.sh", "vale"]
    assert vale.cwd == Path(os.path.expanduser("~/modern-game-studio")).resolve()
    assert vale.repo == ""
    assert vale.setup == []
    assert parse_command("tools/play.sh vale") == ["tools/play.sh", "vale"]
    assert parse_command(["~/bin/game"]) == [os.path.expanduser("~/bin/game")]
    assert parse_section(None) == "main"
    assert parse_section("Developing") == "developing"
    assert cfg.settings.developing_thumbnail == Path(
        os.path.expanduser("~/modern-game-studio/shots/developing-tile.png")
    ).resolve()

    ghost = GameEntry(
        id="ghost",
        name="Ghost",
        repo="",
        kind="native",
        command=["tools/play.sh", "nope"],
        cwd=tmp_path / "no-such-studio",
    )
    assert native_available(ghost) is False
    try:
        launch_native(ghost)
        raise AssertionError("launch_native should fail soft via FileNotFoundError")
    except FileNotFoundError:
        pass

    studio = tmp_path / "studio"
    (studio / "tools").mkdir(parents=True)
    script = studio / "tools" / "play.sh"
    script.write_text("#!/bin/sh\nexit 0\n")
    script.chmod(0o755)
    present = GameEntry(
        id="vale",
        name="Vale",
        repo="",
        kind="native",
        section="developing",
        command=["tools/play.sh", "vale"],
        cwd=studio,
    )
    assert native_available(present) is True

    if not pygame.get_init():
        pygame.init()
    pygame.font.init()
    pygame.display.set_mode((1280, 720))

    swatch = pygame.Surface((64, 36))
    swatch.fill((20, 80, 40))
    thumb = tmp_path / "thumb.png"
    pygame.image.save(swatch, str(thumb))
    art = GameEntry(
        id="custom-thumb",
        name="Custom",
        repo="",
        kind="native",
        command=["tools/play.sh"],
        cwd=studio,
        thumbnail=str(thumb),
    )
    img = load_tile(art, tmp_path, size=(248, 140))
    assert img.get_size() == (248, 140)

    # Missing ~ path should still produce a tile (bundled vale.png or a name card).
    fallback = GameEntry(
        id="vale",
        name="Vale",
        repo="",
        kind="native",
        command=["tools/play.sh"],
        cwd=studio,
        thumbnail="~/definitely-missing-vale-thumb.png",
    )
    img2 = load_tile(fallback, tmp_path, size=(248, 140))
    assert img2.get_size() == (248, 140)

    cfg_path = tmp_path / "sections.json"
    write_config(cfg_path, tmp_path / "games", developing=True, system=True, width=1280, height=720)
    # Make developing titles look installed in this config.
    raw = json.loads(cfg_path.read_text())
    for g in raw["games"]:
        if g.get("section") == "developing":
            g["cwd"] = str(studio)
    cfg_path.write_text(json.dumps(raw), encoding="utf-8")
    ui = HomeScreen(load_config(cfg_path))
    ids = [t.id for t in ui.tiles]
    assert "vale" not in ids
    assert "rookery" not in ids
    assert DEVELOPING_ID in ids
    assert ids.index("daleks") < ids.index(DEVELOPING_ID)
    assert ids.index(DEVELOPING_ID) < ids.index(POWER_ID)
    folder = next(t for t in ui.tiles if t.id == DEVELOPING_ID)
    assert folder.kind == "folder" and folder.section == "developing" and folder.enabled
    assert folder.image is not None and folder.image.get_size() == (ui.tile_w, ui.tile_h)

    # Configured folder art, then a missing file falling back to the collage.
    art = tmp_path / "developing-tile.png"
    swatch = pygame.Surface((1280, 720))
    swatch.fill((12, 28, 18))
    pygame.image.save(swatch, str(art))
    raw["settings"]["developing_thumbnail"] = str(art)
    cfg_path.write_text(json.dumps(raw), encoding="utf-8")
    ui = HomeScreen(load_config(cfg_path))
    folder = next(t for t in ui.tiles if t.id == DEVELOPING_ID)
    expected = load_image_file(art.resolve(), (ui.tile_w, ui.tile_h))
    assert expected is not None and _surf_bytes(folder.image) == _surf_bytes(expected)

    raw["settings"]["developing_thumbnail"] = str(tmp_path / "no-such-developing-tile.png")
    cfg_path.write_text(json.dumps(raw), encoding="utf-8")
    ui = HomeScreen(load_config(cfg_path))
    folder = next(t for t in ui.tiles if t.id == DEVELOPING_ID)
    cfg = load_config(cfg_path)
    developing_games = [g for g in cfg.games if g.section == "developing"]
    thumbs = [
        img
        for img in (
            load_tile_image(g, cfg.settings.games_dir, size=(ui.tile_w, ui.tile_h))
            for g in developing_games
        )
        if img is not None
    ]
    collage = developing_folder_card(thumbs, size=(ui.tile_w, ui.tile_h))
    assert _surf_bytes(folder.image) == _surf_bytes(collage)
    print("developing tile collage fallback ok")

    assert ui.enter_developing() is True
    assert ui.in_developing_menu()
    ids = [t.id for t in ui.tiles]
    assert ids[0] == "vale"
    assert "rookery" in ids
    assert DEVELOPING_ID not in ids
    assert POWER_ID not in ids
    vt = next(t for t in ui.tiles if t.id == "vale")
    assert vt.kind == "native" and vt.section == "developing" and vt.enabled
    ui.move(1)
    assert ui.current() and ui.current().id == "rookery"
    assert ui.leave_developing() is True
    assert not ui.in_developing_menu()
    assert ui.current() and ui.current().id == DEVELOPING_ID
    assert ui.leave_developing() is False

    # Same navigation through the launcher action handler (A to open, B to leave).
    from launcher.main import _handle_action
    from launcher.sounds import Sounds
    from launcher.updates import UpdateService

    ui = HomeScreen(load_config(cfg_path))
    ui.state.selected = [t.id for t in ui.tiles].index(DEVELOPING_ID)
    sfx = Sounds(enabled=False)
    updates = UpdateService(load_config(cfg_path))
    from launcher.controllers import ControllerHub as _Hub
    _handle_action(ACT_CONFIRM, ui, updates, _Hub(), sfx)
    assert ui.in_developing_menu() and ui.current() and ui.current().id == "vale"
    _handle_action(ACT_RIGHT, ui, updates, _Hub(), sfx)
    assert ui.current() and ui.current().id == "rookery"
    _handle_action(ACT_BACK, ui, updates, _Hub(), sfx)
    assert not ui.in_developing_menu()
    assert ui.current() and ui.current().id == DEVELOPING_ID

    # Missing install: greyed in the sub-menu, no crash on draw
    raw["games"] = [g if g.get("id") != "vale" else {**g, "cwd": str(tmp_path / "missing")} for g in raw["games"]]
    cfg_path.write_text(json.dumps(raw), encoding="utf-8")
    ui = HomeScreen(load_config(cfg_path))
    assert ui.enter_developing()
    vt = next(t for t in ui.tiles if t.id == "vale")
    assert vt.enabled is False
    screen = pygame.display.get_surface()
    from launcher.controllers import ControllerHub
    hub = ControllerHub()
    ui.draw(screen, hub.hints)

    # No developing entries: hide the folder tile
    raw["games"] = [g for g in raw["games"] if g.get("section") != "developing"]
    cfg_path.write_text(json.dumps(raw), encoding="utf-8")
    ui = HomeScreen(load_config(cfg_path))
    assert DEVELOPING_ID not in [t.id for t in ui.tiles]
    assert ui.enter_developing() is False
    print("native and sections ok")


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

        cfg_dev = tmp_path / "games_dev.json"
        write_config(cfg_dev, games_dir, system=False, width=1920, height=1080, developing=True)
        standin = install_dev_tile_standin()
        try:
            # 5 main games then the Developing folder (uses developing_thumbnail)
            shot_folder = run_shot(
                "zen_dev_folder_main.png",
                cfg_dev,
                ["--select", "5", "--fake-pad", "xbox"],
            )
            im = pygame.image.load(str(shot_folder))
            assert im.get_size() == (1920, 1080), im.get_size()
        finally:
            remove_dev_tile_standin(standin)
        assert not (standin is not None and standin.exists())

        shot_sub = run_shot(
            "zen_dev_submenu.png",
            cfg_dev,
            ["--menu", "developing", "--select", "0", "--fake-pad", "xbox"],
        )
        im = pygame.image.load(str(shot_sub))
        assert im.get_size() == (1920, 1080), im.get_size()
        print("1080 developing folder shots ok")

        test_cec_tv(tmp_path)
        test_setup_field()
        test_native_and_sections(tmp_path)

        test_navigation(cfg_many)
        test_update_check_local(games_dir)
    print("selftest OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
