# translate - translate the highlighted English, German or Italian word or
# sentence into Slovak, in a small window by the mouse pointer (issue #125).
# The languages are vocab.languages; when the detected one is wrong, pick the
# right one in the window and it is translated again in it (issue #132).
#
# Best started from a global hotkey (boring-setup hotkeys), e.g.
#   hotkeys:
#     translate: "^!p"
# It copies the highlighted text (and puts the clipboard back), asks Claude,
# and shows the base form, article, meanings and an example - for a
# sentence, its translation and its 2-3 harder words.
#
#   Up/Down  pick a word (a sentence)
#   Enter    add the word to today's picks - vocab-digest emails them
#   B        open the word in an online dictionary
#   Esc      close
#
# What the window puts on the clipboard for Ctrl+C is sent to Claude: don't
# use it on confidential text. Some editors (VS Code, JetBrains IDEs) copy the
# whole current line when nothing is selected - that line is sent too. When
# Ctrl+C copies nothing, nothing is sent - never what is already on the
# clipboard. Windows only: elsewhere there is no Ctrl+C to press.

import sys
import threading
import webbrowser
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk

from cases.gui.boring_admin import single_instance
from cases.vocab import selection, translator
from cases.vocab.vocabulary import add_pick, examples, languages
from core.icon import generate_icon
from core.policy import ensure_allowed
from core.stats import record_usage

TITLE = "Translate"
ICON_PATH = Path.home() / ".boring-stuff" / "boring.ico"
APP_ID = "BoringStuff.Launcher"  # the pinned Boring icon's id - see setup_taskbar_icon.py
WIDTH = 460
WRAP_START = 300  # until the window knows its width - narrow enough never to widen it
TEXT_MARGIN = 12  # room the wrapped text keeps from the edge
ERROR = ("#c42b1c", "#ff6b6b")
MUTED = ("gray40", "gray65")
OK = ("#3d6b1f", "#9cc26b")
SELECTED = ("#dbe8f5", "#1f3a52")
SHOWN_SOURCE = 300  # characters of the highlighted text shown on top
PICK_LANGUAGE = "Pick the language"


def headword(word):
    article = word.get("article", "")
    if not article:
        return word["base"]
    return f"{article}{word['base']}" if article.endswith("'") else f"{article} {word['base']}"


def word_details(word):
    """'A2, podstatné meno, pl. die Tische' - the CEFR level first (issue #140)."""
    parts = (word.get("level"), word.get("part_of_speech"), word.get("plural") and f"pl. {word['plural']}")
    return ", ".join(part for part in parts if part)


def word_text(word):
    """The lines under a word's heading: meanings, then the sentence it came
    from and Claude's example."""
    lines = []
    if word.get("meanings"):
        lines.append("; ".join(word["meanings"]))
    for text, sk in examples(word):
        lines.append(f"{text}  -  {sk}" if sk else text)
    return "\n".join(lines)


class TranslateApp(ctk.CTk):
    def __init__(
        self,
        text,
        translate=translator.translate,
        add=add_pick,
        open_url=webbrowser.open,
        position=None,
        known=None,
    ):
        super().__init__()
        self.known = known if known is not None else languages()  # code -> name
        self.requests = 0  # a late answer to an earlier request is dropped
        self.source = " ".join(text.split())
        self.translate_text = translate
        self.add = add
        self.open_url = open_url
        self.result = None
        self.words = []
        self.cards = []
        self.card_texts = []  # the wrapped labels of the cards
        self.current = 0
        self.added = set()
        self.closing = []

        self.title(TITLE)
        self.resizable(False, False)
        try:
            generate_icon(ICON_PATH)
            self.iconbitmap(str(ICON_PATH))
        except Exception:  # noqa: BLE001 - an icon is not worth failing over
            pass
        self.grid_columnconfigure(0, weight=1)
        # A fixed width: the text is wrapped to what the window really has
        # (see fit_text), which differs between monitors' scaling.
        ctk.CTkFrame(self, width=WIDTH, height=1, fg_color="transparent").grid(row=5, column=0)
        self.bind("<Configure>", self.fit_text)

        shown = self.source if len(self.source) <= SHOWN_SOURCE else self.source[:SHOWN_SOURCE] + " ..."
        self.source_label = ctk.CTkLabel(
            self,
            text=shown or "(nothing highlighted)",
            wraplength=WRAP_START,
            justify="left",
            anchor="w",
            font=ctk.CTkFont(size=14, weight="bold"),
        )
        self.source_label.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 4))
        language_row = ctk.CTkFrame(self, fg_color="transparent")
        language_row.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 4))
        ctk.CTkLabel(language_row, text="Language:", text_color=MUTED).pack(side="left")
        self.language_menu = ctk.CTkOptionMenu(
            language_row,
            values=list(self.known.values()),
            width=150,
            command=self.language_picked,
            state="disabled",
        )
        self.language_menu.set("detecting ...")
        self.language_menu.pack(side="left", padx=(8, 0))
        self.translation = ctk.CTkLabel(self, text="Translating ...", wraplength=WRAP_START, justify="left", anchor="w")
        self.translation.grid(row=2, column=0, sticky="ew", padx=16)
        self.word_area = ctk.CTkFrame(self, fg_color="transparent")
        self.word_area.grid(row=3, column=0, sticky="ew", padx=10, pady=(6, 0))
        self.word_area.grid_columnconfigure(0, weight=1)

        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=4, column=0, sticky="ew", padx=16, pady=12)
        bottom.grid_columnconfigure(0, weight=1)
        self.status = ctk.CTkLabel(bottom, text="", anchor="w", justify="left", wraplength=WRAP_START)
        self.status.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 6))
        self.add_button = ctk.CTkButton(
            bottom, text="Add (Enter)", width=110, command=self.add_current, state="disabled"
        )
        self.add_button.grid(row=1, column=0, sticky="w")
        self.dictionary_button = ctk.CTkButton(
            bottom,
            text="Dictionary (B)",
            width=110,
            command=self.open_dictionary,
            state="disabled",
            fg_color="transparent",
            border_width=1,
            text_color=("gray10", "gray90"),
        )
        self.dictionary_button.grid(row=1, column=1, padx=8)
        ctk.CTkButton(
            bottom,
            text="Close (Esc)",
            width=90,
            command=self.destroy,
            fg_color="transparent",
            border_width=1,
            text_color=("gray10", "gray90"),
        ).grid(row=1, column=2)

        self.bind("<Return>", lambda _event: self.add_current())
        self.bind("<KP_Enter>", lambda _event: self.add_current())
        self.bind("<Escape>", lambda _event: self.destroy())
        self.bind("<Key-b>", lambda _event: self.open_dictionary())
        self.bind("<Key-B>", lambda _event: self.open_dictionary())
        self.bind("<Down>", lambda _event: self.select(self.current + 1))
        self.bind("<Up>", lambda _event: self.select(self.current - 1))

        self.place_near(position)
        self.lift()
        self.attributes("-topmost", True)  # started by a hotkey: come to the front
        self.pending = [
            self.after(300, lambda: self.attributes("-topmost", False)),
            self.after(50, self.focus_force),
        ]

    def destroy(self):
        for job in self.pending:
            try:
                self.after_cancel(job)
            except Exception:  # noqa: BLE001 - already run
                pass
        self.pending = []
        super().destroy()

    def fit_text(self, event=None):
        """Wrap every text to the width the window really has: CTk scales a
        wraplength, but not always the way the window's width is scaled
        (a monitor with other scaling), and the text was cut off."""
        if event is not None and event.widget is not self:
            return
        width = self.winfo_width()
        if width <= 1:
            return
        scale = ctk.ScalingTracker.get_widget_scaling(self)
        wraps = [(self.source_label, 32), (self.translation, 32), (self.status, 32)]
        wraps += [(label, 20 + 20) for label in self.card_texts]  # word area + card padding
        for label, padding in wraps:
            label.configure(wraplength=max(100, int(width / scale - padding - TEXT_MARGIN)))

    def place_near(self, position):
        """Just below the mouse pointer, kept on the screen."""
        if position is None:
            return
        self.update_idletasks()
        x, y = position
        x = max(0, min(x - 40, self.winfo_screenwidth() - WIDTH - 10))
        y = max(0, min(y + 20, self.winfo_screenheight() - 420))
        self.geometry(f"+{x}+{y}")

    # --- translating ----------------------------------------------------------

    def start(self, language=None):
        """Translate in the background - in `language` when it's given,
        else in the detected one; the window stays responsive."""
        if not self.source:
            self.show({"error": "Nothing is highlighted - highlight a word or a sentence first."})
            return
        self.requests += 1
        request = self.requests
        answer = {}

        def work():
            try:
                answer["result"] = (
                    self.translate_text(self.source)
                    if language is None
                    else self.translate_text(self.source, language=language)
                )
            except Exception as error:  # noqa: BLE001 - shown in the window
                answer["result"] = {"error": str(error)}

        def poll():
            if request != self.requests:
                return  # a newer request is running
            if "result" not in answer:
                self.pending.append(self.after(100, poll))
                return
            self.show(answer["result"])

        threading.Thread(target=work, daemon=True).start()
        self.pending.append(self.after(100, poll))

    def language_picked(self, name):
        """The language was corrected: translate again in it (issue #132)."""
        code = next((code for code, label in self.known.items() if label == name), None)
        if code is None or (self.result and self.result.get("language") == code):
            return
        self.clear()
        self.language_menu.configure(state="disabled")
        self.translation.configure(text=f"Translating as {name} ...")
        self.start(code)

    def clear(self):
        """Back to the state before the first answer: no cards, nothing to add."""
        for card in self.cards:
            card.destroy()
        self.result = None
        self.words, self.cards, self.card_texts = [], [], []
        self.current = 0
        self.added = set()
        self.add_button.configure(state="disabled")
        self.dictionary_button.configure(state="disabled")
        self.set_status("", MUTED)

    def show(self, result):
        if "error" in result:
            self.translation.configure(text="")
            self.set_status(result["error"], ERROR)
            self.show_language(self.result["language"] if self.result else None)
            return
        self.result = result
        self.words = result["words"]
        language = result["language"]
        self.show_language(language)
        if language not in self.known:
            self.words = []  # not one of your languages: nothing to add, Enter included
            self.translation.configure(text=result["translation"])
            self.set_status("Not one of your languages - pick its language above to add it.", MUTED)
            return
        label = self.known[language]
        if result["kind"] == "sentence":
            self.translation.configure(text=f"{result['translation']}\n\n({label})")
        else:
            self.translation.configure(text=f"({label})")
        for index, word in enumerate(self.words):
            card = ctk.CTkFrame(self.word_area, corner_radius=6, fg_color="transparent")
            card.grid(row=index, column=0, sticky="ew", pady=2)
            card.grid_columnconfigure(0, weight=1)
            heading = headword(word) + (f"   {word_details(word)}" if word_details(word) else "")
            labels = [
                ctk.CTkLabel(card, text=heading, anchor="w", font=ctk.CTkFont(weight="bold")),
                ctk.CTkLabel(card, text=word_text(word), justify="left", anchor="w", wraplength=WRAP_START),
            ]
            for row, label in enumerate(labels):
                label.grid(row=row, column=0, sticky="ew", padx=10, pady=(6 if row == 0 else 0, 6 if row else 0))
            self.card_texts.append(labels[1])
            for widget in (card, *labels):
                widget.bind("<Button-1>", lambda _event, i=index: self.select(i))
            self.cards.append(card)
        self.fit_text()
        if self.words:
            self.select(0)
        else:
            self.set_status("No words to add from this sentence.", MUTED)

    def show_language(self, language):
        self.language_menu.configure(state="normal" if self.source else "disabled")
        self.language_menu.set(self.known.get(language, PICK_LANGUAGE))

    # --- words ---------------------------------------------------------------

    def select(self, index):
        if not self.words:
            return
        self.current = max(0, min(index, len(self.words) - 1))
        for i, card in enumerate(self.cards):
            card.configure(fg_color=SELECTED if i == self.current else "transparent")
        word = self.words[self.current]
        added = self.current in self.added
        self.add_button.configure(state="disabled" if added else "normal")
        self.dictionary_button.configure(state="normal" if translator.dictionary_url(word) else "disabled")
        self.set_status("Added to today's words." if added else "", OK)

    def add_current(self):
        if not self.words or self.current in self.added:
            return
        word = self.words[self.current]
        try:
            new = self.add(word)
        except Exception as error:  # noqa: BLE001 - shown in the window
            self.set_status(f"Couldn't add it: {error}", ERROR)
            return
        self.added.add(self.current)
        self.add_button.configure(state="disabled")
        self.set_status("Added to today's words." if new else "Already in today's words.", OK)
        if self.result["kind"] == "word":
            self.pending.append(self.after(700, self.destroy))

    def open_dictionary(self):
        if not self.words:
            return
        url = translator.dictionary_url(self.words[self.current])
        if url:
            self.open_url(url)

    def set_status(self, text, color):
        self.status.configure(text=text, text_color=color)


def mouse_position():
    try:
        import win32api

        return win32api.GetCursorPos()
    except Exception:  # noqa: BLE001 - no pywin32: the window goes where Tk puts it
        return None


def main(argv=None):
    """Started by translate.exe, a gui-script with no console: an error is
    shown in a message box."""
    ensure_allowed("translate", window=True)
    if sys.platform != "win32":
        messagebox.showerror(TITLE, "translate works only on Windows - it copies the highlighted text with Ctrl+C.")
        sys.exit(1)
    record_usage("translate")
    text, copied = selection.highlighted_text()  # before a window takes the focus away
    if not copied:  # nothing highlighted: never send what happens to be on the clipboard (issue #150)
        text = ""
    single_instance.set_app_id(APP_ID)  # the taskbar shows the B icon, not Python's
    try:
        ctk.set_appearance_mode("system")
        app = TranslateApp(text, position=mouse_position())
        app.start()
        app.mainloop()
    except Exception as error:  # noqa: BLE001 - nowhere else to report it
        messagebox.showerror(TITLE, f"Translate stopped:\n\n{error}")
        raise


if __name__ == "__main__":
    main()
