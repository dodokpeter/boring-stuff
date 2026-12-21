# text-actions - run a text command (decode base64, pretty-print JSON, ...)
# on the clipboard's text, with a preview of the result (issue #121).
#
# A small window, best started with a global hotkey (boring-setup hotkeys):
# type to filter the actions, Up/Down to pick one, Enter puts the result in
# the clipboard and closes, Esc closes and changes nothing. An image result
# (a QR code) is shown as the image and put in the clipboard as one.

import sys
import tkinter
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk
import pyperclip

from cases.devs.qr_clip import copy_image
from cases.gui.boring_admin import single_instance
from cases.gui.text_actions.model import Palette, shorten
from core.icon import generate_icon
from core.policy import ensure_allowed
from core.stats import record_usage
from core.text_actions import available_actions

TITLE = "Text actions"
MUTEX_NAME = "Local\\BoringStuff.TextActions"
ICON_PATH = Path.home() / ".boring-stuff" / "boring.ico"
APP_ID = "BoringStuff.Launcher"  # the pinned Boring icon's id - see setup_taskbar_icon.py
ERROR = ("#c42b1c", "#ff6b6b")
MUTED = ("gray40", "gray65")
TEXT = ("gray10", "gray90")
MONOSPACE = ("Consolas", 13)
IMAGE_SIZE = 320  # the longest side of an image result in the window
LIST_COLORS = {  # tkinter.Listbox has no customtkinter look: (light, dark)
    "bg": ("#f9f9fa", "#1d1e1e"),
    "fg": ("#1a1a1a", "#dce4ee"),
    "selectbackground": ("#3b8ed0", "#1f6aa5"),
    "selectforeground": ("#ffffff", "#ffffff"),
}


class TextActionsApp(ctk.CTk):
    def __init__(self, palette, paste=pyperclip.paste, copy=pyperclip.copy, record=record_usage, copy_image=copy_image):
        super().__init__()
        self.palette = palette
        self.paste = paste
        self.copy = copy
        self.copy_image = copy_image
        self.record = record
        self.shown = []  # the actions in the list, in its order
        self.applied = None  # the action whose result was copied

        self.title(TITLE)
        self.geometry("820x520")
        self.minsize(560, 360)
        if sys.platform == "win32":
            try:
                generate_icon(ICON_PATH)
                self.iconbitmap(str(ICON_PATH))
            except Exception:  # noqa: BLE001 - an icon is not worth failing over
                pass
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(3, weight=1)

        ctk.CTkLabel(self, text="Clipboard", text_color=MUTED).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 0)
        )
        self.source = ctk.CTkTextbox(self, height=90, wrap="word", font=MONOSPACE)
        self.source.grid(row=1, column=0, columnspan=2, sticky="ew", padx=12)

        self.query = ctk.CTkEntry(self, placeholder_text="Type to filter actions")
        self.query.grid(row=2, column=0, columnspan=2, sticky="ew", padx=12, pady=10)

        mode = 1 if ctk.get_appearance_mode() == "Dark" else 0
        frame = ctk.CTkFrame(self, fg_color=tuple(LIST_COLORS["bg"]))
        frame.grid(row=3, column=0, sticky="ns", padx=(12, 6))
        self.list = tkinter.Listbox(
            frame,
            width=24,
            activestyle="none",
            exportselection=False,
            borderwidth=0,
            highlightthickness=0,
            font=("Segoe UI", 11),
            **{key: value[mode] for key, value in LIST_COLORS.items()},
        )
        self.list.pack(fill="both", expand=True, padx=8, pady=8)
        self.result = ctk.CTkTextbox(self, wrap="none", font=MONOSPACE)
        self.result.grid(row=3, column=1, sticky="nsew", padx=(6, 12))
        self.picture = ctk.CTkLabel(self, text="")  # an image result, in the result's place
        self.picture_image = None  # kept: Tk shows nothing once the image is garbage-collected

        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=4, column=0, columnspan=2, sticky="ew", padx=12, pady=10)
        bottom.grid_columnconfigure(0, weight=1)
        self.status = ctk.CTkLabel(bottom, text="", anchor="w", justify="left", wraplength=520)
        self.status.grid(row=0, column=0, sticky="ew")
        self.apply_button = ctk.CTkButton(bottom, text="Copy result (Enter)", command=self.apply)
        self.apply_button.grid(row=0, column=1, padx=(8, 0))
        ctk.CTkButton(
            bottom, text="Close (Esc)", command=self.destroy, fg_color="transparent", border_width=1, text_color=TEXT
        ).grid(row=0, column=2, padx=(8, 0))

        self.query.bind("<KeyRelease>", self.typed)
        self.list.bind("<<ListboxSelect>>", lambda _event: self.show_preview())
        # On the window only: every widget in it passes its keys on to it.
        self.bind("<Return>", lambda _event: self.apply())
        self.bind("<Escape>", lambda _event: self.destroy())
        self.query.bind("<Down>", lambda _event: self.step(1))
        self.query.bind("<Up>", lambda _event: self.step(-1))
        self.bind("<FocusIn>", self.focused)

        self.show_source()
        self.filter()
        self.lift()
        self.attributes("-topmost", True)  # started by a hotkey: come to the front
        self.pending = [
            self.after(300, lambda: self.attributes("-topmost", False)),
            self.after(50, self.focus_query),
        ]

    def destroy(self):
        for job in self.pending:
            self.after_cancel(job)
        self.pending = []
        super().destroy()

    def focus_query(self):
        self.focus_force()
        self.query.focus_set()

    def show_picture(self, image):
        """Show an image result in place of the result text."""
        scale = min(1.0, IMAGE_SIZE / max(image.size))
        size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        self.picture_image = ctk.CTkImage(light_image=image, dark_image=image, size=size)
        self.picture.configure(image=self.picture_image)
        self.result.grid_remove()
        self.picture.grid(row=3, column=1, sticky="nsew", padx=(6, 12))

    def set_textbox(self, box, text, color=TEXT):
        if box is self.result:
            self.picture.grid_remove()  # a text result is shown: put the text box back
            self.result.grid()
        box.configure(state="normal", text_color=color)
        box.delete("1.0", "end")
        box.insert("1.0", text)
        box.configure(state="disabled")

    def show_source(self):
        if self.palette.has_text:
            self.set_textbox(self.source, shorten(self.palette.text))
        else:
            self.set_textbox(self.source, "")

    def typed(self, event=None):
        if event is not None and event.keysym in ("Up", "Down", "Return", "Escape"):
            return
        self.filter()

    def filter(self):
        """Show the actions that match what was typed, the first selected."""
        self.shown = self.palette.matching(self.query.get())
        self.list.delete(0, "end")
        for action in self.shown:
            self.list.insert("end", action.title)
        if self.shown:
            self.list.selection_set(0)
            self.list.see(0)
        self.show_preview()

    def step(self, delta):
        if not self.shown:
            return "break"
        current = self.list.curselection()
        index = min(max((current[0] if current else 0) + delta, 0), len(self.shown) - 1)
        self.list.selection_clear(0, "end")
        self.list.selection_set(index)
        self.list.see(index)
        self.show_preview()
        return "break"

    def selected(self):
        current = self.list.curselection()
        return self.shown[current[0]] if current else None

    def show_preview(self):
        action = self.selected()
        if not self.palette.has_text:
            self.set_textbox(self.result, "")
            self.show_status("The clipboard has no text - copy some text, then come back here.", MUTED)
            self.apply_button.configure(state="disabled")
            return
        if action is None:
            self.set_textbox(self.result, "")
            self.show_status("No action matches what you typed.", MUTED)
            self.apply_button.configure(state="disabled")
            return
        preview = self.palette.preview(action)
        if preview.error:
            self.set_textbox(self.result, preview.error, ERROR)
            self.show_status("This action can't be used on this text - see why above.", ERROR)
            self.apply_button.configure(state="disabled")
            return
        if preview.image is not None:
            self.show_picture(preview.image)
        else:
            self.set_textbox(self.result, shorten(preview.text))
        notes = ["Repaired: " + "; ".join(preview.notes)] if preview.notes else []
        notes += ["Note: " + "; ".join(preview.warnings)] if preview.warnings else []
        self.show_status("\n".join(notes), MUTED)
        self.apply_button.configure(state="normal")

    def show_status(self, text, color):
        self.status.configure(text=text, text_color=color)

    def apply(self):
        """Put the selected action's result in the clipboard and close;
        nothing happens if there is no result."""
        action = self.selected()
        if action is None or not self.palette.has_text:
            return
        preview = self.palette.preview(action)
        if preview.error:
            self.bell()
            return
        if preview.image is not None:
            try:
                self.copy_image(preview.image)
            except OSError as error:  # the clipboard stayed busy: keep the window open
                self.show_status(str(error), ERROR)
                self.bell()
                return
        else:
            self.copy(preview.text)
        self.record(action.command)
        self.applied = action
        self.destroy()

    def focused(self, _event=None):
        """Back in the window (a second start brings it here): pick up a
        clipboard that changed meanwhile."""
        try:
            text = self.paste()
        except Exception:  # noqa: BLE001 - keep what is shown
            return
        if (text or "") != self.palette.text:
            self.palette.set_text(text)
            self.show_source()
            self.filter()


def main(argv=None):
    """Started by text-actions.exe, a gui-script with no console: a second
    start brings the open window to the front, and an error is shown in a
    message box because there is no console to print it to."""
    ensure_allowed("text-actions", window=True)
    record_usage("text-actions")
    if single_instance.already_running(MUTEX_NAME):
        single_instance.focus_window(TITLE)
        return
    single_instance.set_app_id(APP_ID)
    try:
        ctk.set_appearance_mode("system")
        TextActionsApp(Palette(pyperclip.paste(), available_actions())).mainloop()
    except Exception as error:  # noqa: BLE001 - nowhere else to report it
        messagebox.showerror(TITLE, f"Text actions stopped:\n\n{error}")
        raise


if __name__ == "__main__":
    main()
