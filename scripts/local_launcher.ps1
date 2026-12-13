param(
    [ValidateSet('Start', 'Stop')][string]$Action = 'Start',
    [ValidateSet('normal', 'demo')][string]$Mode = 'normal',
    [switch]$NoBrowser
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$runtimeDir = Join-Path $projectRoot '.local-runtime'
$stateFile = Join-Path $runtimeDir 'server.json'
$appUrl = 'http://127.0.0.1:8765'
New-Item -ItemType Directory -Force -Path $runtimeDir | Out-Null

function Read-Health {
    try { Invoke-RestMethod "$appUrl/_pharmasys/health" -TimeoutSec 2 }
    catch { $null }
}
function Read-State {
    if (Test-Path -LiteralPath $stateFile) {
        Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
    }
}
function Find-OwnedProcess($saved) {
    if (!$saved) { return $null }
    $running = Get-Process -Id $saved.pid -ErrorAction SilentlyContinue
    if ($running -and $running.StartTime.ToUniversalTime().Ticks.ToString() -eq $saved.started) {
        return $running
    }
    return $null
}
function Invoke-Logged($Executable, $Arguments, $LogPath) {
    # Windows PowerShell turns native stderr (including npm notices) into errors.
    # Use the executable's exit code, not the presence of a warning on stderr.
    $command = (Get-Command $Executable -ErrorAction Stop).Source
    $ErrorActionPreference = 'Continue'
    & $command @Arguments *> $LogPath
    return $LASTEXITCODE
}
function Get-FileDigest($Path) {
    # Use .NET directly so launching from cmd also works when optional
    # PowerShell modules (including Get-FileHash) are not discoverable.
    $stream = [IO.File]::OpenRead($Path)
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '') }
    finally { $sha.Dispose(); $stream.Dispose() }
}

try {
    # Prevent double-clicks from launching competing processes/builds.
    $lock = [IO.File]::Open((Join-Path $runtimeDir 'launcher.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    $saved = Read-State
    $owned = Find-OwnedProcess $saved
    if ($Action -eq 'Stop') {
        if ($owned) {
            # The Windows venv executable can have a child interpreter.
            & "$env:SystemRoot\System32\taskkill.exe" /PID $owned.Id /T /F | Out-Null
            if ($LASTEXITCODE -ne 0) { throw 'Could not stop the owned PharmaSys process.' }
        }
        if (Test-Path -LiteralPath $stateFile) { Remove-Item -LiteralPath $stateFile }
        Write-Host 'PharmaSys stopped. Your database and saved records are unchanged.'
        exit 0
    }
    $health = Read-Health
    if ($health) {
        if (!$owned -or $health.instance -ne $saved.instance -or $health.application -ne 'PharmaSys-local') {
            throw 'Port 8765 is occupied by another server. Nothing was stopped.'
        }
        if ($health.mode -ne $Mode) { throw 'PharmaSys is already open in a different mode. Use Stop PharmaSys first.' }
        if (!$NoBrowser) { Start-Process $appUrl }
        Write-Host "PharmaSys is already running at $appUrl"
        exit 0
    }
    if ($owned) { throw 'The existing PharmaSys process is not ready. Use Stop PharmaSys, then start it again.' }

    $pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
    if (!(Test-Path -LiteralPath $pythonExe)) { throw 'Complete the one-time Python setup in README.md first.' }
    $code = Invoke-Logged $pythonExe @('-c', 'import fastapi, uvicorn, psycopg, pandas, sklearn, dotenv, reportlab') (Join-Path $runtimeDir 'python-check.log')
    if ($code -ne 0) { throw 'Project Python/dependencies are unavailable. See .local-runtime\python-check.log and README.md.' }
    if ($Mode -eq 'demo' -and !(Test-Path -LiteralPath (Join-Path $projectRoot '.env.arnav-demo'))) {
        throw 'The demo needs its one-time setup first. See docs\arnav-demo.md.'
    }

    $frontendDir = Join-Path $projectRoot 'pharmacy-frontend'
    $buildStamp = Join-Path $runtimeDir 'frontend.sha256'
    $sourceFiles = @(
        Get-ChildItem -LiteralPath (Join-Path $frontendDir 'src') -File -Recurse
        if (Test-Path -LiteralPath (Join-Path $frontendDir 'public')) {
            Get-ChildItem -LiteralPath (Join-Path $frontendDir 'public') -File -Recurse
        }
        foreach ($name in @('package.json', 'package-lock.json', 'vite.config.js', 'index.html')) {
            Get-Item -LiteralPath (Join-Path $frontendDir $name)
        }
    ) | Sort-Object FullName
    $fingerprint = (($sourceFiles | ForEach-Object {
        $_.FullName.Substring($frontendDir.Length) + ':' + (Get-FileDigest $_.FullName)
    }) -join "`n")
    $indexFile = Join-Path $frontendDir 'dist\index.html'
    $needsBuild = !(Test-Path -LiteralPath $indexFile)
    $expectedStamp = $fingerprint
    if (!$needsBuild) { $expectedStamp += "`nBUILD:" + (Get-FileDigest $indexFile) }
    if (!(Test-Path -LiteralPath $buildStamp)) { $needsBuild = $true }
    elseif ((Get-Content -LiteralPath $buildStamp -Raw) -ne $expectedStamp) { $needsBuild = $true }
    if ($needsBuild) {
        Write-Host 'Preparing the local app. This runs only on first launch or after frontend changes...'
        Push-Location $frontendDir
        $oldApiUrl = $env:VITE_API_URL
        try {
            $env:VITE_API_URL = '/api'
            if (!(Test-Path -LiteralPath 'node_modules')) {
                $code = Invoke-Logged 'npm.cmd' @('ci') (Join-Path $runtimeDir 'install.log')
                if ($code -ne 0) { throw 'Dependency installation failed. See .local-runtime\install.log.' }
            }
            $code = Invoke-Logged 'npm.cmd' @('run', 'build') (Join-Path $runtimeDir 'build.log')
            if ($code -ne 0) { throw 'Frontend build failed. See .local-runtime\build.log.' }
            $stamp = $fingerprint + "`nBUILD:" + (Get-FileDigest $indexFile)
            [IO.File]::WriteAllText($buildStamp, $stamp)
        } finally { $env:VITE_API_URL = $oldApiUrl; Pop-Location }
    }
    $instance = [guid]::NewGuid().ToString()
    $serverScript = Join-Path $PSScriptRoot 'local_app.py'
    $child = Start-Process -FilePath $pythonExe -ArgumentList @("`"$serverScript`"", '--mode', $Mode, '--instance', $instance) -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtimeDir 'server.log') -RedirectStandardError (Join-Path $runtimeDir 'server-error.log')
    @{pid=$child.Id; started=$child.StartTime.ToUniversalTime().Ticks.ToString(); instance=$instance; mode=$Mode} | ConvertTo-Json | Set-Content -LiteralPath $stateFile
    for ($attempt=0; $attempt -lt 45; $attempt++) {
        $health = Read-Health
        if ($health -and $health.instance -eq $instance) {
            if (!$NoBrowser) { Start-Process $appUrl }
            Write-Host "PharmaSys is ready at $appUrl ($Mode mode)."
            exit 0
        }
        $child.Refresh()
        if ($child.HasExited) { throw 'The app could not start. Check PostgreSQL and .local-runtime\server-error.log.' }
        Start-Sleep -Milliseconds 500
    }
    throw 'Startup timed out. See .local-runtime\server-error.log; use Stop PharmaSys before retrying.'
} catch {
    Write-Host "PharmaSys: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
} finally {
    if ($lock) { $lock.Dispose() }
}
