@echo off
setlocal
cd /d "%~dp0"
set "DOTNET_CLI_TELEMETRY_OPTOUT=1"
set "VSCMD_SKIP_SENDTELEMETRY=1"
if "%~1"=="" goto package
if /i not "%~1"=="--rebuild" if /i not "%~1"=="--reuse-runtime" (
    echo Usage: Build-MSI.cmd [--rebuild or --reuse-runtime]
    exit /b 2
)
set "CAPTURE=ON"
set "RUNTIME=build\msi\bin"
if /i "%~1"=="--reuse-runtime" (
    set "CAPTURE=OFF"
    set "RUNTIME=bin"
)
for %%T in (cmake ninja g++ windres python makecab) do (
    where %%T >nul 2>&1
    if errorlevel 1 (
        echo Missing %%T on PATH. See BUILD-MSI.md.
        goto failed
    )
)
echo [1/3] Configuring TokenScope for Windows x64...
cmake -S . -B "build\msi" -G Ninja -DCMAKE_BUILD_TYPE=Release -DTOKENSCOPE_VIEWER=ON -DTOKENSCOPE_CAPTURE=%CAPTURE%
if errorlevel 1 goto failed
echo [2/3] Compiling the application...
cmake --build "build\msi" --parallel 4
if errorlevel 1 goto failed
echo [3/3] Packing the application and runtime...
python "tools\build_msi.py" --bin "%RUNTIME%" --viewer "build\msi\bin\TokenScope.exe" --out "dist" --portable
if errorlevel 1 goto failed
goto done

:package
echo Packaging the existing TokenScope binaries...
python "tools\build_msi.py" --bin "bin" --out "dist" --portable
if errorlevel 1 goto failed

:done
echo Finished. The installer and portable ZIP are in "%CD%\dist".
exit /b 0

:failed
echo Build failed. See the error above and BUILD-MSI.md.
echo If the llama.cpp SDK is unavailable, run Build-MSI.cmd --reuse-runtime with the original bin folder.
exit /b 1
