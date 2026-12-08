<div align="center">

<img src="assets/readme-banner.svg" alt="Virtual Monitor — a virtual HDMI display for machines with no display" width="100%">

<br>

<p>
  <img src="https://img.shields.io/badge/Python-3.9+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.9 or newer">
  <a href="https://gitlab.com/danie1net0/virtual-hdmi/-/pipelines"><img src="https://img.shields.io/gitlab/pipeline-status/danie1net0%2Fvirtual-hdmi?branch=master&style=for-the-badge&label=CI" alt="Pipeline status"></a>
  <a href="https://gitlab.com/danie1net0/virtual-hdmi/-/pipelines"><img src="https://img.shields.io/gitlab/pipeline-coverage/danie1net0%2Fvirtual-hdmi?branch=master&style=for-the-badge&label=coverage" alt="Test coverage measured in CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-F2C94C?style=for-the-badge" alt="MIT license"></a>
</p>

<sub><b>🇺🇸 English</b> · <a href="README.pt-BR.md">🇧🇷 Português</a></sub>

<br>

<img src="assets/readme-preview.png" alt="The app window: status, the resolution list with 1920×1080 selected, the Remember choice switch and the EDID section" width="380">

</div>

## Why

A machine with no monitor plugged in, such as a mini PC, a single-board computer (Raspberry Pi,
Orange Pi), a desktop or server in a closet, or a laptop with the lid closed, gives remote desktop
tools such as VNC, RDP or Jump Desktop a small screen, or none. Virtual Monitor makes a free video
output act like a real monitor with the resolutions you choose. A small app then switches between
them and remembers your choice. The default resolutions are three ultrawide ones and the iPad Air
11" screen (2360×1640), so Jump Desktop's Fluid protocol can match it when you connect from the
tablet.

## Install

```sh
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1     # Debian, Ubuntu, Pop!_OS, Armbian
sudo dnf install python3-gobject gtk4 libadwaita            # Fedora
sudo pacman -S python-gobject gtk4 libadwaita               # Arch
curl -fsSL https://gitlab.com/danie1net0/virtual-hdmi/-/raw/master/get.sh | bash
```

This adds **Virtual monitor** to the app menu and the `virtual-monitor` command to
`~/.local/bin`, without sudo. The window needs libadwaita 1.5 or newer (Debian 13, Ubuntu 24.04,
Fedora 40 or later). Run the same line to update; add `-s -- --uninstall` after `bash` to
remove it, or `VERSION=v0.8.0` before `bash` to pin a release ([CHANGELOG.md](CHANGELOG.md)). From
a clone, `bash install.sh` does the same (`--help` lists the options).

## Set up the virtual monitor

Once per machine, then reboot:

```sh
virtual-monitor --install-edid
virtual-monitor --auto-login
sudo reboot
```

`--auto-login` makes the display manager (GDM, SDDM, LightDM or greetd/COSMIC) open your desktop
session at boot, since no one is there to log in (greetd starts no X server, so it needs COSMIC or a
Wayland session); `--auto-login off` undoes it. Anyone at the machine then gets the desktop without
a password, while remote access keeps its own. Logging out ends the session until the next boot:
close the remote window instead, or open the session again with
`sudo systemctl restart display-manager` (with greetd, `sudo rm -f /run/greetd.run` first).

It picks a free output (HDMI first, then DisplayPort), generates the EDID of the default modes and
asks for sudo (or doas) to add it to the boot. The window does the same with the **Install** button on the
**Virtual EDID** page, where you can also change the modes. Add `--output DP-1` to pick the
output, or `--modes '2560x1440 1920x1080'` for other resolutions.
A virtual machine needs none of this: its display already works with no monitor, so skip to
the resolution switch.

The install edits the boot setup it finds (GRUB, kernelstub on Pop!_OS, systemd-boot, a UKI that
mkinitcpio or kernel-install builds, U-Boot's `extlinux.conf`, the Raspberry Pi's `cmdline.txt` or
Armbian's `armbianEnv.txt`) and keeps a `*.before-edid` backup; the header of
[scripts/install-edid.sh](scripts/install-edid.sh) says how to undo it. On NVIDIA it needs the
open kernel modules (the only ones for RTX 50) with `nvidia-drm.modeset=1`. If the driver ignores
the EDID, an HDMI dummy plug does the same job in hardware.

## Use

Open **Virtual monitor** from the menu and tap a mode. If you do not press **Keep** within 15
seconds, the previous mode comes back, so a mode without a picture undoes itself. **Scale** is
saved for each resolution. Without a saved scale, tablet-like modes such as 2360×1640 get 150% and the others 100% (on X11, only XFCE scales,
through its window scaling for the whole part and its font DPI for the rest).

For any other size, such as the screen of the computer you connect from, type it in **Other
size** (`2880x1800` for a 15" MacBook). A size the output does not list gets a new EDID right
away, with no reboot: the output goes off for two seconds and comes back with it, and it stays
at every boot. This needs a driver that lets the kernel's EDID be replaced (not NVIDIA's own
modules) and no kernel lockdown, which refuses the write (Secure Boot turns it on in some
distributions); there, add the size to `--modes` and reboot. The header of
[scripts/set-edid.sh](scripts/set-edid.sh) says how to go back to the installed EDID. On X11 with no
virtual monitor installed, as in a virtual machine, xrandr adds the size instead, with no password,
and the login adds it again.

Or use the terminal (from a clone, `python3 virtual-monitor.py` does the same):

```sh
virtual-monitor --list                           # outputs and modes
virtual-monitor --apply 2560x1080@59.98          # switch and remember
virtual-monitor --apply 1920x1080@60.00 --temp   # switch only
virtual-monitor --next                           # next mode, for a keyboard shortcut
virtual-monitor --size 2880x1800                 # any size; a new one gets a new EDID (sudo or doas)
virtual-monitor --scale 1.25                     # current mode at 125%
```

A remembered resolution comes back at login through an XDG autostart entry. Window managers that do
not run those (sway, Hyprland, i3...) need `virtual-monitor --restore` in their own startup config.

Works on GNOME, COSMIC (Pop!_OS), compositors that `wlr-randr` drives (sway, Hyprland, niri...),
KDE Plasma and X11 (XFCE, MATE, i3). The app uses the first of these that answers; if none does,
`--list` says why each one failed. It finds your desktop session by itself, so it also works over
SSH while you are logged in to the desktop.

<details>
<summary><b>Make your own EDID</b></summary>

<br>

```sh
python3 -m virtual_monitor.edid output.bin 3440x1440@312 2560x1600 1920x1200:50 --vic 16
```

Each mode is `WIDTHxHEIGHT[@CLOCK_MHZ][:TARGET_HZ]`; `--vic` adds standard CEA modes. The app's
**Modes** field and `--modes` take the same format. A mode without a clock gets the standard clock
(`312`, `297`, `241.5`, `216`, `200`, `148.5` or `74.25` MHz) closest to the rate. Every GPU
generates these; some boards, such as the Rockchip RK3566, reject any other with `NOCLOCK`.
`sudo bash scripts/install-edid.sh output.bin DP-1` installs a file you made.

</details>

<details>
<summary><b>Lighter session for a headless server</b></summary>

<br>

```sh
sudo bash scripts/install-xfce.sh [user]   # XFCE + LightDM with auto-login
sudo bash scripts/install-session.sh       # stop GDM from taking the seat back
```

GNOME stays installed. To go back, pick gdm3 in `sudo dpkg-reconfigure gdm3`, then `sudo reboot`.

</details>

## Develop

```sh
bash install.sh --dev     # links the app to this checkout
bash tests/run.sh         # all tests
bash tests/coverage.sh    # 100% required (see the script header on macOS)
```

Standard library only. CI runs the tests on Python 3.9 and 3.13 and on bash 3.2, the macOS bash,
and runs the app against real GNOME, KDE, sway and X11 compositors with no screen.
See [AGENTS.md](AGENTS.md) for the code layout and rules.

## License

[MIT](LICENSE). Main repository on [GitLab](https://gitlab.com/danie1net0/virtual-hdmi);
[GitHub](https://github.com/danie1net0/virtual-hdmi) is a mirror.
