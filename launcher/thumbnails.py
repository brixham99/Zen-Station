"""Load or generate game tile images."""
from __future__ import annotations

import os
from pathlib import Path

import pygame

from .config import ROOT, GameEntry, bundled_thumbnail


TILE_W, TILE_H = 248, 140  # 16:9-ish cards, at the 720p design size


def smoothscale_stepped(img: pygame.Surface, size: tuple[int, int]) -> pygame.Surface:
    """smoothscale, halving first while the source is at least 2× the target.

    A single large reduction aliases; stepping matches the Optica logo path.
    """
    tw, th = max(1, int(size[0])), max(1, int(size[1]))
    while img.get_width() >= tw * 2 and img.get_height() >= th * 2:
        img = pygame.transform.smoothscale(
            img, (max(1, img.get_width() // 2), max(1, img.get_height() // 2))
        )
    if img.get_size() != (tw, th):
        img = pygame.transform.smoothscale(img, (tw, th))
    return img


def name_card(
    name: str,
    size: tuple[int, int] | None = None,
    *,
    font_size: int | None = None,
) -> pygame.Surface:
    w, h = size or (TILE_W, TILE_H)
    # Scale decorations from the 720p tile size
    s = h / TILE_H if TILE_H else 1.0

    def sp(n: float) -> int:
        return max(1, int(round(n * s)))

    sfc = pygame.Surface((w, h), pygame.SRCALPHA)
    # gradient card
    for y in range(h):
        t = y / max(1, h - 1)
        col = (
            int(28 + 20 * t),
            int(34 + 18 * t),
            int(58 + 10 * (1 - t)),
            255,
        )
        pygame.draw.line(sfc, col, (0, y), (w, y))
    pygame.draw.rect(sfc, (220, 200, 140, 80), sfc.get_rect(), sp(2), border_radius=sp(10))
    font = _font(font_size if font_size is not None else sp(36))
    # wrap name
    words = name.split()
    lines: list[str] = []
    cur = ""
    pad = sp(24)
    for word in words:
        trial = f"{cur} {word}".strip()
        if font.size(trial)[0] <= w - pad:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    total_h = sum(font.size(ln)[1] for ln in lines)
    y = (h - total_h) // 2
    for ln in lines:
        img = font.render(ln, True, (240, 230, 210))
        sfc.blit(img, ((w - img.get_width()) // 2, y))
        y += img.get_height()
    return sfc


def load_tile(
    game: GameEntry,
    games_dir: Path,
    size: tuple[int, int] | None = None,
    *,
    font_size: int | None = None,
) -> pygame.Surface:
    tw, th = size or (TILE_W, TILE_H)
    candidates: list[Path] = []
    if game.thumbnail:
        # Honour absolute paths and ~; also the older repo-relative locations.
        expanded = Path(os.path.expanduser(game.thumbnail))
        if expanded.is_absolute():
            candidates.append(expanded)
        bundled = bundled_thumbnail(game.thumbnail)
        if bundled and bundled not in candidates:
            candidates.append(bundled)
        if not expanded.is_absolute():
            candidates.append(ROOT / game.thumbnail)
            folder = game.folder or game.id
            candidates.append(games_dir / folder / game.thumbnail)
    # Bundled fallback by id, then common title-art locations inside the game repo
    for ext in (".png", ".jpg", ".jpeg"):
        candidates.append(ROOT / "assets" / "thumbnails" / f"{game.id}{ext}")
    gp = game.path_under(games_dir)
    candidates.extend(
        [
            gp / "assets" / "art" / "title.jpg",
            gp / "assets" / "art" / "title.png",
            gp / "assets" / "art" / "title_backdrop.jpg",
            gp / "assets" / "title.png",
        ]
    )
    for path in candidates:
        if path.is_file():
            try:
                img = pygame.image.load(str(path)).convert()
                return _fit(img, (tw, th))
            except pygame.error:
                continue
    return name_card(game.name, size=(tw, th), font_size=font_size)


def _fit(img: pygame.Surface, size: tuple[int, int]) -> pygame.Surface:
    tw, th = size
    iw, ih = img.get_size()
    scale = max(tw / iw, th / ih)
    nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
    scaled = smoothscale_stepped(img, (nw, nh))
    out = pygame.Surface((tw, th))
    out.blit(scaled, ((tw - nw) // 2, (th - nh) // 2))
    return out


_font_cache: dict[int, pygame.font.Font] = {}


def clear_font_cache() -> None:
    _font_cache.clear()


def _font(size: int) -> pygame.font.Font:
    if not pygame.font.get_init():
        pygame.font.init()
        _font_cache.clear()
    size = max(1, int(size))
    font = _font_cache.get(size)
    if font is not None:
        try:
            font.size("A")
            return font
        except pygame.error:
            _font_cache.clear()
    font = pygame.font.SysFont("dejavusans", size, bold=True)
    _font_cache[size] = font
    return font
