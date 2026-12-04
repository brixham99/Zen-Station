"""Load games.json and resolve paths."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pygame

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "games.json"

DISPLAY_FALLBACK = (1280, 720)
DISPLAY_CAP = (1920, 1080)


@dataclass
class GameEntry:
    id: str
    name: str
    repo: str
    branch: str = "main"
    entry: str = "game.py"
    folder: str = ""
    thumbnail: str | None = None
    kind: str = "game"  # game | native | action | tv
    # Optional one-off preparation after a clone or update, run with the games'
    # Python in the game folder (e.g. Hide and Seek pre-builds its room images).
    setup: list[str] = field(default_factory=list)
    # Home-screen group. "developing" titles appear inside the Developing sub-menu.
    section: str = "main"
    # kind=native: argv to exec (list or a string in JSON; ~ is expanded).
    command: list[str] = field(default_factory=list)
    # kind=native: working directory (~ expanded). None = inherit.
    cwd: Path | None = None

    def path_under(self, games_dir: Path) -> Path:
        if self.cwd is not None:
            return self.cwd
        folder = self.folder or self.id
        return games_dir / folder


@dataclass
class Settings:
    games_dir: Path
    update_interval_sec: int = 180
    # 0 means auto-detect the desktop size (capped at 1920×1080).
    width: int = 0
    height: int = 0
    launcher_repo: str = ""
    launcher_branch: str = "main"
    include_system_tiles: bool = True
    show_tv_tile: bool = False
    # Original games.json values, 0 = auto. Kept so display can be re-resolved
    # after a game returns, without treating the last resolved size as explicit.
    configured_width: int = 0
    configured_height: int = 0
    # Set by apply_display_size: SCALED only when we cap below the desktop size.
    use_scaled: bool = False
    # When True, Power off stands the TV down over HDMI-CEC and the Pi stays on.
    # A connecting Xbox pad (or a button press after standby) wakes the set.
    cec_tv_control: bool = True
    # Optional artwork for the Developing folder tile (~ expanded).
    # Missing or unset: a collage of the developing games' thumbnails is used.
    developing_thumbnail: Path | None = None


@dataclass
class Config:
    settings: Settings
    games: list[GameEntry] = field(default_factory=list)
    path: Path = DEFAULT_CONFIG


def _expand(p: str) -> Path:
    return Path(os.path.expanduser(p)).resolve()


def _setup_list(v: Any) -> list[str]:
    if not v:
        return []
    if isinstance(v, str):
        return v.split()
    return [str(x) for x in v]


def parse_command(value: Any) -> list[str]:
    """Parse a native command: list or string, with ~ expanded on each part."""
    if not value:
        return []
    if isinstance(value, str):
        import shlex

        parts = shlex.split(value)
    else:
        parts = [str(x) for x in value]
    return [os.path.expanduser(p) for p in parts]


def parse_section(value: Any) -> str:
    text = str(value or "main").strip().lower()
    return text or "main"


def parse_cwd(value: Any) -> Path | None:
    if value is None or value == "":
        return None
    return _expand(str(value))


def parse_bool(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def parse_dimension(value: Any) -> int:
    """Return 0 for auto, otherwise a positive pixel size."""
    if value is None:
        return 0
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"", "auto", "0"}:
            return 0
        return int(text)
    return int(value)


def detect_desktop_size() -> tuple[int, int] | None:
    """Best-effort native desktop size, before set_mode is called."""
    try:
        sizes = pygame.display.get_desktop_sizes()
        if sizes:
            w, h = int(sizes[0][0]), int(sizes[0][1])
            if w > 0 and h > 0:
                return w, h
    except (pygame.error, AttributeError, TypeError, IndexError, ValueError):
        pass
    try:
        info = pygame.display.Info()
        w, h = int(info.current_w), int(info.current_h)
        if w > 0 and h > 0:
            return w, h
    except (pygame.error, AttributeError, TypeError, ValueError):
        pass
    return None


def resolve_display_size(
    width: int,
    height: int,
    *,
    allow_scaled: bool = True,
) -> tuple[int, int, bool]:
    """Honour explicit pixel sizes. If either side is 0 (auto), detect the
    desktop, cap at 1920×1080, and request SCALED only when the desktop is
    larger than that cap (4K is then an exact 2× integer scale). Fall back
    to 1280×720 if detection fails."""
    if width > 0 and height > 0:
        return int(width), int(height), False
    desk = detect_desktop_size()
    if desk is None:
        return DISPLAY_FALLBACK[0], DISPLAY_FALLBACK[1], False
    dw, dh = desk
    if dw > DISPLAY_CAP[0] or dh > DISPLAY_CAP[1]:
        return DISPLAY_CAP[0], DISPLAY_CAP[1], bool(allow_scaled)
    return dw, dh, False


def apply_display_size(settings: Settings, *, allow_scaled: bool = True) -> None:
    """Write the resolved render size onto settings.width/height."""
    w, h, use_scaled = resolve_display_size(
        settings.configured_width,
        settings.configured_height,
        allow_scaled=allow_scaled,
    )
    settings.width = w
    settings.height = h
    settings.use_scaled = use_scaled


def load_config(path: Path | None = None) -> Config:
    cfg_path = Path(path) if path else DEFAULT_CONFIG
    with open(cfg_path, encoding="utf-8") as f:
        raw: dict[str, Any] = json.load(f)
    s = raw.get("settings", {})
    width = parse_dimension(s.get("width", "auto"))
    height = parse_dimension(s.get("height", "auto"))
    settings = Settings(
        games_dir=_expand(s.get("games_dir", "~/games")),
        update_interval_sec=int(s.get("update_interval_sec", 180)),
        width=width,
        height=height,
        launcher_repo=str(s.get("launcher_repo", "")),
        launcher_branch=str(s.get("launcher_branch", "main")),
        include_system_tiles=bool(s.get("include_system_tiles", True)),
        show_tv_tile=bool(s.get("show_tv_tile", False)),
        configured_width=width,
        configured_height=height,
        cec_tv_control=parse_bool(s.get("cec_tv_control"), True),
        developing_thumbnail=parse_cwd(s.get("developing_thumbnail")),
    )
    games: list[GameEntry] = []
    for g in raw.get("games", []):
        games.append(
            GameEntry(
                id=g["id"],
                name=g["name"],
                repo=g.get("repo", ""),
                branch=g.get("branch", "main"),
                entry=g.get("entry", "game.py"),
                folder=g.get("folder", g["id"]),
                thumbnail=g.get("thumbnail"),
                kind=g.get("kind", "game"),
                setup=_setup_list(g.get("setup")),
                section=parse_section(g.get("section")),
                command=parse_command(g.get("command")),
                cwd=parse_cwd(g.get("cwd")),
            )
        )
    return Config(settings=settings, games=games, path=cfg_path)


def bundled_thumbnail(rel: str | None) -> Path | None:
    if not rel:
        return None
    expanded = Path(os.path.expanduser(rel))
    if expanded.is_file():
        return expanded
    p = ROOT / rel
    return p if p.is_file() else None
