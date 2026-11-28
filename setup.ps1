[CmdletBinding()]
param()

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'start.ps1')

function Invoke-Native {
    param([Parameter(Mandatory = $true)][string]$FilePath, [string[]]$Arguments = @())
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) { throw ("Falló: {0} {1} (código {2})" -f $FilePath, ($Arguments -join ' '), $LASTEXITCODE) }
}

function New-Venv {
    if (Test-Path -LiteralPath $Python) {
        Write-Host 'Entorno .venv: ya existe.'
        return
    }
    Write-Host 'Creando el entorno .venv ...'
    $venv = Join-Path $Root '.venv'
    if (Get-Command py -ErrorAction SilentlyContinue) {
        Invoke-Native 'py' @('-3.13', '-m', 'venv', $venv)
    } elseif (Get-Command python -ErrorAction SilentlyContinue) {
        Invoke-Native 'python' @('-m', 'venv', $venv)
    } else {
        throw 'No encuentro Python. Instala Python 3.13 desde https://www.python.org/downloads/ y repite.'
    }
}

function Install-Requirements {
    foreach ($name in @('requirements.txt', 'requirements-speech.txt')) {
        $file = Join-Path $Root $name
        if (Test-Path -LiteralPath $file) {
            Write-Host "Instalando $name ..."
            Invoke-Native $Python @('-m', 'pip', 'install', '--disable-pip-version-check', '-q', '-r', $file)
        }
    }
    $speechSetup = Join-Path $Root 'scripts\setup_speech.py'
    if (Test-Path -LiteralPath $speechSetup) {
        Write-Host 'Preparando los modelos de voz ...'
        Invoke-Native $Python @($speechSetup)
    }

    $visionSetup = Join-Path $Root 'scripts\setup_vision.py'
    if (Test-Path -LiteralPath $visionSetup) {
        Write-Host 'Preparando el análisis de rostro de los retratos ...'
        Invoke-Native $Python @($visionSetup)
    }
}

function Show-OllamaStatus {
    if (-not (Find-Ollama)) {
        Write-Warning 'Ollama no está instalado. Descárgalo de https://ollama.com/download y repite setup.ps1.'
        return
    }
    if (-not (Start-OllamaIfNeeded)) { return }
    $models = @((Invoke-RestMethod -Uri "$OllamaUrl/api/tags" -TimeoutSec 5 -UseBasicParsing).models)
    Write-Host 'Modelos de Ollama:'
    foreach ($model in $models) { Write-Host ('  {0,-36} {1,6:N1} GB' -f $model.name, ($model.size / 1e9)) }

    $recommended = 'gemma4:e2b-it-q4_K_M'
    $chat = @($models | Where-Object { $_.name -notmatch 'embed' -and $_.name -notmatch 'cloud' })
    if ($chat.Count -eq 0) {
        Write-Host 'No hay ningún modelo de chat local. Descarga uno con:' -ForegroundColor Yellow
        Write-Host "  ollama pull $recommended" -ForegroundColor Yellow
    } elseif (-not @($models | Where-Object { $_.name -eq $recommended })) {
        Write-Host "Sugerencia: el modelo que mejor rindió en este equipo es $recommended." -ForegroundColor Yellow
        Write-Host "  ollama pull $recommended" -ForegroundColor Yellow
    }
    if (-not @($models | Where-Object { $_.name -match 'embeddinggemma' })) {
        Write-Host 'La memoria necesita el modelo de embeddings:  ollama pull embeddinggemma' -ForegroundColor Yellow
    }
}

function Invoke-Setup {
    New-Venv
    Install-Requirements
    Show-OllamaStatus
    Write-Host 'Listo. Arranca jotahcron con start.cmd (o .\start.ps1).' -ForegroundColor Green
}

if ($MyInvocation.InvocationName -ne '.') { Invoke-Setup }
