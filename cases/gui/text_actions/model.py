# The Text actions palette without its window (issue #121): the clipboard
# text, the actions that match what was typed, and each action's result -
# so the logic is tested without Tk.

from dataclasses import dataclass

from core.text_actions import TextActionError

SHOWN_CHARS = 5000  # of the clipboard and of a result; longer text is cut in the window only


@dataclass(frozen=True)
class Preview:
    text: str | None  # the result, or None if the action failed
    error: str | None = None
    notes: tuple = ()
    warnings: tuple = ()
    image: object = None  # a Pillow image when the result is one (a QR code)


def shorten(text, limit=SHOWN_CHARS):
    """`text` cut to `limit` characters for showing, with how much is left out."""
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n\n... ({len(text) - limit:,} more characters)"


class Palette:
    def __init__(self, text, actions):
        self.text = text or ""
        self.actions = list(actions)
        self._previews = {}

    @property
    def has_text(self):
        return bool(self.text)

    def set_text(self, text):
        """The clipboard changed: results are worked out again."""
        self.text = text or ""
        self._previews.clear()

    def matching(self, query):
        """The actions whose title or name contains every word typed, in
        their own order; none while there is no text to run them on."""
        if not self.has_text:
            return []
        words = query.lower().split()
        return [
            action for action in self.actions if all(word in f"{action.title} {action.name}".lower() for word in words)
        ]

    def preview(self, action):
        """The action's result on the clipboard text - worked out once."""
        if action.name not in self._previews:
            try:
                result = action.run(self.text)
                self._previews[action.name] = Preview(
                    result.text, notes=tuple(result.notes), warnings=tuple(result.warnings), image=result.image
                )
            except TextActionError as error:
                self._previews[action.name] = Preview(None, error=str(error))
        return self._previews[action.name]
