# Builds rondbg_cap.dll (32-bit, for riseofnations.exe) with zig cc (python -m pip install ziglang).
# Output: build\rondbg_cap.dll. The DLL is loaded from here by rondbg's agent; never copy it into the game.
param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$out = Join-Path $here 'build'
New-Item -ItemType Directory -Force $out | Out-Null
& $Python -m ziglang cc -target x86-windows-gnu -shared -O2 -msse2 -mstackrealign -Wall -Wno-unused-function -s `
    -o (Join-Path $out 'rondbg_cap.dll') (Join-Path $here 'rondbg_cap.c') `
    -ld3d11 -ldxgi -lwindowscodecs -lole32 -luuid
if ($LASTEXITCODE -ne 0) { throw "zig cc failed ($LASTEXITCODE)" }
Remove-Item (Join-Path $out '*.lib'), (Join-Path $out '*.pdb') -ErrorAction SilentlyContinue
Write-Output ("built " + (Join-Path $out 'rondbg_cap.dll'))
