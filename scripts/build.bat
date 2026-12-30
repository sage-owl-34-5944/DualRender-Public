@echo off
cd /d "%~dp0.."
setlocal
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
if /I "%~d0"=="C:" (
    echo Copy the source tree to a writable non-C drive before running tests and build.
    exit /b 1
)
if not exist "%CD%\build\testtmp" mkdir "%CD%\build\testtmp"
set "TEMP=%CD%\build\testtmp"
set "TMP=%TEMP%"
set "LOCALAPPDATA=%TEMP%"
set "DR_BLENDER=%TEMP%\dualrender-no-render-tests-disabled.exe"
echo [1/2] running tests...
py -3.12 -m unittest discover -s tests -v
if errorlevel 1 exit /b 1
py -3.12 tests\automation_smoke.py
if errorlevel 1 exit /b 1
echo [2/2] building EXE...
for %%f in (*.spec) do (
    py -3.12 -m PyInstaller "%%f" --noconfirm --clean --distpath dist --workpath build
    if errorlevel 1 exit /b 1
)
py -3.12 scripts\bundle.py
if errorlevel 1 exit /b 1
echo done: dist\ (see dist folder)
