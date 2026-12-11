#Requires -Version 5.1
<#
.SYNOPSIS
    Clean-environment smoke test for the built CardStudio EXE (onefile + onedir).

.DESCRIPTION
    This is the part that actually matters for a shippable EXE. For each build:
      1) copy the artifact into a fresh temp directory (proves it runs without
         the source tree next to it)
      2) wipe PATH down to C:\Windows\System32;C:\Windows and drop every
         PYTHON*/VIRTUAL_ENV variable (proves no Python install is needed)
      3) launch it with --smoke, which builds a REAL window, fills sample data,
         takes window screenshots and exits by itself
      4) assert: exit code 0, finished inside the timeout, screenshots exist,
         log contains "SMOKE OK" and the expected backend marker

    Scenarios per mode (all must pass):
      run 1: --smoke --real                 real core.api engine
      run 2: --smoke --real --smoke-pack    real engine, full pack + re-validate
      run 3: --smoke --smoke-pack           MOCK backend (proves gui.mock_core
                                            survived freezing too)
      run 4: detached launch via ShellExecute (no inherited std handles at all -
             the closest thing to double clicking in Explorer). This is the only
             scenario where sys.stdout/sys.stderr really are None, i.e. where
             the guard in tools\entry.py earns its keep. Exit code is not
             observable there, so the assertion is "log says SMOKE OK".

    Extra switches:
      -Timing      cold start comparison: launch 3x, time until a main window
                   handle appears, report the median.
      -WindowShot  launch normally (no arguments), wait for the window, capture
                   it with PrintWindow and check that the image is not blank.

    PROCESS HYGIENE (hard requirements, they are asserted at the end):
      * A PyInstaller --onefile EXE is TWO processes: the bootloader parent
        unpacks to %TEMP%\_MEIxxxxxx and spawns the real app as a CHILD. The
        window belongs to the CHILD. Process.Kill() on the started process kills
        only the bootloader -> the child survives as an ORPHAN WINDOW.
        Every launch therefore goes through Stop-CardStudio, which does a
        taskkill /T /F tree kill on the pid and then sweeps by image name.
      * Temp directories are removed in a finally block (success or failure),
        unless -KeepTemp is given.
      * At the end the script asserts that ZERO CardStudio processes are left.
        That assertion is fatal: leftovers mean the next build inherits ghosts.

    NOTE: because the sweep matches by image name, running this script will also
    close any CardStudio instance you opened yourself. That is intended.

    MAINTAINER NOTE - ASCII-ONLY file, UTF-8 without BOM, same reason as
    build_exe.ps1: Windows PowerShell 5.1 decodes a BOM-less script using the
    ANSI code page, so Chinese literals here would be parser errors. All
    Chinese output comes from tools\messages.txt (explicit UTF-8).

    NOTE on --windowed + exit codes: the smoke runs redirect the child's
    stdout/stderr to files (so the console stays clean and we keep a second copy
    of the output). A redirected handle is still a valid handle, so the child
    sees a real sys.stdout there - exactly why scenario 4 exists.

.PARAMETER Mode
    both (default) | onefile | onedir

.PARAMETER TimeoutSec
    Per-launch timeout, default 30 seconds (assertions fail if a launch hangs).

.PARAMETER KeepTemp
    Keep the temp directories (screenshots + logs) for inspection.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\smoke_exe.ps1

.EXAMPLE
    .\tools\smoke_exe.ps1 -Mode onefile -Timing -WindowShot -KeepTemp

.NOTES
    Exit code 0 = every assertion passed; 1 = at least one failed.
#>
[CmdletBinding()]
param(
    [ValidateSet('both', 'onefile', 'onedir')]
    [string]$Mode = 'both',
    [ValidateRange(5, 600)]
    [int]$TimeoutSec = 30,
    [switch]$Timing,
    [switch]$WindowShot,
    [switch]$KeepTemp
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }

$script:TaskKill = Join-Path $env:SystemRoot 'System32\taskkill.exe'
$script:TempDirs = New-Object System.Collections.Generic.List[string]

# ---------------------------------------------------------------------------
# Message table (UTF-8, explicit encoding - see the note above)
# ---------------------------------------------------------------------------
function Read-MsgTable {
    param([string]$Path)
    $table = @{}
    if (-not (Test-Path -LiteralPath $Path)) { return $table }
    foreach ($line in [System.IO.File]::ReadAllLines($Path, [System.Text.Encoding]::UTF8)) {
        if ($line -match '^\s*#') { continue }
        if ([string]::IsNullOrWhiteSpace($line)) { continue }
        $idx = $line.IndexOf('=')
        if ($idx -lt 1) { continue }
        $table[$line.Substring(0, $idx).Trim()] = $line.Substring($idx + 1).TrimEnd()
    }
    return $table
}

$script:MSG = Read-MsgTable (Join-Path $PSScriptRoot 'messages.txt')

function M {
    param([string]$Key)
    if ($script:MSG.ContainsKey($Key)) { return $script:MSG[$Key] }
    return ('<' + $Key + '>')
}

function Write-Line {
    param([string]$Text)
    Write-Output ('      ' + $Text)
}

$script:Failures = New-Object System.Collections.Generic.List[string]

function Add-Failure {
    param([string]$Text)
    $script:Failures.Add($Text)
    Write-Output ('      [FAIL] ' + $Text)
}

function Read-SharedText {
    param([string]$Path)
    # The app keeps its log open (append, line buffered) while it runs, so a
    # plain ReadAllText/Get-Content hits a sharing violation. Open it tolerantly.
    if (-not (Test-Path -LiteralPath $Path)) { return '' }
    try {
        $stream = [System.IO.File]::Open($Path, [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::Read,
            ([System.IO.FileShare]::ReadWrite -bor [System.IO.FileShare]::Delete))
        try {
            $reader = New-Object System.IO.StreamReader($stream, [System.Text.Encoding]::UTF8)
            return $reader.ReadToEnd()
        } finally { $stream.Dispose() }
    } catch {
        return ''
    }
}

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
# 项目根：优先读 messages.txt 的 cfg.root；没配就按「脚本所在目录的上一级」推导。
$Root = $script:MSG['cfg.root']
if (-not $Root) { $Root = Split-Path -Parent $PSScriptRoot }
$Build = Join-Path $Root 'build'

# ---------------------------------------------------------------------------
# Win32 interop: window capture
# ---------------------------------------------------------------------------
$script:Win32Loaded = $false
function Initialize-Win32 {
    if ($script:Win32Loaded) { return }
    $code = @'
using System;
using System.Drawing;
using System.Runtime.InteropServices;

public class CsWin32 {
    [StructLayout(LayoutKind.Sequential)]
    public struct RECT { public int Left, Top, Right, Bottom; }

    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int cmd);
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr hWnd, IntPtr hdc, uint flags);
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();

    // flags: 2 = PW_RENDERFULLCONTENT, captures the real window content even when
    // the window is partly covered. Same trick gui\screenshot.py uses.
    public static Bitmap GrabWindow(IntPtr hWnd, int flags) {
        RECT r;
        if (!GetWindowRect(hWnd, out r)) return null;
        int w = r.Right - r.Left;
        int h = r.Bottom - r.Top;
        if (w <= 0 || h <= 0) return null;
        Bitmap bmp = new Bitmap(w, h);
        using (Graphics g = Graphics.FromImage(bmp)) {
            IntPtr hdc = g.GetHdc();
            bool ok = PrintWindow(hWnd, hdc, (uint)flags);
            g.ReleaseHdc(hdc);
            if (!ok) { bmp.Dispose(); return null; }
        }
        return bmp;
    }

    public static Bitmap GrabScreen(int left, int top, int width, int height) {
        if (width <= 0 || height <= 0) return null;
        Bitmap bmp = new Bitmap(width, height);
        using (Graphics g = Graphics.FromImage(bmp)) {
            g.CopyFromScreen(left, top, 0, 0, new Size(width, height));
        }
        return bmp;
    }
}
'@
    Add-Type -TypeDefinition $code -ReferencedAssemblies System.Drawing, System.Windows.Forms
    try { [CsWin32]::SetProcessDPIAware() | Out-Null } catch { }
    $script:Win32Loaded = $true
}

# ---------------------------------------------------------------------------
# Process hygiene
# ---------------------------------------------------------------------------
function Get-AppProcesses {
    return @(Get-Process -Name 'CardStudio' -ErrorAction SilentlyContinue)
}

function Get-AppWindows {
    return @(Get-Process -Name 'CardStudio' -ErrorAction SilentlyContinue |
        Where-Object { $_.MainWindowHandle -ne [IntPtr]::Zero })
}

function Stop-CardStudio {
    param([int]$ProcessId = 0)
    # onefile = bootloader(parent) + real app(child, owns the window).
    # Process.Kill() only reaps the bootloader -> the child becomes an orphan
    # window, so tree kill first and then sweep by image name because the child
    # pid is not something we can rely on knowing.
    # NOTE: $PID is a read-only automatic variable in PowerShell, hence
    # $ProcessId as the parameter name.
    if ($ProcessId -gt 0) {
        try { & $script:TaskKill /PID $ProcessId /T /F 2>&1 | Out-Null } catch { }
    }
    foreach ($proc in @(Get-AppProcesses)) {
        try { & $script:TaskKill /PID $proc.Id /T /F 2>&1 | Out-Null } catch { }
    }
    $still = @(Get-AppProcesses)
    foreach ($proc in $still) {
        try { $proc.Kill() } catch { }
    }
    if ($still.Count -gt 0) { Start-Sleep -Milliseconds 200 }
}

function Close-App {
    param([int]$ProcessId = 0)
    # graceful first (lets the app run its WM_DELETE_WINDOW path) ...
    foreach ($proc in @(Get-AppWindows)) {
        try { $proc.CloseMainWindow() | Out-Null } catch { }
    }
    for ($i = 0; $i -lt 25; $i++) {
        if (@(Get-AppProcesses).Count -eq 0) { break }
        Start-Sleep -Milliseconds 200
    }
    # ... then make sure nothing survives, children included.
    if (@(Get-AppProcesses).Count -gt 0) { Stop-CardStudio -ProcessId $ProcessId }
}

function New-TempDir {
    param([string]$Prefix)
    $dir = Join-Path $env:TEMP ($Prefix + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
    $script:TempDirs.Add($dir)
    return $dir
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

function ConvertTo-ArgString {
    param([string[]]$Items)
    $parts = @()
    foreach ($item in $Items) {
        if ($item -match '[\s"]') {
            $parts += ('"' + ($item -replace '"', '\"') + '"')
        } else {
            $parts += $item
        }
    }
    return ($parts -join ' ')
}

function Find-Exe {
    param([string]$Which)
    if ($Which -eq 'onefile') {
        return (Join-Path $Build 'onefile\CardStudio.exe')
    }
    return (Join-Path $Build 'onedir\CardStudio\CardStudio.exe')
}

function Copy-Artifact {
    param([string]$Which, [string]$TargetDir)
    New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
    if ($Which -eq 'onefile') {
        $src = Find-Exe -Which 'onefile'
        $dst = Join-Path $TargetDir 'CardStudio.exe'
        Copy-Item -LiteralPath $src -Destination $dst -Force
        return $dst
    }
    $srcDir = Split-Path -Parent (Find-Exe -Which 'onedir')
    $dstDir = Join-Path $TargetDir 'CardStudio'
    New-Item -ItemType Directory -Path $dstDir -Force | Out-Null
    Copy-Item -Path (Join-Path $srcDir '*') -Destination $dstDir -Recurse -Force
    return (Join-Path $dstDir 'CardStudio.exe')
}

function New-StartInfo {
    param([string]$ExePath, [string]$WorkingDirectory, [string]$ArgLine, [bool]$Shell)
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $ExePath
    $psi.Arguments = $ArgLine
    $psi.WorkingDirectory = $WorkingDirectory
    $psi.UseShellExecute = $Shell
    if (-not $Shell) {
        $psi.RedirectStandardOutput = $false
        $psi.RedirectStandardError = $false
    }
    return $psi
}

function Invoke-Exe {
    param(
        [string]$ExePath,
        [string[]]$ArgumentList,
        [string]$WorkingDirectory,
        [string]$StdOutFile,
        [string]$StdErrFile,
        [int]$TimeoutSec = 30
    )
    # stdout/stderr go to FILES on purpose: keeps this console clean and gives a
    # second copy of the app's output next to CARDSTUDIO_LOG. Note that a
    # redirected handle still counts as valid, so sys.stdout is not None here -
    # see the detached scenario for the real "no handles at all" case.
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $ExePath
    $psi.Arguments = (ConvertTo-ArgString -Items $ArgumentList)
    $psi.WorkingDirectory = $WorkingDirectory
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $psi.StandardErrorEncoding = New-Object System.Text.UTF8Encoding($false)

    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    $proc = [System.Diagnostics.Process]::Start($psi)
    $launchedId = $proc.Id
    $outTask = $proc.StandardOutput.ReadToEndAsync()
    $errTask = $proc.StandardError.ReadToEndAsync()
    $finished = $proc.WaitForExit($TimeoutSec * 1000)
    $clock.Stop()
    $timedOut = -not $finished
    $code = -1
    if ($finished) { try { $code = $proc.ExitCode } catch { $code = -1 } }
    try { if ($outTask) { [System.IO.File]::WriteAllText($StdOutFile, $outTask.Result, (New-Object System.Text.UTF8Encoding($false))) } } catch { }
    try { if ($errTask) { [System.IO.File]::WriteAllText($StdErrFile, $errTask.Result, (New-Object System.Text.UTF8Encoding($false))) } } catch { }
    try { $proc.Dispose() } catch { }
    return [pscustomobject]@{
        ExitCode = $code
        TimedOut = $timedOut
        Milliseconds = [int]$clock.Elapsed.TotalMilliseconds
        ProcessId = $launchedId
    }
}

function Wait-AppWindow {
    param([int]$TimeoutSec = 30)
    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    while ($clock.Elapsed.TotalSeconds -lt $TimeoutSec) {
        $windows = @(Get-AppWindows)
        if ($windows.Count -gt 0) {
            return [pscustomobject]@{
                Found = $true
                Milliseconds = [int]$clock.Elapsed.TotalMilliseconds
                Process = $windows[0]
            }
        }
        if (@(Get-AppProcesses).Count -eq 0) {
            Start-Sleep -Milliseconds 150
            continue
        }
        Start-Sleep -Milliseconds 20
    }
    return [pscustomobject]@{ Found = $false; Milliseconds = [int]$clock.Elapsed.TotalMilliseconds; Process = $null }
}

function Test-Screenshots {
    param([string]$Dir)
    $expected = @(
        'cardstudio-smoke-startup.png',
        'cardstudio-smoke.png',
        'cardstudio-smoke-legacy.png',
        'cardstudio-smoke-guide.png'
    )
    foreach ($name in $expected) {
        $path = Join-Path $Dir $name
        if (-not (Test-Path -LiteralPath $path)) {
            Add-Failure ((M 's.missing') + ': ' + $name)
            continue
        }
        $size = (Get-Item -LiteralPath $path).Length
        if ($size -lt 5000) {
            Add-Failure (((M 's.missing') + ': ' + $name) + ' (too small: ' + $size + ' bytes)')
        }
    }
}

# ---------------------------------------------------------------------------
# Banner + clean environment
# ---------------------------------------------------------------------------
Write-Output '============================================================'
Write-Output (' ' + (M 's.title'))
Write-Output '============================================================'

$modes = @()
if ($Mode -eq 'both') { $modes = @('onefile', 'onedir') } else { $modes = @($Mode) }

$savedPath = $env:PATH
$savedLog = $env:CARDSTUDIO_LOG
$env:PATH = 'C:\Windows\System32;C:\Windows'
$dropped = @()
foreach ($name in @('PYTHONHOME', 'PYTHONPATH', 'PYTHONUTF8', 'PYTHONIOENCODING', 'PYTHONSTARTUP', 'VIRTUAL_ENV', 'CONDA_PREFIX')) {
    if (Test-Path -LiteralPath ('Env:\' + $name)) {
        Remove-Item -LiteralPath ('Env:\' + $name) -Force
        $dropped += $name
    }
}
Write-Output ''
Write-Output ('[env] ' + (M 's.cleanpath'))
Write-Line ('PATH=' + $env:PATH)
Write-Line ('dropped: ' + ($(if ($dropped.Count -gt 0) { $dropped -join ', ' } else { '(none were set)' })))

$probeOut = ''
$probeCode = 1
try {
    $probeOut = (& cmd.exe /c 'where python 2>nul' 2>$null | Out-String).Trim()
    $probeCode = $LASTEXITCODE
} catch {
    $probeCode = 1
}
Write-Output ('[env] ' + (M 's.probe'))
if ($probeCode -ne 0 -or [string]::IsNullOrWhiteSpace($probeOut)) {
    Write-Line (M 's.nopython')
} else {
    Write-Line ((M 's.foundpython') + ': ' + $probeOut)
    Add-Failure (M 's.foundpython')
}

# ---------------------------------------------------------------------------
# Work (temp dirs are released in the finally block, processes are reaped too)
# ---------------------------------------------------------------------------
$summary = @()
$timingRows = @()
$scenarios = @(
    @{ Name = 'real';      Args = @('--smoke', '--real');                Backend = 'core.api' },
    @{ Name = 'real+pack'; Args = @('--smoke', '--real', '--smoke-pack'); Backend = 'core.api' },
    @{ Name = 'mock+pack'; Args = @('--smoke', '--smoke-pack');           Backend = 'MOCK' }
)

# start from a clean slate: no ghost windows from an earlier run may interfere
Stop-CardStudio

try {
    foreach ($which in $modes) {
        Write-Output ''
        Write-Output '------------------------------------------------------------'
        Write-Output (' ' + (M 's.mode') + ': ' + $which)
        Write-Output '------------------------------------------------------------'

        $sourceExe = Find-Exe -Which $which
        if (-not (Test-Path -LiteralPath $sourceExe)) {
            Add-Failure ((M 's.skip') + ': ' + $sourceExe)
            continue
        }
        $tmp = New-TempDir -Prefix ('cardstudio-smoke-' + $which)
        Write-Output ('[tmp] ' + (M 's.stage'))
        Write-Line ('temp dir: ' + $tmp)
        $exe = Copy-Artifact -Which $which -TargetDir $tmp
        Write-Line ('exe: ' + $exe + '  (' + [math]::Round((Get-Item -LiteralPath $exe).Length / 1MB, 2) + ' MB)')
        if ($which -eq 'onedir') {
            $dirBytes = (Get-ChildItem -LiteralPath (Join-Path $tmp 'CardStudio') -Recurse -File |
                Measure-Object -Property Length -Sum).Sum
            Write-Line ('copied folder: ' + [math]::Round($dirBytes / 1MB, 2) + ' MB')
        }

        $modeOk = $true
        $runIndex = 0
        foreach ($scenario in $scenarios) {
            $runIndex++
            $runDir = Join-Path $tmp ('_smoke\run' + $runIndex)
            New-Item -ItemType Directory -Path $runDir -Force | Out-Null
            $shotBase = Join-Path $runDir 'cardstudio-smoke.png'
            $logPath = Join-Path $runDir 'CardStudio.log'
            $env:CARDSTUDIO_LOG = $logPath
            $exeArgs = @($scenario.Args) + @('--screenshot', $shotBase)

            Write-Output ''
            Write-Output ((('[run ' + $runIndex + '] ') + (M 's.run')) -f $runIndex, ($exeArgs -join ' '))
            $result = Invoke-Exe -ExePath $exe -ArgumentList $exeArgs -WorkingDirectory $tmp `
                -StdOutFile (Join-Path $runDir 'stdout.txt') -StdErrFile (Join-Path $runDir 'stderr.txt') `
                -TimeoutSec $TimeoutSec
            # reaps bootloader + child either way; a normal exit leaves nothing
            Stop-CardStudio -ProcessId $result.ProcessId

            if ($result.TimedOut) {
                Write-Line ((M 's.timeout') -f $TimeoutSec)
                Add-Failure ('timeout (' + $TimeoutSec + 's): ' + $which + ' / ' + $scenario.Name)
                $modeOk = $false
            } elseif ($result.ExitCode -eq 0) {
                Write-Line ((M 's.exitok') -f $result.Milliseconds)
            } else {
                Write-Line ((M 's.exitbad') -f $result.ExitCode)
                Add-Failure ('exit ' + $result.ExitCode + ': ' + $which + ' / ' + $scenario.Name)
                $modeOk = $false
            }

            # ---- artifacts ----
            Write-Output ('      ' + (M 's.artifact') + ':')
            $files = @(Get-ChildItem -LiteralPath $runDir -Filter '*.png' -File -ErrorAction SilentlyContinue |
                Sort-Object Name)
            if ($files.Count -eq 0) { Write-Line '(none)' }
            foreach ($f in $files) {
                Write-Line ('{0,-40} {1,8} bytes' -f $f.Name, $f.Length)
            }
            Test-Screenshots -Dir $runDir

            # ---- log assertions ----
            if (-not (Test-Path -LiteralPath $logPath)) {
                Write-Line (M 's.logmiss')
                Add-Failure ('no log file: ' + $which + ' / ' + $scenario.Name)
                $modeOk = $false
            } else {
                $logText = Read-SharedText -Path $logPath
                $hasOk = $logText.Contains('SMOKE OK')
                $hasBackend = $logText.Contains('backend=' + $scenario.Backend)
                if ($hasOk -and $hasBackend) {
                    Write-Line (M 's.logok')
                    Write-Line ('backend=' + $scenario.Backend + ' / log bytes: ' + $logText.Length)
                } else {
                    Write-Line (M 's.logbad')
                    Add-Failure ('log assertions: ' + $which + ' / ' + $scenario.Name +
                        ' (SMOKE OK=' + $hasOk + ', backend=' + $scenario.Backend + ' -> ' + $hasBackend + ')')
                    $modeOk = $false
                }
                foreach ($line in ($logText -split "`r?`n")) {
                    if ($line -match '^\[entry\] CardStudio|SMOKE OK|SMOKE FAILED|Traceback|backend=') {
                        Write-Line ('| ' + $line)
                    }
                }
            }
        }

        # ---- scenario 4: detached launch (no inherited std handles) ----
        $runIndex++
        $detachedDir = Join-Path $tmp ('_smoke\run' + $runIndex)
        New-Item -ItemType Directory -Path $detachedDir -Force | Out-Null
        $detachedLog = Join-Path $detachedDir 'CardStudio.log'
        $env:CARDSTUDIO_LOG = $detachedLog
        Write-Output ''
        Write-Output ((('[run ' + $runIndex + '] ') + (M 's.detached')))
        $detachedArgs = @('--smoke', '--real', '--screenshot', (Join-Path $detachedDir 'cardstudio-smoke.png'))
        $shellPsi = New-StartInfo -ExePath $exe -WorkingDirectory $tmp `
            -ArgLine (ConvertTo-ArgString -Items $detachedArgs) -Shell $true
        [System.Diagnostics.Process]::Start($shellPsi) | Out-Null
        $deadline = (Get-Date).AddSeconds($TimeoutSec)
        $detachedOk = $false
        $missingStreams = 'unknown'
        while ((Get-Date) -lt $deadline) {
            Start-Sleep -Milliseconds 250
            if (-not (Test-Path -LiteralPath $detachedLog)) { continue }
            $text = Read-SharedText -Path $detachedLog
            if ($text -match 'sys\.stdout/stderr[^=]*=([^\r\n]+)') { $missingStreams = $Matches[1].Trim() }
            if ($text.Contains('SMOKE OK')) { $detachedOk = $true; break }
            if ($text.Contains('SMOKE FAILED')) { break }
        }
        if ($detachedOk) {
            Write-Line ((M 's.detached.ok') -f $missingStreams)
        } else {
            Write-Line ((M 's.detached.bad') -f $TimeoutSec)
            Add-Failure ('detached launch: ' + $which)
            $modeOk = $false
        }
        $screens = @(Get-ChildItem -LiteralPath $detachedDir -Filter '*.png' -File -ErrorAction SilentlyContinue)
        Write-Line ((M 's.artifact') + ': ' + $screens.Count + ' png, log bytes ' + (
            $(if (Test-Path -LiteralPath $detachedLog) { (Get-Item -LiteralPath $detachedLog).Length } else { 0 })))
        if ($screens.Count -lt 4) {
            Add-Failure ('detached screenshots: ' + $screens.Count + ' < 4 (' + $which + ')')
            $modeOk = $false
        }
        Close-App

        $summary += [pscustomobject]@{
            Mode = $which
            Runs = $runIndex
            Ok   = $modeOk
            Temp = $tmp
        }
    }

    # -----------------------------------------------------------------------
    # Optional: cold start timing (process start -> main window handle appears)
    # -----------------------------------------------------------------------
    if ($Timing) {
        Write-Output ''
        Write-Output '------------------------------------------------------------'
        Write-Output (' ' + (M 's.timing'))
        Write-Output '------------------------------------------------------------'
        foreach ($which in $modes) {
            $sourceExe = Find-Exe -Which $which
            if (-not (Test-Path -LiteralPath $sourceExe)) { continue }
            $tmp = New-TempDir -Prefix ('cardstudio-timing-' + $which)
            $exe = Copy-Artifact -Which $which -TargetDir $tmp
            $env:CARDSTUDIO_LOG = Join-Path $tmp 'CardStudio.log'
            $samples = @()
            for ($i = 1; $i -le 3; $i++) {
                Close-App            # every sample starts from a clean slate
                $psi = New-StartInfo -ExePath $exe -WorkingDirectory $tmp -ArgLine '' -Shell $false
                $started = [System.Diagnostics.Process]::Start($psi)
                $launchedId = $started.Id
                $found = Wait-AppWindow -TimeoutSec $TimeoutSec
                $ms = $found.Milliseconds
                $samples += $ms
                Write-Line (((M 's.timing.row') -f $i, $ms) + $(if ($found.Found) { '' } else { '  (no window!)' }))
                if (-not $found.Found) { Add-Failure ('no window during timing: ' + $which) }
                # window belongs to the CHILD of the bootloader: tree kill by pid
                Close-App -ProcessId $launchedId
                try { $started.Dispose() } catch { }
            }
            $sorted = @($samples | Sort-Object)
            $median = $sorted[[int][math]::Floor($sorted.Count / 2)]
            Write-Line (((M 's.timing.median') -f $median, ($samples -join ' / ')))
            $timingRows += [pscustomobject]@{ Mode = $which; Samples = ($samples -join '/'); Median = $median }
        }
    }

    # -----------------------------------------------------------------------
    # Optional: window shot - normal launch (like a double click), capture window
    # -----------------------------------------------------------------------
    if ($WindowShot) {
        Write-Output ''
        Write-Output '------------------------------------------------------------'
        Write-Output (' ' + (M 's.window'))
        Write-Output '------------------------------------------------------------'
        Initialize-Win32
        foreach ($which in $modes) {
            $sourceExe = Find-Exe -Which $which
            if (-not (Test-Path -LiteralPath $sourceExe)) { continue }
            $tmp = New-TempDir -Prefix ('cardstudio-window-' + $which)
            $exe = Copy-Artifact -Which $which -TargetDir $tmp
            $env:CARDSTUDIO_LOG = Join-Path $tmp 'CardStudio.log'
            Close-App
            $psi = New-StartInfo -ExePath $exe -WorkingDirectory $tmp -ArgLine '' -Shell $false
            $started = [System.Diagnostics.Process]::Start($psi)
            $launchedId = $started.Id
            $found = Wait-AppWindow -TimeoutSec $TimeoutSec
            if (-not $found.Found) {
                Write-Line ((M 's.window.bad') -f $TimeoutSec)
                Add-Failure ('no window: ' + $which)
            } else {
                $handle = $found.Process.MainWindowHandle
                $title = ''
                try { $title = $found.Process.MainWindowTitle } catch { }
                Start-Sleep -Milliseconds 1500
                try { [CsWin32]::ShowWindow($handle, 9) | Out-Null } catch { }
                try { [CsWin32]::SetForegroundWindow($handle) | Out-Null } catch { }
                Start-Sleep -Milliseconds 400

                $bitmap = $null
                $method = 'PrintWindow'
                try { $bitmap = [CsWin32]::GrabWindow($handle, 2) } catch { $bitmap = $null }
                if ($null -eq $bitmap) {
                    $method = 'CopyFromScreen'
                    try { $bitmap = [CsWin32]::GrabWindow($handle, 0) } catch { $bitmap = $null }
                }
                if ($null -eq $bitmap) {
                    $rect = New-Object CsWin32+RECT
                    try {
                        [CsWin32]::GetWindowRect($handle, [ref]$rect) | Out-Null
                        $bitmap = [CsWin32]::GrabScreen($rect.Left, $rect.Top, ($rect.Right - $rect.Left), ($rect.Bottom - $rect.Top))
                    } catch { $bitmap = $null }
                }
                if ($null -eq $bitmap) {
                    Add-Failure ('window capture failed: ' + $which)
                } else {
                    $colors = @{}
                    $stepX = [math]::Max(1, [int]($bitmap.Width / 48))
                    $stepY = [math]::Max(1, [int]($bitmap.Height / 48))
                    for ($x = 0; $x -lt $bitmap.Width; $x += $stepX) {
                        for ($y = 0; $y -lt $bitmap.Height; $y += $stepY) {
                            $colors[$bitmap.GetPixel($x, $y).ToArgb()] = 1
                        }
                    }
                    $shotPath = Join-Path $tmp ('window-' + $which + '.png')
                    $bitmap.Save($shotPath, [System.Drawing.Imaging.ImageFormat]::Png)
                    Write-Line ((M 's.window.ok') -f $title, $bitmap.Width, $bitmap.Height, $handle)
                    Write-Line ('window appeared after ' + $found.Milliseconds + ' ms, capture=' + $method)
                    $blank = ($colors.Count -lt 25)
                    Write-Line ((M 's.window.saved') -f $shotPath, $colors.Count, (-not $blank))
                    if ($blank) {
                        Write-Line (M 's.window.blank')
                        Add-Failure ('blank window shot: ' + $which)
                    }
                    $bitmap.Dispose()
                }
            }
            Close-App -ProcessId $launchedId
            try { $started.Dispose() } catch { }
        }
    }
} catch {
    Add-Failure ('unexpected error: ' + $_.Exception.Message)
} finally {
    # ---- always: reap processes, release temp dirs, restore the environment ----
    Stop-CardStudio
    if ($KeepTemp) {
        foreach ($dir in $script:TempDirs) {
            Write-Output ('[tmp] ' + ((M 's.keep') -f $dir))
        }
    } else {
        foreach ($dir in $script:TempDirs) {
            if (Test-Path -LiteralPath $dir) {
                Remove-Item -LiteralPath $dir -Recurse -Force -ErrorAction SilentlyContinue
            }
        }
        Write-Output ('[tmp] ' + ((M 's.cleanedall') -f $script:TempDirs.Count))
    }
    if (-not $KeepTemp) {
        # safety net for directories left behind by an aborted earlier run
        # (only our three known prefixes, never anything else)
        $stale = @(Get-ChildItem -LiteralPath $env:TEMP -Directory -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -match '^cardstudio-(smoke|timing|window)-' })
        $removed = 0
        foreach ($dir in $stale) {
            if ($script:TempDirs -contains $dir.FullName) { continue }
            Remove-Item -LiteralPath $dir.FullName -Recurse -Force -ErrorAction SilentlyContinue
            $removed++
        }
        if ($removed -gt 0) { Write-Output ('[tmp] ' + ((M 's.stale') -f $removed)) }
    }
    $env:PATH = $savedPath
    if ($savedLog) { $env:CARDSTUDIO_LOG = $savedLog } else { Remove-Item Env:\CARDSTUDIO_LOG -ErrorAction SilentlyContinue }
}

# ---------------------------------------------------------------------------
# HARD assertion: no residual CardStudio process may survive this script
# ---------------------------------------------------------------------------
Write-Output ''
$left = @(Get-AppProcesses)
if ($left.Count -gt 0) {
    Write-Output (('[' + (M 's.fail') + '] ') + (M 's.zero.bad') + ' (' + $left.Count + ')')
    foreach ($proc in $left) {
        $title = ''
        try { $title = $proc.MainWindowTitle } catch { }
        $procPath = '?'
        try { $procPath = $proc.Path } catch { }
        Write-Output ('  pid=' + $proc.Id + '  window=' + $title + '  path=' + $procPath)
    }
    Add-Failure ('residual CardStudio processes: ' + $left.Count)
} else {
    Write-Output ('[' + (M 's.zero.ok') + ']')
}

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
Write-Output ''
Write-Output '============================================================'
Write-Output (' ' + (M 's.summary'))
Write-Output '============================================================'
foreach ($row in $summary) {
    $state = if ($row.Ok) { M 's.pass' } else { M 's.fail' }
    Write-Output ('{0,-10} runs={1,-3} {2}' -f $row.Mode, $row.Runs, $state)
}
foreach ($row in $timingRows) {
    Write-Output ('{0,-10} cold start median={1} ms  (samples {2})' -f $row.Mode, $row.Median, $row.Samples)
}
Write-Output ''
if ($script:Failures.Count -eq 0) {
    Write-Output (('[' + (M 's.pass') + '] ') + (M 's.allpass'))
    exit 0
}
Write-Output (('[' + (M 's.fail') + '] ') + (M 's.somefail'))
foreach ($failure in $script:Failures) {
    Write-Output ('  - ' + $failure)
}
exit 1
