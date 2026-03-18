@echo off
cd /d "%~dp0"
if exist venv_win\Scripts\activate.bat call venv_win\Scripts\activate.bat
python -m backend.main
