@echo off
REM Ejecuta la extraccion incremental de e-Stat (para el Programador de tareas de Windows)
cd /d "%~dp0"
python src\01_extract_estat.py
