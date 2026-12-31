#! python3
# boring-admin - a window to edit ~/.boring-stuff/BoringStuff.yml: every
# registered setting by section, with its description, default and check,
# and the YAML comments shown as editable notes (issue #98). The logic is in
# model.py; this module is only the customtkinter widgets.

import os
import tkinter
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from cases.gui.boring_admin import single_instance
from cases.gui.boring_admin.model import (
    BACKUP_SUFFIX,
    OTHER,
    ConfigModel,
    ExternalChangeError,
    InvalidValuesError,
    repeated_rows,
)
from core import policy
from core.addons import load_addons
from core.configuration import settings as registry
from core.hotkey_labels import hotkey_label
from core.icon import generate_icon
from core.policy import ensure_allowed
from core.stats import record_usage

ICON_PATH = Path.home() / ".boring-stuff" / "boring.ico"
APP_ID = "BoringStuff.Launcher"  # the pinned Boring icon's id - see setup_taskbar_icon.py
CHANGED = "#e0115f"
INVALID = "#e5484d"
NOTE_GREEN = ("#3d6b1f", "#9cc26b")
MUTED = ("gray40", "gray65")
APPEARANCE = {"Light": "light", "Dark": "dark", "System": "system"}


class Card(ctk.CTkFrame):
    """One setting: label, key, tags, description, its control, the error,
    the note and "Reset to default"."""

    def __init__(self, master, app, entry):
        super().__init__(master, corner_radius=8, border_width=2, border_color=("gray85", "gray20"))
        self.app, self.entry, self.model = app, entry, app.model
        self.grid_columnconfigure(0, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 0))
        ctk.CTkLabel(head, text=entry.label, font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
        ctk.CTkLabel(head, text=entry.key, text_color=MUTED, font=ctk.CTkFont(family="Consolas", size=12)).pack(
            side="left", padx=(10, 0)
        )
        self.tags = ctk.CTkFrame(head, fg_color="transparent", width=1, height=1)  # an empty CTkFrame is 200px tall
        self.tags.pack(side="left", padx=(8, 0))

        ctk.CTkLabel(self, text=entry.description, text_color=MUTED, anchor="w", justify="left", wraplength=560).grid(
            row=1, column=0, sticky="ew", padx=14
        )

        self.control = ctk.CTkFrame(self, fg_color="transparent")
        self.control.grid(row=2, column=0, sticky="ew", padx=14, pady=(6, 0))
        self.build_control()

        self.message = ctk.CTkLabel(self, text="", text_color=INVALID, anchor="w", justify="left", wraplength=560)
        self.message.grid(row=3, column=0, sticky="ew", padx=14)

        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=4, column=0, sticky="ew", padx=14, pady=(2, 10))
        self.note_box = None
        self.note_frame = ctk.CTkFrame(bottom, fg_color="transparent")
        self.note_frame.pack(side="left", fill="x", expand=True)
        if self.model.note(entry.key):
            self.show_note()
        else:
            ctk.CTkButton(
                self.note_frame, text="+ Note", width=70, height=24, fg_color="transparent", border_width=1,
                text_color=MUTED, command=self.show_note,
            ).pack(side="left")  # fmt: skip
        if entry.registered:
            self.reset_button = ctk.CTkButton(bottom, text="Reset to default", width=120, height=24, command=self.reset)
            self.reset_button.pack(side="right")
        self.refresh()

    # --- controls ---

    def value_text(self):
        value = self.model.value(self.entry.key)
        return "" if value is None else str(value)

    def build_control(self):
        kind = self.entry.type
        if kind == "readonly":
            text = f"{self.model.value(self.entry.key)!r}  -  edit this one in the YAML file"
            ctk.CTkLabel(self.control, text=text, text_color=MUTED, anchor="w").pack(fill="x")
            return
        if kind == registry.COMMANDS:
            self.build_commands()
            return
        if kind == registry.HOTKEYS:
            self.build_hotkeys()
            return
        if kind == registry.LANGUAGES:
            self.build_languages()
            return
        if kind == registry.LEVELS:
            self.build_levels()
            return
        if kind == registry.CHOICE_OR_TEXT:
            self.field = ctk.CTkComboBox(self.control, values=list(self.entry.setting.choices), command=self.typed)
            self.field.set(self.value_text())
            self.field.bind("<KeyRelease>", lambda _e: self.typed(self.field.get()))
            self.field.pack(side="left", fill="x", expand=True)
            return

        default = self.entry.setting.default if self.entry.registered else None
        self.field = ctk.CTkEntry(self.control, placeholder_text="" if default is None else str(default))
        if self.model.is_set(self.entry.key):
            self.field.insert(0, self.value_text())
        self.field.bind("<KeyRelease>", lambda _e: self.typed(self.field.get()))
        self.field.pack(side="left", fill="x", expand=True)

        if kind == registry.NUMBER:
            for text, step in (("-", -1), ("+", 1)):
                ctk.CTkButton(self.control, text=text, width=32, command=lambda s=step: self.step(s)).pack(
                    side="left", padx=(6, 0)
                )
        elif kind == registry.FOLDER:
            ctk.CTkButton(self.control, text="Browse...", width=90, command=self.browse).pack(side="left", padx=(6, 0))
        elif kind == registry.URL:
            ctk.CTkButton(self.control, text="Open", width=70, command=self.open_url).pack(side="left", padx=(6, 0))
        elif kind == registry.DATE_FORMAT:
            self.preview = ctk.CTkLabel(self.control, text="", text_color=MUTED, width=230, anchor="w")
            self.preview.pack(side="left", padx=(10, 0))

    def stored_mapping(self):
        """The value as a mapping for a row editor - {} for anything else
        (e.g. a list written in the YAML file): the card shows the check's
        error, and editing a row replaces the value."""
        value = self.model.value(self.entry.key)
        return value if isinstance(value, dict) else {}

    def stored_rows(self):
        """The rows a row editor shows: those kept with a repeated-row error
        (the value has lost one of them), otherwise the value's items."""
        rows = self.model.problem_rows.get(self.entry.key)
        return rows if rows is not None else list(self.stored_mapping().items())

    def build_commands(self):
        """One switch per installed command - on means allowed on this
        device (issue #103)."""
        disabled = set(self.model.value(self.entry.key))
        hotkeys = self.model.value("hotkeys") or {}
        self.switches = {}
        self.hotkey_tags = {}
        for name, target in policy.installed_commands().items():
            row = ctk.CTkFrame(self.control, fg_color="transparent")
            row.pack(fill="x", pady=1)
            switch = ctk.CTkSwitch(row, text=name, width=170, font=ctk.CTkFont(family="Consolas", size=12),
                                   command=lambda n=name: self.command_switched(n))  # fmt: skip
            switch.select() if name not in disabled else switch.deselect()
            if name in policy.ALWAYS_ALLOWED:
                switch.configure(state="disabled")
            switch.pack(side="left")
            # The command's hotkey, as set in the Hotkeys section (issue #112).
            hotkey = hotkey_label(name, hotkeys) or ""
            tag = ctk.CTkLabel(row, text=hotkey, width=120, anchor="w", font=ctk.CTkFont(family="Consolas", size=12))
            tag.pack(side="left")
            self.hotkey_tags[name] = tag
            note = "always allowed - it's how commands are switched back on" if name in policy.ALWAYS_ALLOWED else ""
            text = note or policy.command_description(target)
            ctk.CTkLabel(row, text=text, text_color=MUTED, anchor="w").pack(side="left", fill="x", expand=True)
            self.switches[name] = switch

    def build_hotkeys(self):
        """One row per hotkey: the command, the hotkey and what it means
        (issue #109)."""
        self.hotkey_rows = []
        self.hotkeys_frame = ctk.CTkFrame(self.control, fg_color="transparent", width=1, height=1)
        self.hotkeys_frame.pack(fill="x")
        for command, hotkey in self.stored_rows():
            self.add_hotkey_row(command, hotkey)
        ctk.CTkButton(self.control, text="+ Hotkey", width=90, command=lambda: self.add_hotkey_row("", "")).pack(
            anchor="w", pady=(6, 0)
        )

    def add_hotkey_row(self, command, hotkey):
        row = ctk.CTkFrame(self.hotkeys_frame, fg_color="transparent")
        row.pack(fill="x", pady=2)
        names = list(policy.installed_commands())
        command_box = ctk.CTkComboBox(row, values=names, width=180, command=lambda _v: self.hotkeys_changed())
        command_box.set(command)
        command_box.pack(side="left")
        hotkey_entry = ctk.CTkEntry(row, width=110, placeholder_text="^!s")
        if hotkey:
            hotkey_entry.insert(0, hotkey)
        hotkey_entry.pack(side="left", padx=(6, 0))
        meaning = ctk.CTkLabel(row, text="", text_color=MUTED, width=150, anchor="w")
        meaning.pack(side="left", padx=(8, 0))
        record = (row, command_box, hotkey_entry, meaning)
        ctk.CTkButton(row, text="Remove", width=70, command=lambda: self.remove_hotkey_row(record)).pack(
            side="left", padx=(6, 0)
        )
        for widget in (command_box, hotkey_entry):
            widget.bind("<KeyRelease>", lambda _e: self.hotkeys_changed())
        self.hotkey_rows.append(record)
        self.show_hotkey_meaning(record)

    def remove_hotkey_row(self, record):
        record[0].destroy()
        self.hotkey_rows.remove(record)
        self.hotkeys_changed()

    def show_hotkey_meaning(self, record):
        try:
            text = registry.describe_hotkey(record[2].get())
        except ValueError:
            text = ""
        record[3].configure(text=text)

    def hotkeys_changed(self):
        value, rows = {}, []
        for record in self.hotkey_rows:
            command, hotkey = record[1].get().strip(), record[2].get().strip()
            self.show_hotkey_meaning(record)
            if command or hotkey:
                value[command] = hotkey
                rows.append((command, hotkey))
        if value:
            self.model.set_value(self.entry.key, value)
        else:
            self.model.reset(self.entry.key)  # no hotkeys is the default
        self.model.set_row_problem(self.entry.key, repeated_rows([k for k, _ in rows], "command"), rows)
        self.changed()

    def build_languages(self):
        """One row per language: its code and its Slovak name (issue #132)."""
        self.language_rows = []
        self.languages_frame = ctk.CTkFrame(self.control, fg_color="transparent", width=1, height=1)
        self.languages_frame.pack(fill="x")
        for code, name in self.stored_rows():
            self.add_language_row(code, name)
        ctk.CTkButton(self.control, text="+ Language", width=90, command=lambda: self.add_language_row("", "")).pack(
            anchor="w", pady=(6, 0)
        )

    def add_language_row(self, code, name):
        row = ctk.CTkFrame(self.languages_frame, fg_color="transparent")
        row.pack(fill="x", pady=2)
        code_entry = ctk.CTkEntry(row, width=60, placeholder_text="fr")
        if code:
            code_entry.insert(0, code)
        code_entry.pack(side="left")
        name_entry = ctk.CTkEntry(row, width=160, placeholder_text="francúzština")
        if name:
            name_entry.insert(0, name)
        name_entry.pack(side="left", padx=(6, 0))
        record = (row, code_entry, name_entry)
        ctk.CTkButton(row, text="Remove", width=70, command=lambda: self.remove_language_row(record)).pack(
            side="left", padx=(6, 0)
        )
        for widget in (code_entry, name_entry):
            widget.bind("<KeyRelease>", lambda _e: self.languages_changed())
        self.language_rows.append(record)

    def remove_language_row(self, record):
        record[0].destroy()
        self.language_rows.remove(record)
        self.languages_changed()

    def languages_changed(self):
        value, rows = {}, []
        for _row, code_entry, name_entry in self.language_rows:
            code, name = code_entry.get().strip(), name_entry.get().strip()
            if code or name:
                value[code] = name
                rows.append((code, name))
        self.model.set_value(self.entry.key, value)  # an empty list is shown as an error
        self.model.set_row_problem(self.entry.key, repeated_rows([k for k, _ in rows], "language code"), rows)
        self.changed()

    def build_levels(self):
        """One row per language: its code and my CEFR level in it (issue #140)."""
        self.level_rows = []
        self.levels_frame = ctk.CTkFrame(self.control, fg_color="transparent", width=1, height=1)
        self.levels_frame.pack(fill="x")
        for code, level in self.stored_rows():
            self.add_level_row(code, level)
        ctk.CTkButton(self.control, text="+ Level", width=90, command=lambda: self.add_level_row("", "")).pack(
            anchor="w", pady=(6, 0)
        )

    def add_level_row(self, code, level):
        row = ctk.CTkFrame(self.levels_frame, fg_color="transparent")
        row.pack(fill="x", pady=2)
        languages = self.model.value("vocab.languages")
        codes = [str(c) for c in languages] if isinstance(languages, dict) else []
        code_box = ctk.CTkComboBox(row, values=codes, width=90, command=lambda _v: self.levels_changed())
        code_box.set(code)
        code_box.pack(side="left")
        level_box = ctk.CTkComboBox(
            row, values=list(registry.CEFR_LEVELS), width=90, command=lambda _v: self.levels_changed()
        )
        level_box.set(level)
        level_box.pack(side="left", padx=(6, 0))
        record = (row, code_box, level_box)
        ctk.CTkButton(row, text="Remove", width=70, command=lambda: self.remove_level_row(record)).pack(
            side="left", padx=(6, 0)
        )
        for widget in (code_box, level_box):
            widget.bind("<KeyRelease>", lambda _e: self.levels_changed())
        self.level_rows.append(record)

    def remove_level_row(self, record):
        record[0].destroy()
        self.level_rows.remove(record)
        self.levels_changed()

    def levels_changed(self):
        value, rows = {}, []
        for _row, code_box, level_box in self.level_rows:
            code, level = code_box.get().strip(), level_box.get().strip()
            if code or level:
                value[code] = level.upper()
                rows.append((code, level.upper()))
        if value:
            self.model.set_value(self.entry.key, value)
        else:
            self.model.reset(self.entry.key)  # no levels is the default: B1 everywhere
        self.model.set_row_problem(self.entry.key, repeated_rows([k for k, _ in rows], "language code"), rows)
        self.changed()

    def command_switched(self, name):
        self.model.set_command_allowed(name, bool(self.switches[name].get()))
        self.changed()

    # --- events ---

    def typed(self, text):
        if text == "" and self.entry.registered:
            self.model.reset(self.entry.key)  # an emptied field means "use the default"
        else:
            self.model.set_text(self.entry.key, text)
        self.changed()

    def step(self, delta):
        current = self.model.value(self.entry.key)
        base = current if isinstance(current, int) else (self.entry.setting.default or 0)
        value = max(self.entry.setting.minimum or 0, base + delta)
        self.field.delete(0, "end")
        self.field.insert(0, str(value))
        self.typed(str(value))

    def browse(self):
        start = self.field.get() or str(Path.home())
        chosen = filedialog.askdirectory(initialdir=start if Path(start).is_dir() else str(Path.home()))
        if chosen:
            self.field.delete(0, "end")
            self.field.insert(0, str(Path(chosen)))
            self.typed(str(Path(chosen)))

    def open_url(self):
        url = self.field.get().strip()
        if url.startswith(("http://", "https://")):
            webbrowser.open(url)

    def reset(self):
        self.model.reset(self.entry.key)
        self.app.render()  # rebuild, so the field shows the default again
        self.app.refresh_status()

    def show_note(self):
        for child in self.note_frame.winfo_children():
            child.destroy()
        ctk.CTkLabel(self.note_frame, text="#", text_color=NOTE_GREEN, width=14).pack(side="left", anchor="n")
        text = self.model.note(self.entry.key)
        self.note_box = ctk.CTkTextbox(
            self.note_frame, height=max(30, 20 * (text.count("\n") + 1) + 8), text_color=NOTE_GREEN,
            font=ctk.CTkFont(family="Consolas", size=12),
        )  # fmt: skip
        self.note_box.insert("1.0", text)
        self.note_box.bind("<KeyRelease>", lambda _e: self.note_changed())
        self.note_box.pack(side="left", fill="x", expand=True, padx=(0, 12))
        if not text:
            self.note_box.focus_set()

    def note_changed(self):
        self.model.set_note(self.entry.key, self.note_box.get("1.0", "end-1c"))
        self.changed()

    def changed(self):
        self.refresh()
        self.app.refresh_status()

    # --- state ---

    def refresh(self):
        key = self.entry.key
        for child in self.tags.winfo_children():
            child.destroy()
        tags = []
        if self.entry.registered and not self.model.is_set(key):
            tags.append(("default", ("#d6e6f7", "#20334a")))
        if self.entry.registered and self.entry.setting.required:
            tags.append(("required", ("gray85", "gray25")))
        if self.model.changed(key):
            tags.append(("changed", ("#fbd3e3", "#4a1530")))
        for text, color in tags:
            ctk.CTkLabel(self.tags, text=text, fg_color=color, corner_radius=8, height=20, padx=8,
                         font=ctk.CTkFont(size=11)).pack(side="left", padx=(0, 4))  # fmt: skip

        error = self.model.error(key)
        self.message.configure(text=error or "")
        self.message.grid() if error else self.message.grid_remove()
        border = INVALID if error and self.model.is_set(key) else CHANGED if self.model.changed(key) else None
        self.configure(border_color=border or ("gray85", "gray20"))
        if self.entry.registered:
            self.reset_button.configure(state="normal" if self.model.is_set(key) else "disabled")
        # A note is a YAML comment, so only a key that's in the file can have one.
        if self.model.is_set(key):
            self.note_frame.pack(side="left", fill="x", expand=True)
        else:
            self.note_frame.pack_forget()
        if self.entry.type == registry.DATE_FORMAT:
            try:
                sample = datetime.now().strftime(str(self.model.value(key)))
                self.preview.configure(text=f"e.g. {sample}_photo.jpg")
            except ValueError:
                self.preview.configure(text="")


class AdminApp(ctk.CTk):
    def __init__(self, model):
        super().__init__()
        self.model = model
        self.section = model.sections()[0]
        self.title(f"Boring admin - {model.path.name}")
        self.geometry("1040x700")
        self.minsize(780, 480)
        try:
            generate_icon(ICON_PATH)
            self.iconbitmap(str(ICON_PATH))
        except (OSError, tkinter.TclError):
            pass  # no icon is no reason not to start
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        side = ctk.CTkFrame(self, width=220, corner_radius=0)
        side.grid(row=0, column=0, sticky="ns")
        side.grid_propagate(False)
        self.search = ctk.CTkEntry(side, placeholder_text="Search settings...")
        self.search.pack(fill="x", padx=12, pady=(14, 10))
        self.search.bind("<KeyRelease>", lambda _e: self.render())
        self.nav = {}
        for section in model.sections():
            button = ctk.CTkButton(side, text=section, anchor="w", fg_color="transparent",
                                   text_color=("gray10", "gray90"), hover_color=("gray80", "gray28"),
                                   command=lambda s=section: self.select(s))  # fmt: skip
            button.pack(fill="x", padx=8, pady=1)
            self.nav[section] = button
        mode = ctk.CTkSegmentedButton(
            side, values=list(APPEARANCE), command=lambda v: ctk.set_appearance_mode(APPEARANCE[v])
        )
        mode.set("System")
        mode.pack(side="bottom", fill="x", padx=12, pady=14)

        self.main = ctk.CTkScrollableFrame(self, corner_radius=0, fg_color="transparent")
        self.main.grid(row=0, column=1, sticky="nsew")
        self.main.grid_columnconfigure(0, weight=1)

        foot = ctk.CTkFrame(self, corner_radius=0)
        foot.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.status = ctk.CTkLabel(foot, text="", anchor="w")
        self.status.pack(side="left", fill="x", expand=True, padx=14, pady=10)
        self.save_button = ctk.CTkButton(foot, text="Save", width=90, command=self.save)
        self.save_button.pack(side="right", padx=(6, 14))
        ctk.CTkButton(foot, text="Reload", width=90, command=self.reload).pack(side="right", padx=6)
        ctk.CTkButton(foot, text="Open YAML", width=100, command=self.open_yaml).pack(side="right", padx=6)

        self.bind("<Control-s>", lambda _e: self.save())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.render()
        self.refresh_status()

    # --- content ---

    def select(self, section):
        self.section = section
        if self.search.get():
            self.search.delete(0, "end")
        self.render()
        self.refresh_status()

    def render(self):
        for child in self.main.winfo_children():
            child.destroy()
        query = self.search.get().strip()
        if query:
            entries = self.model.search(query)
            groups = [(s, [e for e in entries if e.section == s]) for s in self.model.sections()]
            groups = [(s, items) for s, items in groups if items]
            if not groups:
                ctk.CTkLabel(self.main, text=f"No setting matches '{query}'.", text_color=MUTED).grid(
                    row=0, column=0, sticky="w", padx=20, pady=20
                )
        else:
            groups = [(self.section, self.model.section_entries(self.section))]
        row = 0
        for section, entries in groups:
            ctk.CTkLabel(self.main, text=section, font=ctk.CTkFont(size=22, weight="bold"), anchor="w").grid(
                row=row, column=0, sticky="ew", padx=20, pady=(18, 2)
            )
            row += 1
            if section == OTHER:
                hint = "Keys the settings registry doesn't know - they can be edited, not added or deleted."
            else:
                commands = sorted({c for e in entries if e.registered for c in e.setting.commands})
                hint = "Used by: " + ", ".join(commands)
            ctk.CTkLabel(self.main, text=hint, text_color=MUTED, anchor="w").grid(
                row=row, column=0, sticky="ew", padx=20, pady=(0, 6)
            )
            row += 1
            for entry in entries:
                Card(self.main, self, entry).grid(row=row, column=0, sticky="ew", padx=(16, 12), pady=5)
                row += 1

    def refresh_status(self):
        for section, button in self.nav.items():
            state = self.model.section_state(section)
            mark = {"invalid": "   ● invalid", "changed": "   ●"}.get(state, "")
            active = section == self.section and not self.search.get().strip()
            button.configure(
                text=section + mark,
                fg_color=("#3b8ed0", "#1f6aa5") if active else "transparent",
                text_color=("white", "white") if active else (INVALID if state == "invalid" else
                            CHANGED if state == "changed" else ("gray10", "gray90")),
            )  # fmt: skip
        changed, errors = len(self.model.changed_keys()), len(self.model.errors())
        if errors:
            text, color = f"{changed} unsaved change(s), {errors} invalid - fix them to save", INVALID
        elif changed:
            text, color = f"{changed} unsaved change(s)", CHANGED
        elif problems := load_addons().problems:
            text, color = f"Addon skipped: {'; '.join(f'{name} - {why}' for name, why in problems.items())}", INVALID
        else:
            text, color = f"No unsaved changes - {self.model.path}", MUTED
        self.status.configure(text=text, text_color=color)
        self.save_button.configure(state="normal" if changed and not errors else "disabled")

    # --- actions ---

    def save(self, overwrite=False):
        if not self.model.dirty:
            return True
        try:
            self.model.save(overwrite=overwrite)
        except InvalidValuesError as error:
            messagebox.showerror("Boring admin", str(error), parent=self)
            return False
        except ExternalChangeError as error:
            answer = messagebox.askyesnocancel(
                "Boring admin",
                f"{error}\n\nYes - overwrite it with your changes.\nNo - reload it and drop your changes.",
                parent=self,
            )
            if answer is None:
                return False
            if answer:
                return self.save(overwrite=True)
            self.model.load()
            self.render()
            self.refresh_status()
            return False
        self.render()
        self.refresh_status()
        self.status.configure(text=f"Saved. The previous version is in {self.model.path.name}{BACKUP_SUFFIX}.")
        return True

    def reload(self):
        if self.model.dirty and not messagebox.askyesno(
            "Boring admin", "Reload the file and drop your unsaved changes?", parent=self
        ):
            return
        self.model.load()
        self.render()
        self.refresh_status()

    def open_yaml(self):
        os.startfile(self.model.path)  # the default editor for .yml files

    def close(self):
        if self.model.dirty:
            answer = messagebox.askyesnocancel("Boring admin", "Save your changes before closing?", parent=self)
            if answer is None or (answer and not self.save()):
                return
        self.destroy()


def main(argv=None):
    """Started by boring-admin.exe, a gui-script with no console (issue
    #99): a second start brings the open window to the front, and an error
    is shown in a message box because there is no console to print it to."""
    ensure_allowed("boring-admin", window=True)
    record_usage("boring-admin")
    if single_instance.already_running():
        single_instance.focus_window()
        return
    single_instance.set_app_id(APP_ID)
    try:
        ctk.set_appearance_mode("system")
        AdminApp(ConfigModel()).mainloop()
    except Exception as error:  # noqa: BLE001 - nowhere else to report it
        messagebox.showerror("Boring admin", f"Boring admin stopped:\n\n{error}")
        raise


if __name__ == "__main__":
    main()
