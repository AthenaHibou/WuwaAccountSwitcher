@echo off
setlocal
pushd "%~dp0" || exit /b 1

where uv >nul 2>&1
if errorlevel 1 (
    echo uv was not found. Install uv and make sure it is on PATH.
    set "result=1"
) else (
    uv run --locked python -m wuwa_account_switcher.cli --gui %*
    set "result=0"
    if errorlevel 1 set "result=1"
)

popd
if not "%result%"=="0" pause
exit /b %result%
