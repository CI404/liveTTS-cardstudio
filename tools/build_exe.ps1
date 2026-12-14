#Requires -Version 5.1
<#
.SYNOPSIS
    Build CardStudio as a double-clickable Windows EXE: onefile + onedir.

.DESCRIPTION
    One command:
      1) check the toolchain (MUST use the venv python full path;
         "python" on PATH is the Microsoft Store stub and fails)
      2) regenerate tools\CardStudio.ico via tools\make_ico.py
      3) run the unittest regression (engine must be green before packing)
      4) PyInstaller --onefile  -> build\onefile\CardStudio.exe
         PyInstaller --onedir   -> build\onedir\CardStudio\CardStudio.exe
      5) write build\BUILD-INFO.txt and print path / size / sha256(16) / time

    MAINTAINER NOTE - this file is ASCII-ONLY on purpose and must stay
    UTF-8 without BOM:
      Windows PowerShell 5.1 decodes a BOM-less script using the ANSI code
      page (936 on zh-CN Windows), so any non-ASCII literal here becomes a
      parser error. All Chinese output is read from tools\messages.txt as
      explicit UTF-8. Keep this file ASCII; edit text in messages.txt.

.PARAMETER SkipTests
    Skip the unittest regression. Debugging only - the default runs it.

.PARAMETER Only
    Build a single mode: both (default) | onefile | onedir.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\build_exe.ps1

.EXAMPLE
    .\tools\build_exe.ps1 -SkipTests

.NOTES
    Exit code 0 = both artifacts built; non-zero = something failed.
#>
[CmdletBinding()]
param(
    [switch]$SkipTests,
    [ValidateSet('both', 'onefile', 'onedir')]
    [string]$Only = 'both'
)

$ErrorActionPreference = 'Stop'
$script:StepNo = 0
$script:TotalSteps = 7

# ---------------------------------------------------------------------------
# Encoding hygiene: child python processes must emit UTF-8 (paths are Chinese).
# ---------------------------------------------------------------------------
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

# ---------------------------------------------------------------------------
# Message table (UTF-8, explicit encoding - see the note above)
# ---------------------------------------------------------------------------
function Read-MsgTable {
    param([string]$Path)
    $table = @{}
    if (-not (Test-Path -LiteralPath $Path)) { return $table }
    $lines = [System.IO.File]::ReadAllLines($Path, [System.Text.Encoding]::UTF8)
    foreach ($line in $lines) {
        if ($line -match '^\s*#') { continue }
        if ([string]::IsNullOrWhiteSpace($line)) { continue }
        $idx = $line.IndexOf('=')
        if ($idx -lt 1) { continue }
        $key = $line.Substring(0, $idx).Trim()
        $val = $line.Substring($idx + 1).TrimEnd()
        $table[$key] = $val
    }
    return $table
}

$script:MSG = Read-MsgTable (Join-Path $PSScriptRoot 'messages.txt')

function M {
    param([string]$Key)
    if ($script:MSG.ContainsKey($Key)) { return $script:MSG[$Key] }
    return ('<' + $Key + '>')
}

# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------
function Write-Step {
    param([string]$Text)
    $script:StepNo++
    Write-Output ''
    Write-Output ('[' + $script:StepNo + '/' + $script:TotalSteps + '] ' + $Text)
}

function Write-Line {
    param([string]$Text)
    Write-Output ('      ' + $Text)
}

function Write-Block {
    param([string]$Text)
    if ([string]::IsNullOrWhiteSpace($Text)) { return }
    foreach ($line in ($Text -split "`r?`n")) {
        Write-Output ('      ' + $line)
    }
}

function Stop-Build {
    param([string]$Message)
    Write-Output ''
    Write-Output (('[' + (M 'b.fail') + '] ') + $Message)
    exit 1
}

function Get-Sha256Hex {
    param([string]$Path)
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Get-DirBytes {
    param([string]$Path)
    $sum = (Get-ChildItem -LiteralPath $Path -Recurse -File -ErrorAction SilentlyContinue |
        Measure-Object -Property Length -Sum).Sum
    if ($null -eq $sum) { return 0 }
    return [int64]$sum
}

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

function Invoke-Native {
    param(
        [string]$FilePath,
        [string[]]$ArgumentList,
        [string]$WorkingDirectory,
        [string]$Tag,
        [int]$TimeoutSec = 1800
    )
    # NOTE: Start-Process -PassThru gives a NULL ExitCode in Windows PowerShell 5.1
    # unless -Wait is used, but -Wait has no timeout. So drive ProcessStartInfo
    # directly: async pipe readers (no 4 KB pipe deadlock) + WaitForExit(ms) +
    # a trustworthy ExitCode. This is also what makes the 30 s smoke timeout work.
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $FilePath
    $psi.Arguments = (ConvertTo-ArgString -Items $ArgumentList)
    $psi.WorkingDirectory = $WorkingDirectory
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $psi.StandardErrorEncoding = New-Object System.Text.UTF8Encoding($false)

    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    $proc = [System.Diagnostics.Process]::Start($psi)
    $outTask = $proc.StandardOutput.ReadToEndAsync()
    $errTask = $proc.StandardError.ReadToEndAsync()
    $finished = $proc.WaitForExit($TimeoutSec * 1000)
    $clock.Stop()
    if (-not $finished) {
        try { $proc.Kill() } catch { }
    }
    $outText = ''
    $errText = ''
    try { if ($outTask) { $outText = $outTask.Result } } catch { }
    try { if ($errTask) { $errText = $errTask.Result } } catch { }
    $exitCode = -1
    if ($finished) {
        try { $exitCode = $proc.ExitCode } catch { $exitCode = -1 }
    }
    try { $proc.Dispose() } catch { }

    if (-not $finished) {
        throw ('timeout after ' + $TimeoutSec + 's: ' + $Tag)
    }
    $chunks = New-Object System.Collections.Generic.List[string]
    if (-not [string]::IsNullOrWhiteSpace($outText)) { $chunks.Add($outText.TrimEnd()) }
    if (-not [string]::IsNullOrWhiteSpace($errText)) { $chunks.Add($errText.TrimEnd()) }
    return [pscustomobject]@{
        ExitCode = $exitCode
        Seconds  = [math]::Round($clock.Elapsed.TotalSeconds, 2)
        Output   = ($chunks -join [Environment]::NewLine)
    }
}

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
# 项目根：优先读 messages.txt 的 cfg.root；没配就按「脚本所在目录的上一级」推导。
# 为什么不写死绝对路径：仓库要被复制到别的目录、或别人 clone 下来，
# 写死的话一换位置构建就失败。
$Root = $script:MSG['cfg.root']
if (-not $Root) { $Root = Split-Path -Parent $PSScriptRoot }

# Python：优先用 cfg.python（本机推荐值）；它不存在时回落到 PATH 上的 python，
# 换机器不用改文件。两者都没有时下面的环境检查会明确报错。
$Py = $script:MSG['cfg.python']
if (-not $Py -or -not (Test-Path -LiteralPath $Py)) {
    $cand = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($cand) { $Py = $cand.Source }
}
$Tools = Join-Path $Root 'tools'
$Build = Join-Path $Root 'build'
$EntryPy = Join-Path $Tools 'entry.py'
$IconFile = Join-Path $Tools 'CardStudio.ico'
$VersionFile = Join-Path $Tools 'version_info.txt'
$MakeIco = Join-Path $Tools 'make_ico.py'
$SamplesDir = Join-Path $Root 'samples'

$Hidden = @(
    'core.api', 'core.constants', 'core.errors', 'core.rules', 'core.manifest',
    'core.container', 'core.validate', 'core.pack', 'core.unpack',
    'core.pmxlayout', 'core.report', 'core.live2d',
    'cli', 'pmxkit', 'live2dkit',
    'gui.mock_core', 'gui.pack_tab', 'gui.inspect_tab', 'gui.issues_view',
    'gui.tasks', 'gui.theme', 'gui.guide'
)

# ---------------------------------------------------------------------------
# Banner + step 1: environment
# ---------------------------------------------------------------------------
Write-Output '============================================================'
Write-Output (' ' + (M 'b.title'))
Write-Output '============================================================'

Write-Step (M 'b.step.env')
foreach ($need in @($EntryPy, $MakeIco, $VersionFile, $SamplesDir)) {
    if (-not (Test-Path -LiteralPath $need)) {
        Stop-Build ((M 'b.err.missing') + ': ' + $need)
    }
}
if (-not (Test-Path -LiteralPath $Py)) {
    Write-Line ((M 'b.err.nopython') + $Py)
    Stop-Build ((M 'b.err.missing') + ': ' + $Py)
}
Write-Line ((M 'b.root') + ': ' + $Root)
Write-Line ((M 'b.python') + ': ' + $Py)
$pyVer = Invoke-Native -FilePath $Py -ArgumentList @('-V') -WorkingDirectory $Root -Tag 'pyver'
$pyiVer = Invoke-Native -FilePath $Py -ArgumentList @('-m', 'PyInstaller', '--version') -WorkingDirectory $Root -Tag 'pyiver'
if ($pyiVer.ExitCode -ne 0) {
    Write-Block $pyiVer.Output
    Stop-Build ('PyInstaller not importable in: ' + $Py)
}
$pyVerText = ($pyVer.Output -replace '^\s*Python\s*', '').Trim()
$pyiVerText = $pyiVer.Output.Trim()
Write-Line ('python=' + $pyVerText + '  pyinstaller=' + $pyiVerText)
$appVer = ''
$verLine = Select-String -LiteralPath (Join-Path $Root 'gui\app.py') -Pattern '^VERSION\s*=' | Select-Object -First 1
if ($null -ne $verLine) { $appVer = ($verLine.Line -replace '^VERSION\s*=\s*', '').Trim([char]32, [char]34, [char]39) }
Write-Line ((M 'b.appver') + ': ' + $appVer)
Write-Line (M 'b.envok')

# ---------------------------------------------------------------------------
# Step 2: icon
# ---------------------------------------------------------------------------
Write-Step ((M 'b.step.ico') + ' -> tools\CardStudio.ico')
$ico = Invoke-Native -FilePath $Py -ArgumentList @('tools\make_ico.py') -WorkingDirectory $Root -Tag 'ico'
Write-Block $ico.Output
if ($ico.ExitCode -ne 0) {
    Stop-Build (((M 'b.err.stepfail') -f 'make_ico.py') + ' (exit ' + $ico.ExitCode + ')')
}
if (-not (Test-Path -LiteralPath $IconFile)) {
    Stop-Build ((M 'b.err.missing') + ': ' + $IconFile)
}

# ---------------------------------------------------------------------------
# Step 3: regression tests
# ---------------------------------------------------------------------------
Write-Step (M 'b.step.test')
if ($SkipTests) {
    Write-Line (M 'b.test.skip')
    $testSummary = 'skipped (-SkipTests)'
} else {
    $tests = Invoke-Native -FilePath $Py `
        -ArgumentList @('-m', 'unittest', 'discover', '-s', 'tests') `
        -WorkingDirectory $Root -Tag 'tests'
    Write-Block $tests.Output
    Write-Line ('unittest exit=' + $tests.ExitCode + ' / ' + $tests.Seconds + 's')
    if ($tests.ExitCode -ne 0) {
        Stop-Build (M 'b.test.bad')
    }
    Write-Line (M 'b.test.ok')
    $ranLine = ($tests.Output -split "`r?`n" | Where-Object { $_ -match '^Ran \d+ test' } | Select-Object -First 1)
    $testSummary = if ($ranLine) { $ranLine.Trim() + ' OK' } else { 'passed' }
}

# ---------------------------------------------------------------------------
# Steps 4+: build each mode
# ---------------------------------------------------------------------------
if (-not (Test-Path -LiteralPath $Build)) {
    New-Item -ItemType Directory -Path $Build -Force | Out-Null
}
$modes = @()
if ($Only -eq 'both') { $modes = @('onefile', 'onedir') } else { $modes = @($Only) }

$rows = @()
foreach ($mode in $modes) {
    $label = if ($mode -eq 'onefile') { M 'b.mode.onefile' } else { M 'b.mode.onedir' }
    Write-Step ((M 'b.step.build') + ': ' + $label)

    $distDir = Join-Path $Build $mode
    $workDir = Join-Path $Build ('_pyi\' + $mode)
    foreach ($d in @($distDir, $workDir)) {
        if (Test-Path -LiteralPath $d) { Remove-Item -LiteralPath $d -Recurse -Force }
    }

    # Absolute paths for --icon / --version-file on purpose: with --specpath,
    # PyInstaller 6 resolves RELATIVE input paths against the spec directory,
    # so "tools\version_info.txt" turns into build\_pyi\<mode>\tools\... and the
    # build dies with FileNotFoundError. Absolute paths behave identically for
    # everything else and keep the spec reproducible.
    $pyiArgs = @(
        '-m', 'PyInstaller',
        $EntryPy,
        ('--' + $mode),
        '--windowed',
        '--name', 'CardStudio',
        '--icon', $IconFile,
        '--version-file', $VersionFile,
        '--paths', $Root,
        '--add-data', ($SamplesDir + ';samples'),
        '--distpath', ('build\' + $mode),
        '--workpath', ('build\_pyi\' + $mode),
        '--specpath', ('build\_pyi\' + $mode),
        '--noconfirm',
        '--clean'
    )
    foreach ($mod in $Hidden) {
        $pyiArgs += @('--hidden-import', $mod)
    }

    $buildRun = Invoke-Native -FilePath $Py -ArgumentList $pyiArgs -WorkingDirectory $Root -Tag ('pyi-' + $mode)
    Write-Block $buildRun.Output
    Write-Line ('PyInstaller exit=' + $buildRun.ExitCode + ' / ' + $buildRun.Seconds + 's')
    if ($buildRun.ExitCode -ne 0) {
        Stop-Build (((M 'b.err.stepfail') -f ('PyInstaller --' + $mode)) + ' (exit ' + $buildRun.ExitCode + ')')
    }

    if ($mode -eq 'onefile') {
        $exePath = Join-Path $distDir 'CardStudio.exe'
        $sizeBytes = (Get-Item -LiteralPath $exePath).Length
    } else {
        $exePath = Join-Path $distDir 'CardStudio\CardStudio.exe'
        $sizeBytes = Get-DirBytes -Path (Join-Path $distDir 'CardStudio')
    }
    if (-not (Test-Path -LiteralPath $exePath)) {
        Stop-Build ((M 'b.err.missing') + ': ' + $exePath)
    }
    $sha = Get-Sha256Hex -Path $exePath
    $rows += [pscustomobject]@{
        Mode      = $mode
        ExePath   = $exePath
        ExeBytes  = (Get-Item -LiteralPath $exePath).Length
        SizeBytes = $sizeBytes
        Sha256    = $sha
        Seconds   = $buildRun.Seconds
        Tests     = $testSummary
    }
    Write-Line ((((M 'b.build.ok') -f $mode) + ' -> ' + $exePath))
}

# ---------------------------------------------------------------------------
# Step: cleanup intermediate output (build\ keeps artifacts + BUILD-INFO only)
# ---------------------------------------------------------------------------
Write-Step (M 'b.step.clean')
$workRoot = Join-Path $Build '_pyi'
if (Test-Path -LiteralPath $workRoot) {
    Remove-Item -LiteralPath $workRoot -Recurse -Force
    Write-Line ('removed: build\_pyi')
}
Get-ChildItem -LiteralPath $Build -Filter '*.spec' -File -ErrorAction SilentlyContinue |
    ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force; Write-Line ('removed: ' + $_.Name) }
Get-ChildItem -LiteralPath $Root -Filter '*.spec' -File -ErrorAction SilentlyContinue |
    ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force; Write-Line ('removed: ' + $_.FullName) }
Write-Line (M 'b.note.clean')
Write-Line (M 'b.note.samples')
Write-Line (M 'b.note.hidden')

# ---------------------------------------------------------------------------
# Step: BUILD-INFO.txt
# ---------------------------------------------------------------------------
Write-Step ((M 'b.step.info') + ' -> build\BUILD-INFO.txt')
$now = Get-Date
$info = New-Object System.Collections.Generic.List[string]
$info.Add((M 'i.title'))
$info.Add('=' * 70)
$info.Add('build time    : ' + $now.ToString('yyyy-MM-dd HH:mm:ss') + ' ' + $now.ToString('zzz'))
$info.Add('version       : 1.0.0.0  (FileVersion / ProductVersion, tools\version_info.txt)')
$info.Add('gui version   : ' + $appVer)
$info.Add('python        : ' + $pyVerText)
$info.Add('pyinstaller   : ' + $pyiVerText)
$info.Add('os            : ' + [System.Environment]::OSVersion.VersionString + ' ' + $env:PROCESSOR_ARCHITECTURE)
$info.Add('tests         : ' + $testSummary)
$info.Add('entry point   : tools\entry.py')
$info.Add('build command : python -m PyInstaller ' + $EntryPy + ' --<mode> --windowed --name CardStudio')
$info.Add('                --icon ' + $IconFile + ' --version-file ' + $VersionFile)
$info.Add('                --paths ' + $Root + ' --add-data "' + $SamplesDir + ';samples" --noconfirm --clean')
$info.Add('note          : --icon / --version-file are ABSOLUTE on purpose. With --specpath,')
$info.Add('                PyInstaller 6 resolves relative input paths against the spec dir,')
$info.Add('                so "tools\version_info.txt" becomes build\_pyi\<mode>\tools\... ->')
$info.Add('                FileNotFoundError. See tools\README.md pitfall 6.')
$info.Add('hidden imports: ' + ($Hidden -join ', '))
$info.Add('')
$info.Add('artifacts:')
foreach ($row in $rows) {
    $modeLabel = if ($row.Mode -eq 'onefile') { 'onefile (single exe)' } else { 'onedir  (folder)' }
    $info.Add('  [' + $modeLabel + ']')
    $info.Add('    exe        : ' + $row.ExePath)
    $info.Add('    exe bytes  : ' + $row.ExeBytes)
    $info.Add('    total bytes: ' + $row.SizeBytes + '  (' + ([math]::Round($row.SizeBytes / 1MB, 2)) + ' MB)')
    $info.Add('    sha256     : ' + $row.Sha256)
    $info.Add('    build time : ' + $row.Seconds + ' s')
}
$info.Add('')
$info.Add((M 'i.footer'))
$infoPath = Join-Path $Build 'BUILD-INFO.txt'
[System.IO.File]::WriteAllText($infoPath, (($info -join "`r`n") + "`r`n"), (New-Object System.Text.UTF8Encoding($false)))
Write-Line ((M 'b.info') + ': ' + $infoPath)

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
$totalSeconds = 0.0
$fmtRow = '{0,-8} {1,-40} {2,11} {3,18} {4,9}'
Write-Output ''
Write-Output '============================================================'
Write-Output (' ' + (M 'b.summary'))
Write-Output '============================================================'
Write-Output ($fmtRow -f 'mode', 'artifact', 'size', 'sha256[16]', 'build')
Write-Output ('-' * 92)
foreach ($row in $rows) {
    $totalSeconds += [double]$row.Seconds
    $relPath = $row.ExePath.Substring($Root.Length).TrimStart('\')
    $mb = '{0:N2} MB' -f ($row.SizeBytes / 1MB)
    Write-Output ($fmtRow -f $row.Mode, $relPath, $mb, $row.Sha256.Substring(0, 16), (('{0:N1}s' -f $row.Seconds)))
    if ($row.SizeBytes -gt 60MB) { Write-Output ('      ' + (M 'b.warn.big')) }
}
Write-Output ('-' * 92)
Write-Output ((M 'b.total') + ': ' + ('{0:N1}' -f $totalSeconds) + ' s')
Write-Output ((M 'b.info') + ': ' + $infoPath)
Write-Output ''
Write-Output (('[' + (M 'b.ok') + '] ' + $pyVerText + ' / PyInstaller ' + $pyiVerText))
exit 0
