# What this addon tells Boring Stuff. Import only from core here, never a
# command of the addon (see core/addons.py).

from core.addons import Addon
from core.configuration.settings import TEXT, Setting, check_not_empty

ADDON = Addon(
    settings=(
        Setting(
            "helloAddon.greeting",
            TEXT,
            "Hello",
            "Greeting",
            "The word hello-addon greets with.",
            ("hello-addon",),
            check_not_empty,
        ),
    ),
    sections={"helloAddon": "Hello addon"},
)
