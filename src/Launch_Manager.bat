@echo off
setlocal
cd /d "%~dp0"

where py.exe >nul 2>&1
if errorlevel 1 goto TRY_PYTHON
py.exe -3 -c "import sys,tkinter;sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if errorlevel 1 goto TRY_PYTHON
where pyw.exe >nul 2>&1
if errorlevel 1 goto START_WITH_PY
start "" pyw.exe -3 "%~dp0PolyStrata_Manager.py"
exit /b 0

:START_WITH_PY
start "" py.exe -3 "%~dp0PolyStrata_Manager.py"
exit /b 0

:TRY_PYTHON
where python.exe >nul 2>&1
if errorlevel 1 goto NO_PYTHON
python.exe -c "import sys,tkinter;sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if errorlevel 1 goto NO_PYTHON
where pythonw.exe >nul 2>&1
if errorlevel 1 goto START_WITH_PYTHON
start "" pythonw.exe "%~dp0PolyStrata_Manager.py"
exit /b 0

:START_WITH_PYTHON
start "" python.exe "%~dp0PolyStrata_Manager.py"
exit /b 0

:NO_PYTHON
echo Python 3.10 or newer with Tcl/Tk was not found.
echo Install Python for Windows and include Tcl/Tk.
echo https://www.python.org/downloads/windows/
pause
exit /b 1
