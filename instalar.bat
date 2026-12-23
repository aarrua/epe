@echo off
rem Instala las dependencias solo para el usuario actual, sin administrador.
title EPE - Instalacion
pushd "%~dp0" || goto sin_carpeta

where py >nul 2>nul || goto sin_python
py --version 2>nul || py install default || goto con_error

echo.
echo Instalando dependencias...
py -m pip install --user -r requirements.txt || goto con_error
py -c "import tkinter, playwright" || goto con_error

echo.
echo Listo. Ya podes abrir iniciar_app.bat
popd
pause
exit /b 0

:sin_carpeta
echo.
echo No se puede instalar desde esta ubicacion.
echo Copia la carpeta del proyecto al disco de esta PC y proba de nuevo.
goto fin

:sin_python
echo.
echo No se encontro Python en esta PC.
echo Segui el paso 1 de docs\guia_companeros.md y volve a ejecutar este archivo.
goto fin

:con_error
echo.
echo No se pudo completar la instalacion. El motivo esta mas arriba.
echo Revisa la conexion a internet y proba de nuevo.

:fin
echo.
pause
exit /b 1
