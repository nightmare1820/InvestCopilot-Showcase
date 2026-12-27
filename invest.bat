@echo off
setlocal
pushd "%~dp0" || exit /b 1
where.exe /q py.exe
if errorlevel 1 goto python
py -3 -I -S -B -X utf8 run.py %*
goto done
:python
python -I -S -B -X utf8 run.py %*
:done
set "result=%errorlevel%"
popd
exit /b %result%
