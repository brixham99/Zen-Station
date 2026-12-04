"""Home-screen layout: scrolling tiles, badges, confirms, button hints."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pygame

from .backdrop import build_backdrop
from .config import Config, GameEntry
from .controllers import PadHints, format_hints
from .launch import kodi_available, native_available
from .thumbnails import developing_tile_image, load_tile, load_tile_image, name_card

ASSETS = Path(__file__).resolve().parent / "assets"
OPTICA_LOGO = ASSETS / "optica.png"


# Synthetic tiles appended after games
TV_ID = "__tv__"
POWER_ID = "__power__"
SHUTDOWN_ID = "__shutdown__"
EXIT_ID = "__exit__"
LAUNCHER_UPDATE_ID = "__launcher_update__"
DEVELOPING_ID = "__developing__"

# Fixed baseline for title labels (so selected scale doesn't shift text)
NAME_Y_OFFSET = 18


@dataclass
class Tile:
    id: str
    name: str
    kind: str  # game | native | tv | action | folder
    entry: GameEntry | None = None
    image: pygame.Surface | None = None
    enabled: bool = True
    section: str = "main"
    update_available: bool = False
    just_updated: bool = False
    up_to_date_until: float = 0.0   # a brief "Up to date" after Y found nothing new


@dataclass
class UIState:
    selected: int = 0
    scroll_x: float = 0.0
    menu: str = "main"  # main | developing
    main_selected: int = 0  # home-row index remembered while in the sub-menu
    confirm_power: bool = False
    confirm_shutdown: bool = False
    message: str = ""
    message_until: float = 0.0
    fake_updates: set[str] = field(default_factory=set)  # for screenshots / selftest


class HomeScreen:
    GAP = 32
    TILE_SCALE_SEL = 1.10
    ROW_Y = 268
    SIDE_MARGIN = 64
    LOGO_H = 78          # lockup height at 720p
    LOGO_MARGIN_X = 40
    LOGO_MARGIN_Y = 36

    def __init__(self, config: Config, clock_fn=pygame.time.get_ticks) -> None:
        self.config = config
        self.w = config.settings.width
        self.h = config.settings.height
        self.s = self.h / 720.0 if self.h else 1.0
        self.tile_w = self._s(248)
        self.tile_h = self._s(140)
        self.gap = self._s(self.GAP)
        self.row_y = self._s(self.ROW_Y)
        self.side_margin = self._s(self.SIDE_MARGIN)
        self.name_y_offset = self._s(NAME_Y_OFFSET)
        self.clock_fn = clock_fn
        self.backdrop = build_backdrop(self.w, self.h)
        self.state = UIState()
        self.tv_asleep = False
        self.tiles: list[Tile] = []
        self._font_title = pygame.font.SysFont("dejavusans", self._s(54), bold=True)
        self._font_name = pygame.font.SysFont("dejavusans", self._s(24), bold=True)
        self._font_small = pygame.font.SysFont("dejavusans", self._s(20))
        self._font_badge = pygame.font.SysFont("dejavusans", self._s(16), bold=True)
        self._font_hint = pygame.font.SysFont("dejavusans", self._s(22))
        self._logo = self._load_logo()
        self.main_tiles: list[Tile] = []
        self.dev_tiles: list[Tile] = []
        self.reload_tiles()

    def _s(self, n: float) -> int:
        """Scale a 720p design pixel to the current height."""
        return max(1, int(round(n * self.s)))

    def _load_logo(self) -> pygame.Surface | None:
        if not OPTICA_LOGO.is_file():
            return None
        try:
            img = pygame.image.load(str(OPTICA_LOGO))
            try:
                img = img.convert_alpha()
            except pygame.error:
                pass
        except pygame.error:
            return None
        target_h = self._s(self.LOGO_H)
        if img.get_height() != target_h:
            tw = max(1, int(round(img.get_width() * target_h / img.get_height())))
            # Halve in steps first: a single big smoothscale reduction aliases.
            while img.get_height() >= target_h * 2:
                img = pygame.transform.smoothscale(
                    img, (max(1, img.get_width() // 2), img.get_height() // 2))
            img = pygame.transform.smoothscale(img, (tw, target_h))
        return img

    def reload_tiles(self, update_flags: dict[str, bool] | None = None) -> None:
        update_flags = update_flags or {}
        games_dir = self.config.settings.games_dir
        prev_id = self.current().id if self.tiles else None

        def add_game_tile(g: GameEntry) -> Tile:
            img = load_tile(g, games_dir, size=(self.tile_w, self.tile_h), font_size=self._s(36))
            if g.kind == "native":
                enabled = native_available(g)
                kind = "native"
            else:
                enabled = True
                kind = "game"
            return Tile(
                id=g.id,
                name=g.name,
                kind=kind,
                entry=g,
                image=img,
                enabled=enabled,
                section=g.section or "main",
                update_available=bool(update_flags.get(g.id))
                or g.id in self.state.fake_updates,
            )

        # Main games on the home row; developing titles live in a sub-menu.
        main = [g for g in self.config.games if (g.section or "main") == "main"]
        developing = [g for g in self.config.games if g.section == "developing"]
        other = [
            g
            for g in self.config.games
            if (g.section or "main") not in {"main", "developing"}
        ]
        self.dev_tiles = [add_game_tile(g) for g in developing]

        tiles: list[Tile] = []
        for g in main:
            tiles.append(add_game_tile(g))
        if self.dev_tiles:
            thumbs = [
                img
                for img in (
                    load_tile_image(g, games_dir, size=(self.tile_w, self.tile_h))
                    for g in developing
                )
                if img is not None
            ]
            tiles.append(
                Tile(
                    id=DEVELOPING_ID,
                    name="Developing",
                    kind="folder",
                    image=developing_tile_image(
                        self.config.settings.developing_thumbnail,
                        thumbs,
                        size=(self.tile_w, self.tile_h),
                    ),
                    enabled=True,
                    section="developing",
                    update_available=any(t.update_available for t in self.dev_tiles),
                )
            )
        for g in other:
            tiles.append(add_game_tile(g))
        if self.config.settings.include_system_tiles:
            if self.config.settings.show_tv_tile:
                # TV / Kodi
                has_kodi = kodi_available()
                tv_img = name_card("TV", size=(self.tile_w, self.tile_h), font_size=self._s(36))
                if not has_kodi:
                    tv_img = tv_img.copy()
                    shade = pygame.Surface(tv_img.get_size(), pygame.SRCALPHA)
                    shade.fill((0, 0, 0, 120))
                    tv_img.blit(shade, (0, 0))
                tiles.append(
                    Tile(
                        id=TV_ID,
                        name="TV" if has_kodi else "TV (Kodi not installed)",
                        kind="tv",
                        image=tv_img,
                        enabled=has_kodi,
                    )
                )
            tiles.append(
                Tile(
                    id=POWER_ID,
                    name="Power off",
                    kind="action",
                    image=name_card("Power off", size=(self.tile_w, self.tile_h), font_size=self._s(36)),
                    enabled=True,
                )
            )
            tiles.append(
                Tile(
                    id=SHUTDOWN_ID,
                    name="Shut down Pi",
                    kind="action",
                    image=name_card("Shut down Pi", size=(self.tile_w, self.tile_h), font_size=self._s(36)),
                    enabled=True,
                )
            )
        self.main_tiles = tiles
        if self.state.menu == "developing" and self.dev_tiles:
            self.tiles = self.dev_tiles
        else:
            self.state.menu = "main"
            self.tiles = self.main_tiles
        if prev_id:
            ids = [t.id for t in self.tiles]
            if prev_id in ids:
                self.state.selected = ids.index(prev_id)
        if self.state.selected >= len(self.tiles):
            self.state.selected = max(0, len(self.tiles) - 1)
        self._ensure_visible()

    def set_update_flags(self, flags: dict[str, bool], updated: set[str] | None = None) -> None:
        updated = updated or set()
        for t in (*self.main_tiles, *self.dev_tiles):
            if t.kind in {"game", "native"}:
                t.update_available = bool(flags.get(t.id)) or t.id in self.state.fake_updates
                t.just_updated = (t.id in updated) and not t.update_available
        folder = next((t for t in self.main_tiles if t.id == DEVELOPING_ID), None)
        if folder:
            folder.update_available = any(t.update_available for t in self.dev_tiles)

    def mark_up_to_date(self, tile_id: str, seconds: float = 2.5) -> None:
        until = self.clock_fn() / 1000.0 + seconds
        for t in (*self.main_tiles, *self.dev_tiles):
            if t.id == tile_id:
                t.up_to_date_until = until

    def move(self, delta: int) -> None:
        if self.state.confirm_power or self.state.confirm_shutdown:
            return
        n = len(self.tiles)
        if n == 0:
            return
        self.state.selected = (self.state.selected + delta) % n
        self._ensure_visible()

    def current(self) -> Tile | None:
        if not self.tiles:
            return None
        return self.tiles[self.state.selected]

    def in_developing_menu(self) -> bool:
        return self.state.menu == "developing"

    def enter_developing(self) -> bool:
        """Open the Developing sub-menu. Returns False if it is empty."""
        if not self.dev_tiles:
            return False
        if self.state.menu != "developing":
            self.state.main_selected = self.state.selected
        self.state.menu = "developing"
        self.tiles = self.dev_tiles
        self.state.selected = 0
        self._ensure_visible()
        return True

    def leave_developing(self) -> bool:
        """Return to the home row with the Developing tile selected."""
        if self.state.menu != "developing":
            return False
        self.state.menu = "main"
        self.tiles = self.main_tiles
        idx = next((i for i, t in enumerate(self.main_tiles) if t.id == DEVELOPING_ID), None)
        if idx is not None:
            self.state.selected = idx
        elif self.main_tiles:
            self.state.selected = min(self.state.main_selected, len(self.main_tiles) - 1)
        else:
            self.state.selected = 0
        self._ensure_visible()
        return True

    def flash(self, msg: str, seconds: float = 2.5) -> None:
        self.state.message = msg
        self.state.message_until = self.clock_fn() / 1000.0 + seconds

    def _slot_w(self) -> float:
        return self.tile_w + self.gap

    def _content_width(self) -> float:
        if not self.tiles:
            return 0.0
        return len(self.tiles) * self._slot_w() - self.gap

    def _all_fit(self) -> bool:
        return self._content_width() <= (self.w - 2 * self.side_margin)

    def _ensure_visible(self) -> None:
        """Keep selection on-screen with side margins; centre the row when it fits."""
        if not self.tiles:
            self.state.scroll_x = 0.0
            return
        slot = self._slot_w()
        content = self._content_width()
        # Extra pad so a scaled-up selected tile never kisses the screen edge
        scale_pad = int(self.tile_w * (self.TILE_SCALE_SEL - 1.0) / 2) + self._s(8)
        margin = self.side_margin + scale_pad
        avail = self.w - 2 * margin
        if content <= avail:
            self.state.scroll_x = -(self.w - content) / 2
            return
        selected_centre = self.state.selected * slot + self.tile_w / 2
        ideal = selected_centre - self.w / 2
        max_scroll = content - self.w + margin
        min_scroll = -margin
        self.state.scroll_x = max(min_scroll, min(max_scroll, ideal))

    def _tile_x(self, index: int) -> float:
        return index * self._slot_w() - self.state.scroll_x

    def draw(self, screen: pygame.Surface, hints: PadHints, status_msg: str = "") -> None:
        screen.blit(self.backdrop, (0, 0))

        title = self._font_title.render("Zen Station", True, (245, 235, 210))
        screen.blit(title, ((self.w - title.get_width()) // 2, self._s(42)))
        sub_y = self._s(104)
        for line in ("Anderson Family - Gaming Creations", "\u00a9 2026 - Made in England"):
            sub = self._font_small.render(line, True, (180, 170, 150))
            screen.blit(sub, ((self.w - sub.get_width()) // 2, sub_y))
            sub_y += sub.get_height() + self._s(2)

        if self._logo:
            lx = self._s(self.LOGO_MARGIN_X)
            ly = self._s(self.LOGO_MARGIN_Y)
            # Keep clear of the centred title; skip rather than overlap.
            title_left = (self.w - title.get_width()) // 2
            if lx + self._logo.get_width() + self._s(24) <= title_left:
                screen.blit(self._logo, (lx, ly))

        base_y = self.row_y
        # Fixed name baseline so selected scale doesn't push labels down
        # Shared baseline below the *scaled* selected height so every label shares one line
        name_y = base_y + int(self.tile_h * self.TILE_SCALE_SEL) + self.name_y_offset

        for i, tile in enumerate(self.tiles):
            selected = i == self.state.selected
            scale = self.TILE_SCALE_SEL if selected else 1.0
            tw, th = int(self.tile_w * scale), int(self.tile_h * scale)
            # Centre larger selected tile on its slot
            slot_x = self._tile_x(i)
            rect = pygame.Rect(
                int(slot_x - (tw - self.tile_w) / 2),
                base_y + (self.tile_h - th) // 2,
                tw,
                th,
            )

            # Skip if fully off-screen (with a little margin)
            if rect.right < -self._s(40) or rect.left > self.w + self._s(40):
                continue

            img = tile.image or name_card(tile.name)
            if img.get_size() != (tw, th):
                img = pygame.transform.smoothscale(img, (tw, th))

            # Fade tiles that sit partially off the edge (carousel feel)
            fade = 255
            edge = self.side_margin + self._s(24)
            if rect.centerx < edge:
                fade = int(255 * max(0.20, rect.centerx / edge))
            elif rect.centerx > self.w - edge:
                fade = int(255 * max(0.20, (self.w - rect.centerx) / edge))
            if not selected and fade < 255:
                img = img.copy()
                img.set_alpha(fade)

            shadow = pygame.Surface((tw + self._s(8), th + self._s(8)), pygame.SRCALPHA)
            shadow.fill((0, 0, 0, 70 if selected else 50))
            screen.blit(shadow, (rect.x + self._s(5), rect.y + self._s(7)))

            screen.blit(img, rect.topleft)
            border_col = (255, 210, 110) if selected else (90, 85, 75)
            width = self._s(4) if selected else self._s(2)
            pygame.draw.rect(screen, border_col, rect, width, border_radius=self._s(12))

            if not tile.enabled:
                dim = pygame.Surface((tw, th), pygame.SRCALPHA)
                dim.fill((0, 0, 0, 110))
                screen.blit(dim, rect.topleft)

            if tile.update_available:
                badge = self._font_badge.render("Update available", True, (20, 20, 20))
                bw, bh = badge.get_width() + self._s(16), badge.get_height() + self._s(8)
                br = pygame.Rect(rect.right - bw - self._s(8), rect.top + self._s(8), bw, bh)
                pygame.draw.rect(screen, (255, 200, 70), br, border_radius=self._s(8))
                screen.blit(badge, (br.x + self._s(8), br.y + self._s(4)))
            elif getattr(tile, "up_to_date_until", 0.0) > self.clock_fn() / 1000.0:
                badge = self._font_badge.render("Up to date", True, (255, 255, 255))
                bw, bh = badge.get_width() + self._s(16), badge.get_height() + self._s(8)
                br = pygame.Rect(rect.right - bw - self._s(8), rect.top + self._s(8), bw, bh)
                pygame.draw.rect(screen, (70, 110, 160), br, border_radius=self._s(8))
                screen.blit(badge, (br.x + self._s(8), br.y + self._s(4)))
            elif getattr(tile, "just_updated", False):
                badge = self._font_badge.render("Updated", True, (255, 255, 255))
                bw, bh = badge.get_width() + self._s(16), badge.get_height() + self._s(8)
                br = pygame.Rect(rect.right - bw - self._s(8), rect.top + self._s(8), bw, bh)
                pygame.draw.rect(screen, (46, 160, 67), br, border_radius=self._s(8))
                screen.blit(badge, (br.x + self._s(8), br.y + self._s(4)))

            if tile.section == "developing":
                self._draw_dev_badge(screen, rect, fade if not selected else 255)

            name_col = (250, 240, 220) if selected else (170, 160, 145)
            name = self._font_name.render(tile.name, True, name_col)
            if fade < 255 and not selected:
                name.set_alpha(fade)
            screen.blit(name, (rect.centerx - name.get_width() // 2, name_y))

        self._draw_section_labels(screen, base_y)

        # Dots only when the row needs scrolling
        if not self._all_fit() and len(self.tiles) > 1:
            self._draw_scroll_hint(screen, name_y + self._s(36))

        msg = status_msg
        now = self.clock_fn() / 1000.0
        if self.state.message and now < self.state.message_until:
            msg = self.state.message
        elif self.state.message and now >= self.state.message_until:
            self.state.message = ""
        if msg:
            banner = self._font_hint.render(msg, True, (240, 230, 200))
            bg = pygame.Surface((banner.get_width() + self._s(28), banner.get_height() + self._s(14)), pygame.SRCALPHA)
            bg.fill((20, 16, 12, 180))
            bx = (self.w - bg.get_width()) // 2
            by = self.h - self._s(110)
            screen.blit(bg, (bx, by))
            screen.blit(banner, (bx + self._s(14), by + self._s(7)))

        hint = format_hints(hints)
        hint_s = self._font_hint.render(hint, True, (160, 150, 135))
        screen.blit(hint_s, ((self.w - hint_s.get_width()) // 2, self.h - self._s(48)))

        if self.state.confirm_power or self.state.confirm_shutdown:
            self._draw_confirm(screen, hints)

    def _draw_dev_badge(self, screen: pygame.Surface, rect: pygame.Rect, fade: int) -> None:
        """Small 'DEV' chip on Developing tiles, top-left, away from update badges."""
        label = self._font_badge.render("DEV", True, (36, 28, 22))
        pad_x, pad_y = self._s(8), self._s(3)
        bw, bh = label.get_width() + pad_x * 2, label.get_height() + pad_y * 2
        br = pygame.Rect(rect.left + self._s(8), rect.top + self._s(8), bw, bh)
        chip = pygame.Surface((bw, bh), pygame.SRCALPHA)
        pygame.draw.rect(chip, (255, 210, 110, fade), chip.get_rect(), border_radius=self._s(6))
        label.set_alpha(fade)
        chip.blit(label, (pad_x, pad_y))
        screen.blit(chip, br.topleft)

    def _draw_section_labels(self, screen: pygame.Surface, base_y: int) -> None:
        """A 'Developing' page heading when that sub-menu is open."""
        if self.state.menu != "developing":
            return
        grow = int(self.tile_h * (self.TILE_SCALE_SEL - 1.0) / 2) + self._s(8)
        text = self._font_name.render("Developing", True, (210, 180, 120))
        y = base_y - grow - text.get_height() - self._s(10)
        if y < self._s(150):
            y = base_y - grow - text.get_height() - self._s(4)
        x = (self.w - text.get_width()) // 2
        screen.blit(text, (x, y))
        gap = self._s(16)
        ly = y + text.get_height() // 2
        left_r = x - gap
        if left_r - self.side_margin >= self._s(16):
            pygame.draw.line(
                screen, (210, 180, 120), (self.side_margin, ly), (left_r, ly), self._s(1)
            )
        right_l = x + text.get_width() + gap
        right_r = self.w - self.side_margin
        if right_r - right_l >= self._s(16):
            pygame.draw.line(
                screen, (210, 180, 120), (right_l, ly), (right_r, ly), self._s(1)
            )

    def _draw_scroll_hint(self, screen: pygame.Surface, dot_y: int) -> None:
        n = len(self.tiles)
        step = self._s(14)
        total_w = n * step
        x0 = (self.w - total_w) // 2
        for i in range(n):
            col = (255, 210, 110) if i == self.state.selected else (80, 75, 65)
            pygame.draw.circle(screen, col, (x0 + i * step + self._s(5), dot_y), self._s(4))

    def _draw_confirm(self, screen: pygame.Surface, hints: PadHints) -> None:
        overlay = pygame.Surface((self.w, self.h), pygame.SRCALPHA)
        overlay.fill((0, 0, 0, 160))
        screen.blit(overlay, (0, 0))
        box_w, box_h = self._s(600), self._s(260)
        box = pygame.Rect((self.w - box_w) // 2, (self.h - box_h) // 2, box_w, box_h)
        pygame.draw.rect(screen, (36, 28, 22), box, border_radius=self._s(16))
        pygame.draw.rect(screen, (255, 210, 110), box, self._s(3), border_radius=self._s(16))
        if self.state.confirm_shutdown:
            title = "Shut down the Pi?"
            subtitle = "The telly will be turned off too."
            action = f"{hints.confirm}: yes, shut down     {hints.back}: cancel"
        else:
            title = "Turn the TV off?"
            subtitle = "The Pi will stay on, ready to wake the set."
            action = f"{hints.confirm}: yes, TV off     {hints.back}: cancel"
        q = self._font_name.render(title, True, (245, 235, 210))
        screen.blit(q, (box.centerx - q.get_width() // 2, box.y + self._s(36)))
        sub = self._font_small.render(subtitle, True, (200, 190, 170))
        screen.blit(sub, (box.centerx - sub.get_width() // 2, box.y + self._s(92)))
        a = self._font_hint.render(action, True, (200, 190, 170))
        screen.blit(a, (box.centerx - a.get_width() // 2, box.y + self._s(160)))
