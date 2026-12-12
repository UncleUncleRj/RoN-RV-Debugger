<#
.SYNOPSIS
Builds RoN-RV-Debugger: the capture DLL, the payload, and the single-file exe in dist\.

.DESCRIPTION
    powershell -File build.ps1 [-Test] [-NoCapture] [-Python python]

In order:
  0. a warning (repeated at the end) when the agent's workspace holds lessons or tips agent\ronplay.md lacks
     (tools\pull_lessons.py --check);
  1. the capture DLL (devtools\rondbg\capture\build.ps1), unless -NoCapture, which uses the one already built;
  2. with -Test: the engine tests (tools\ptest.py: the suite in six worker processes), the agent, build, pull
     and host tests, the UI check, then the standalone viewer check;
  3. the payload: tools\payload.py writes build\payload\, build\payload.zip and build\payload.build;
     with -Test, tests\build\check_payload.py then checks the real payload;
  4. dotnet publish -c Release -p:PayloadZip=build\payload.zip into build\publish\;
  5. the exe is copied to dist\RoN-RV-Debugger-<version>.exe;
  6. its size is printed.
Each test suite and the publish write their output to build\logs\<name>.log; a failure prints the log's end.
The script stops at the first failure.
#>
param(
    [switch]$Test,
    [switch]$NoCapture,
    [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2

$root = $PSScriptRoot
$buildDir = Join-Path $root 'build'
$logs = Join-Path $buildDir 'logs'
$project = Join-Path $root 'src\RoNRVDebugger\RoNRVDebugger.csproj'
$captureDll = Join-Path $root 'devtools\rondbg\capture\build\rondbg_cap.dll'
$payloadDir = Join-Path $buildDir 'payload'
$payloadZip = Join-Path $buildDir 'payload.zip'
$publishDir = Join-Path $buildDir 'publish'
$version = (Select-Xml -Path $project -XPath '//Version').Node.InnerText.Trim()
if (-not $version) { throw "No <Version> in $project" }
$exeName = 'RoN-RV-Debugger.exe'
$distExe = Join-Path $root "dist\RoN-RV-Debugger-$version.exe"
New-Item -ItemType Directory -Force $logs | Out-Null

function Write-Step([string]$text) { Write-Output "== $text" }

# Runs a program in $dir with its output (stdout and stderr) in build\logs\<name>.log; throws, with the log's end,
# when it exits non-zero. Windows PowerShell turns a native program's stderr into error records, which would stop the
# script under 'Stop', so they are taken as plain text here.
function Invoke-Logged([string]$name, [string]$exe, [string[]]$arguments, [string]$dir = $root) {
    $log = Join-Path $logs "$name.log"
    $clock = [Diagnostics.Stopwatch]::StartNew()
    Push-Location $dir
    $saved = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $exe @arguments 2>&1 | ForEach-Object {
            if ($_ -is [Management.Automation.ErrorRecord]) { $_.Exception.Message } else { "$_" }
        } | Set-Content -Encoding UTF8 $log
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $saved
        Pop-Location
    }
    $seconds = [math]::Round($clock.Elapsed.TotalSeconds, 1)
    if ($code -ne 0) {
        Get-Content $log -Tail 30 | Write-Output
        throw "$name failed (exit $code, $seconds s); the whole output is in $log"
    }
    Write-Output "   $name ok ($seconds s, log $log)"
}

# Runs a program with its output on the console; throws when it exits non-zero.
function Invoke-Checked([string]$name, [string]$exe, [string[]]$arguments) {
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "$name failed (exit $LASTEXITCODE)" }
}

function Get-FreePort {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
    $listener.Start()
    try { return $listener.LocalEndpoint.Port } finally { $listener.Stop() }
}

# The UI checks: tests\ui\fake_backend.py in the background, then headless Edge over tests\ui\ui-check.mjs.
function Invoke-UiCheck {
    $port = Get-FreePort
    $out = Join-Path $buildDir 'ui-check'
    $backendLog = Join-Path $logs 'ui-backend.log'
    $backend = Start-Process -FilePath $Python -PassThru -WindowStyle Hidden `
        -ArgumentList @('-P', '-E', "`"$(Join-Path $root 'tests\ui\fake_backend.py')`"", '--port', $port) `
        -RedirectStandardOutput $backendLog -RedirectStandardError (Join-Path $logs 'ui-backend.err.log')
    try {
        $deadline = (Get-Date).AddSeconds(15)
        while ($true) {
            $client = [Net.Sockets.TcpClient]::new()
            try { $client.Connect('127.0.0.1', $port); break } catch { } finally { $client.Dispose() }
            if ($backend.HasExited) { throw "the fake backend stopped (exit $($backend.ExitCode)); see $backendLog" }
            if ((Get-Date) -gt $deadline) { throw "the fake backend did not listen on port $port within 15 s" }
            Start-Sleep -Milliseconds 200
        }
        Invoke-Logged 'ui' 'node' @((Join-Path $root 'tests\ui\ui-check.mjs'), "http://127.0.0.1:$port", $out)
    } finally {
        if (-not $backend.HasExited) { Stop-Process -Id $backend.Id -Force -ErrorAction SilentlyContinue }
    }
}

# The standalone viewer check: tests\ui\viewer_backend.py (the real viewer.py over a scripted fake daemon, with a
# control port for the check) in the background, then headless Edge over tests\ui\viewer-check.mjs, which compares
# the page with tests\ui\viewer-golden.json.
function Invoke-ViewerCheck {
    $port = Get-FreePort
    $controlPort = Get-FreePort
    while ($controlPort -eq $port) { $controlPort = Get-FreePort }
    $out = Join-Path $buildDir 'viewer-check'
    $backendLog = Join-Path $logs 'viewer-backend.log'
    $backend = Start-Process -FilePath $Python -PassThru -WindowStyle Hidden `
        -ArgumentList @('-P', '-E', "`"$(Join-Path $root 'tests\ui\viewer_backend.py')`"", '--port', $port,
            '--control-port', $controlPort) `
        -RedirectStandardOutput $backendLog -RedirectStandardError (Join-Path $logs 'viewer-backend.err.log')
    try {
        $deadline = (Get-Date).AddSeconds(15)
        foreach ($p in @($port, $controlPort)) {
            while ($true) {
                $client = [Net.Sockets.TcpClient]::new()
                try { $client.Connect('127.0.0.1', $p); break } catch { } finally { $client.Dispose() }
                if ($backend.HasExited) { throw "the viewer backend stopped (exit $($backend.ExitCode)); see $backendLog" }
                if ((Get-Date) -gt $deadline) { throw "the viewer backend did not listen on port $p within 15 s" }
                Start-Sleep -Milliseconds 200
            }
        }
        Invoke-Logged 'viewer' 'node' @((Join-Path $root 'tests\ui\viewer-check.mjs'), "http://127.0.0.1:$port", $out,
            '--control', "http://127.0.0.1:$controlPort")
    } finally {
        if (-not $backend.HasExited) { Stop-Process -Id $backend.Id -Force -ErrorAction SilentlyContinue }
    }
}

$started = [Diagnostics.Stopwatch]::StartNew()
Write-Output "RoN-RV-Debugger $version"

# 0. Lessons and tips in the agent's workspace that agent\ronplay.md lacks: a build without them ships without them
#    (tools\pull_lessons.py). A warning only: the build goes on.
$lessons = @(& $Python -P -E (Join-Path $root 'tools\pull_lessons.py') --check 2>&1)
$lessonsWaiting = $LASTEXITCODE -ne 0
if ($lessonsWaiting) {
    Write-Warning ("the agent's workspace has lines agent\ronplay.md lacks; run tools\pull_lessons.py, commit, " +
        "and build again:`n" + ($lessons -join "`n"))
}

# 1. The capture DLL.
if ($NoCapture) {
    if (-not (Test-Path $captureDll)) { throw "-NoCapture, but $captureDll is not built (run devtools\rondbg\capture\build.ps1)" }
    Write-Step "capture DLL: kept ($captureDll)"
} else {
    Write-Step 'capture DLL'
    & (Join-Path $root 'devtools\rondbg\capture\build.ps1') -Python $Python
}

# 2. The test suites.
if ($Test) {
    Write-Step 'tests'
    Invoke-Logged 'engine-tests' $Python @('-P', '-E', (Join-Path $root 'tools\ptest.py'), $root)
    Invoke-Logged 'agent-tests' $Python @('-P', '-E', (Join-Path $root 'tests\agent\test_pack.py'))
    Invoke-Logged 'build-tests' $Python @('-P', '-E', (Join-Path $root 'tests\build\test_payload.py'))
    Invoke-Logged 'pull-tests' $Python @('-P', '-E', (Join-Path $root 'tests\build\test_pull_lessons.py'))
    Invoke-Logged 'host-tests' 'dotnet' @('test', (Join-Path $root 'tests\RoNRVDebugger.Tests'), '--nologo')
    Invoke-UiCheck
    Invoke-ViewerCheck
}

# 3. The payload, its zip and its build id.
Write-Step 'payload'
Invoke-Checked 'tools\payload.py' $Python @('-P', '-E', (Join-Path $root 'tools\payload.py'),
    '--root', $root, '--out', $payloadDir, '--zip', $payloadZip, '--version', $version)
$buildId = (Get-Content -Raw (Join-Path $buildDir 'payload.build')).Trim()
if ($Test) {
    Invoke-Checked 'tests\build\check_payload.py' $Python @('-P', '-E', (Join-Path $root 'tests\build\check_payload.py'),
        '--payload', $payloadDir, '--zip', $payloadZip)
}

# 4. The single-file exe, with the payload as an embedded resource.
Write-Step 'publish'
if (Test-Path $publishDir) { Remove-Item -Recurse -Force $publishDir }
Invoke-Logged 'publish' 'dotnet' @('publish', $project, '-c', 'Release', '-o', $publishDir, '--nologo',
    "-p:PayloadZip=$payloadZip")
$published = @(Get-ChildItem -File $publishDir)
$extra = @($published | Where-Object { $_.Name -ne $exeName })
if (-not ($published | Where-Object { $_.Name -eq $exeName })) { throw "dotnet publish made no $exeName in $publishDir" }
if ($extra.Count -gt 0) { throw "dotnet publish left more than the exe: $(($extra | ForEach-Object Name) -join ', ')" }

# 5. dist\.
New-Item -ItemType Directory -Force (Split-Path $distExe) | Out-Null
Copy-Item -Force (Join-Path $publishDir $exeName) $distExe

# 6. The size.
$mb = [math]::Round((Get-Item $distExe).Length / 1MB, 1)
$zipMb = [math]::Round((Get-Item $payloadZip).Length / 1MB, 1)
Write-Output ("built {0}: {1} MB (payload {2} MB, build {3}) in {4} s" -f $distExe, $mb, $zipMb, $buildId,
    [math]::Round($started.Elapsed.TotalSeconds))
if ($lessonsWaiting) { Write-Warning "built without the workspace's newest lessons (see the warning at the start)" }
