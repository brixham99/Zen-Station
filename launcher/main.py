"""Zen Station launcher entry point."""
from __future__ import annotations

import argparse
import os
import sys
import threading
from pathlib import Path

# Headless / selftest may set dummy drivers before import
import pygame

from . import __version__
from .config import ROOT, apply_display_size, load_config
from .controllers import (
    ACT_BACK,
    ACT_CONFIRM,
    ACT_LEFT,
    ACT_RIGHT,
    ACT_UPDATE,
    ControllerHub,
)
from .launch import launch_game, launch_kodi, launch_native, power_off, tv_standby, tv_wake
from .ui import DEVELOPING_ID, EXIT_ID, POWER_ID, SHUTDOWN_ID, TV_ID, HomeScreen

QUIT_HOLD_S = 1.5  # seconds Q must be held on the launcher to exit
RESTART_HOLD_S = 1.0  # seconds X + B must be held together to update and restart
RESTART_EXIT_CODE = 75  # start.sh pulls the latest Zen Station and starts it again
PAD_B, PAD_X = 1, 2
from .thumbnails import clear_font_cache
from .updates import UpdateService
from .sounds import Sounds


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Zen Station home screen")
    p.add_argument("--windowed", action="store_true", help="Run in a window (for testing)")
    p.add_argument("--fullscreen", action="store_true", help="Force full screen")
    p.add_argument("--config", type=Path, default=None, help="Path to games.json")
    p.add_argument("--games-dir", type=Path, default=None, help="Override games directory")
    p.add_argument("--once", action="store_true", help="Draw one frame and exit (selftest)")
    p.add_argument("--screenshot", type=Path, default=None, help="Save a PNG and exit")
    p.add_argument("--select", type=int, default=None, help="Select tile index before shot")
    p.add_argument("--menu", choices=("main", "developing"), default="main",
                   help="Which menu to show (for screenshots / selftest)")
    p.add_argument("--fake-update", action="append", default=[], help="Mark game id as having an update")
    p.add_argument("--confirm-power", action="store_true", help="Show power-off confirm (for shots)")
    p.add_argument("--no-updates", action="store_true", help="Skip background git checks")
    p.add_argument("--fake-pad", choices=("xbox", "playstation", "keyboard"), default=None,
                   help="Force on-screen button hints as if this pad were connected")
    p.add_argument("--version", action="version", version=f"Zen Station {__version__}")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = load_config(args.config)
    if args.games_dir:
        config.settings.games_dir = Path(args.games_dir).expanduser().resolve()

    pygame.init()
    pygame.font.init()
    clear_font_cache()
    pygame.display.set_caption("Zen Station")
    screen = _open_screen(config, args)
    clock = pygame.time.Clock()

    hub = ControllerHub()
    if args.fake_pad:
        hub.force_family(args.fake_pad)
    quiet = bool(args.screenshot or args.once)
    sfx = Sounds(enabled=not quiet)
    if not quiet:
        sfx.play("startup")
    ui = HomeScreen(config)
    for gid in args.fake_update:
        ui.state.fake_updates.add(gid)
    ui.reload_tiles()

    updates = UpdateService(config)
    if not args.no_updates and not args.screenshot and not args.once:
        # Clone any missing games in a background thread, then start checks
        def boot() -> None:
            updates.ensure_all_cloned()
            updates.start()

        threading.Thread(target=boot, name="gb-boot", daemon=True).start()

    if args.menu == "developing":
        ui.enter_developing()
    if args.select is not None:
        ui.state.selected = max(0, min(args.select, len(ui.tiles) - 1))
        ui._ensure_visible()
    if args.confirm_power:
        ui.state.confirm_power = True

    if config.settings.cec_tv_control and not _headless(args):
        # Optional: wake and switch the telly to the Pi when the launcher starts.
        _wake_tv_async(config)

    running = True
    pending_action = None  # set when leaving to launch something
    q_held = 0.0           # hold Q on the keyboard to exit
    xb_held = 0.0          # hold X + B on a pad to update and restart
    exit_code = 0

    while running:
        dt = clock.tick(60) / 1000.0
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
                continue
            if ui.tv_asleep and _is_wake_event(event) and config.settings.cec_tv_control:
                ui.tv_asleep = False
                _wake_tv_async(config, force=True)
            for act in hub.handle_event(event):
                pending_action = _handle_action(act, ui, updates, hub, sfx) or pending_action

        for act in hub.poll_sticks(dt):
            pending_action = _handle_action(act, ui, updates, hub, sfx) or pending_action

        # Keyboard only: hold Q for a moment to exit.
        if pygame.key.get_pressed()[pygame.K_q]:
            q_held += dt
            if q_held >= QUIT_HOLD_S:
                running = False
            else:
                ui.flash("Keep holding Q to exit", 0.3)
        else:
            q_held = 0.0

        # Pad: hold X and B together to pull the latest Zen Station and restart.
        if hub.buttons_held(PAD_X, PAD_B) and not (ui.state.confirm_power or ui.state.confirm_shutdown):
            xb_held += dt
            if xb_held >= RESTART_HOLD_S:
                sfx.play("update_start")
                _show_loading(screen, ui, "Updating Zen Station and restarting…")
                pygame.time.wait(600)
                exit_code = RESTART_EXIT_CODE
                running = False
        else:
            xb_held = 0.0

        sfx.pump()

        # Refresh update badges
        ui.set_update_flags(updates.status.available, updates.status.updated)

        status = updates.status.message
        if updates.status.offline and not status:
            status = "Offline"
        ui.draw(screen, hub.hints, status_msg=status)
        pygame.display.flip()

        if args.screenshot:
            args.screenshot.parent.mkdir(parents=True, exist_ok=True)
            pygame.image.save(screen, str(args.screenshot))
            running = False
        elif args.once:
            running = False

        if pending_action:
            action = pending_action
            pending_action = None
            if action == "quit":
                running = False
            elif action == "tv-standby":
                pygame.time.wait(200)
                if not config.settings.cec_tv_control:
                    ui.flash("HDMI-CEC is turned off in settings")
                else:
                    ok = tv_standby(config.path)
                    ui.tv_asleep = True
                    if ok:
                        ui.flash("TV off — press a button to wake")
                    else:
                        ui.flash("Could not reach the TV (CEC)")
            elif action == "power":
                pygame.time.wait(500)  # let the click finish
                pygame.quit()
                power_off(config.path)
                return 0
            elif action == "tv":
                _show_loading(screen, ui, "Starting TV…")
                _hand_over_sound(sfx)
                try:
                    launch_kodi(while_waiting=_keep_alive)
                except FileNotFoundError:
                    ui.flash("Kodi is not installed")
                _after_child()
                sfx.open()
                hub.refresh()
            elif isinstance(action, tuple) and action[0] in {"game", "native"}:
                game = action[1]
                _show_loading(screen, ui, f"Starting {game.name}…")
                _hand_over_sound(sfx)
                try:
                    if game.kind == "native":
                        # Cage keeps DRM master on tty1; play.sh's VT switch
                        # releases it. The launcher just runs the command and blocks.
                        launch_native(game, while_waiting=_keep_alive)
                    else:
                        launch_game(game, config.settings.games_dir, while_waiting=_keep_alive)
                    updates.mark_played(game.id)
                except FileNotFoundError:
                    ui.flash(f"{game.name} is not installed yet")
                except Exception as e:  # noqa: BLE001
                    ui.flash(f"Could not start {game.name}")
                    print(e, file=sys.stderr)
                _after_child()
                sfx.open()
                hub.refresh()

    pygame.quit()
    updates.stop()
    return exit_code


def _handle_action(act: str, ui: HomeScreen, updates: UpdateService, hub: ControllerHub, sfx: Sounds):
    if ui.state.confirm_power:
        if act == ACT_CONFIRM:
            sfx.play("select")
            ui.state.confirm_power = False
            return "tv-standby"
        if act == ACT_BACK:
            sfx.play("back")
            ui.state.confirm_power = False
        return None
    if ui.state.confirm_shutdown:
        if act == ACT_CONFIRM:
            sfx.play("select")
            return "power"
        if act == ACT_BACK:
            sfx.play("back")
            ui.state.confirm_shutdown = False
        return None

    if act == ACT_LEFT:
        ui.move(-1)
        sfx.play("move")
    elif act == ACT_RIGHT:
        ui.move(1)
        sfx.play("move")
    elif act == ACT_BACK:
        if ui.leave_developing():
            sfx.play("back")
        # ignore on the home row
    elif act == ACT_UPDATE:
        tile = ui.current()
        if not tile:
            return None
        if tile.kind in {"game", "native"} and tile.entry:
            if tile.kind == "native" and not tile.entry.repo:
                sfx.play("error")
                ui.flash(f"Nothing to update for {tile.name}")
                return None
            if updates.status.offline:
                sfx.play("error")
                ui.flash("Offline")
                return None
            sfx.play("update_start")

            def do_pull() -> None:
                msg = updates.pull_game(tile.entry)
                if msg == "ok":
                    sfx.queue("updated")
                    ui.flash(f"{tile.name} updated")
                elif msg == "current":
                    sfx.queue("up_to_date")
                    ui.mark_up_to_date(tile.id)
                    ui.flash(f"{tile.name} is up to date")
                elif msg == "offline":
                    sfx.queue("error")
                    ui.flash("Offline")
                else:
                    sfx.queue("error")
                    ui.flash(msg)

            threading.Thread(target=do_pull, daemon=True).start()
        elif tile.id == TV_ID:
            sfx.play("error")
            ui.flash("Nothing to update for TV")
        elif tile.kind == "folder":
            sfx.play("error")
            ui.flash("Open Developing to update a game")
        else:
            # Try launcher self-update when on an action tile with Y
            sfx.play("update_start")

            def do_self() -> None:
                msg = updates.pull_launcher()
                if msg == "ok":
                    sfx.queue("updated")
                    ui.flash("Zen Station updated — restart to apply")
                elif msg == "current":
                    sfx.queue("up_to_date")
                    ui.flash("Zen Station is up to date")
                elif msg == "offline":
                    sfx.queue("error")
                    ui.flash("Offline")
                else:
                    sfx.queue("error")
                    ui.flash(msg)

            threading.Thread(target=do_self, daemon=True).start()
    elif act == ACT_CONFIRM:
        tile = ui.current()
        if not tile or not tile.enabled:
            sfx.play("error")
            if tile and tile.id == TV_ID:
                ui.flash("Install Kodi to use TV")
            elif tile and tile.kind == "native":
                ui.flash(f"{tile.name} is not installed yet")
            return None
        if tile.id == POWER_ID:
            sfx.play("power")
            ui.state.confirm_power = True
            return None
        if tile.id == SHUTDOWN_ID:
            sfx.play("power")
            ui.state.confirm_shutdown = True
            return None
        if tile.id == EXIT_ID:
            return "quit"
        if tile.id == TV_ID:
            sfx.play("launch")
            return "tv"
        if tile.id == DEVELOPING_ID:
            sfx.play("select")
            ui.enter_developing()
            return None
        if tile.kind in {"game", "native"} and tile.entry:
            sfx.play("launch")
            return (tile.kind, tile.entry)
    return None


def _show_loading(screen, ui, text: str) -> None:
    """Keep Zen Station's full-screen window up behind the game so the desktop never shows."""
    screen.fill((8, 8, 12))
    label = ui._font_title.render(text, True, (245, 235, 210))
    screen.blit(label, label.get_rect(center=screen.get_rect().center))
    pygame.display.flip()


def _hand_over_sound(sfx: Sounds, longest_ms: int = 900) -> None:
    """Let the launch jingle ring out, then free the sound device for the game."""
    waited = 0
    while sfx.busy() and waited < longest_ms:
        pygame.event.pump()
        pygame.time.wait(30)
        waited += 30
    sfx.close()


def _keep_alive() -> None:
    # Answer the window system while the game runs, and throw away the events
    pygame.event.pump()
    pygame.event.clear()


def _after_child() -> None:
    # Drop any key/quit events left over from the game (e.g. its Esc or window close)
    pygame.event.clear()


def _suspend_display() -> None:
    pygame.display.quit()


def _is_wake_event(event) -> bool:
    """A deliberate button, key, hat, or newly-connected pad — not stick drift."""
    return event.type in (
        pygame.JOYBUTTONDOWN,
        pygame.JOYHATMOTION,
        pygame.JOYDEVICEADDED,
        pygame.KEYDOWN,
    )


def _wake_tv_async(config, *, force: bool = False) -> None:
    path = config.path

    def _run() -> None:
        try:
            tv_wake(path, force=force)
        except Exception as exc:  # noqa: BLE001
            print("CEC wake failed:", exc, file=sys.stderr)

    threading.Thread(target=_run, name="cec-wake", daemon=True).start()


def _headless(args) -> bool:
    return bool(
        args.screenshot
        or args.once
        or os.environ.get("SDL_VIDEODRIVER") == "dummy"
    )


def _open_screen(config, args):
    """Open the window at the resolved native size.

    Auto (the default) uses the desktop size, capped at 1920×1080. SCALED is
    only used when the desktop is larger than that cap, so a 4K telly is an
    exact 2× integer scale. Explicit width/height in games.json are honoured.
    Games open their own displays and are not affected.
    """
    if _headless(args):
        args.windowed = True
    windowed = bool(args.windowed)
    apply_display_size(config.settings, allow_scaled=not windowed)
    flags = 0
    if not windowed:
        flags = pygame.FULLSCREEN
        if config.settings.use_scaled:
            flags |= pygame.SCALED
    return pygame.display.set_mode(
        (config.settings.width, config.settings.height), flags
    )


def _resume_display(screen_holder, config, args) -> None:
    pygame.display.init()
    pygame.display.set_caption("Zen Station")
    screen = _open_screen(config, args)
    # Drop any key/quit events left over from the game (e.g. its Esc or window close)
    pygame.event.clear()
    return screen


if __name__ == "__main__":
    raise SystemExit(main())
