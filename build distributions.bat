@echo off
setlocal enabledelayedexpansion
chcp 65001 > nul

echo.
echo  =============================================
echo   Demons ^& Despair  --  Build Distributions
echo  =============================================
echo.
echo   1  Desktop  (PyInstaller / NiceGUI)
echo   2  Android  (Buildozer via WSL / Kivy)
echo   3  iOS      (kivy-ios -- requires macOS)
echo   4  Web      (browser build / NiceGUI --web)
echo   A  All of the above
echo.
set /p CHOICE="  Target [1/2/3/4/A]: "

set CHOICE=%CHOICE: =%
if /i "%CHOICE%"=="a" set CHOICE=1234

set BUILD_DESKTOP=0
set BUILD_ANDROID=0
set BUILD_IOS=0
set BUILD_WEB=0

echo %CHOICE% | findstr "1" > nul && set BUILD_DESKTOP=1
echo %CHOICE% | findstr "2" > nul && set BUILD_ANDROID=1
echo %CHOICE% | findstr "3" > nul && set BUILD_IOS=1
echo %CHOICE% | findstr "4" > nul && set BUILD_WEB=1

echo.

:: ── Desktop (PyInstaller) ─────────────────────────────────────────────────────

if "%BUILD_DESKTOP%"=="1" (
    echo [DESKTOP] Building with PyInstaller...
    py -m PyInstaller ^
        --noconfirm ^
        --name "Demons and Despair" ^
        --windowed ^
        --add-data "src\assets;assets" ^
        --add-data "actions;actions" ^
        --add-data "demons;demons" ^
        --add-data "forms;forms" ^
        --add-data "shapeshifts;shapeshifts" ^
        --add-data "species;species" ^
        --add-data "translations.json;." ^
        --collect-all nicegui ^
        --collect-all webview ^
        src\desktop\main.py
    if errorlevel 1 (
        echo [DESKTOP] FAILED.
    ) else (
        rem The game data ^(actions, demons, forms, shapeshifts, species, translations.json^) has to have come
        rem along: the built app loads it and exits 1 if anything is missing ^(core/selfcheck.py^).
        start "" /wait "dist\Demons and Despair\Demons and Despair.exe" --self-check
        if errorlevel 1 (
            echo [DESKTOP] FAILED -- the build is missing its game data ^(JSON^). To see what, run:
            echo           "dist\Demons and Despair\Demons and Despair.exe" --self-check
        ) else (
            echo [DESKTOP] Done -- dist\Demons and Despair\  ^(game data checked^)
        )
    )
    echo.
)

:: ── Android (Buildozer via WSL) ───────────────────────────────────────────────

if "%BUILD_ANDROID%"=="1" (
    echo [ANDROID] Building with Buildozer via WSL...
    wsl --exec buildozer android release
    if errorlevel 1 (
        echo [ANDROID] FAILED. Check that WSL and Buildozer are installed,
        echo           and that buildozer.spec exists in the project root.
    ) else (
        echo [ANDROID] Done -- bin\
    )
    echo.
)

:: ── iOS (kivy-ios -- macOS only) ──────────────────────────────────────────────

if "%BUILD_IOS%"=="1" (
    echo [iOS] iOS builds require macOS and kivy-ios -- skipping on Windows.
    echo.
    echo       To build on a Mac:
    echo         toolchain build python3 kivy
    echo         toolchain pip install websockets certifi
    echo         toolchain create DemonsAndDespair .     ^(the project root: main.py + game data^)
    echo         toolchain build DemonsAndDespair
    echo.
)

:: ── Web (browser build) ────────────────────────────────────────────────────────
:: No compiled artifact -- this is the same NiceGUI app run with native=False
:: instead of a pywebview window. This step just verifies dependencies install
:: cleanly; deploy by pushing render.yaml's "demons-and-despair-app" service to
:: Render, or run it yourself elsewhere with: py src\desktop\main.py --web

if "%BUILD_WEB%"=="1" (
    echo [WEB] Verifying dependencies install...
    py -m pip install . -q
    if errorlevel 1 (
        echo [WEB] FAILED -- dependency install errored, see above.
    ) else (
        echo [WEB] Dependencies OK.
        echo [WEB] Run locally with:  py src\desktop\main.py --web
        echo [WEB] Deploy by pushing this repo to Render -- see render.yaml
        echo       ^("demons-and-despair-app" service^).
        echo [WEB] NOTE: manuscript/character/video import use native file
        echo       pickers and won't work for a client on a different machine.
    )
    echo.
)

echo Done.
pause
