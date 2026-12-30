<div align="center">

<img src="assets/readme-banner.svg" alt="Virtual Monitor — a virtual HDMI display for machines with no display" width="100%">

<br>

<p>
  <img src="https://img.shields.io/badge/Python-3.9+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.9 or newer">
  <a href="https://gitlab.com/danie1net0/virtual-hdmi/-/pipelines"><img src="https://img.shields.io/gitlab/pipeline-status/danie1net0%2Fvirtual-hdmi?branch=master&style=for-the-badge&label=CI" alt="Pipeline status"></a>
  <a href="https://gitlab.com/danie1net0/virtual-hdmi/-/pipelines"><img src="https://img.shields.io/gitlab/pipeline-coverage/danie1net0%2Fvirtual-hdmi?branch=master&style=for-the-badge&label=coverage" alt="Test coverage measured in CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-F2C94C?style=for-the-badge" alt="MIT license"></a>
</p>

<sub><a href="https://danie1net0.gitlab.io/virtual-hdmi/">🌐 Website</a> · <b>🇺🇸 English</b> · <a href="README.pt-BR.md">🇧🇷 Português</a></sub>

<br>

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="assets/demo-still.webp">
  <img src="assets/demo.webp" alt="The app switching a GNOME desktop from 1600×900 to an ultrawide 1600×680, to a tablet's 1180×820 and back, asking each time whether to keep the resolution" width="720">
</picture>

</div>

**Virtual Monitor** makes a free HDMI or DisplayPort output act like a real monitor, so a Linux
machine with no screen plugged in still has a desktop at the resolution you want, ready for VNC,
RDP or Jump Desktop.

## Why

Mini PCs, single-board computers (Raspberry Pi, Orange Pi), servers in a closet and laptops with
the lid closed often run with no monitor. Without one, the graphics card does not know which
resolutions to use, so remote desktop tools get a tiny screen or none at all. An HDMI dummy plug
fixes this in hardware, with a fixed list of resolutions. Virtual Monitor fixes it in software,
with the resolutions you choose.

## How it works

1. It installs an **EDID**, the data a monitor sends to say which resolutions it supports, in the
   kernel. The output then looks connected to a monitor.
2. A small app and a command switch between those resolutions and remember your choice.
3. Any other size gets a new EDID on the spot, without a reboot.

## Requirements

- Linux with GTK 4 and libadwaita 1.5 or newer (Debian 13, Ubuntu 24.04, Fedora 40 or later).
- A free HDMI or DisplayPort output, and sudo (or doas) once, for the setup.
- On NVIDIA, the open kernel modules with `nvidia-drm.modeset=1`.

A virtual machine already has a display with no monitor. To give it a size the hypervisor does not
offer, install the app and use `--size` (or the **Other size** row): on X11 and on wlroots compositors
(sway, Hyprland) the size comes at once; elsewhere it is installed and comes after a reboot.

## Getting started

**1. Install the dependencies**

```sh
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1     # Debian, Ubuntu, Pop!_OS, Armbian
sudo dnf install python3-gobject gtk4 libadwaita            # Fedora
sudo pacman -S python-gobject gtk4 libadwaita               # Arch
```

**2. Install the app**

```sh
curl -fsSL https://gitlab.com/danie1net0/virtual-hdmi/-/raw/master/get.sh | bash
```

This adds **Virtual monitor** to the app menu and the `virtual-monitor` command to
`~/.local/bin`, without sudo. Run the same line to update.

**3. Set up the virtual monitor** (once per machine)

```sh
virtual-monitor --install-edid    # adds the EDID to the boot
virtual-monitor --auto-login      # opens your desktop at boot, since no one is there to log in
sudo reboot
```

After the reboot, connect with your remote desktop tool and pick a resolution.

## Usage

**In the app**, pick a resolution. If you do not press **Keep** within 15 seconds, the previous
one comes back, so a resolution with no picture undoes itself. **Scale** is saved for each
resolution. For a size that is not listed, such as the screen of the computer you connect from,
type it in **Other size** (`2880x1800` for a 15" MacBook).

**In the terminal:**

```sh
virtual-monitor --list                           # outputs and resolutions
virtual-monitor --apply 2560x1080@59.98          # switch and remember
virtual-monitor --apply 1920x1080@60.00 --temp   # switch only
virtual-monitor --next                           # next resolution, for a keyboard shortcut
virtual-monitor --size 2880x1800                 # any size (a new one asks for sudo)
virtual-monitor --scale 1.25                     # current resolution at 125%
```

`virtual-monitor --help` lists every option. The app finds your desktop session by itself, so the
command also works over SSH while you are logged in.

## Supported systems

| | |
|---|---|
| **Desktops** | GNOME, KDE Plasma, Cinnamon, COSMIC (Pop!_OS), sway, Hyprland, niri, X11 (XFCE, MATE, i3) |
| **Boot setups** | GRUB, systemd-boot, kernelstub (Pop!_OS), UKI, U-Boot `extlinux.conf`, Raspberry Pi, Armbian |
| **Auto-login** | GDM, SDDM, LightDM, greetd |

## Good to know

<details>
<summary><b>Resolutions and outputs</b></summary>

<br>

The default resolutions are three ultrawide ones and the iPad Air 11" screen (2360×1640), so Jump
Desktop's Fluid protocol can match it from the tablet. Choose others with
`--modes '2560x1440 1920x1080'`, or in the **Modes** field of the app's **Virtual EDID** page,
whose **Install** button does the same as `--install-edid`. The setup picks a free output, HDMI
first; `--output DP-1` picks another.

</details>

<details>
<summary><b>Auto-login</b></summary>

<br>

Anyone at the machine gets the desktop without a password; remote access keeps its own.
`--auto-login off` undoes it. Logging out ends the session until the next boot, so close the
remote window instead, or open the session again with `sudo systemctl restart display-manager`
(with greetd, `sudo rm -f /run/greetd.run` first). greetd starts no X server, so it needs COSMIC or
a Wayland session.

</details>

<details>
<summary><b>New sizes without a reboot</b></summary>

<br>

A size the output does not list gets a new EDID: the output goes off for two seconds and comes
back with it, and it stays at every boot. The sizes asked for before stay in the EDID too, up to
nine modes, so going back to one needs no password. This needs a driver that lets the kernel's EDID
be replaced (not NVIDIA's own modules) and no kernel lockdown, which Secure Boot turns on in some
distributions. Otherwise, add the size to `--modes` and reboot. With no virtual monitor installed,
xrandr (X11) and wlr-randr (sway, Hyprland) add the size instead, with no password. The header of
[scripts/set-edid.sh](scripts/set-edid.sh) says how to go back to the installed EDID.

</details>

<details>
<summary><b>Scale</b></summary>

<br>

Without a saved scale, tablet-like resolutions such as 2360×1640 get 150% and the others 100%. On
X11, Cinnamon scales as GNOME does, XFCE through its window scaling for the whole part and its font
DPI for the rest, and MATE and i3 do not scale.

</details>

<details>
<summary><b>sway, Hyprland, i3 and other window managers</b></summary>

<br>

A remembered resolution comes back at login through an XDG autostart entry. Window managers that
do not run those need `virtual-monitor --restore` in their own startup config.

</details>

<details>
<summary><b>When it does not work</b></summary>

<br>

`virtual-monitor --list` says why each desktop backend failed. If the driver ignores the EDID, an
HDMI dummy plug does the same job in hardware.

</details>

<details>
<summary><b>Undo, uninstall and versions</b></summary>

<br>

The setup edits the boot files it finds and keeps a `*.before-edid` copy of each; the header of
[scripts/install-edid.sh](scripts/install-edid.sh) says how to undo it. To remove the app, add
`-s -- --uninstall` after `bash` in the install line; to pin a release, put `VERSION=v0.9.0` before
`bash` ([CHANGELOG.md](CHANGELOG.md)). From a clone, `bash install.sh` does the same as the install
line (`--help` lists the options), and `python3 virtual-monitor.py` runs the command.

</details>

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
and runs the app against real GNOME, Cinnamon, KDE, sway and X11 compositors with no screen.
See [AGENTS.md](AGENTS.md) for the code layout and rules.

## License

[MIT](LICENSE). Main repository on [GitLab](https://gitlab.com/danie1net0/virtual-hdmi);
[GitHub](https://github.com/danie1net0/virtual-hdmi) is a mirror.
