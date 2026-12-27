"""A screenshot of a whole page, top to bottom, past what the window shows: the phone's own scrolling
screenshot ("Capture more") never comes up for a Kivy app, since Kivy draws everything onto one OpenGL
surface and Android can't tell there's more to scroll.

`save_page(widget)` draws the widget (a Page's scrolling body) into an off-screen buffer on the app's black
background and saves it as a PNG. On Android it goes into the phone's gallery (Pictures/Demons & Despair)
through MediaStore, which needs no storage permission on Android 10 and later; elsewhere (and on an older
Android) into USER_DIR/screenshots/.

The Android part is written for python-for-android's pyjnius, which only exists in the Android build, like
mobile/files.py. NOT VERIFIED ON A PHONE."""
from __future__ import annotations

import time
from pathlib import Path

from kivy.graphics import ClearBuffers, ClearColor, Fbo, Scale, Translate
from kivy.utils import platform

from core.paths import user_path
from mobile import theme

GALLERY_FOLDER = "Pictures/Demons & Despair"  # MediaStore's RELATIVE_PATH
_MEDIASTORE_SINCE = 29                         # Android 10: RELATIVE_PATH, no storage permission needed


def file_name(page_name: str) -> str:
    return f"demons_and_despair_{page_name}_{time.strftime('%Y%m%d_%H%M%S')}.png"


def save_page(widget, page_name: str) -> str:
    """Save `widget` whole as a PNG; returns where it went, in words for a toast. Raises on failure."""
    name = file_name(page_name)
    if platform == "android" and _sdk_int() >= _MEDIASTORE_SINCE:
        temporary = user_path("screenshots", ".pending.png")
        render_png(widget, temporary)
        try:
            _to_gallery(temporary.read_bytes(), name)
        finally:
            temporary.unlink(missing_ok=True)
        return f"{GALLERY_FOLDER}/{name}"
    path = user_path("screenshots", name)
    render_png(widget, path)
    return str(path)


def render_png(widget, path: Path) -> None:
    """Draw the widget whole (Kivy's export_to_png, but onto the app's background instead of transparency,
    which washes out dark text), shrunk if needed to fit the graphics card's largest texture."""
    path.parent.mkdir(parents=True, exist_ok=True)
    width, height = max(1, widget.width), max(1, widget.height)
    scale = min(1.0, _max_texture_size() / max(width, height))
    parent = widget.parent
    index = parent.canvas.indexof(widget.canvas) if parent is not None else -1
    if index > -1:  # a canvas can only be in one place: lend it to the buffer
        parent.canvas.remove(widget.canvas)
    fbo = Fbo(size=(int(width * scale), int(height * scale)), with_stencilbuffer=True)
    with fbo:
        ClearColor(*theme.BACKGROUND[:3], 1)
        ClearBuffers()
        Scale(1, -1, 1)
        Scale(scale, scale, 1)
        Translate(-widget.x, -widget.y - height, 0)
    try:
        fbo.add(widget.canvas)
        fbo.draw()
        fbo.texture.save(str(path), flipped=False)
    finally:
        fbo.remove(widget.canvas)
        if index > -1:
            parent.canvas.insert(index, widget.canvas)


def _max_texture_size() -> int:
    try:
        from kivy.graphics.opengl import GL_MAX_TEXTURE_SIZE, glGetIntegerv
        size = glGetIntegerv(GL_MAX_TEXTURE_SIZE)
        size = size[0] if isinstance(size, (list, tuple)) else int(size)
        return size if size > 0 else 4096
    except Exception:
        return 4096  # every phone GPU manages this much


def _sdk_int() -> int:
    from jnius import autoclass  # type: ignore[import-not-found]
    return autoclass("android.os.Build$VERSION").SDK_INT


def _to_gallery(data: bytes, name: str) -> None:
    """Put a PNG in the phone's gallery: a MediaStore entry under Pictures/Demons & Despair, written through
    the ContentResolver (no storage permission on Android 10+)."""
    from jnius import autoclass  # type: ignore[import-not-found]

    columns = autoclass("android.provider.MediaStore$MediaColumns")
    images = autoclass("android.provider.MediaStore$Images$Media")
    resolver = autoclass("org.kivy.android.PythonActivity").mActivity.getContentResolver()
    values = autoclass("android.content.ContentValues")()
    values.put(columns.DISPLAY_NAME, name)
    values.put(columns.MIME_TYPE, "image/png")
    values.put(columns.RELATIVE_PATH, GALLERY_FOLDER)
    uri = resolver.insert(images.EXTERNAL_CONTENT_URI, values)
    if uri is None:
        raise OSError("the gallery wouldn't take a new picture")
    try:
        stream = resolver.openOutputStream(uri)
        if stream is None:
            raise OSError("couldn't open the new picture to write it")
        try:
            stream.write(bytearray(data))
        finally:
            stream.close()
    except Exception:
        resolver.delete(uri, None, None)  # don't leave an empty picture in the gallery
        raise
