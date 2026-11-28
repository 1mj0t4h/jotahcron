[CmdletBinding()]
param(
    [int]$Port = 8790,
    [int]$JotaPort = 8765,
    [switch]$NoBrowser
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch { }

$Here = $PSScriptRoot
$Root = Split-Path -Parent (Split-Path -Parent $Here)
$Python = Join-Path $Root '.venv\Scripts\python.exe'
$OllamaUrl = 'http://127.0.0.1:11434'
$Url = "http://127.0.0.1:$Port"
$JotaUrl = "http://127.0.0.1:$JotaPort"

function Test-Http {
    param([Parameter(Mandatory = $true)][string]$Address)
    try {
        $null = Invoke-WebRequest -Uri $Address -TimeoutSec 2 -UseBasicParsing
        return $true
    } catch {
        return $false
    }
}

function Find-Ollama {
    $command = Get-Command ollama -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    $default = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
    if (Test-Path -LiteralPath $default) { return $default }
    return $null
}

if (-not (Test-Path -LiteralPath $Python)) {
    Write-Host 'Falta el entorno de Python. Ejecuta primero setup.ps1 en la carpeta principal.'
    exit 1
}

if (-not (Test-Http "$OllamaUrl/api/version")) {
    $exe = Find-Ollama
    if ($exe) {
        Write-Host 'Arrancando Ollama...'
        Start-Process -FilePath $exe -ArgumentList 'serve' -WindowStyle Hidden | Out-Null
    } else {
        Write-Warning 'No encuentro Ollama: la web funciona, y Jota contesta con respuestas cortas sin el modelo.'
    }
}

$jota = $null
if (Test-Http "$JotaUrl/api/status") {
    Write-Host "Jota ya está en marcha en $JotaUrl"
} else {
    Write-Host "Arrancando a Jota en $JotaUrl ..."
    $env:PYTHONPATH = Join-Path $Root 'server'
    $env:PYTHONUTF8 = '1'
    $env:PYTHONIOENCODING = 'utf-8'
    $jota = Start-Process -FilePath $Python -ArgumentList @('-m', 'jotahcron', '--port', "$JotaPort") `
        -WorkingDirectory $Root -WindowStyle Minimized -PassThru
}

if (Test-Http "$Url/api/lotes") {
    Write-Host "secinvestor ya está en marcha en $Url"
    if (-not $NoBrowser) { Start-Process $Url | Out-Null }
    exit 0
}

if (-not $NoBrowser) {
    $null = Start-Job -ArgumentList $Url -ScriptBlock {
        param($Address)
        for ($i = 0; $i -lt 60; $i++) {
            try {
                $null = Invoke-WebRequest -Uri "$Address/api/lotes" -TimeoutSec 2 -UseBasicParsing
                Start-Process $Address | Out-Null
                return
            } catch {
                Start-Sleep -Milliseconds 500
            }
        }
    }
}

$code = 0
try {
    Write-Host "secinvestor en $Url (Ctrl+C para detenerlo)"
    & $Python (Join-Path $Here 'servidor.py') --port $Port --holograma $JotaUrl
    $code = $LASTEXITCODE
} finally {
    if ($jota -and -not $jota.HasExited) {
        Write-Host 'Deteniendo a Jota...'
        & taskkill.exe /PID $jota.Id /T /F | Out-Null
    }
}
exit $code
