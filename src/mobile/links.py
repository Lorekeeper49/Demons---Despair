"""Links that open the phone app: `demonsanddespair://join?table=...`, from the button on the page a table's
QR code leads to (core/table_link.py). Android hands them over as an Intent, either the one that started the
app or a new one while it's running (src/mobile/join_link.xml says which links are ours; buildozer.spec adds
it to the app's manifest). Elsewhere there's nothing to listen to."""
from __future__ import annotations

from typing import Callable

from kivy.clock import Clock
from kivy.utils import platform

_FROM_HISTORY = 0x00100000  # Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY: an old link, handed over again


def listen(on_link: Callable[[str], None]) -> None:
    """Call `on_link(the link)` on Kivy's thread for the link that started the app, if one did, and for
    each one opened from now on."""
    if platform != "android":
        return
    from android import activity  # type: ignore[import-not-found]  # python-for-android
    from jnius import autoclass  # type: ignore[import-not-found]

    def opened(intent) -> None:
        link = intent.getDataString() if intent is not None else None
        if link and not intent.getFlags() & _FROM_HISTORY:
            Clock.schedule_once(lambda *_: on_link(link), 0)

    activity.bind(on_new_intent=opened)
    opened(autoclass("org.kivy.android.PythonActivity").mActivity.getIntent())
