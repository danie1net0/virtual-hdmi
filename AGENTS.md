# Virtual monitor

Virtual monitor for any machine with no monitor plugged in (single-board computers, mini PCs,
desktops, laptops with the lid closed): an EDID installed in the kernel makes a free video output
look connected to a monitor with the resolutions it defines, and a GTK4/libadwaita app and CLI
switch the resolution and generate/install the EDID. Nothing in the code or docs may assume one
board, GPU, distribution or desktop: hardware-specific facts (the RK3566 clocks, NVIDIA's open
modules) are notes, not defaults.

## Layout

- `virtual-monitor.py`: entry point. No arguments opens the window; `--list`, `--apply ID [--temp]`,
  `--next`, `--size WIDTHxHEIGHT`, `--restore`, `--scale N|auto`, `--install-edid [--output NAME] [--modes ...]`,
  `--auto-login [on|off]` and `--version` run in the terminal.
- `virtual_monitor/`: `edid.py`, `displays.py` (Mutter, Muffin (Cinnamon, through Mutter's DisplayConfig under its own name, and xrandr to add a
  mode), cosmic-randr, wlr-randr, KScreen, xrandr backends; `detect`
  takes the first that lists an output, `survey` also says why the ones before it failed; `apply` takes a
  `ModeChange` with the mode and desktop scale; a `Mode` lists the scales the desktop accepts where the
  backend says (Mutter, whole ones only without fractional scaling), and only those are offered or saved; `pick_connector` takes the output with the virtual monitor's EDID,
  read where the backend can (xrandr, Mutter, KScreen on X11 through xrandr), since X11 drivers name outputs
  otherwise than the kernel, and else matches the kernel's name),
  `choice.py` (remembered resolution, autostart, and the scale saved per mode size in
  `settings.json`, with `auto_scale` as the default), `session.py` (fills the missing session
  variables from `/run/user/<uid>` and `/tmp/.X11-unix`, so the app also runs over SSH; the X display
  and its cookie are the ones the user's own processes use (their environment in `/proc`), since a
  cookie in `~/.Xauthority` may be stale (a VDI runs the desktop on `:99` with its cookie elsewhere),
  then one an X cookie file has a cookie for, since its socket's owner does not tell the desktop from an
  Xvfb; `__main__` calls it first), `cli.py`, `window.py` (GTK; a switch goes back after `REVERT_SECONDS` without Keep, and closing the
  window while Keep is asked closes the question and goes back; failures and hints open a dialog,
  since a libadwaita toast shows one cut line; Restart only with `systemctl` or `loginctl`).
- `scripts/`: root-only system scripts. All accept `ROOT=` for tests. `install-edid.sh`,
  `set-edid.sh` and `auto-login.sh` (GDM, SDDM, LightDM, greetd) ship with the app and back
  `--install-edid`, `--size` and `--auto-login`. `set-edid.sh` writes the kernel's EDID override in
  debugfs and turns the output off and on, so the desktop lists a new size with no reboot, and
  fails, keeping nothing, when the output's EDID in `/sys/class/drm` is not the new one (a driver
  that ignores the override, as a virtual machine's); a systemd service sets it again at every boot.
  `install-edid.sh` takes a third argument, MODE (`WIDTHxHEIGHT@RATE`), that makes its `video=` word
  `video=OUTPUT:MODEe`: the kernel adds that mode even where the driver reads no EDID. Three more
  stay in the repository, run by hand for a lighter session on a headless server: `install-xfce.sh`
  (XFCE and LightDM with auto-login next to GNOME, Debian and Ubuntu only) and `install-session.sh`,
  which installs `keep-session.sh` as a service that gives the seat back to the auto-login session
  when GDM opens the login screen over it.
- `edid/virtual-monitor.bin`: the default EDID, equal to `edid.generate(DEFAULT_MODES)`; its clocks
  (`SAFE_CLOCKS_MHZ`) are standard ones every GPU generates, the RK3566 PLL included.
- `virtual_monitor/edid_setup.py`: picks the output for the EDID (the one at boot, else a free
  external one from `/sys/class/drm`, HDMI first, else a virtual machine's, of the Virtual kind) and
  builds the `install-edid.sh` command that `--install-edid` (sudo or doas) and the window (pkexec)
  run, with the EDID's first mode as MODE on a Virtual output; for `--size` and the Other size row, the
  EDID with the size first and the modes the output has now after it (read from its EDID in
  `/sys/class/drm`, up to the 9 an EDID holds), so a size asked for before needs no password again,
  and the `set-edid.sh` command; where no new EDID can give the size (no virtual monitor at this
  boot), a backend that `adds_modes` (xrandr, and wlr-randr with a custom mode) adds it with
  `add_mode`, and `--restore` adds it again at login. A virtual machine's driver reads no new EDID
  while it runs, so there (`at_boot`) a backend that adds modes adds it, and with any other the size
  is installed for the next boot (`boot_size_command`).
- `site/`: the project page (GitLab Pages), plain HTML and CSS in English (`index.html`) and
  Portuguese (`pt-BR/`), with Cantarell reduced to Latin characters. `site/assets` links to
  `assets/`. `python3 -m http.server --directory site` shows it.
- `assets/`: app icon, README banners, demo of the app (`demo.webp`, animated, and
  `demo-still.webp`, its first frame, for readers who ask for less motion), GitHub social preview
  (SVG source and the 1280×640 PNG uploaded in Settings) and the GitLab project avatar.
- `install.sh`: per-user install of app, icon, launcher and the `~/.local/bin/virtual-monitor`
  command (`--dev`, `--dest-dir`, `--skip-check`, `--uninstall`), with the launcher from
  `data/virtual-monitor.desktop`.
- `CHANGELOG.md`: one `## vX.Y.Z (date)` section per release, newest first; the top one equals
  `__version__` in `virtual_monitor/__init__.py`. Pushing the tag makes CI create the GitLab release
  from that section (`tests/test_release.py` checks both).
- `.github/workflows/release.yml`: the only thing GitHub runs. When the mirror pushes the tag, it
  creates the GitHub release, with the same section as notes and the tag's files in
  `virtual-monitor-vX.Y.Z.tar.gz`, whose downloads GitHub counts (`tests/test_github_release.py`
  runs its script). It does not wait for the pipeline of the tag, so tag only a commit that passed.
- `tests/mutation/`: the mutation gate behind `tests/check-mutations.sh` (see Tests).
- `get.sh`: `curl | bash` installer. Downloads the GitLab archive of `VERSION` (default `master`)
  and runs `install.sh` with the options after `--`.

## Rules

- Standard library only (plus `gi` in the window). Everything in English: code, names, messages.
- Shell scripts must run on macOS bash 3.2 and Linux bash 5: no `sed -i`, `install -D`,
  associative arrays or other bash 4 features (`tests/test_shell_portability.py` checks it).
- New or changed code ships with tests and 100% coverage.
- In the shipped scripts (`scripts/`, `install.sh`, `get.sh`), a function that keeps variables of
  its own runs in a subshell, `name() ( ... )`, instead of using `local`; one that sets a global
  keeps braces, and so does `fail`. A subshell function may call `fail` or `exit`, which stops the
  script through `set -e`, so it is never called inside a condition (`if`, `||`, `&&`).
- Flat control flow: no `else`, `elif`, conditional expressions or `if` inside `if`; use guard
  clauses and small functions. `tests/test_flow_rules.py` checks it.
- `README.md` (English, default) and `README.pt-BR.md` (Portuguese) say the same thing; change both together.
  Keep them short: details live in `--help`, the script headers and this file.
- The two pages of `site/` have the same elements and commands, every command is in the README, and
  each README links to the page in its language (`tests/test_site.py` checks it).

## Tests

`bash tests/run.sh` runs everything, the mutation gate last. Each shell test file also compares
what every run printed with `tests/shell/snapshots/<test file>.txt`; after changing a message, run
the file with `UPDATE_SNAPSHOTS=1` and check the diff. `tests/test_interface_texts.py` does the
same for what the user reads in Python (options, help, hints, window labels) against
`tests/snapshots/*.txt`. `bash tests/coverage.sh` measures coverage; the shell part needs bash 4.1+
and a non-root user (on macOS use the container in the script header).

`bash tests/check-mutations.sh` is the mutation gate (`tests/mutation/`, standard library only,
Python 3.12 or later): it mutates the lines added or changed since `origin/master` (or
`MUTATION_BASE`) and fails if any mutant survives: a mutant counts when it replaces one of those
lines, so a whole command or statement does when one of its lines changed. Each mutant of a Python
source runs the test file that `PYTHON_TESTS` in `tests/mutation/scope.py` lists for it and, if
it passes that, the whole Python suite; one of a script runs the shell tests that `SHELL_TESTS`
lists for it, each stopping at its first failure (the two must list every new source, script and
shell test). Each process of the tests may take 2 GB of data memory, so a mutant that makes a test
allocate without end is killed instead of taking the machine's memory. A changed
test pulls in no code, and deleted lines have no mutants: what a test made weaker, a new mutation
operator or a deletion lets survive shows only in the scheduled full run, so after changing a test
run the gate on what it covers when that is small. Files given as arguments are mutated whole, and
`MUTATION_SCOPE=all` mutates everything: minutes for Python, hours for the scripts. It tests two
mutants at once (`MUTATION_JOBS` sets more), so it never takes the whole machine. An equivalent
mutant is not excluded: rewrite the code until it is gone. `SKIP_MUTATION=1 bash tests/run.sh`
leaves the gate out. The gate refuses to run as root and puts `sudo`, `doas` and `pkexec` stubs that
refuse first in the tests' `PATH`, so no mutant reaches the real system.

`.gitlab-ci.yml` runs the tests on Python 3.9 and on bash 3.2 (the `bash:3.2` image), coverage on
Python 3.13 (the only run on it) and the mutation gate in two slices of up to 12 hours
(`MUTATION_SHARD`, each with `MUTATION_JOBS` set to the job's share of the processors of the
runner, which runs `RUNNER_CONCURRENT_JOBS` jobs at once; only a new or rewritten script takes
hours), for every push and MR. A branch is checked from where it left `master`, a push to `master`
only for what it adds, and a weekly pipeline schedule (Sundays at 04:00, São Paulo time) mutates
every file in `mutation:all`: four slices of up to 12 hours each.
Every job runs on the ryzen Docker runner (tag `ryzen`; the test jobs as a non-root user, and
`compositors` drops to one before the checks), so none spends GitLab CI minutes; no job runs on
macOS, so `tests/test_shell_portability.py` checks for the GNU-only options and bash 4 features it
lists. A `vX.Y.Z` tag also runs the `release` job (same runner), which creates the GitLab release. A
push to `master` that changes `site/` or `assets/` runs the `pages` job, which publishes the project
page.

`bash tests/compositors/run.sh SESSION` runs the app against a real compositor with no screen, in a
Debian 13 container: `x11` (Xorg with the dummy driver), `gnome` (Mutter nested on Xvfb),
`cinnamon` (Muffin on Xorg with the dummy driver), `kde` (KWin's virtual output) and `sway`
(headless, with xrandr, XWayland and kscreen-doctor installed: xrandr must be refused, an exported
`DISPLAY=:0` must not hide the Wayland session, and kscreen-doctor is not tried with no KWin
running). It checks a switch through the compositor's own tool and `--next` through `--list` on
x11, gnome and cinnamon, the scale through the compositor's tool on gnome, cinnamon, kde and sway,
`--size` through a mode xrandr adds on cinnamon and a custom mode on sway, and on gnome and cinnamon
that `--scale 1.75` takes the whole scale 2 and says so (KWin's and sway's outputs have one mode
each); CI runs every session in the `compositors` job. Run it after
changing a backend in `displays.py`; the header has the `docker run` line. COSMIC and the output off and on of
`set-edid.sh` stay out: Debian has no COSMIC, and the reconnect needs a DRM device.

`tests/compositors/install.sh` installs what a session needs (packages, configuration, the user
who runs the checks), and `run.sh` runs it first. In CI each session runs on an image that has it
installed already, built from `tests/compositors/Dockerfile` by the `compositors:image` job and
kept in the project's registry, so the job installs nothing. The runner keeps the image it has
under a tag, so the tag is `COMPOSITORS_IMAGE_TAG` in `.gitlab-ci.yml`, which
`tests/test_compositors_image.py` ties to the two files: after changing either, set the tag the
test gives, and the pipeline builds the images again. The images keep the packages of the day they
were built (change the date in the Dockerfile to take newer ones); the weekly schedule runs the
sessions on plain Debian with the packages of the day (`compositors:fresh`).

`bash tests/boot/run.sh IMAGE [aarch64|x86_64]` is the real boot test, by hand on macOS with QEMU:
it runs `install-edid.sh` in a distribution's cloud image, reboots and checks the EDID the kernel
read. Run it after changing how `install-edid.sh` sets the kernel parameters or builds the boot
image; the header lists the images it passed on (Fedora, Debian, Ubuntu, openSUSE, Arch).
