# Zen Station

![Zen Station screenshot](docs/screenshot.png)

A controller-driven home screen for a Raspberry Pi 5 plugged into the telly.
Pick Daleks in Hedges, Haunted Mansion, Moon Sweeper, Courtyard or Hide and Seek (Beta), update them
from GitHub, or open Kodi for TV.

British English on screen. The launcher draws at the telly’s native resolution,
capped at 1920×1080 (a 4K set is then an exact 2× scale). Games keep their own
window sizes.

## What you need

- Raspberry Pi 5 (4 GB is fine) with the kit’s microSD card
- Raspberry Pi OS **64-bit Bookworm** desktop (already on the kit card — no
  fresh card required)
- HDMI to the TV, keyboard for the first setup, wired Xbox pad (PlayStation /
  Bluetooth pad later)
- Wi-Fi

## First-time setup

1. Boot the Pi and finish the welcome wizard (country **United Kingdom**,
   Wi-Fi, user account).
2. Open **Terminal** and run:

```bash
git clone https://github.com/brixham99/Zen-Station.git
cd Zen-Station
./install.sh
```

(`Zen-Station` will be on GitHub after the first commit; until then you can copy
this folder onto the Pi with a USB stick and run `./install.sh` from there.)

3. Reboot. After the desktop loads, **Zen Station** should start on its own.

To start it by hand later:

```bash
zen-station
# or windowed on a monitor while testing:
zen-station --windowed
```

Optional TV apps:

```bash
sudo apt install kodi
```

The home screen’s **TV** tile launches Kodi when it is installed; otherwise the
tile is greyed out.

## Kiosk mode (no desktop)

To boot straight into Zen Station without loading the desktop:

```bash
cd ~/Zen-Station && git pull && ./install.sh --kiosk
sudo reboot
```

The Pi logs in on the console and starts Zen Station in `cage`, a tiny
full-screen display server. Wi-Fi, updates, sound, games and Kodi all work as
before. Hold **Q** on the launcher to exit to a text console, where
`zen-station-tv` starts it again and `zen-desktop` opens the normal desktop.

To go back to the desktop version: `./install.sh --desktop` then reboot.

## Controls

| Action | Xbox | PlayStation | Keyboard |
|--------|------|-------------|----------|
| Move   | D-pad / left stick | D-pad / left stick | Arrow keys |
| Play / confirm | A | Cross | Enter |
| Update selected game | Y | Triangle | U |
| Back / cancel | B | Circle | Esc |

Hot-plug is supported — connect the pad before or after starting.

## HDMI-CEC (TV power)

The Pi can stay on and idle. Pressing the Xbox button to connect the pad turns
the telly on and switches it to the Pi’s HDMI input. **Power off** on the home
screen stands the TV down; the launcher stays running so a later button press
can wake it. **Shut down Pi** still powers the computer off (and stands the TV
down first).

This needs:

- CEC enabled on the TV (Anynet+ / SimpLink / Bravia Sync / HDMI-CEC). A
  non-ARC HDMI port is fine.
- The `v4l-utils` package and a one-shot udev hook, both installed by
  `./install.sh` (re-run it once after a git pull that adds this feature).
- `cec_tv_control: true` in `games.json` (the default). Set it to `false` to
  disable wake and TV standby.

`hdmi_ignore_cec_init=1` is left in place so the firmware does not switch the
TV at boot; userspace `cec-ctl` is the wake path.

## Updates

On start-up (and every few minutes) the launcher runs `git fetch` on each game
repo and on itself. Tiles show an **Update available** badge when upstream has
moved on. Press **Y / Triangle / U** to `git pull --ff-only` that game (and
`pip install -r requirements.txt` if requirements changed). Offline checks fail
quietly with **Offline**.

## Adding another game

Edit `games.json` — one object per game:

```json
{
  "id": "my-game",
  "name": "My Game",
  "repo": "https://github.com/brixham99/My-Game.git",
  "branch": "main",
  "entry": "game.py",
  "folder": "My-Game",
  "thumbnail": "assets/thumbnails/my-game.png"
}
```

A game can also list a one-off `"setup"` step, a script in its own folder run
with the games' Python after it is cloned or updated (and checked at each
start). Hide and Seek uses `["zenbuild.py", "--background"]` to build its room
images in the background at low priority, so the first play doesn't wait; if
you start it before that has finished, the game shows a progress screen and
carries on from where the build has got to.

`install.sh` and the launcher both auto-clone any listed Python game that is
not yet under `~/games/`. If no thumbnail is set (or the file is missing), the
launcher looks for the game’s own title art, then a bundled
`assets/thumbnails/<id>.png`, then falls back to a generated name card.
Thumbnail paths may be repo-relative, absolute, or `~`-expanded.
The home screen scrolls horizontally and shows page dots when there are more
than a handful of tiles.

### Native games and the Developing section

Experimental titles from another studio use `"kind": "native"` and
`"section": "developing"`. They are not listed on the home row. When at least
one is present, a single **Developing** tile appears after the main games
(before Power off). Press **A / Cross / Enter** to open a sub-menu of those
titles; **B / Circle / Esc** returns to the home screen with Developing still
selected. After a game quits, the launcher comes back to that sub-menu.

They are launched as a command, not with Python; the updater only `git pull`s
if `"repo"` is set, and never runs pip or a setup script. Press **Y** in the
sub-menu to update the selected title, the same as on the home screen. If there
are no developing entries, the Developing tile is hidden.

The folder tile’s artwork comes from `settings.developing_thumbnail` in
`games.json` (a path; `~` is expanded). The usual value is
`~/modern-game-studio/shots/developing-tile.png`. If that file is missing, the
launcher builds a stacked collage from the developing games’ thumbnails
instead. A small **DEV** badge is drawn on the tile in either case.

```json
{
  "id": "vale",
  "name": "Vale",
  "kind": "native",
  "section": "developing",
  "command": ["tools/play.sh", "vale"],
  "cwd": "~/modern-game-studio",
  "thumbnail": "~/modern-game-studio/shots/vale-pi-drm-1080p.png"
}
```

`command` may be a list or a string (`~` is expanded on each part). If the
command or `cwd` is missing, the tile is greyed and does not crash the
launcher. Vale is a DRM/KMS binary: `tools/play.sh vale` (run from
`~/modern-game-studio`) switches to tty7 so it can be sole display master, then
returns to tty1 when it quits. The launcher just runs that script and waits;
Cage stays on tty1.

Branch is per-game (Daleks has an `hd-1280` branch if you want that later;
default is `main`. Haunted Mansion uses `master`).

## How boot-start works

`install.sh` writes:

`~/.config/autostart/zen-station.desktop`

Raspberry Pi OS Bookworm’s desktop (labwc / wayfire) starts `.desktop` files in
that folder when you log into the graphical session. The Pi is set to auto-login
to the desktop by default on the kit image, so Zen Station appears after boot
without a display manager tweak. To stop auto-start, delete or rename that
file.

## Layout on disk

```
~/Zen-Station/          # this launcher (or wherever you cloned it)
~/games/
  Daleks-in-Hedges/
  Haunted-Mansion/
  Moon-Sweeper/
  Courtyard/
  Hide-and-Seek/        # cache/ inside holds its built room images (not in git)
```

## Controller support in the games

The launcher itself understands Xbox and PlayStation pads. Haunted Mansion and
Hide and Seek have full pad support (hold **Back / Share** for a second to quit
back to Zen Station); for the others use the keyboard in-game until they get
pad mapping.

Hide and Seek on a pad: left stick or D-pad turns and walks (tank controls),
right trigger walks forwards, **Y / Triangle** looks from the other side, **B /
Circle** goes back to the title, **A / Cross** starts.

## Caveats on the Pi 5

- Full screen uses the desktop’s native size, capped at 1920×1080. `SCALED` is
  only used when the set is larger than that cap (so 4K is an exact 2× scale).
  Set `width` / `height` in `games.json` to pin a size, or `"auto"` (the default)
  to detect it. On Wayland (labwc) a first boot may need one logout/login if the
  autostart entry is added while already logged in.
- Haunted Mansion draws at **1280×800**; the others are **1280×720**. The TV
  will letterbox or the desktop will scale — both are fine.
- Dreamlo leaderboards talk plain HTTP; fine on the Pi, awkward for any future
  browser build.
- Netflix etc. through Kodi are unofficial and unreliable on a Pi; YouTube and
  iPlayer are the realistic TV targets.

## Development / self-test

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m tools.selftest
```

Screenshots from the self-test land in `/workspace/zenstation_shots/` when run on
the build machine, or `./shots/` locally.
