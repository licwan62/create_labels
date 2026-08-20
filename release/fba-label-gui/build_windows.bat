@echo off
setlocal
cd /d "%~dp0"
python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name FBA_Label_GUI ^
  --distpath . ^
  --workpath build ^
  --specpath build ^
  --exclude-module pandas ^
  --exclude-module numpy ^
  --exclude-module PIL ^
  --exclude-module IPython ^
  --exclude-module pytest ^
  --exclude-module scipy ^
  --exclude-module matplotlib ^
  --exclude-module sqlalchemy ^
  --exclude-module lxml ^
  --exclude-module psutil ^
  --exclude-module zmq ^
  fba_label_gui.py
if errorlevel 1 exit /b %errorlevel%
echo.
echo Build complete: %CD%\FBA_Label_GUI.exe
endlocal
