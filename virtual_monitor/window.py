"""
GTK4/libadwaita window of the Virtual monitor:

  - shows whether the virtual EDID is active at the current boot
  - lists the monitor modes and switches the resolution right away (displays.py); a new mode
    goes back to the previous one after REVERT_SECONDS unless Keep is pressed, in case it shows
    no picture
  - "Remember choice" reapplies the resolution at every login (choice.py)
  - scale of the current mode, saved for each mode size (choice.py)
  - any other size, like the screen of the computer that connects: one the output does not list
    gets a new EDID right away (scripts/set-edid.sh, via pkexec), with no reboot
  - on its own page, opened from the status row, generates a new EDID (edid.py), with a preview
    of the timings, and installs it (scripts/install-edid.sh, via pkexec)
"""

import functools
import shutil
import sys
from dataclasses import dataclass

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from virtual_monitor import choice, displays, edid, edid_setup  # noqa: E402

APPLICATION_ID = "br.app.VirtualMonitor"
ICON_NAME = "virtual-monitor"
EDID_HELP = (
    "The virtual monitor makes a video output work with no monitor plugged in, with these modes: "
    "WIDTHxHEIGHT or WIDTHxHEIGHT@MHz, separated by spaces. Without MHz, the mode takes the standard "
    "clock closest to 60 Hz, which every GPU generates. Takes effect after a reboot."
)
NO_FREE_OUTPUT = "No free video output: every external output has something plugged in"
NO_EXTERNAL_OUTPUT = "No external video output (HDMI, DisplayPort, DVI) for the virtual monitor"
REVERT_SECONDS = 15
# The desktop needs a moment to report a mode it has just set
REFRESH_DELAY_MILLISECONDS = 600
SIZE_HELP = (
    "Any size, like the screen of the computer you connect from: WIDTHxHEIGHT. One that is not in the "
    "list gets a new EDID right away and asks for the administrator password; on X11 with no virtual "
    "monitor, as in a virtual machine, xrandr adds it instead."
)
# pkexec's own exit statuses: 126 when the user dismissed the password prompt, 127 when not authorized,
# and also when no polkit authentication agent runs to ask for the password (sway, labwc, Hyprland,
# a bare X11 session), which pkexec then says
PKEXEC_FAILURES = {126: "Cancelled: the EDID did not change", 127: "Not authorized: the EDID did not change"}
NO_AUTHENTICATION_AGENT = (
    "No polkit authentication agent is running to ask for the administrator password, so the EDID did not "
    "change. Run this in a terminal instead: {command}"
)
WAIT_TO_CLOSE = "Wait for the EDID change to end: closing now would stop it halfway"
INSTALLED = "EDID installed"
RESTART_NOW = "Restart for it to take effect. Restart now?"
RESTART_YOURSELF = "Restart the computer for it to take effect."
# What restarts the computer without root, the first one installed: systemd's, then elogind's on
# distributions without systemd (Void, Alpine, Devuan); with neither, the user restarts it
REBOOT_COMMANDS = (("systemctl", "reboot"), ("loginctl", "reboot"))
SCALES = (("Automatic", None), ("100%", 1.0), ("125%", 1.25), ("150%", 1.5), ("175%", 1.75), ("200%", 2.0))


@dataclass
class PendingMode:
    """A mode applied temporarily, waiting for Keep; without it, previous comes back."""

    dialog: object
    mode: object
    previous: object
    remaining: int = REVERT_SECONDS


@dataclass
class PendingSize:
    """A size whose EDID was just set, waiting for the desktop to list it; text is the size as typed,
    before the listing of the output before the change (edid_setup.listing)."""

    text: str
    timing: object
    previous: object
    before: list
    remaining: int = edid_setup.WAIT_ATTEMPTS


def run_async(command, done):
    """Runs argv without freezing the window and calls done(status, output) at the end, with the exit
    status of the command, or None when it could not run. The output is read as bytes: in a locale
    that is not UTF-8 a script prints other bytes, which the UTF-8 reading of Gio refuses."""
    try:
        process = Gio.Subprocess.new(command, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE)
    except GLib.Error as error:  # the program is not installed
        done(None, error.message)
        return

    def finished(source, result):
        try:
            _succeeded, output, _errors = source.communicate_finish(result)
        except GLib.Error as error:
            done(None, error.message)
            return

        done(source.get_exit_status(), output.get_data().decode(errors="replace"))

    process.communicate_async(None, None, finished)


def edid_text(wanted):
    if not wanted:
        return "not configured at this boot"

    return f"active at boot ({wanted})"


def navigation_page(content, title, tag):
    """A page with its own header bar, which shows the back button on pushed pages."""
    view = Adw.ToolbarView()
    view.add_top_bar(Adw.HeaderBar())
    view.set_content(content)
    return Adw.NavigationPage(child=view, title=title, tag=tag)


def countdown_text(seconds):
    return f"Going back to the previous resolution in {seconds} s."


def timings_text(texts):
    """The timings the EDID would get for these modes, one per line, or why they do not fit."""
    try:
        timings, _data = edid.generate(texts)
    except edid.EdidError as error:
        return f"Invalid: {error}"

    return "\n".join(timing.label() for timing in timings)


def choice_index(choices, value):
    """Position of value in (label, value) choices; 0 (the first) when it is not there."""
    return next((index for index, (_label, choice_value) in enumerate(choices) if choice_value == value), 0)


def percent_text(scale):
    """The scale in whole percent, as GNOME Settings shows Mutter's fractional ones (1.7391 is 174%)."""
    return f"{round(scale * 100)}%"


def offered_scales(mode):
    """Automatic and the scales the desktop supports on mode, which Mutter lists (only whole ones
    without fractional scaling); SCALES when the backend takes any."""
    if not mode.scales:
        return SCALES

    return (SCALES[0], *((percent_text(scale), scale) for scale in mode.scales))


def scale_choices(mode, chosen):
    """The scales offered on mode, and last the chosen scale when it is not one of them (virtual-monitor
    --scale 1.3), so that the row shows it and picking any listed scale is a change; None is Automatic."""
    offered = offered_scales(mode)
    if any(value == chosen for _label, value in offered):
        return offered

    return (*offered, (percent_text(chosen), chosen))


def choice_model(choices):
    return Gtk.StringList.new([label for label, _value in choices])


def combo_row(title, choices):
    return Adw.ComboRow(title=title, model=choice_model(choices), use_markup=False)


def no_output_text():
    """Why there is no output for the EDID: every external one has something plugged in, or there is none."""
    if edid_setup.external_outputs():
        return NO_FREE_OUTPUT

    return NO_EXTERNAL_OUTPUT


def install_subtitle(output):
    if output is None:
        return "No output for the virtual monitor."

    return f"On {output}. Asks for the administrator password."


def no_authentication_agent(status, output):
    """Whether pkexec found no polkit authentication agent: "No authentication agent found", or
    "Error creating textual authentication agent" when it tried one on a terminal there is none of."""
    return status == 127 and "authentication agent" in output


def failure_text(status, output, terminal_command):
    """Why pkexec set-edid.sh or install-edid.sh failed: with no authentication agent, the
    terminal_command that does the same; by pkexec's exit status when the password prompt was
    dismissed or not authorized (it then prints its own error, of no use to the user); else the last
    line the script printed."""
    if no_authentication_agent(status, output):
        return NO_AUTHENTICATION_AGENT.format(command=terminal_command)

    if status in PKEXEC_FAILURES:
        return PKEXEC_FAILURES[status]

    lines = output.strip().splitlines()
    if not lines:
        return f"Failed with exit status {status}: the EDID did not change"

    return f"Failed: {lines[-1]}"


def install_terminal_command(texts):
    """The command that installs the EDID of these modes from a terminal."""
    return f"virtual-monitor --install-edid --modes '{' '.join(texts)}'"


def rate_text(mode):
    """The rate of a mode row; Mutter lists each mode of a monitor with a variable refresh rate (VRR)
    twice, and the row of the copy says it."""
    if not mode.variable_rate:
        return f"{mode.refresh:.2f} Hz"

    return f"{mode.refresh:.2f} Hz, variable rate (VRR)"


def reboot_command():
    """The first of REBOOT_COMMANDS that is installed, or None."""
    return next((command for command in REBOOT_COMMANDS if shutil.which(command[0])), None)


def install_label(installed):
    if installed:
        return "Installed"

    return "Install"


class Window(Adw.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application, title="Virtual monitor", default_width=520, default_height=840)
        self.backend = displays.detect()
        self.mode_rows = []
        self.pending = None
        self.waiting_size = None
        # set-edid.sh or install-edid.sh runs as root: one at a time
        self.running_script = False
        self.scales = SCALES
        self.syncing = False

        # Day to day the window only switches resolutions; the EDID, set once, lives on its own page
        main = Adw.PreferencesPage()
        main.add(self.build_status())
        main.add(self.build_current())
        main.add(self.build_modes())
        main.add(self.build_size())

        edid_page = Adw.PreferencesPage()
        edid_page.add(self.build_edid())

        self.navigation = Adw.NavigationView()
        self.navigation.add(navigation_page(main, "Virtual monitor", "main"))
        self.edid_page = navigation_page(edid_page, "Virtual EDID", "edid")
        self.navigation.add(self.edid_page)

        self.toasts = Adw.ToastOverlay()
        self.toasts.set_child(self.navigation)
        self.set_content(self.toasts)
        self.connect("close-request", self.on_close_request)
        self.connector = self.pick_connector()
        self.refresh()

    def pick_connector(self):
        """The output the window switches; None without a backend, and after a dialog when the display
        tool fails, so the window still opens."""
        if not self.backend:
            return None

        try:
            return displays.pick_connector(self.backend)
        except Exception as error:  # a display tool or DBus failed, as gnome-shell restarting
            self.report(f"Failed: {error}")

    def on_close_request(self, _window):
        """Runs only with no dialog open: libadwaita's dialog host handles close-request first, and while
        a dialog is open, closing the window closes that dialog instead and the window stays. So closing
        while Keep is asked answers Go back, its close response, which goes back to the previous mode.
        Closing ends the app, and with it the pipe the running script prints to: the script would
        die at its next line, under set -e, before the boot image or grub.cfg is rebuilt. While one
        runs the window stays (True), and says why; otherwise it closes (False)."""
        if not self.running_script:
            return False

        self.report(WAIT_TO_CLOSE)
        return True

    def build_status(self):
        group = Adw.PreferencesGroup(title="Status")
        self.display_row = Adw.ActionRow(title="Display", use_markup=False)
        group.add(self.display_row)

        self.edid_row = Adw.ActionRow(title="Virtual EDID", use_markup=False)
        self.edid_row.set_activatable(True)
        self.edid_row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        self.edid_row.connect("activated", self.on_edid_row)
        group.add(self.edid_row)
        return group

    def on_edid_row(self, _row):
        self.navigation.push(self.edid_page)

    def build_current(self):
        group = Adw.PreferencesGroup(title="Current mode", description="Saved for each resolution.")
        self.scale_row = combo_row("Scale", SCALES)
        self.scale_row.connect("notify::selected", self.on_scale)
        group.add(self.scale_row)
        return group

    def build_modes(self):
        self.modes_group = Adw.PreferencesGroup(title="Resolution", description="Tap a mode to switch right away.")
        self.remember = Adw.SwitchRow(title="Remember choice", subtitle="Reapplies the resolution on the next logins.")
        self.remember.set_active(True)
        self.modes_group.add(self.remember)
        return self.modes_group

    def build_size(self):
        group = Adw.PreferencesGroup(title="Other size", description=SIZE_HELP)
        self.size_entry = Adw.EntryRow(title="Size, like 2880x1800", show_apply_button=True)
        self.size_entry.connect("apply", self.on_size)
        group.add(self.size_entry)
        return group

    def build_edid(self):
        group = Adw.PreferencesGroup(description=EDID_HELP)
        self.modes_entry = Adw.EntryRow(title="Modes")
        self.modes_entry.set_text(" ".join(edid.DEFAULT_MODES))
        group.add(self.modes_entry)

        self.timings_row = Adw.ActionRow(title="Timings", use_markup=False)
        self.timings_row.add_css_class("property")
        group.add(self.timings_row)

        self.output = edid_setup.target_output()
        install = Adw.ActionRow(title="Generate and install EDID", subtitle=install_subtitle(self.output), use_markup=False)
        self.install_button = Gtk.Button(valign=Gtk.Align.CENTER)
        self.install_button.add_css_class("suggested-action")
        self.install_button.connect("clicked", self.on_install)
        install.add_suffix(self.install_button)
        group.add(install)

        self.modes_entry.connect("changed", self.update_install_button)
        self.update_install_button()
        return group

    def update_install_button(self, *_arguments):
        texts = self.modes_entry.get_text().split()
        self.timings_row.set_subtitle(timings_text(texts))
        installed = edid.is_installed(texts)
        self.install_button.set_label(install_label(installed))
        self.install_button.set_sensitive(not installed and not self.running_script)

    def toast(self, text):
        """Confirms a switch in a toast, as text is. libadwaita 1.5 shows a toast's title on one line, cut
        with an ellipsis, so a toast only takes a short confirmation; report() shows the rest.
        libadwaita reads titles and subtitles as Pango markup unless told not to, and a typed size or an
        error message with & or < is not valid markup, which shows blank; so toasts and every row that
        shows changing text set use_markup off (Toast has it since libadwaita 1.4, rows since 1.1; the
        window needs ADWAITA_MINOR_VERSION)."""
        self.toasts.add_toast(Adw.Toast(title=text, use_markup=False))

    def report(self, text):
        """Shows a failure, or what the user has to do, in a dialog until it is read: its body wraps,
        where a toast would cut the end of a long message, often the part to act on (the terminal
        command, the --install-edid hint). The body is plain text (body-use-markup is off by default)."""
        self.show_message(Adw.AlertDialog(body=text))

    def show_message(self, dialog):
        """Presents dialog with only OK."""
        dialog.add_response("close", "OK")
        dialog.present(self)

    def refresh(self):
        self.display_row.set_subtitle(self.display_text())
        self.edid_row.set_subtitle(edid_text(displays.command_line_connector()))

        for row in self.mode_rows:
            self.modes_group.remove(row)

        self.mode_rows = []
        self.current = None
        self.add_mode_rows()

        self.update_size_entry()
        self.sync_current()

    def update_size_entry(self):
        """The Other size entry needs an output, and stays off while set-edid.sh or install-edid.sh runs."""
        self.size_entry.set_sensitive(self.connector is not None and not self.running_script)

    def update_script_buttons(self):
        """Install and Other size, which start a root script, stay off while one runs."""
        self.update_install_button()
        self.update_size_entry()

    def run_script(self, command, done):
        """Runs set-edid.sh or install-edid.sh and then done(status, output); the EDID file the
        command took goes once it ends, since the script copies it."""
        self.running_script = True
        self.update_script_buttons()
        run_async(command, functools.partial(self.after_script, done))

    def after_script(self, done, status, output):
        self.running_script = False
        edid_setup.remove_edids()
        self.update_script_buttons()
        done(status, output)

    def listed_modes(self):
        """The modes of the output; [] without one, or after a dialog when the display tool fails."""
        if not self.connector:
            return []

        try:
            return self.backend.modes(self.connector)
        except Exception as error:  # a display tool or DBus failed, as gnome-shell restarting
            self.report(f"Failed: {error}")
            return []

    def add_mode_rows(self):
        for mode in self.listed_modes():
            row = self.mode_row(mode)
            self.modes_group.add(row)
            self.mode_rows.append(row)
            self.remember_current(mode)

    def remember_current(self, mode):
        if mode.current:
            self.current = mode

    def sync_current(self):
        """Shows the scale of the current mode, without applying it again: the one the desktop takes,
        which may support only some (Mutter), and the scales it offers on that mode."""
        self.scale_row.set_sensitive(self.current is not None)
        if self.current is None:
            self.scale_row.set_subtitle("no current mode")
            return

        settings = choice.size_settings(self.current.width, self.current.height)
        scale = self.current.supported_scale(choice.saved_scale(settings, self.current.width, self.current.height))
        chosen = choice.supported_choice(self.current, choice.chosen_scale(settings))
        self.scales = scale_choices(self.current, chosen)
        self.syncing = True
        self.scale_row.set_model(choice_model(self.scales))
        self.scale_row.set_selected(choice_index(self.scales, chosen))
        self.syncing = False
        self.scale_row.set_subtitle(f"{percent_text(scale)} at {self.current.width}×{self.current.height}")

    def display_text(self):
        if not self.backend:
            return "unsupported video environment"

        return f"{self.backend.name} · {self.connector or 'no monitor found'}"

    def mode_row(self, mode):
        row = Adw.ActionRow(title=f"{mode.width}×{mode.height}", subtitle=rate_text(mode), use_markup=False)
        row.set_activatable(True)

        if mode.preferred:
            tag = Gtk.Label(label="default of the EDID", valign=Gtk.Align.CENTER)
            tag.add_css_class("dim-label")
            row.add_suffix(tag)

        if mode.current:
            row.add_suffix(Gtk.Image.new_from_icon_name("object-select-symbolic"))

        row.connect("activated", self.on_mode, mode)
        return row

    def apply(self, mode):
        """Applies mode; on failure says why and returns False."""
        try:
            choice.apply_mode(self.backend, self.connector, mode, False)
        except Exception as error:  # a display tool or DBus refused the mode
            self.report(f"Failed: {error}")
            return False

        GLib.timeout_add(REFRESH_DELAY_MILLISECONDS, self.refresh_once)
        return True

    def on_mode(self, _row, mode):
        """The row's mode found again: a new EDID set from elsewhere may have changed the list, and
        KScreen numbers its modes by position."""
        listed = self.listed_again(mode)
        if listed is None:
            return

        self.switch_to(listed, self.mode_on_screen())

    def switch_to(self, mode, previous):
        """Applies mode and, coming from another mode, asks to keep it. A size still waiting to be
        listed no longer switches: this switch comes after it."""
        self.waiting_size = None
        if not self.apply(mode):
            return

        self.toast(f"{mode.width}×{mode.height} applied")
        if previous is None or previous.identity == mode.identity:
            self.keep(mode)
            return

        self.ask_to_keep(mode, previous)

    def ask_to_keep(self, mode, previous):
        self.close_pending()
        dialog = Adw.AlertDialog(heading="Keep this resolution?", body=countdown_text(REVERT_SECONDS))
        dialog.add_response("revert", "Go back")
        dialog.add_response("keep", "Keep")
        dialog.set_response_appearance("keep", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_close_response("revert")

        self.pending = PendingMode(dialog, mode, previous)
        dialog.connect("response", self.on_keep_response, self.pending)
        GLib.timeout_add_seconds(1, self.count_down, self.pending)
        dialog.present(self)

    def on_keep_response(self, _dialog, response, pending):
        if pending is not self.pending:
            return

        self.pending = None
        if response == "keep":
            self.keep(pending.mode)
            return

        self.go_back(pending)

    def count_down(self, pending):
        if pending is not self.pending:
            return GLib.SOURCE_REMOVE

        pending.remaining -= 1
        if pending.remaining > 0:
            pending.dialog.set_body(countdown_text(pending.remaining))
            return GLib.SOURCE_CONTINUE

        self.close_pending()
        self.go_back(pending)
        return GLib.SOURCE_REMOVE

    def close_pending(self):
        """Closes the dialog of the switch waiting for Keep, if any, which then no longer answers."""
        pending = self.pending
        if pending is None:
            return

        self.pending = None
        pending.dialog.force_close()

    def keep(self, mode):
        """With Remember choice on, makes the mode last past the next login."""
        if not self.remember.get_active():
            return

        try:
            choice.remember_choice(self.backend, self.connector, mode)
        except Exception as error:  # mode.json or the autostart entry cannot be written, or the display tool failed
            self.report(f"Failed: {error}")

    def go_back(self, pending):
        target = self.going_back_to(pending.previous, pending.mode)
        if target is None:
            return

        if self.apply(target):
            self.toast(f"Went back to {target.width}×{target.height} at {target.refresh:.2f} Hz")

    def going_back_to(self, previous, reverted):
        """The mode to go back to, or None after a dialog: previous, or after Other size, whose new EDID
        may not have it, the mode of its size with the closest rate, else the default of the EDID, else
        its first mode. Never the reverted mode: the default of a new EDID is its new size."""
        try:
            modes = self.backend.modes(self.connector)
        except Exception as error:  # a display tool or DBus failed, as gnome-shell restarting
            self.report(f"Failed: {error}")
            return None

        others = [mode for mode in modes if mode.identity != reverted.identity]
        same_size = displays.nearest_rate(others, previous.identity)
        defaults_first = sorted(others, key=lambda mode: not mode.preferred)
        target = same_size or next(iter(defaults_first), None)
        if target is None:
            self.report(f"{previous.width}×{previous.height} is no longer listed; pick a mode")

        return target

    def listed_again(self, mode):
        """The mode of a row as the output lists it now, or None after a dialog, and after listing the
        modes again when it is gone. A new EDID set from elsewhere may no longer have it, or KScreen
        may list it under another id; and kscreen-doctor ends with status 0 on a mode it does not know."""
        try:
            listed = self.backend.find_listed(self.connector, mode.identity)
        except Exception as error:  # a display tool or DBus failed, as gnome-shell restarting
            self.report(f"Failed: {error}")
            return None

        if listed is None:
            self.report(f"{mode.width}×{mode.height} at {mode.refresh:.2f} Hz is no longer listed; pick a mode")
            self.refresh()

        return listed

    def on_scale(self, row, _property_specification):
        """A scale picked by the user; sync_current also changes the selection, and the model."""
        if self.syncing:
            return

        self.apply_scale(self.scales[row.get_selected()][1])

    def apply_scale(self, scale):
        """Applies the current mode again with scale, saved for its size; on failure the row shows the
        scale the size keeps."""
        if self.current is None:
            return

        current = self.mode_on_screen()
        try:
            choice.apply_with_scale(self.backend, self.connector, current, scale, False)
        except Exception as error:  # settings.json cannot be written, or the display refused the scale
            self.report(f"Failed: {error}")
            self.sync_current()
            return

        GLib.timeout_add(REFRESH_DELAY_MILLISECONDS, self.refresh_once)
        self.keep(current)

    def mode_on_screen(self):
        """The current mode read again: the remote desktop client may have switched it since the last refresh."""
        for mode in self.listed_modes():
            if mode.current:
                return mode

        return self.current

    def refresh_once(self):
        self.refresh()
        return GLib.SOURCE_REMOVE

    def on_size(self, row):
        text = row.get_text().strip()
        try:
            timing = edid.parse_mode(text)
        except edid.EdidError as error:
            self.report(f"Invalid size: {error}")
            return

        try:
            modes = self.backend.modes(self.connector)
        except Exception as error:  # a display tool or DBus failed
            self.report(f"Failed: {error}")
            return

        mode = edid_setup.listed_mode(modes, text, timing)
        if mode is not None:
            self.switch_to(mode, self.mode_on_screen())
            return

        self.set_size(text, timing, edid_setup.listing(modes))

    def set_size(self, text, timing, before):
        """Gives the virtual monitor an EDID with the size in text, then waits for the desktop to list
        it; before is the listing of the output now, which the desktop may still show for a moment. A
        virtual machine gets it at the next boot, unless the display tool adds modes."""
        if edid_setup.at_boot(self.backend):
            self.install_size(text, timing)
            return

        try:
            refusal = edid_setup.size_refusal(self.backend, self.connector, f"{timing.width}×{timing.height}")
        except Exception as error:  # a display tool or DBus failed
            self.report(f"Failed: {error}")
            return

        if self.backend.adds_modes and (refusal or edid_setup.virtual_output()):
            self.add_size(timing)
            return

        if refusal:
            self.report(refusal)
            return

        try:
            command = edid_setup.size_command(timing, ["pkexec"])
        except OSError as error:
            self.report(edid_setup.WRITE_FAILED.format(error=error))
            return

        pending = PendingSize(text, timing, self.mode_on_screen(), before)
        self.waiting_size = pending
        self.run_script(command, functools.partial(self.after_size, pending))

    def install_size(self, text, timing):
        """Installs the virtual monitor with the size in text (whose timing is timing) on the virtual
        machine's output, then offers to restart, after which the desktop lists it."""
        try:
            command = edid_setup.boot_size_command(timing, ["pkexec"])
        except OSError as error:
            self.report(edid_setup.WRITE_FAILED.format(error=error))
            return

        self.run_script(command, functools.partial(self.after_install, f"virtual-monitor --size {text}"))

    def add_size(self, timing):
        """Gives the output the size of timing through the display tool (xrandr, wlr-randr), with no
        EDID or password, and switches to it."""
        previous = self.mode_on_screen()
        try:
            mode = edid_setup.add_size(self.backend, self.connector, timing)
        except Exception as error:  # xrandr refused the mode
            self.report(f"Failed: {error}")
            return

        if mode is None:
            self.report(f"The desktop does not list {timing.width}×{timing.height}")
            return

        self.switch_to(mode, previous)

    def after_size(self, pending, status, output):
        if status != 0:
            self.report(failure_text(status, output, f"virtual-monitor --size {pending.text}"))
            return

        GLib.timeout_add(edid_setup.WAIT_MILLISECONDS, functools.partial(self.wait_for_size, pending))

    def wait_for_size(self, pending):
        """Checks again until the desktop lists the size, then switches to it; stops when the user
        switched to another mode or size meanwhile, and after a dialog when the desktop fails other
        than by the output being away (Mutter's DBus, as gnome-shell restarting)."""
        if pending is not self.waiting_size:
            return GLib.SOURCE_REMOVE

        try:
            modes = edid_setup.listed_modes(self.backend, self.connector)
        except Exception as error:  # an exception left in a GLib callback would stop the wait silently
            self.report(f"Failed: {error}")
            return GLib.SOURCE_REMOVE

        mode = edid_setup.new_size_mode(modes, pending.timing, pending.before, pending.remaining == 1)
        if mode is not None:
            self.switch_to(mode, pending.previous)
            return GLib.SOURCE_REMOVE

        pending.remaining -= 1
        if pending.remaining > 0:
            return GLib.SOURCE_CONTINUE

        self.report(f"The desktop does not list {pending.timing.width}×{pending.timing.height}")
        self.refresh()
        return GLib.SOURCE_REMOVE

    def on_install(self, _button):
        if self.output is None:
            self.report(no_output_text())
            return

        texts = self.modes_entry.get_text().split()
        try:
            path = edid_setup.write_edid(texts)
        except edid.EdidError as error:
            self.report(f"Invalid EDID: {error}")
            return
        except OSError as error:
            self.report(edid_setup.WRITE_FAILED.format(error=error))
            return

        command = edid_setup.install_command(path, self.output, ["pkexec"])
        self.run_script(command, functools.partial(self.after_install, install_terminal_command(texts)))

    def after_install(self, terminal_command, status, output):
        if status != 0:
            self.report(failure_text(status, output, terminal_command))
            return

        command = reboot_command()
        if command is None:
            self.show_message(Adw.AlertDialog(heading=INSTALLED, body=RESTART_YOURSELF))
            return

        self.ask_to_reboot(command)

    def ask_to_reboot(self, command):
        """Offers to restart with command, run without sudo: logind decides, and polkit may ask for a password."""
        dialog = Adw.AlertDialog(heading=INSTALLED, body=RESTART_NOW)
        dialog.add_response("later", "Later")
        dialog.add_response("reboot", "Restart")
        dialog.set_response_appearance("reboot", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", self.on_reboot_response, command)
        dialog.present(self)

    def on_reboot_response(self, _dialog, response, command):
        if response != "reboot":
            return

        run_async(command, self.after_reboot)

    def after_reboot(self, status, output):
        if status == 0:
            return

        self.report(f"Could not restart ({output.strip()}); restart the computer yourself")


class VirtualMonitorApplication(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APPLICATION_ID)

    def do_activate(self):
        (self.props.active_window or Window(self)).present()


# Adw.AlertDialog came in libadwaita 1.5; SwitchRow, ToolbarView and NavigationView in 1.4
ADWAITA_MINOR_VERSION = 5
OLD_ADWAITA = (
    "The window needs libadwaita 1.{needed} or newer, and this system has 1.{found}. Update it, or use the "
    "terminal options (virtual-monitor --help)."
)
NO_DISPLAY = (
    "No graphical session to open the window in. Log in to the desktop, or use the terminal options "
    "(virtual-monitor --help)."
)


def run():
    found = Adw.get_minor_version()
    if found < ADWAITA_MINOR_VERSION:
        print(OLD_ADWAITA.format(needed=ADWAITA_MINOR_VERSION, found=found), file=sys.stderr)
        return 1

    if not Gtk.init_check():
        print(NO_DISPLAY, file=sys.stderr)
        return 1

    # The panel matches the window to the launcher by its class and icon name.
    GLib.set_prgname(ICON_NAME)
    Gtk.Window.set_default_icon_name(ICON_NAME)
    return VirtualMonitorApplication().run([])
