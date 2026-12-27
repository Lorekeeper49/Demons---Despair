"""Picking a file to read on a phone. Android: the system's own file picker (Storage Access Framework,
Intent.ACTION_OPEN_DOCUMENT), read through the ContentResolver, so the app needs no storage permission and
any file the phone can see works (Downloads, Drive, what a chat app saved). Elsewhere (a PC trying the app
out, iOS) there's nothing here: the screen shows Kivy's own file browser instead (mobile/screens/importing.py).

Written for python-for-android's `android` module and pyjnius, which only exist in the Android build."""
from __future__ import annotations

from pathlib import PurePosixPath
from typing import Callable

from kivy.clock import Clock
from kivy.utils import platform

_REQUEST_CODE = 0x4A53  # which activity result is ours
_RESULT_OK = -1         # android.app.Activity.RESULT_OK


def system_picker_available() -> bool:
    return platform == "android"


def pick_text_file(on_text: Callable[[str, str], None], on_error: Callable[[str], None]) -> None:
    """Open Android's file picker; when a file's picked, `on_text(its text, a name for it)` is called on
    Kivy's thread (`on_error(why)` if it couldn't be read). Nothing's called if the picker's cancelled."""
    from android import activity  # type: ignore[import-not-found]  # python-for-android
    from jnius import autoclass  # type: ignore[import-not-found]

    intent_class = autoclass("android.content.Intent")
    python_activity = autoclass("org.kivy.android.PythonActivity").mActivity

    def picked(request_code, result_code, data):
        if request_code != _REQUEST_CODE:
            return
        activity.unbind(on_activity_result=picked)
        if result_code != _RESULT_OK or data is None:
            return
        try:
            uri = data.getData()
            text = _read_all(python_activity.getContentResolver().openInputStream(uri), autoclass)
            name = _name_of(uri.getLastPathSegment() or "")
        except Exception as exc:  # (whatever Java threw: say so, don't crash the app)
            message = str(exc) or type(exc).__name__
            Clock.schedule_once(lambda *_: on_error(message), 0)
            return
        Clock.schedule_once(lambda *_: on_text(text, name), 0)

    intent = intent_class(intent_class.ACTION_OPEN_DOCUMENT)
    intent.addCategory(intent_class.CATEGORY_OPENABLE)
    intent.setType("*/*")  # a .json file often has no type a phone knows, so don't filter on one
    activity.bind(on_activity_result=picked)
    python_activity.startActivityForResult(intent, _REQUEST_CODE)


def _read_all(stream, autoclass) -> str:
    scanner = autoclass("java.util.Scanner")(stream, "UTF-8").useDelimiter("\\A")  # \A: the whole thing at once
    try:
        return scanner.next() if scanner.hasNext() else ""
    finally:
        scanner.close()


def _name_of(segment: str) -> str:
    """A file's name without .json, from the end of its Android document id ("primary:Download/justo.json")."""
    name = PurePosixPath(segment.rsplit(":", 1)[-1]).name
    return name[:-5] if name.lower().endswith(".json") else name
