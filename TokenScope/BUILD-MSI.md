# TokenScope 1.1.0 for Windows x64

## Install and run

1. Double-click **TokenScope-1.1.0-x64.msi**. Windows Installer shows basic progress and installs for your Windows account in `%LOCALAPPDATA%\Programs\TokenScope`. The package is unsigned.
2. Open **TokenScope** from the Start menu or desktop. The first window is **New generation**. Use **New run** to reopen it.
3. Already have a model? Choose **Choose GGUF...** and pick your file wherever you keep it. For example, select the existing `C:\qwen2.5-0.5b-instruct-q4_k_m.gguf`.
4. Otherwise choose **Download** beside one model. Wait for the browser to finish, then use **Choose GGUF...** to select the saved file. **Copy** puts that direct link on the clipboard. If the list is closed, click **Download models**.
5. For questions, set **Input format** to **Chat (one user turn)**. Leave **Assistant prefix** at **None**. Enter a short question and click **Generate**. For a sentence continuation, choose **Raw text**.
6. For a first test try “What is 2 plus 2?” with a budget of 32 new tokens. Inspect **Model input** to see the actual input. Small models can give incorrect answers.

The installed app runs locally. It never downloads weights at startup. You can reopen a saved trace with **Open**. The MSI contains no GGUFs, recordings, source files or build tools. Downloaded models stay in the folder you chose. Uninstall through **Settings → Apps → Installed apps → TokenScope**.

For a no-install option, extract the whole portable ZIP to a writable folder. Open **TokenScope.exe** inside the extracted **TokenScope** folder and keep the other files beside it.

### Direct GGUF downloads

These are single-file Q4_K_M Instruct models. Sizes are approximate. Each download opens Hugging Face, where the publisher provides model details and license terms.

| Model | Publisher | File size | Download |
| --- | --- | ---: | --- |
| SmolLM2 135M | [bartowski](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF) | 105 MB | [GGUF](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF/resolve/main/SmolLM2-135M-Instruct-Q4_K_M.gguf?download=true) |
| SmolLM2 360M | [bartowski](https://huggingface.co/bartowski/SmolLM2-360M-Instruct-GGUF) | 271 MB | [GGUF](https://huggingface.co/bartowski/SmolLM2-360M-Instruct-GGUF/resolve/main/SmolLM2-360M-Instruct-Q4_K_M.gguf?download=true) |
| Qwen2.5 0.5B | [Qwen](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) | 491 MB | [GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf?download=true) |
| Qwen2.5 1.5B | [Qwen](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) | 1.12 GB | [GGUF](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf?download=true) |

### What the computer needs

- A 64-bit Windows PC and a graphics driver supporting OpenGL 3.3 or later.
- For live runs, the supplied llama.cpp DLLs need the [Microsoft Visual C++ x64 runtime](https://aka.ms/vc14/vc_redist.x64.exe). If the app detects missing libraries, choose **Get Microsoft runtime**, run Microsoft's installer and click **Check again**. The default package keeps this system component separate.
- For CPU inference, set **GPU layers** to **0**. GPU offload needs a compatible Vulkan driver. OpenGL is still used to draw the scene.
- The end user needs no compiler, Python, SDK, CMake or separate llama.cpp installation.

## Build your own MSI

The companion build kit contains the updated viewer, its source and the installer files. It uses the rest of your existing TokenScope source tree, including the vendor files, runtime notices, capture worker and examples.

1. Copy your full **TokenScope** project to a separate working folder, for example `C:\Projects\TokenScope`. Preserve the original while trying the build.
2. Extract the contents of the build kit into the copy. Accept replacement of the matching source files in that copy. **Build-MSI.cmd** and **CMakeLists.txt** should be next to each other. Check that **src\ts.ico** is present. The viewer uses that same file for its executable and window icon and the MSI uses it in Installed apps.
3. The simplest option uses the supplied 1.1.0 viewer and your existing **bin** runtime. Check that Python 3.9 or later is available with `python --version`. Windows provides MakeCab and the Windows Installer APIs. No additional Python packages are required.
4. In PowerShell, open the project copy and run the following command.

```powershell
.\Build-MSI.cmd
```

5. Wait for **Finished**. Open **dist** for **TokenScope-1.1.0-x64.msi** and **TokenScope-1.1.0-portable-x64.zip**. Share the MSI alone for a normal installation. The ZIP contains the same app files and runs after extraction.
6. Test on a second Windows x64 account or PC. Check both shortcuts, the first-run window, file selection, a short chat, a CPU run, reopening a trace and uninstall. Verify that user-downloaded GGUF files remain untouched. Sign public builds with your own code-signing certificate if available.

### Recompile after changing C++ code

The default command packages existing binaries. To recompile from source, install 64-bit MinGW-w64 with GCC, G++ and windres, CMake 3.20+ and Ninja on your build computer. Keep them on PATH. You can keep using Antigravity.

- Run `.\Build-MSI.cmd --reuse-runtime` to recompile the viewer and package the worker and DLLs already in **bin**.
- Run `.\Build-MSI.cmd --rebuild` to recompile both executables and create the packages. This requires the matching llama.cpp SDK or b10816 runtime. CMake checks the installed SDK and WinGet paths. Changes to the capture worker require this option.

Both commands place the resulting packages in **dist**. Build output stays under **build\\msi**. The binaries in **bin** remain unchanged by these commands.

### How the build works

- CMake and Ninja compile the Release viewer and embed the icon. Full builds also compile Capture. The reuse option pairs the new viewer with the existing worker and DLLs in **bin**.
- **tools\build_msi.py** selects the two executables, llama.cpp, GGML, CPU backends, the Vulkan backend, OpenMP and third-party notices. Windows MakeCab compresses them into a cabinet embedded in the MSI.
- Windows Installer registers a per-user app and shortcuts. The builder verifies the file list and shortcuts and prints a SHA-256 checksum. To check a downloaded package, run `Get-FileHash .\dist\TokenScope-1.1.0-x64.msi -Algorithm SHA256` on the same build.
- To include a licensed app-local VC++ runtime, add `--crt-dir "PATH_TO_X64_CRT"` to the Python invocation in **Build-MSI.cmd**. Use a matching redistributable directory containing msvcp140.dll, vcruntime140.dll and vcruntime140_1.dll. [Microsoft redistribution guidance](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files?view=msvc-170).
- To release a new version, increase the three-part project version in **CMakeLists.txt** before rebuilding. The builder keeps the upgrade family stable and derives the product ID from the version. Close the previous app before upgrading.

### Troubleshooting

If Windows Installer stops, use the portable ZIP or capture a log in the folder containing the MSI with the command below. Keep the log private because it can contain local paths.

```powershell
msiexec.exe /i ".\TokenScope-1.1.0-x64.msi" /L*v "$env:TEMP\TokenScope-install.log"
```

If the full build cannot find matching llama.cpp headers, use the `--reuse-runtime` command with the original **bin** folder. Keep the whole original runtime together. If Windows shows an unknown publisher, check the file source and the checksum for that build before installing.

