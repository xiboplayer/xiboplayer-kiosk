"""The pages of the assistant. They show things and call back; they decide nothing."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango  # noqa: E402

from ..i18n import _, ngettext
from . import qr, texts
from .checks import Line, State
from .cms_client import MAX_ITEMS, MAX_MESSAGE, DisplayState, Programme, is_pin
from .flow import DEFAULT_SECONDS, Result, Step, last_days
from .stick import Found, StickFile
from .thumbnails import Thumbnail
from .udisks import Volume

THUMBNAIL = 96
SECONDS_OFFERED = (5, 10, 15, 20, 30, 60)
_ICONS = {"image": "image-x-generic-symbolic", "video": "video-x-generic-symbolic", "pdf": "x-office-document-symbolic"}


def _label(text: str = "", *classes: str, **properties) -> Gtk.Label:
    label = Gtk.Label(label=text, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, **properties)
    for name in classes:
        label.add_css_class(name)
    return label


def _button(text: str, call: Callable[[], None], *classes: str) -> Gtk.Button:
    button = Gtk.Button(label=text)
    button.connect("clicked", lambda _b: call())
    for name in classes:
        button.add_css_class(name)
    return button


# Ubuntu 24.04 has libadwaita 1.5, without the two widgets below.
def _spinner(size: int, **properties) -> Gtk.Widget:
    if hasattr(Adw, "Spinner"):
        return Adw.Spinner(height_request=size, width_request=size, **properties)
    return Gtk.Spinner(height_request=size, width_request=size, spinning=True, **properties)


def _button_box() -> Gtk.Widget:
    if hasattr(Adw, "WrapBox"):
        return Adw.WrapBox(child_spacing=6, line_spacing=6)
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, halign=Gtk.Align.START)


def _row(title: str, subtitle: str = "", icon: str = "", **properties) -> Adw.ActionRow:
    """A line of a list; names of files and displays are never read as markup."""
    row = Adw.ActionRow(use_markup=False, title=title, subtitle=subtitle, title_lines=0, subtitle_lines=0, **properties)
    if icon:
        row.add_prefix(Gtk.Image(icon_name=icon, pixel_size=24))
    return row


def _choice_row(title: str, choices: Sequence[str]) -> Adw.ComboRow:
    """A line with a list to choose from; a plain one would cut the texts at 20 letters."""
    row = Adw.ComboRow(title=title, model=Gtk.StringList.new(choices))

    def factory(marked: bool) -> Gtk.SignalListItemFactory:
        def setup(_factory: Gtk.ListItemFactory, item: Gtk.ListItem) -> None:
            box = Gtk.Box(spacing=12)
            box.append(Gtk.Label(xalign=0, hexpand=True))
            box.append(Gtk.Image(icon_name="object-select-symbolic", visible=marked))
            item.set_child(box)

        def show_mark(item: Gtk.ListItem) -> None:
            item.get_child().get_last_child().set_opacity(item.get_position() == row.get_selected())

        def bind(_factory: Gtk.ListItemFactory, item: Gtk.ListItem) -> None:
            item.get_child().get_first_child().set_label(item.get_item().get_string())
            item.mark = row.connect("notify::selected", lambda *_a: show_mark(item))
            show_mark(item)
        made = Gtk.SignalListItemFactory()
        made.connect("setup", setup)
        made.connect("bind", bind)
        made.connect("unbind", lambda _factory, item: row.disconnect(item.mark))
        return made
    row.set_factory(factory(marked=False))
    row.set_list_factory(factory(marked=True))
    return row


def _programme_row(programme: Programme) -> Adw.ActionRow:
    row = _row(texts.about_programme(programme, datetime.now().astimezone()),
               ", ".join(item.name for item in programme.items), focusable=False)
    row.set_subtitle_lines(2)
    return row


def _opens(row: Adw.ActionRow, call: Callable[[], None]) -> Adw.ActionRow:
    row.set_activatable(True)
    row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
    row.connect("activated", lambda _r: call())
    return row


class Page(Adw.NavigationPage):
    """A page with its content in a column of ``width``, and buttons under it."""

    width = 460  # of what it shows; the window has two sizes
    wide = False

    def __init__(self, title: str, room: tuple[int, int], *, buttons: Iterable[Gtk.Widget] = ()):
        super().__init__(title=title)
        self.room = room
        self.first: Gtk.Widget | None = None  # has the keyboard when the page opens
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, vexpand=True, valign=Gtk.Align.CENTER,
                            margin_top=12, margin_bottom=24, margin_start=24, margin_end=24)
        width = min(self.width, room[0])
        self._scroll = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True,
            child=Adw.Clamp(maximum_size=width, tightening_threshold=width, child=self.body))
        toolbar = Adw.ToolbarView(content=self._scroll)
        # Without the button to minimise: there is no way back from that here.
        toolbar.add_top_bar(Adw.HeaderBar(decoration_layout=":close"))
        self.buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER, margin_top=12, margin_bottom=18,
                               margin_start=24, margin_end=24)
        for button in buttons:
            self._add_button(button)
        self._can_talk = False
        self._talk = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER, width_request=width - 48, margin_top=12,
                             margin_start=24, margin_end=24, visible=False)
        toolbar.add_bottom_bar(self._talk)
        toolbar.add_bottom_bar(self.buttons)
        self.buttons.set_visible(self.buttons.get_first_child() is not None)
        self.set_child(toolbar)
        self.connect("shown", self._on_shown)

    def _add_button(self, button: Gtk.Widget) -> None:
        button.add_css_class("pill")
        self.buttons.append(button)
        self.buttons.set_visible(True)

    def offer_talk(self, hint: str, on_say: Callable[[str], None]) -> None:
        """A field above the buttons, to say what is wanted instead of choosing it."""
        entry = Gtk.Entry(placeholder_text=hint, max_length=MAX_MESSAGE, hexpand=True)
        entry.update_property([Gtk.AccessibleProperty.LABEL], [hint])
        send = Gtk.Button(icon_name="go-next-symbolic", sensitive=False, tooltip_text=_("Send"),
                          css_classes=["suggested-action", "circular"])

        def say(_widget: Gtk.Widget) -> None:
            text = entry.get_text().strip()
            if text:
                entry.set_text("")
                on_say(text)
        entry.connect("changed", lambda _e: send.set_sensitive(bool(entry.get_text().strip())))
        entry.connect("activate", say)
        send.connect("clicked", say)
        self._talk.append(entry)
        self._talk.append(send)
        self._entry_to_talk = entry
        self._talk.set_margin_bottom(0 if self.buttons.get_visible() else 18)
        self._can_talk = True
        self._talk.set_visible(True)

    def no_talk(self) -> None:
        self._can_talk = False
        self._talk.set_visible(False)

    def _on_shown(self, _page: Adw.NavigationPage) -> None:
        if self.first:
            self.first.grab_focus()
            self.first = None  # later the page itself knows where it was


class MessagePage(Page):
    """One thing to say, and what can be done now."""

    def __init__(self, title: str, room: tuple[int, int], *, icon: str, text: str,
                 actions: Sequence[tuple[str, Callable[[], None]]] = (), more: Gtk.Widget | None = None):
        buttons = [_button(name, call) for name, call in actions]
        super().__init__(title, room, buttons=buttons)
        self.body.append(Gtk.Image(icon_name=icon, pixel_size=64))
        self.body.append(_label(title, "title-2", justify=Gtk.Justification.CENTER))
        if text:
            self.body.append(_label(text, justify=Gtk.Justification.CENTER))
        if more:
            self.body.append(more)
        if buttons:
            buttons[0].add_css_class("suggested-action")
            self.first = buttons[0]


class WaitPage(Page):
    def __init__(self, title: str, room: tuple[int, int]):
        super().__init__(title, room)
        self.body.append(_spinner(48))
        self.body.append(_label(title, "title-4", justify=Gtk.Justification.CENTER))


class PinPage(Page):
    """The only thing that a passer-by gets to see."""


    def __init__(self, room: tuple[int, int], on_pin: Callable[[str], None]):
        super().__init__(_("Add content"), room)
        self._on_pin = on_pin
        self._locked_until = 0.0
        self._timer = 0
        self.body.append(_label(_("Enter PIN"), "title-2"))
        self._entry = Gtk.Entry(visibility=False, max_length=8, xalign=0.5, halign=Gtk.Align.CENTER, width_chars=10,
                                input_purpose=Gtk.InputPurpose.PIN)
        self._entry.add_css_class("title-2")
        self._entry.connect("changed", self._on_changed)
        self._entry.connect("activate", lambda _e: self._send())
        self._entry.update_property([Gtk.AccessibleProperty.LABEL], [_("Enter PIN")])
        self.body.append(self._entry)
        self._message = _label("", "error", justify=Gtk.Justification.CENTER, visible=False)
        self.body.append(self._message)
        # For a mouse or a touch screen; the keyboard does not stop at these keys.
        self._keys = Gtk.Grid(row_spacing=6, column_spacing=6, halign=Gtk.Align.CENTER)
        for place, digit in enumerate("123456789"):
            self._add_key(place, Gtk.Label(label=digit), digit, lambda digit=digit: self._type(digit))
        self._add_key(9, Gtk.Image(icon_name="edit-clear-symbolic"), _("Delete"),
                      lambda: self._entry.set_text(self._entry.get_text()[:-1]))
        self._add_key(10, Gtk.Label(label="0"), "0", lambda: self._type("0"))
        self._enter = self._add_key(11, Gtk.Image(icon_name="object-select-symbolic"), _("Continue"), self._send)
        self._enter.add_css_class("suggested-action")
        self._enter.set_sensitive(False)
        self.body.append(self._keys)
        self.first = self._entry
        self.connect("hidden", lambda _p: self._entry.set_text(""))

    def _add_key(self, place: int, child: Gtk.Widget, name: str, call: Callable[[], None]) -> Gtk.Button:
        button = Gtk.Button(child=child, focusable=False, width_request=72, height_request=48)
        button.update_property([Gtk.AccessibleProperty.LABEL], [name])
        button.connect("clicked", lambda _b: call())
        self._keys.attach(button, place % 3, place // 3, 1, 1)
        return button

    def _type(self, digit: str) -> None:
        self._entry.set_text(self._entry.get_text() + digit)
        self._entry.set_position(-1)

    def _on_changed(self, entry: Gtk.Entry) -> None:
        text = entry.get_text()
        digits = "".join(c for c in text if c.isascii() and c.isdigit())
        if digits != text:
            entry.set_text(digits)
            entry.set_position(-1)
            return
        self._enter.set_sensitive(is_pin(digits))
        if digits and not self._timer:
            self._message.set_visible(False)

    def _send(self) -> None:
        pin = self._entry.get_text()
        if is_pin(pin):
            self._set_busy(True)
            self._on_pin(pin)
        elif pin:
            self._say(_("The PIN has 4 to 8 digits."))

    def _set_busy(self, busy: bool) -> None:
        self._entry.set_sensitive(not busy)
        self._keys.set_sensitive(not busy)

    def _say(self, text: str) -> None:
        self._message.set_label(text)
        self._message.set_visible(True)

    def refuse(self, text: str) -> None:
        self._set_busy(False)
        self._entry.set_text("")
        self._say(text)
        self._entry.grab_focus()

    def lock(self, wait: float) -> None:
        """Nothing can be typed until the CMS accepts a PIN again."""
        self._entry.set_text("")
        self._set_busy(True)
        self._locked_until = time.monotonic() + wait
        self._say(texts.minutes_left(wait))
        if not self._timer:
            self._timer = GLib.timeout_add_seconds(1, self._count_down)

    def _count_down(self) -> bool:
        wait = self._locked_until - time.monotonic()
        if wait > 0 and self.get_root():
            self._say(texts.minutes_left(wait))
            return True
        self._timer = 0
        self._message.set_visible(False)
        self._set_busy(False)
        self._entry.grab_focus()
        return False


class HomePage(Page):
    width, wide = 600, True

    def __init__(self, room: tuple[int, int], *, on_stick: Callable[[Volume], None], on_phone: Callable[[], None],
                 on_check: Callable[[], None], on_remove: Callable[[], None]):
        super().__init__(_("This screen"), room)
        self._on_stick, self._on_remove = on_stick, on_remove
        self._add = Adw.PreferencesGroup(title=_("Add content"))
        self._no_stick = _row(_("USB stick"), _("Plug in a stick with pictures, videos or PDFs."),
                              "drive-harddisk-usb-symbolic", focusable=False)
        self._sticks: dict[tuple[str, str], Gtk.Widget] = {}
        self._rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        self._rows.append(self._no_stick)
        self._phone = _opens(_row(_("Use a phone"), _("Send pictures and videos from a phone, with a QR code."),
                                  "phone-symbolic"), on_phone)
        self._rows.append(self._phone)
        self._add.add(self._rows)
        self.body.append(self._add)
        self._shown = Adw.PreferencesGroup(title=_("Added at this screen"), visible=False)
        self._shown_row: Adw.ActionRow | None = None
        self.body.append(self._shown)
        check = Adw.PreferencesGroup()
        check.add(_opens(_row(_("Check this screen"), _("Network, CMS, player and resolution."),
                              "emblem-system-symbolic"), on_check))
        self.body.append(check)
        self.first = self._phone

    def show_sticks(self, volumes: Sequence[Volume]) -> None:
        """Only the rows of sticks that come or go change: Tab goes on from the others."""
        focus = self.get_root() and self.get_root().get_focus()
        now = {(volume.path, volume.label): volume for volume in volumes}  # being mounted makes no other stick
        for stick in [stick for stick in self._sticks if stick not in now]:
            row = self._sticks.pop(stick)
            if focus and (focus is row or focus.is_ancestor(row)):
                self._phone.grab_focus()  # the keyboard goes on from a row that is still there
            self._rows.remove(row)
        for place, (stick, volume) in enumerate(now.items()):
            if stick not in self._sticks:
                row = self._sticks[stick] = _opens(
                    _row(volume.label or _("USB stick"), _("USB stick with pictures, videos or PDFs"),
                         "drive-harddisk-usb-symbolic"), lambda volume=volume: self._on_stick(volume))
                self._rows.insert(row, place)
        self._no_stick.set_visible(not volumes)

    def show_state(self, state: DisplayState) -> None:
        if self._shown_row:
            self._shown.remove(self._shown_row)
            self._shown_row = None
        programme = state.programme
        self._shown.set_visible(bool(programme and programme.items))
        self._talk.set_visible(self._can_talk and self._shown.get_visible())
        if programme and programme.items:
            self._shown_row = _programme_row(programme)
            remove = _button(_("Remove"), self._on_remove, "destructive-action")
            remove.set_valign(Gtk.Align.CENTER)
            self._shown_row.add_suffix(remove)
            self._shown.add(self._shown_row)


class FilesPage(Page):
    """What is on the stick; everything that can be shown is marked."""

    width, wide = 760, True

    def __init__(self, room: tuple[int, int], found: Found, max_bytes: int, screen: tuple[int, int],
                 on_next: Callable[[list[StickFile]], None]):
        self._next = _button(_("Next"), lambda: on_next(self.chosen()), "suggested-action")
        self._all = _button("", self._mark_all)
        super().__init__(_("Content found"), room, buttons=[self._all, self._next])
        self.body.set_valign(Gtk.Align.START)
        self._checks: list[tuple[StickFile, Gtk.CheckButton]] = []  # the first ones are marked, as many as fit
        self._pictures: dict[StickFile, Gtk.Box] = {}
        usable = [file for file in found.files if not file.problem or file.problem.can_choose]
        unusable = [file for file in found.files if file.problem and not file.problem.can_choose]
        self._count = _label("", "dim-label", xalign=0)
        self.body.append(self._count)
        group = Adw.PreferencesGroup()
        for file in usable:
            row = self._file_row(file, texts.about_file(file, max_bytes, screen))
            check = Gtk.CheckButton(active=len(self._checks) < MAX_ITEMS, focusable=False, valign=Gtk.Align.CENTER)
            check.connect("toggled", lambda _c: self._recount())
            row.add_prefix(check)
            row.set_activatable_widget(check)
            if file.problem:
                row.add_suffix(Gtk.Image(icon_name="dialog-warning-symbolic", css_classes=["warning"]))
            self._checks.append((file, check))
            group.add(row)
        self.body.append(group)
        if unusable:
            others = Adw.PreferencesGroup(title=_("These cannot be shown"))
            for file in unusable:
                row = self._file_row(file, texts.about_file(file, max_bytes, screen))
                row.add_css_class("dim-label")
                others.add(row)
            self.body.append(others)
        if found.cut:
            self.body.append(_label(_("There is more on the stick than what is listed here. "
                                      "Put the files for this screen in the first folder."), "dim-label", xalign=0))
        self._recount()
        self.first = self._next

    def _file_row(self, file: StickFile, text: str) -> Adw.ActionRow:
        row = _row(file.name, text)
        row.set_title_lines(2)
        picture = Gtk.Box(width_request=THUMBNAIL, height_request=THUMBNAIL * 9 // 16, margin_top=6, margin_bottom=6,
                          hexpand=False)  # or the row would share its width with the picture
        icon = Gtk.Image(icon_name=_ICONS.get(file.info.kind, "text-x-generic-symbolic"), pixel_size=32, hexpand=True)
        picture.append(icon)
        self._pictures[file] = picture
        row.add_prefix(picture)
        return row

    def show_thumbnail(self, file: StickFile, made: Thumbnail | None) -> None:
        if made is None:
            return
        texture = Gdk.MemoryTexture.new(made.width, made.height, Gdk.MemoryFormat.R8G8B8A8,
                                        GLib.Bytes.new(made.rgba), made.width * 4)
        box = self._pictures[file]
        box.remove(box.get_first_child())
        box.append(Gtk.Picture(paintable=texture, content_fit=Gtk.ContentFit.CONTAIN, can_shrink=True, hexpand=True,
                               height_request=THUMBNAIL * 9 // 16, width_request=THUMBNAIL))

    def chosen(self) -> list[StickFile]:
        return [file for file, check in self._checks if check.get_active()]

    def _mark_all(self) -> None:
        mark = MAX_ITEMS if len(self.chosen()) < min(len(self._checks), MAX_ITEMS) else 0
        for index, (_file, check) in enumerate(self._checks):
            check.set_active(index < mark)

    def _recount(self) -> None:
        count, total = len(self.chosen()), len(self._checks)
        text = ngettext("{marked} of {count} file is marked.", "{marked} of {count} files are marked.",
                        total).format(marked=count, count=total)
        if total > MAX_ITEMS:
            text += " " + _("{limit} at most can be shown.").format(limit=MAX_ITEMS)
        self._count.set_label(text)
        self._next.set_sensitive(0 < count <= MAX_ITEMS)
        self._talk.set_sensitive(0 < count <= MAX_ITEMS)
        self._all.set_label(_("Mark none") if count >= min(total, MAX_ITEMS) else
                            _("Mark the first {limit}").format(limit=MAX_ITEMS) if total > MAX_ITEMS else _("Mark all"))
        self._all.set_visible(total > 1)


class ChoicesPage(Page):
    """The three questions, with answers that are right most of the time."""

    width, wide = 600, True

    def __init__(self, room: tuple[int, int], files: Sequence[StickFile], state: DisplayState,
                 on_show: Callable[[str, int, datetime | None], None]):
        show = _button(_("Show now"), self._go, "suggested-action")
        super().__init__(_("How to show it"), room, buttons=[show])
        self._on_show = on_show
        programme = state.programme if state.programme and state.programme.items else None
        now = datetime.now().astimezone()

        group = Adw.PreferencesGroup(title=_("What is on the screen now"))
        self._replace = Gtk.CheckButton(active=True, focusable=False, valign=Gtk.Align.CENTER)
        self._add = Gtk.CheckButton(group=self._replace, focusable=False, valign=Gtk.Align.CENTER)
        adding = _("These files are shown together with the ones added before.") if programme else \
            _("The present content stays, and these files alternate with it.")
        fits = not programme or len(programme.items) + len(files) <= MAX_ITEMS
        if not fits:
            adding = _("There is no room: {limit} files at most can be shown.").format(limit=MAX_ITEMS)
        for check, title, text in (
                (self._replace, _("Replace it"), _("Only these files are shown.")),
                (self._add, _("Add to it"), adding)):
            row = _row(title, text)
            row.add_prefix(check)
            row.set_activatable_widget(check)
            row.set_sensitive(fits or check is self._replace)
            group.add(row)
        self.body.append(group)

        group = Adw.PreferencesGroup()
        self._seconds = _choice_row(_("Each picture stays"), [texts.seconds(count) for count in SECONDS_OFFERED])
        self._seconds.set_selected(SECONDS_OFFERED.index(DEFAULT_SECONDS))
        self._seconds.set_visible(any(file.info.kind == "image" for file in files))
        group.add(self._seconds)
        current = programme.until if programme else None
        self._days = last_days(now, current)
        self._until = _choice_row(_("It stays on the screen"), [texts.until(day, now) for day in self._days])
        group.add(self._until)
        self.body.append(group)
        if current:
            # What is added goes together with the rest, and so does its end.
            self._add.connect("toggled", lambda check: self._until.set_selected(
                self._days.index(current) if check.get_active() and current in self._days else 0))
        self.first = show

    def _go(self) -> None:
        self._on_show("replace" if self._replace.get_active() else "add",
                      SECONDS_OFFERED[self._seconds.get_selected()], self._days[self._until.get_selected()])


class ProgressPage(Page):
    def __init__(self, room: tuple[int, int], on_cancel: Callable[[], None]):
        self._cancel = _button(_("Cancel"), self.stop)
        super().__init__(_("Sending"), room, buttons=[self._cancel])
        self.set_can_pop(False)
        self._on_cancel = on_cancel
        self._stopping = False
        self._title = _label(_("Sending the files…"), "title-2", justify=Gtk.Justification.CENTER)
        self._bar = Gtk.ProgressBar()
        self._note = _label(_("The present content stays on the screen until everything is there."),
                            justify=Gtk.Justification.CENTER)
        self._stick = _label(_("You can remove the USB stick."), "success", visible=False)
        for widget in (self._title, self._bar, self._note, self._stick):
            self.body.append(widget)
        self.first = self._cancel

    def stop(self) -> None:
        if not self._cancel.get_sensitive():
            return
        self._stopping = True
        self._cancel.set_sensitive(False)
        self._title.set_label(_("Stopping…"))
        self._on_cancel()

    def show_step(self, step: Step) -> None:
        self._bar.set_fraction(min(1.0, step.fraction))
        if self._stopping:
            return
        if step.files_sent:
            self._cancel.set_sensitive(False)
            self._title.set_label(_("Putting it on the screen…"))
        else:
            self._title.set_label(_("Sending {number} of {count}").format(number=step.number, count=step.count))
        self._note.set_label(_("The connection was lost. Trying again…") if step.waiting else
                             _("The present content stays on the screen until everything is there."))

    def stick_is_free(self) -> None:
        self._stick.set_visible(True)


def refused_list(result: Result, max_bytes: int) -> Gtk.Widget | None:
    if not result.refused:
        return None
    group = Adw.PreferencesGroup(title=_("Not added"))
    for file, code in result.refused:
        group.add(_row(file.name, texts.about_refused(code, max_bytes)))
    return group


class ChatPage(Page):
    """What was said and answered, and what is on the screen after it."""

    width, wide = 600, True

    def __init__(self, room: tuple[int, int], *, on_say: Callable[[str], None], on_undo: Callable[[], None],
                 on_close: Callable[[], None]):
        self._undo = _button(_("Undo"), on_undo)
        self._undo.set_visible(False)
        super().__init__(_("Add content"), room, buttons=[self._undo, _button(_("Close"), on_close)])
        self.body.set_valign(Gtk.Align.END)
        self._lines = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self._waits = _spinner(32, halign=Gtk.Align.START)
        self._choices = _button_box()
        self._now = Adw.PreferencesGroup(title=_("Added at this screen"))
        self._now_row: Adw.ActionRow | None = None
        for widget in (self._lines, self._waits, self._choices, self._now):
            self.body.append(widget)
        self.offer_talk(_("Tell me what you want"), on_say)
        self.first = self._entry_to_talk
        # The newest line is the one to see.
        self._scroll.get_vadjustment().connect("changed", lambda a: a.set_value(a.get_upper()))

    def _line(self, text: str, mine: bool) -> None:
        """Plain text in any case: the answer comes from outside."""
        label = _label(text, *(["accent"] if mine else []), xalign=0, margin_top=9, margin_bottom=9, margin_start=12,
                       margin_end=12)
        box = Gtk.Box(css_classes=["card"], halign=Gtk.Align.END if mine else Gtk.Align.START,
                      margin_start=48 if mine else 0, margin_end=0 if mine else 48)
        box.append(label)
        self._lines.append(box)

    def wait(self, text: str, note: str = "") -> None:
        """This was said, and the answer takes a moment."""
        self._line(text, mine=True)
        if note:
            self._lines.append(_label(note, "dim-label", xalign=0))
        self._set_waiting(True)

    def answer(self, text: str, programme: Programme | None, choices: Iterable[tuple[str, Callable[[], None]]] = (),
               *, undo: bool = False, more: Gtk.Widget | None = None) -> None:
        self._line(text, mine=False)
        if more:
            self._lines.append(more)
        while old := self._choices.get_first_child():
            self._choices.remove(old)
        for name, call in choices:
            self._choices.append(_button(name, call))
        self._undo.set_visible(undo)
        if self._now_row:
            self._now.remove(self._now_row)
        self._now_row = _programme_row(programme) if programme and programme.items else \
            _row(_("Nothing was added at this screen."))
        self._now.add(self._now_row)
        self._set_waiting(False)
        if not self.first:
            self._entry_to_talk.grab_focus()

    def _set_waiting(self, waiting: bool) -> None:
        self._waits.set_visible(waiting)
        self._now.set_visible(not waiting)
        self._choices.set_visible(not waiting and self._choices.get_first_child() is not None)
        self._talk.set_sensitive(not waiting)
        self._undo.set_sensitive(not waiting)


class PhonePage(Page):
    def __init__(self, room: tuple[int, int], rows: list[list[bool]], expires: datetime | None):
        super().__init__(_("Use a phone"), room)
        side, data = qr.pixels(rows, min(360, room[1] - 200))
        texture = Gdk.MemoryTexture.new(side, side, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(data), side * 3)
        picture = Gtk.Picture(paintable=texture, can_shrink=False, halign=Gtk.Align.CENTER)
        picture.set_alternative_text(_("QR code"))
        self.body.append(picture)
        self.body.append(_label(_("Point the camera of the phone at the code and open the page. "
                                  "It asks for the same PIN."), justify=Gtk.Justification.CENTER))
        if expires:
            self.body.append(_label(_("The code works until {time}.").format(time=f"{expires.astimezone():%H:%M}"),
                                    "dim-label"))


class CheckPage(Page):
    width, wide = 680, True
    _LOOKS = {State.GOOD: ("object-select-symbolic", "success"), State.LOOK: ("dialog-warning-symbolic", "warning"),
              State.BAD: ("dialog-error-symbolic", "error"), State.LATER: ("dialog-question-symbolic", "dim-label")}

    def __init__(self, room: tuple[int, int], on_again: Callable[[], None], on_panel: Callable[[str], None]):
        self._again = _button(_("Check again"), on_again)
        super().__init__(_("Check this screen"), room, buttons=[self._again])
        self._on_panel = on_panel
        self._rows: dict[str, tuple[Gtk.Widget, str]] = {}
        self._group = Adw.PreferencesGroup()
        self.body.append(self._group)
        self._spinner = _spinner(32)
        self.body.append(self._spinner)
        self.first = self._again

    def start(self) -> None:
        self._again.set_sensitive(False)
        self._spinner.set_visible(True)
        for row, _panel in self._rows.values():
            self._group.remove(row)
        self._rows.clear()

    def show_line(self, line: Line) -> None:
        said = {State.GOOD: _("Good"), State.LOOK: _("Look at this"), State.BAD: _("To be solved"),
                State.LATER: _("Not known yet")}[line.state]
        icon, style = self._LOOKS[line.state]
        image = Gtk.Image(icon_name=icon, pixel_size=24, tooltip_text=said, css_classes=[style])
        image.update_property([Gtk.AccessibleProperty.LABEL], [said])
        row = _row(line.title, line.text, focusable=bool(line.panel))
        row.add_prefix(image)
        if line.panel:
            name = {"wifi": _("Choose Wi-Fi"), "cms": _("Enter the CMS"), "timezone": _("Set the time zone"),
                    "player": _("Choose the player"), "displays": _("Display settings")}[line.panel]
            button = _button(name, lambda: self._on_panel(line.panel))
            button.set_valign(Gtk.Align.CENTER)
            button.set_focusable(False)
            row.add_suffix(button)
            row.set_activatable_widget(button)
        self._rows[line.key] = (row, line.panel)
        self._group.add(row)

    def finish(self) -> None:
        self._spinner.set_visible(False)
        self._again.set_sensitive(True)
        needs = [row for row, panel in self._rows.values() if panel]
        here = needs[0] if needs else self._again
        if self.first:  # the page is still on its way in
            self.first = here
        else:
            here.grab_focus()
