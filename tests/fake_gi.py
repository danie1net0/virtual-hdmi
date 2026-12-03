"""
Fake gi, to test the window and the GNOME backend without GTK, libadwaita or DBus.

Each widget keeps what it received (subtitle, children, suffixes, signals) for the
tests to check; signals fire with widget.emit(name, *arguments).
"""

import sys
import types
from dataclasses import dataclass
from xml.etree import ElementTree


def shown_text(text, use_markup):
    """What libadwaita shows of a title or subtitle. With use-markup on, its default, the text is Pango
    markup: its tags and entities go, and text that is not valid markup (a bare & or <) shows blank."""
    if not use_markup or text is None:
        return text

    try:
        return "".join(ElementTree.fromstring(f"<markup>{text}</markup>").itertext())
    except ElementTree.ParseError:
        return ""


class Widget:
    def __init__(self, **properties):
        self.constructor_properties = properties
        self.use_markup = properties.get("use_markup", True)
        self.children = []
        self.suffixes = []
        self.css_classes = []
        self.handlers = {}
        self.toasts = []
        self.responses = []
        self.subtitle = properties.get("subtitle")
        self.label = properties.get("label")
        self.text = ""
        self.active = False
        self.sensitive = True
        self.activatable = False
        self.child = None
        self.content = None
        self.top_bars = []
        self.appearances = {}
        self.presented_on = []
        self.selected = 0
        self.body = properties.get("body")
        self.close_response = None
        self.force_closed = False
        self.model = properties.get("model")

    def connect(self, signal, handler, *arguments):
        self.handlers[signal] = (handler, arguments)

    def emit(self, signal, *extra):
        handler, arguments = self.handlers[signal]
        return handler(self, *extra, *arguments)

    def add(self, child):
        self.children.append(child)

    def remove(self, child):
        self.children.remove(child)

    def add_suffix(self, widget):
        self.suffixes.append(widget)

    def add_css_class(self, name):
        self.css_classes.append(name)

    def add_top_bar(self, bar):
        self.top_bars.append(bar)

    def add_toast(self, toast):
        self.toasts.append(toast)

    def add_response(self, response_id, label):
        self.responses.append((response_id, label))

    def set_response_appearance(self, response_id, appearance):
        self.appearances[response_id] = appearance

    def set_subtitle(self, text):
        self.subtitle = text

    def shown_title(self):
        return shown_text(self.constructor_properties.get("title"), self.use_markup)

    def shown_subtitle(self):
        return shown_text(self.subtitle, self.use_markup)

    def set_label(self, text):
        self.label = text

    def set_text(self, text):
        self.text = text

    def get_text(self):
        return self.text

    def set_active(self, value):
        self.active = value

    def get_active(self):
        return self.active

    def set_sensitive(self, value):
        self.sensitive = value

    def set_activatable(self, value):
        self.activatable = value

    def set_child(self, child):
        self.child = child

    def set_content(self, content):
        self.content = content

    def present(self, parent=None):
        self.presented_on.append(parent)

    def set_selected(self, index):
        """Like GTK, a change of selection fires notify::selected, also when the code makes it."""
        changed = index != self.selected
        self.selected = index
        if changed and "notify::selected" in self.handlers:
            self.emit("notify::selected", "pspec")

    def get_selected(self):
        return self.selected

    def set_model(self, model):
        """Like GTK, a new model selects its first item."""
        self.model = model
        self.set_selected(0)

    def set_body(self, text):
        self.body = text

    def set_close_response(self, response_id):
        self.close_response = response_id

    def force_close(self):
        self.force_closed = True


class ApplicationWindow(Widget):
    def __init__(self, **properties):
        super().__init__(**properties)
        self.presented_dialogs = []

    def present(self, parent=None):
        super().present(parent)
        self.constructor_properties["application"].props.active_window = self

    def emit(self, signal, *extra):
        """Like libadwaita 1.5, whose AdwDialogHost connects to close-request before the app can
        (adw-dialog-host.c, adw-application-window.c): while a dialog is open, closing the window
        closes the topmost dialog instead, with its close response, and stops there (True), so the
        window's own handler does not run."""
        open_dialogs = [dialog for dialog in self.presented_dialogs if not dialog.closed]
        if signal == "close-request" and open_dialogs:
            open_dialogs[-1].close()
            return True

        return super().emit(signal, *extra)


class NavigationView(Widget):
    def __init__(self, **properties):
        super().__init__(**properties)
        self.pushed = []

    def push(self, page):
        self.pushed.append(page)


class AlertDialog(Widget):
    created = []

    def __init__(self, **properties):
        super().__init__(**properties)
        AlertDialog.created.append(self)
        # libadwaita's default close response
        self.close_response = "close"
        self.closed = False

    def present(self, parent=None):
        super().present(parent)
        parent.presented_dialogs.append(self)

    def emit(self, signal, *extra):
        """A response closes the dialog, as a click on its button does."""
        if signal == "response":
            self.closed = True

        return super().emit(signal, *extra)

    def close(self):
        """Escape, or closing the window under it: the dialog closes with its close response, which
        reaches the handler the code connected, if any."""
        self.send_close_response()

    def force_close(self):
        """Like libadwaita 1.5, whose force_close still sends the close response: the dialog closes,
        AdwDialog::closed runs adw_alert_dialog_closed (adw-alert-dialog.c), and only a click on a
        button keeps it from answering a second time. Code that closes a dialog this way must stop
        listening to it first."""
        super().force_close()
        self.send_close_response()

    def send_close_response(self):
        self.closed = True
        if "response" in self.handlers:
            self.emit("response", self.close_response)

    def shown_body(self):
        """The body as libadwaita shows it: plain text, since body-use-markup is off by default; it wraps."""
        return shown_text(self.body, self.constructor_properties.get("body_use_markup", False))


# About what fits on the one line of a toast title in the 520 px window: libadwaita 1.5 cuts a longer
# one with an ellipsis (adw-toast-widget.c, update_title_widget), and its end is lost
TOAST_TITLE_CHARACTERS = 50


class Toast(Widget):
    """Refuses a title that libadwaita would cut, so a long message sent to a toast fails the test."""

    def __init__(self, **properties):
        super().__init__(**properties)
        title = properties["title"]
        if len(title) > TOAST_TITLE_CHARACTERS:
            raise AssertionError(f"A toast cuts a title of {len(title)} characters: {title}")


class Application:
    created = []

    def __init__(self, application_id):
        Application.created.append(self)
        self.application_id = application_id
        self.props = types.SimpleNamespace(active_window=None)
        self.run_arguments = None

    def run(self, command):
        self.run_arguments = command
        self.do_activate()
        return 0


class Image(Widget):
    @classmethod
    def new_from_icon_name(fake_class, name):
        return fake_class(icon_name=name)


class StringList:
    def __init__(self, strings):
        self.strings = strings

    @classmethod
    def new(fake_class, strings):
        return fake_class(list(strings))


class Bytes:
    """GLib.Bytes, which communicate_finish gives for what the command printed."""

    def __init__(self, data):
        self.data = data

    def get_data(self):
        return self.data


def encoded(output):
    """output as bytes: the tests pass text, or bytes that are not UTF-8."""
    if isinstance(output, str):
        return output.encode()

    return output


class GError(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


class Subprocess:
    created = []
    # Programs that are not installed: new() raises, as Gio does
    missing = set()

    def __init__(self, command, flags):
        self.command = command
        self.flags = flags
        self.callback = None
        self.status = 0
        self.output = b""
        self.error = None

    @classmethod
    def new(fake_class, command, flags):
        if command[0] in fake_class.missing:
            raise GError(f"Failed to execute child process “{command[0]}” (No such file or directory)")

        process = fake_class(command, flags)
        fake_class.created.append(process)
        return process

    def communicate_async(self, standard_input, cancellable, callback):
        self.callback = callback

    def communicate_finish(self, result):
        """Like Gio, the merged output as GLib.Bytes, never None (the output is piped), and no stderr."""
        if self.error:
            raise GError(self.error)

        return True, Bytes(encoded(self.output)), None

    def get_exit_status(self):
        return self.status

    def finish(self, status=0, output="", error=None):
        """Simulates the end of the process and calls the communicate_async callback."""
        self.status, self.output, self.error = status, output, error
        self.callback(self, "result")


class DBusProxy:
    """new_for_bus_sync returns DBusProxy.next, which the test sets up; raises if it is an exception."""

    next = None
    calls = []

    @classmethod
    def new_for_bus_sync(fake_class, *arguments):
        fake_class.calls.append(arguments)
        if isinstance(fake_class.next, Exception):
            raise fake_class.next

        return fake_class.next


@dataclass
class Variant:
    """Compares equal to a Variant of the same signature and value, so a test can compare a whole call."""

    signature: str
    value: object


def namespace(name, **attributes):
    module = types.ModuleType(name)
    module.__dict__.update(attributes)
    return module


Gtk = namespace(
    "gi.repository.Gtk",
    Button=type("Button", (Widget,), {}),
    Label=type("Label", (Widget,), {}),
    Image=Image,
    StringList=StringList,
    Window=type("Window", (), {"default_icons": [], "set_default_icon_name": staticmethod(lambda name: Gtk.Window.default_icons.append(name))}),
    Align=types.SimpleNamespace(CENTER="center"),
    displays=[True],
    init_check=lambda: Gtk.displays[0],
)

Adw = namespace(
    "gi.repository.Adw",
    ApplicationWindow=ApplicationWindow,
    Application=Application,
    ToastOverlay=type("ToastOverlay", (Widget,), {}),
    ToolbarView=type("ToolbarView", (Widget,), {}),
    NavigationView=NavigationView,
    NavigationPage=type("NavigationPage", (Widget,), {}),
    HeaderBar=type("HeaderBar", (Widget,), {}),
    PreferencesPage=type("PreferencesPage", (Widget,), {}),
    PreferencesGroup=type("PreferencesGroup", (Widget,), {}),
    ActionRow=type("ActionRow", (Widget,), {}),
    SwitchRow=type("SwitchRow", (Widget,), {}),
    EntryRow=type("EntryRow", (Widget,), {}),
    ComboRow=type("ComboRow", (Widget,), {}),
    Toast=Toast,
    AlertDialog=AlertDialog,
    ResponseAppearance=types.SimpleNamespace(DESTRUCTIVE="destructive", SUGGESTED="suggested"),
    minor_versions=[5],
    get_minor_version=lambda: Adw.minor_versions[0],
)

Gio = namespace(
    "gi.repository.Gio",
    Subprocess=Subprocess,
    SubprocessFlags=types.SimpleNamespace(NONE=0, STDOUT_PIPE=1, STDERR_MERGE=2),
    DBusProxy=DBusProxy,
    BusType=types.SimpleNamespace(SESSION="session"),
    DBusProxyFlags=types.SimpleNamespace(NONE="none", DO_NOT_AUTO_START="do-not-auto-start"),
    DBusCallFlags=types.SimpleNamespace(NONE="none"),
)

GLib = namespace(
    "gi.repository.GLib",
    Error=GError,
    Bytes=Bytes,
    Variant=Variant,
    SOURCE_REMOVE=False,
    SOURCE_CONTINUE=True,
    timeouts=[],
    second_timeouts=[],
    program_names=[],
    set_prgname=lambda name: GLib.program_names.append(name),
    timeout_add=lambda milliseconds, callback: GLib.timeouts.append((milliseconds, callback)),
    timeout_add_seconds=lambda seconds, callback, *data: GLib.second_timeouts.append((seconds, callback, data)),
)

repository = namespace("gi.repository", Adw=Adw, Gio=Gio, GLib=GLib, Gtk=Gtk)
gi = namespace("gi", repository=repository, versions={})
gi.require_version = lambda name, version: gi.versions.__setitem__(name, version)


def install():
    """Puts the fake gi in place of the real one (or of its absence) and clears what was recorded."""
    sys.modules["gi"] = gi
    sys.modules["gi.repository"] = repository
    reset()


def reset():
    AlertDialog.created.clear()
    Application.created.clear()
    Subprocess.created.clear()
    Subprocess.missing.clear()
    DBusProxy.calls.clear()
    DBusProxy.next = None
    GLib.timeouts.clear()
    GLib.second_timeouts.clear()
    GLib.program_names.clear()
    Gtk.Window.default_icons.clear()
    Gtk.displays[0] = True
    Adw.minor_versions[0] = 5
