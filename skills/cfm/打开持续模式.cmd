@echo off
setlocal DisableDelayedExpansion
set "VAC_PY="
for %%P in (pythonw.exe) do set "VAC_PY=%%~$PATH:P"
if defined VAC_PY goto :launch
for %%P in (pyw.exe) do set "VAC_PY=%%~$PATH:P"
if defined VAC_PY goto :launch
echo Install Python 3 with Tk and add it to PATH. Then open this launcher again.
pause
exit /b 1
:launch
if "%~1"=="" goto :picker
if not exist "%~f1\." goto :picker
start "" "%VAC_PY%" -I -B -X utf8 "%~dp0scripts\panel.py" --root "%~f1\."
exit /b %errorlevel%
:picker
start "" "%VAC_PY%" -I -B -X utf8 "%~dp0scripts\panel.py"
exit /b %errorlevel%
