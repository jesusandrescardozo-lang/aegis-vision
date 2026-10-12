@echo off
chcp 65001 >nul 2>nul
title AEGIS VISION - Instalador
cd /d "%~dp0"

echo ======================================================================
echo   AEGIS VISION - Instalador del sistema (Windows)
echo ======================================================================
echo.

rem --- Buscar un intérprete de Python utilizable -------------------------
set "PY="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=py -3"

if defined PY goto ejecutar
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=python"

if defined PY goto ejecutar
echo [ERROR] No se encontro Python 3.10 o superior.
echo         Instala Python desde https://www.python.org/downloads/
echo         y marca la opcion "Add python.exe to PATH".
echo.
pause
exit /b 1

:ejecutar
echo Usando: %PY%
echo.
%PY% instalar.py %*
set "CODIGO=%errorlevel%"

echo.
if "%CODIGO%"=="0" (
    echo Instalacion correcta. Arranca el sistema con:  py main.py
) else if "%CODIGO%"=="2" (
    echo Instalacion completada con avisos. Revisa los mensajes anteriores.
) else (
    echo La instalacion termino con errores (codigo %CODIGO%).
)
echo.
pause
exit /b %CODIGO%
