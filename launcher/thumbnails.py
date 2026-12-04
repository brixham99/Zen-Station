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


def _tile_candidates(game: GameEntry, games_dir: Path) -> list[Path]:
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
    return candidates


def load_tile_image(
    game: GameEntry,
    games_dir: Path,
    size: tuple[int, int] | None = None,
) -> pygame.Surface | None:
    """Fitted artwork if a thumbnail file exists, otherwise None."""
    tw, th = size or (TILE_W, TILE_H)
    seen: set[Path] = set()
    for path in _tile_candidates(game, games_dir):
        try:
            resolved = path if path.is_absolute() else path
        except OSError:
            continue
        if resolved in seen or not path.is_file():
            continue
        seen.add(resolved)
        try:
            img = pygame.image.load(str(path)).convert()
            return _fit(img, (tw, th))
        except pygame.error:
            continue
    return None


def load_tile(
    game: GameEntry,
    games_dir: Path,
    size: tuple[int, int] | None = None,
    *,
    font_size: int | None = None,
) -> pygame.Surface:
    tw, th = size or (TILE_W, TILE_H)
    img = load_tile_image(game, games_dir, size=(tw, th))
    if img is not None:
        return img
    return name_card(game.name, size=(tw, th), font_size=font_size)


def load_image_file(
    path: Path | None,
    size: tuple[int, int] | None = None,
) -> pygame.Surface | None:
    """Load a still image, fitted with stepped-halving downscale, or None."""
    if path is None:
        return None
    try:
        if not path.is_file():
            return None
    except OSError:
        return None
    tw, th = size or (TILE_W, TILE_H)
    try:
        img = pygame.image.load(str(path)).convert()
        return _fit(img, (tw, th))
    except pygame.error:
        return None


def developing_tile_image(
    configured: Path | None,
    sources: list[pygame.Surface],
    size: tuple[int, int] | None = None,
) -> pygame.Surface:
    """Folder-tile art: the configured file if present, otherwise the collage."""
    img = load_image_file(configured, size)
    if img is not None:
        return img
    return developing_folder_card(sources, size=size)


def developing_folder_card(
    sources: list[pygame.Surface],
    size: tuple[int, int] | None = None,
) -> pygame.Surface:
    """A stacked collage of developing-game thumbs, for the folder tile.

    Composed at the 720p tile size and scaled up, so a 1080p home screen
    does not build large intermediate surfaces (that path can trip a
    dummy-driver crash after a later pygame.quit()).

    If no artwork is provided, falls back to the bundled Vale crop, then a
    'Developing' name card.
    """
    tw, th = size or (TILE_W, TILE_H)
    pics = list(sources)
    if not pics:
        bundled = ROOT / "assets" / "thumbnails" / "vale.png"
        if bundled.is_file():
            try:
                pics = [_fit(pygame.image.load(str(bundled)).convert(), (TILE_W, TILE_H))]
            except pygame.error:
                pics = []
    if not pics:
        card = name_card("Developing", size=(TILE_W, TILE_H))
        return card if (tw, th) == (TILE_W, TILE_H) else smoothscale_stepped(card, (tw, th))

    # Fit source thumbs to the design size before composing.
    pics = [_fit(src, (TILE_W, TILE_H)) if src.get_size() != (TILE_W, TILE_H) else src for src in pics[:3]]
    card = _compose_folder_card(pics)
    if (tw, th) != (TILE_W, TILE_H):
        card = smoothscale_stepped(card, (tw, th))
    return card


def _compose_folder_card(pics: list[pygame.Surface]) -> pygame.Surface:
    """Stack up to three thumbs on a 248x140 card (720p design size)."""
    w, h = TILE_W, TILE_H
    sfc = pygame.Surface((w, h), pygame.SRCALPHA)
    for y in range(h):
        tfrac = y / max(1, h - 1)
        col = (
            int(28 + 20 * tfrac),
            int(34 + 18 * tfrac),
            int(58 + 10 * (1 - tfrac)),
            255,
        )
        pygame.draw.line(sfc, col, (0, y), (w, y))

    n = len(pics)
    pw, ph = max(1, int(w * 0.72)), max(1, int(h * 0.78))

    def _card(src: pygame.Surface | None, *, blank: bool = False) -> pygame.Surface:
        if blank or src is None:
            out = pygame.Surface((pw, ph), pygame.SRCALPHA)
            out.fill((48, 42, 70, 255))
        else:
            out = smoothscale_stepped(src, (pw, ph))
        pygame.draw.rect(out, (220, 200, 140), out.get_rect(), 2)
        return out

    def _blit_card(card: pygame.Surface, x: int, y: int) -> None:
        shade = pygame.Surface((pw, ph), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 80))
        sfc.blit(shade, (x + 3, y + 4))
        sfc.blit(card, (x, y))

    back_x = (w - pw) // 2 + (14 if n == 1 else 12)
    back_y = (h - ph) // 2 - 8
    _blit_card(_card(None, blank=True), back_x, back_y)

    if n == 1:
        offsets = [(-8, 6)]
    elif n == 2:
        offsets = [(-18, 8), (14, 2)]
    else:
        offsets = [(-22, 10), (0, -2), (20, 6)]

    origin_x, origin_y = (w - pw) // 2, (h - ph) // 2 + 4
    for i, src in enumerate(pics):
        dx, dy = offsets[i]
        _blit_card(_card(src), origin_x + dx, origin_y + dy)

    pygame.draw.rect(sfc, (220, 200, 140, 80), sfc.get_rect(), 2, border_radius=10)
    return sfc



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
