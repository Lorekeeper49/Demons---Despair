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
echo   A  All of the above
echo.
set /p CHOICE="  Target [1/2/3/A]: "

set CHOICE=%CHOICE: =%
if /i "%CHOICE%"=="a" set CHOICE=123

set BUILD_DESKTOP=0
set BUILD_ANDROID=0
set BUILD_IOS=0

echo %CHOICE% | findstr "1" > nul && set BUILD_DESKTOP=1
echo %CHOICE% | findstr "2" > nul && set BUILD_ANDROID=1
echo %CHOICE% | findstr "3" > nul && set BUILD_IOS=1

echo.

:: ── Desktop (PyInstaller) ─────────────────────────────────────────────────────

if "%BUILD_DESKTOP%"=="1" (
    echo [DESKTOP] Building with PyInstaller...
    py -m PyInstaller ^
        --noconfirm ^
        --name "Demons and Despair" ^
        --windowed ^
        --add-data "src\assets;assets" ^
        --collect-all nicegui ^
        --collect-all pywebview ^
        src\desktop\main.py
    if errorlevel 1 (
        echo [DESKTOP] FAILED.
    ) else (
        echo [DESKTOP] Done -- dist\Demons and Despair\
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
    echo         toolchain create DemonsAndDespair src/mobile/main.py
    echo         toolchain build DemonsAndDespair
    echo.
)

echo Done.
pause
