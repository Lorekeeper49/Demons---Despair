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

rem --- Desktop (PyInstaller) ---
rem PyInstaller deletes the folder it builds into, so it builds into build\desktop. Only the program itself
rem (the .exe and _internal) is then copied into dist: the saves folder there is never touched.

if "%BUILD_DESKTOP%"=="1" (
    echo [DESKTOP] Building with PyInstaller...
    py -m PyInstaller ^
        --noconfirm ^
        --distpath "build\desktop" ^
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
        call :install_desktop
    )
    echo.
)

rem --- Android (Buildozer via WSL) ---

if "%BUILD_ANDROID%"=="1" (
    echo [ANDROID] Building with Buildozer via WSL...
    wsl --exec buildozer android release
    if errorlevel 1 (
        echo [ANDROID] FAILED. Check that WSL and Buildozer are installed,
        echo           and that buildozer.spec exists in the project root.
        echo           Or build it on GitHub instead: gh workflow run android.yml
    ) else (
        echo [ANDROID] Done -- bin\
    )
    echo.
)

rem --- iOS (kivy-ios -- macOS only) ---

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

rem --- Web (browser build) ---
rem No compiled artifact -- this is the same NiceGUI app run with native=False
rem instead of a pywebview window. This step just verifies dependencies install
rem cleanly; deploy by pushing render.yaml's "demons-and-despair-app" service to
rem Render, or run it yourself elsewhere with: py src\desktop\main.py --web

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
exit /b

:install_desktop
set "BUILT=build\desktop\Demons and Despair"
set "APP=dist\Demons and Despair"
if not exist "%APP%" mkdir "%APP%"
rem The .exe goes first: if the app is open this fails, before anything has been changed.
copy /y "%BUILT%\Demons and Despair.exe" "%APP%\" > nul
if errorlevel 1 (
    echo [DESKTOP] FAILED -- couldn't replace the app in %APP%\. Close it if it's open, then build again.
    exit /b 1
)
robocopy "%BUILT%\_internal" "%APP%\_internal" /MIR /R:2 /W:1 /NFL /NDL /NJH /NJS /NP > nul
if errorlevel 8 (
    echo [DESKTOP] FAILED -- couldn't copy all of the app into %APP%\. Close it if it's open, then build again.
    exit /b 1
)
rem The game data (actions, demons, forms, shapeshifts, species, translations.json) has to have come
rem along: the built app loads it and exits 1 if anything is missing (core/selfcheck.py).
start "" /wait "%APP%\Demons and Despair.exe" --self-check
if errorlevel 1 (
    echo [DESKTOP] FAILED -- the build is missing its game data (JSON^). To see what, run:
    echo           "%APP%\Demons and Despair.exe" --self-check
    exit /b 1
)
echo [DESKTOP] Done -- %APP%\  (game data checked, saves kept)
exit /b 0
