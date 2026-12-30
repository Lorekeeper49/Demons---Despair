[app]

# The phone app (src/mobile), built by Buildozer for Android — on GitHub by .github/workflows/android.yml
# (on demand, and for every v* tag through release.yml), or locally through WSL with `build distributions.bat`.
# The root main.py is the entry point; it starts src/mobile/main.py.

# Written into Android's strings.xml unescaped, so the & has to be XML's &amp;
# (the phone still shows "Demons & Despair"); a bare & fails the Gradle build.
title = Demons &amp; Despair
package.name = demonsanddespair
package.domain = org.lorekeeper49
version = 0.1.0

# The whole project folder is the app; what it doesn't need is left out below. The game data —
# actions/, demons/, forms/, shapeshifts/, species/ (core/paths.py's DATA_FOLDERS) and translations.json
# (DATA_FILES) — has to be in here: that's why json and md are in include_exts, and
# tests/test_packaging.py checks that nothing below leaves them out.
source.dir = .
source.include_exts = py,json,md,png,ttf,txt
# The desktop app, the server, tests, build output and release archives; the desktop's audio and video
# (the phone app has no sound yet). Folders starting with "." (.git, .github, .buildozer...) are always
# skipped by Buildozer.
source.exclude_dirs = tests, build, dist, bin, releases, venv, src/desktop, src/server, src/assets/audio, src/assets/video
# Saves and settings stay on the machine that made them: the phone keeps its own (core/paths.py's USER_DIR).
source.exclude_patterns = characters.pkl, options.json, music_library.json, readme.md, claude.md, battle_rules.md, readable_rules.md, requirements*.txt

# websockets and certifi (the certificates for wss://): joining a table, core/network.py.
requirements = python3,kivy,websockets,certifi

orientation = portrait
fullscreen = 0
# PLACEHOLDERS until the real art: plain red Cinzel on black (the old ones were Flet's logo). Replace the
# files, keeping their names: the icon square (1024x1024), the splash centred on presplash_color.
icon.filename = %(source.dir)s/src/assets/images/icon.png
presplash.filename = %(source.dir)s/src/assets/images/splash_android.png
android.presplash_color = #000000

android.api = 34
android.minapi = 24
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True
# A release build (`buildozer android release`, what .github/workflows/android.yml runs when the repo has
# a signing key) makes an APK people install themselves, not a Play Store bundle (.aab).
android.release_artifact = apk
# To join a table. (Characters are saved in the app's private storage, which needs none.)
android.permissions = android.permission.INTERNET
# A table's QR code leads to a page whose button opens the app (core/table_link.py): which links are ours, and
# that one opened while the app is running goes to it rather than starting a second copy.
android.manifest.intent_filters = src/mobile/join_link.xml
android.manifest.launch_mode = singleTask

# iOS (kivy-ios, on a Mac): `toolchain build python3 kivy` and `toolchain pip install websockets certifi`, then `toolchain create DemonsAndDespair .`
# from the project root; the same root main.py starts the app.
ios.kivy_ios_url = https://github.com/kivy/kivy-ios
ios.kivy_ios_branch = master

# python-for-android, pinned to a development commit: its 2026.05.09 release
# (Buildozer's default, the master branch) resolves pure-Python packages for
# the phone but installs them with the build machine's pip, which refuses an
# Android-only wheel (charset_normalizer, from Kivy's requests). Fixed by
# 5865575 on develop; move to the next release once it's out.
p4a.branch = develop
p4a.commit = bb42398b3eb7cf4d8c156b0612d98dd46e76e43b

[buildozer]
log_level = 2
warn_on_root = 1
