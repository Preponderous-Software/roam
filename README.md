# Roam

[![Play in your browser](https://img.shields.io/badge/Play-in%20your%20browser-2ea44f)](https://danielstephenson.dev/play/roam)

Roam is a **single-player** game that allows you to explore a procedurally-generated 2D world and interact with your surroundings. There are currently no plans to add multiplayer.

![A walk through a freshly generated Roam world in the experimental 3D view: out of the starting home, a full turn of the camera around the player, then on past the home](pics/roam3d-hero.gif)

*The experimental 3D view of the browser game (`/play?view=3d`): a scripted walk through a new world, recorded from the real build by [`scripts/capture_3d_hero.sh`](scripts/capture_3d_hero.sh). The default game is the 2D view; see [Experimental 3D view](#experimental-3d-view).*

## Planning Document
The planning document can be found [here](./PLANNING.md)

## Controls
Key | Action
------------ | -------------
W / A / S / D (or Arrow Keys) | Move up / left / down / right
Shift (hold) or R (toggle) | Run
Ctrl (hold) or Z (toggle) | Crouch
G | Gather / Harvest mature crop
F | Place item / Interact
X | Look (examine the tile you are facing)
Left Mouse | Gather / Pick up / Harvest mature crop
Right Mouse | Place item / Plant seed on grass
1-0 | Select hotbar slot
`[` / `]` | Cycle hotbar left / right
Scroll Wheel | Cycle through hotbar
I | Open / Close inventory
M | Toggle minimap
= / - | Minimap zoom in / out
Page Up / Page Down (or `,` / `.`) | Show the map of the cave level above / below the one displayed
Home (or `/`) | Show the map of the level you are standing on again
C | Toggle camera follow mode
Middle Mouse (drag) | Reposition a HUD element — hotbar, status, energy bar or minimap (saved between sessions)
F1 (or H) | Toggle controls help overlay
F3 (or `\`) | Toggle debug info
F2 (or N) | Toggle NPC/CPC mode
L | Open Codex
Print Screen (or P) | Take screenshot
Esc | Quit (main menu) / Open menu (world) / Go back (other screens)
Left Mouse (outside inventory panel) | Drop entire cursor stack (inventory screen)
Middle Mouse (outside inventory panel) | Drop single item from cursor (inventory screen)
Right Mouse (inventory slot) | Select inventory slot (inventory screen)

> **Tip:** Keybindings are configurable in-game. Open the options menu and select **Controls** to view or remap bindings. Remapped keys are respected across all screens (world, inventory, stats, etc.).
>
> **Tip:** On keyboards without F-keys (e.g. Android / Userland), use **H** for the help overlay and **`\`** for debug info.
>
> **Tip:** In text / terminal mode (`--text`), a terminal can't detect held keys, so use the toggles **R** (run) and **Z** (crouch) instead of holding Shift / Ctrl. The active state is shown in the status bar. A terminal also can't send Print Screen — use **P** to save a `.txt` screenshot instead, and **`,`** / **`.`** / **`/`** in place of Page Up / Page Down / Home to page the minimap between cave levels.
>
> **Tip:** CPC mode (`npcMode: cpc` in `config.yml`) is driven by a language model, chosen from environment variables:
> - **Any OpenAI-compatible server**, such as a self-hosted llama.cpp `llama-server`, Ollama, vLLM or LM Studio: set `ROAM_NPC_MODEL_URL` to its API root (e.g. `http://localhost:11434/v1` for Ollama). Optional: `ROAM_NPC_MODEL_NAME` (the model to ask for; Ollama needs it, e.g. `llama3.2:3b`), `ROAM_NPC_MODEL_KEY` (sent as a bearer token) and `ROAM_NPC_MODEL_TIMEOUT` (seconds per request, default 60; raise it for slow hardware). No extra package is needed. This wins when set.
> - **Claude**: install the `anthropic` package (`pip install anthropic`, which `requirements.txt` leaves out because the game runs without it) and set `ANTHROPIC_API_KEY`.
>
> With neither, CPCs fall back to the built-in NPC behaviour.

## Download & Install (recommended)
The easiest way to play Roam — no Python and no command line. Grab the latest build from the [Releases page](https://github.com/Preponderous-Software/roam/releases):

- **Windows:** `Roam-<version>-Setup.exe` — a standard installer that adds Start Menu/Desktop shortcuts and an uninstaller. Prefer no install? Use `Roam-<version>-windows-portable.zip`.
- **macOS:** `Roam-<version>.dmg` — open it and drag `Roam.app` to Applications.

These builds aren't code-signed yet, so on first run Windows SmartScreen shows an "unknown publisher" prompt (choose **More info → Run anyway**) and macOS Gatekeeper may block the app (right-click it → **Open**). See issues #393 / #396.

## Run from Source (for developers)
Want the latest code, or to contribute? Run Roam from a clone. (To just play, use the [download above](#download--install-recommended).)
### Clone
1. If you don't have git installed, install it from [here](https://git-scm.com/downloads).
2. Clone the repository with the following command:
> git clone https://github.com/Preponderous-Software/roam.git

### Install Dependencies
3. If you don't have python installed, install it from [here](https://www.python.org/downloads/). Roam needs **Python 3.9 or newer**: graphik, which `requirements.txt` installs from source, declares `requires-python = ">=3.9"`, and on Python 3.8 pip stops while building it. CI runs every check on Python 3.12.
4. Install the dependencies with the following command:
> pip install -r requirements.txt

`requirements.txt` covers everything the game needs — pygame included — as lower bounds rather than exact pins, so pip can pick wheels that match your Python version.

### Run
5. Run the game with the following command:
> python src/roam.py

Roam auto-detects whether a display is available. If no display server is found (e.g. SSH without X forwarding, Android Userland without XServer), it switches to **text / TUI mode** automatically — no extra flags needed. You can also force text mode explicitly:
> python src/roam.py --text

### Command-line options
Run `python src/roam.py --help` to print this list.

Option | Effect
------ | ------
`--text` | Force text / TUI mode instead of the graphical frontend. Only needed to override a working display — text mode is selected automatically when none is available.
`--selftest` | Start up, load assets/schemas/config, then exit without opening a window. Used to verify a packaged build (see [Building a standalone executable](#building-a-standalone-executable-advanced)).
`-h`, `--help` | Print the usage summary and exit.

Any other argument is rejected with an error and a non-zero exit status.

## Run Script (Linux Only)
There is also a run.sh script you can execute if you're on linux. It runs `git pull`, installs the dependencies, runs the test suite and then starts the game, with the game's output redirected to `output.txt`.

## Play in a Browser (from source)
Roam also runs in a browser. The Python game itself is executed client-side by [Pyodide](https://pyodide.org/) inside a Web Worker, so the server only ever hands out static files.

1. Build the bundle the browser downloads (`web/game.zip`):
> python3 web/build_zip.py
2. Start the static file server:
> python3 web/serve.py
3. Open <http://localhost:8080/play>.

Set `PORT` to serve somewhere else (`PORT=9000 python3 web/serve.py`). A plain `python -m http.server` will not do: the page allocates a `SharedArrayBuffer` to deliver input to the worker, which browsers only permit on a cross-origin-isolated page, and `web/serve.py` is what sends the required `Cross-Origin-Opener-Policy` / `Cross-Origin-Embedder-Policy` headers.

A `Dockerfile` is included that does both steps and exposes port 8080:
> docker build -t roam .
>
> docker run -p 8080:8080 roam

Saves made in the browser live in that browser's own storage (an IndexedDB database named `roam-saves`), not on the server — clearing site data clears them. Re-run `web/build_zip.py` after changing anything under `src/` or `schemas/`, otherwise the worker keeps unpacking the previously built bundle.

### Experimental 3D view
![The starting home in the 3D view, with the player inside by the doorway: lit 3D terrain and trees with Roam's own sprites, and the 2D HUD and hotbar on top](pics/roam3d-hero.png)

Add `?view=3d` to the address (<http://localhost:8080/play?view=3d>) to play with the world drawn in 3D behind the usual HUD and menus. It is opt-in and experimental: without the parameter the page is the normal 2D game and loads none of the 3D code. Saves are the same either way.

| Action | Keyboard / mouse | Touch |
|--------|------------------|-------|
| Turn the camera 90° | Q / E | Twist two fingers (snaps on release) |
| Zoom | Mouse wheel, or numpad + / − | Pinch |
| Move | W A S D or arrows: "up" is always away from the camera | D-pad (same rule) |
| Gather / place / inspect | Click (or hover) what you see | Tap / long-press what you see |

The camera is remembered in this browser only. On a weak GPU, add `&gfx=low` (no shadows). If 3D stays slow, the page offers to switch to 2D; it never switches on its own. Without WebGL the page says so and stays 2D.

### Moving your saves
The **Saves** button (in the footer on desktop, in the d-pad's corner on a phone) downloads every world in the browser as one file (`roam-saves-<date>.json`) and loads such a file in another browser, device or Roam site, such as from roam.preponderous.org to the arcade copy below. Loading a file never replaces or deletes anything:

- a world that is not in this browser is added under its own name;
- a world that is already here with exactly the same files is left alone;
- a world that is already here but differs (two browsers both have a `save_1`) is added as a new world, `<name>-imported`, and the one already here is not touched.

The file is checked in full first (a damaged file, another game's file, or a path outside `/saves/` is refused with nothing changed), and the change is listed for confirmation. On confirmation the game is stopped (the page clears and rewrites its whole store on every save, so a running game would otherwise erase what was loaded), a backup of the browser's saves is kept in a second IndexedDB database (`roam-saves.backups`, the last five, each downloadable from the panel), the new files are added, everything is read back and checked, and the page reloads. Close other tabs of the game before loading: a tab still running a page from before this feature cannot be told to stop. The design follows [tak](https://github.com/Stephenson-Software/tak)'s save panel.

### The arcade copy
The same build is also published to [arcade](https://github.com/Stephenson-Software/arcade) (RFC 0006 / RFC 0012) as a static site at <https://roam.play.danielstephenson.dev>, by `.github/workflows/arcade.yml` on a push to `main` once the repository variable `ARCADE_ENABLED` is `true` (or by hand from the Actions tab). The site is built with
> python3 web/build_arcade_site.py [OUT_DIR]

which runs `web/build_zip.py` and lays out `index.html`, `web/game-worker.js`, `web/game.zip`, `web/game_version.txt` and `assets/` exactly as `web/serve.py` serves them. The page uses root-relative URLs, so the site must sit at the root of its host, and it needs `SharedArrayBuffer`, so arcade's registry entry for `roam` must set `kind: static` and `isolation: on`. <https://roam.preponderous.org/play> is unchanged. The two are different origins, so a browser's saves on one are not visible on the other; use the Saves button to carry them across.

## Watch your world in 3D (spectator)
![The Roam 3D spectator showing a running world at midday](pics/spectator.jpg)

A running desktop or `--text` game can be watched in 3D from a browser on the same machine. Roam's own sprites stand in a lit 3D diorama: terrain rises with the biome, trees and rocks are blocks, creatures and the player are upright cards, and torches and campfires light up at night. It is read-only: it never sends input to the game and cannot change your saves.

1. In `config.yml`, set `restEnabled: true` (the port is `restPort`, 8090 by default).
2. Start Roam and open a world.
3. Open <http://127.0.0.1:8090/spectator/>.

It only listens on `127.0.0.1`, so other machines cannot reach it. The game does no extra work unless the page is open. More detail is in [`docs/spectator.md`](docs/spectator.md).

## Windows setup script (run from source)
If you're [running from source](#run-from-source-for-developers) on Windows, `install.ps1` is a setup *script* — the from-source counterpart to `run.sh`. It checks that Python and pip are available, installs the dependencies, and creates Desktop and Start Menu shortcuts so you can launch the game without using the command line. (For a normal install, use the `Roam-<version>-Setup.exe` **installer** from [Download & Install](#download--install-recommended) instead — it needs no Python.)

1. [Clone or download](#clone) the repository.
2. Right-click `install.ps1` and choose **Run with PowerShell**.
   - If Windows blocks the script, open PowerShell in the project folder and run:
     > powershell -ExecutionPolicy Bypass -File .\install.ps1
3. Follow the prompts. When it finishes, launch Roam from the **Roam** Desktop/Start Menu shortcut, or by double-clicking `run.bat`.

If Python is not installed, the wizard opens the [Python download page](https://www.python.org/downloads/) for you — install it (make sure **Add python.exe to PATH** is checked) and run the wizard again.

To undo what the wizard created (the Desktop/Start Menu shortcuts and the generated `icon.ico`), run it with `-Uninstall`:
> powershell -ExecutionPolicy Bypass -File .\install.ps1 -Uninstall

By default your saves/settings/screenshots under `%APPDATA%\Roam` are kept; you'll be asked whether to delete them too, or pass `-RemoveData` to delete them without asking. It does not touch the cloned repository or your Python installation. (The `Roam-<version>-Setup.exe` installer registers its own uninstaller in Add/Remove Programs instead — this `-Uninstall` flag is only for the script-based wizard above.)

### Building a standalone executable (advanced)
A self-contained Windows build that bundles Python and all dependencies can be produced with [PyInstaller](https://pyinstaller.org/):

> pip install -r requirements.txt pyinstaller
> pyinstaller roam.spec --noconfirm

This writes `dist\Roam\Roam.exe` along with its bundled `assets`, `schemas`, and `config.yml`. You can verify the bundle without launching the game using `dist\Roam\Roam.exe --selftest`.

To produce a setup wizard (a `RoamSetup.exe` that installs the game with Start Menu/Desktop shortcuts and an uninstaller), build the executable above, then compile the [Inno Setup](https://jrsoftware.org/isinfo.php) script with Inno Setup 6:

> "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" roam.iss

This writes `installer-output\RoamSetup.exe`. Run it (or `RoamSetup.exe /VERYSILENT` for an unattended install, which installs into `Program Files`) to install Roam; the wizard lets you choose between installing for all users (`Program Files`, requires admin) or for yourself only (no elevation required). User data is kept under `%APPDATA%\Roam` either way.

#### macOS
On macOS the same spec produces an app bundle (`dist/Roam.app`). Build it, then wrap it in a disk image:

> pip install -r requirements.txt pyinstaller
> pyinstaller roam.spec --noconfirm
> hdiutil create -volname Roam -srcfolder dist/Roam.app -ov -format UDZO dist/Roam.dmg

Open `Roam.dmg` and drag `Roam.app` to Applications. User data (saves, settings, screenshots) is kept under `~/Library/Application Support/Roam`.

#### Steam
A build for Steam comes from the same spec, with one setting:

> ROAM_DISTRIBUTION=steam pyinstaller roam.spec --noconfirm

On Windows, run `set ROAM_DISTRIBUTION=steam` first. Any value other than `steam` stops the build, so a typo cannot produce a Steam upload that behaves like a GitHub build.

The setting differs from a normal build in one way: the game never checks GitHub for updates, because Steam delivers them. The `checkForUpdates` setting is ignored and **Check For Updates** is left out of the Settings screen. Usage reporting is unchanged, so the store page's privacy section needs to mention it (see [Usage reporting](#usage-reporting)).

Upload the `dist/Roam` folder to the Steam depot, not `RoamSetup.exe`: Steam installs the files itself. Windows is the first target and Linux uses the same steps. macOS needs signing and notarization first.

Saves sync through Steam Auto-Cloud by configuration alone, with no code. These are the Auto-Cloud settings for each OS:

Platform | Root | Subdirectory | Pattern
------------ | ------------- | ------------- | -------------
Windows | `WinAppDataRoaming` | `Roam/saves` | `*` (recursive)
macOS | `MacAppSupport` | `Roam/saves` | `*` (recursive)
Linux | `LinuxXdgDataHome` | `roam/saves` | `*` (recursive)

Saves and settings live outside the install folder on every OS, so a Steam update or a file verification cannot replace them.

### Where your data is stored
Installed and packaged builds keep your user data in a per-user directory, so it stays with your account, works even when the game is installed somewhere read-only (`Program Files`, `/Applications`), and is left alone by updates. Running from source on Linux or another platform, it stays next to the game.

Platform | Saves | Settings | Screenshots
------------ | ------------- | ------------- | -------------
Windows | `%APPDATA%\Roam\saves` | `%APPDATA%\Roam\config.yml` | `%APPDATA%\Roam\screenshots`
macOS | `~/Library/Application Support/Roam/saves` | `~/Library/Application Support/Roam/config.yml` | `~/Library/Application Support/Roam/screenshots`
Linux, packaged | `~/.local/share/roam/saves` | `~/.local/share/roam/config.yml` | `~/.local/share/roam/screenshots`
Linux / other, from source | `saves/` | `config.yml` | `screenshots/`

`%APPDATA%` is typically `C:\Users\<you>\AppData\Roaming`. On Linux, `$XDG_DATA_HOME/roam` is used instead of `~/.local/share/roam` when `XDG_DATA_HOME` is set. The settings file is seeded from the shipped defaults the first time it is needed, so the version in the install directory is left untouched.

Packaged Linux builds used to keep saves and settings in the install folder (`_internal/`). The first launch of a newer build copies `_internal/saves` to the new location and seeds the settings from `_internal/config.yml`, so existing worlds and settings carry over if those files are still there. The originals are left in place and can be deleted afterwards. Screenshots are not copied.

To keep saves somewhere else, set the `ROAM_SAVE_DIR` environment variable to the folder that should hold them. It replaces the Saves column of the table above. `pathToSaveDirectory` in `config.yml` currently has no effect, because the save selection screen always opens a world from that folder (#644). `ROAM_SAVE_DIR` applies to a desktop or `--text` run of the game; saves made in the [browser build](#play-in-a-browser-from-source) are held by the browser, so it has no effect there.

## Usage reporting
Usage reporting is on by default: Roam sends its name (`roam`), the game version and two events to [trace](https://danielstephenson.dev/usage-reporting) at `https://trace.danielstephenson.dev`, so the number of installations actually in use can be seen — a `startup` event on launch and a `world-loaded` event each time a save is opened. Each event also carries a random installation ID (the tag `install`) so installations can be counted rather than events. Never a username, machine name, IP address, path or save name; nothing about your saves' contents. The request is made on a background thread, never blocks or interrupts the game, and is dropped if the service cannot be reached.

The first launch after installing a version with it logs a one-line notice and records the setting in your `config.yml` (see the table above for where that is).

The installation ID is a random UUID kept in a file named `trace-install-id`: next to your `config.yml` in `%APPDATA%\Roam\` on Windows and `~/Library/Application Support/Roam/` on macOS, and in `~/.local/share/roam/` (or `$XDG_DATA_HOME/roam/`) on Linux. It identifies no person, account or address; delete the file to get a new one. Setting the environment variable `TRACE_INSTALL_ID` sends that value instead and leaves the file alone. The file is only created while reporting is on, so every opt-out below also stops it.

To turn it off, any one of these is enough:

- in `config.yml`:

  ```yaml
  usageReportingEnabled: false
  ```

- the environment variable `TRACE_USAGE_REPORTING=off` (any value other than blank, `true`, `on`, `yes` or `1` counts), which turns off every program that reports to trace
- the environment variable `DO_NOT_TRACK=1` (any value other than blank, `0`, `false`, `off` or `no` counts; see [consoledonottrack.com](https://consoledonottrack.com))
- the environment variable `ROAM_USAGE_REPORTING=0`, for Roam alone (what the test harness sets; like `TRACE_USAGE_REPORTING`, any value other than blank, `true`, `on`, `yes` or `1` counts)

Every switch fails closed: once `usageReportingEnabled` is in `config.yml`, only `true` (or `on`, `yes`, `"true"`) reports, so `off`, `no`, `0`, `"false"`, a blank value or a typo keep reporting off. An opt-out written under another spelling also counts as off: `usage_reporting_enabled: false`, `UsageReportingEnabled: off`, `usageReportingEnable: no`, `usageReporting: false` or `usageReportingDisabled: true`. A `config.yml` that cannot be read in full turns reporting off and is never rewritten. The environment variables win over `config.yml`. The [browser build](#play-in-a-browser-from-source) never reports: the Pyodide build has no threads or sockets, so the client is never even started there, and no installation ID is made. The client is the vendored `src/lib/trace_client.py` (standard library only).

Details: https://danielstephenson.dev/usage-reporting

## Support
You can find the support discord server [here](https://discord.gg/49J4RHQxhy).

## Authors and acknowledgement
### Developers
Name | Main Contributions
------------ | -------------
Daniel McCoy Stephenson | Creator

## Libraries
This project makes use of [graphik](https://github.com/Stephenson-Software/graphik) (installed from a release tag pinned in `requirements.txt`) and [py_env_lib](https://github.com/Preponderous-Software/py_env_lib) (vendored under `src/lib/`).

## 📄 License

This project is licensed under the **Preponderous Non-Commercial License (Preponderous-NC)**.  
It is free to use, modify, and self-host for **non-commercial** purposes, but **commercial use requires a separate license**.

> **Disclaimer:** *Preponderous Software is not a legal entity.*  
> All rights to works published under this license are reserved by the copyright holder, **Daniel McCoy Stephenson**.

Full license text:  
[https://github.com/Preponderous-Software/preponderous-nc-license/blob/main/LICENSE.md](https://github.com/Preponderous-Software/preponderous-nc-license/blob/main/LICENSE.md)
