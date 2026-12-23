@echo off
rem Abre la app de escritorio sin dejar una consola abierta.
rem Primero comprueba que se pueda cargar: con pyw los errores no se ven.
title EPE - Iniciando la app
pushd "%~dp0" || goto sin_carpeta
echo Abriendo la app...

where py >nul 2>nul || goto sin_python
py -c "import tkinter, playwright" 2>nul || goto sin_dependencias
py -c "import sys; sys.tracebacklimit = 0; import app_escritorio" || goto con_error

start "" pyw "%~dp0app_escritorio.py"
popd
exit /b 0

:sin_carpeta
echo.
echo No se puede abrir desde esta ubicacion.
echo Copia la carpeta del proyecto al disco de esta PC y proba de nuevo.
goto fin

:sin_python
echo.
echo No se encontro Python en esta PC.
echo Segui el paso 1 de docs\guia_companeros.md y despues ejecuta instalar.bat
goto fin

:sin_dependencias
echo.
echo Falta instalar lo que usa la app.
echo Ejecuta instalar.bat y proba de nuevo.
goto fin

:con_error
echo.
echo La app no pudo cargar. Sacale una foto a este mensaje y pasaselo
echo a quien mantiene la herramienta.

:fin
echo.
pause
exit /b 1
