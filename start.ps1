[CmdletBinding()]
param(
    [int]$Port = 8765,
    [switch]$NoBrowser,
    [switch]$Windowed,
    [int]$Display = -1
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch { }

$Root = $PSScriptRoot
$Python = Join-Path $Root '.venv\Scripts\python.exe'
$OllamaUrl = 'http://127.0.0.1:11434'

function Test-Http {
    param([Parameter(Mandatory = $true)][string]$Url)
    try {
        $null = Invoke-RestMethod -Uri $Url -TimeoutSec 2 -UseBasicParsing
        return $true
    } catch {
        return $false
    }
}

function Wait-Until {
    param([Parameter(Mandatory = $true)][scriptblock]$Condition, [int]$TimeoutSeconds = 30)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (& $Condition) { return $true }
        Start-Sleep -Milliseconds 300
    }
    return $false
}

function Find-Ollama {
    $command = Get-Command ollama -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    $default = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
    if (Test-Path -LiteralPath $default) { return $default }
    return $null
}

function Start-OllamaIfNeeded {
    if (Test-Http "$OllamaUrl/api/version") { return $true }
    $exe = Find-Ollama
    if (-not $exe) {
        Write-Warning 'No encuentro Ollama. Instálalo desde https://ollama.com/download'
        return $false
    }
    Write-Host 'Arrancando Ollama...'
    Start-Process -FilePath $exe -ArgumentList 'serve' -WindowStyle Hidden | Out-Null
    if (Wait-Until { Test-Http "$OllamaUrl/api/version" } 30) { return $true }
    Write-Warning 'Ollama no responde: el holograma funcionará, pero no podrá contestar.'
    return $false
}

function Find-Browser {
    $roots = @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA) | Where-Object { $_ }
    foreach ($relative in @('Google\Chrome\Application\chrome.exe', 'Microsoft\Edge\Application\msedge.exe')) {
        foreach ($base in $roots) {
            $candidate = Join-Path $base $relative
            if (Test-Path -LiteralPath $candidate) { return $candidate }
        }
    }
    return $null
}

function Get-Screens {
    Add-Type -AssemblyName System.Windows.Forms
    return @([System.Windows.Forms.Screen]::AllScreens | ForEach-Object {
        [pscustomobject]@{ Primary = $_.Primary; Bounds = $_.Bounds }
    })
}

function Get-HologramPlacement {

    param(
        [Parameter(Mandatory = $true)][object[]]$Screens,
        [int]$Display = -1,
        [switch]$Windowed
    )
    $index = -1
    if ($Display -ge 0 -and $Display -lt $Screens.Count) {
        $index = $Display
    } else {
        for ($i = 0; $i -lt $Screens.Count; $i++) {
            if (-not $Screens[$i].Primary) { $index = $i; break }
        }
        if ($index -lt 0) {
            for ($i = 0; $i -lt $Screens.Count; $i++) {
                if ($Screens[$i].Primary) { $index = $i; break }
            }
        }
        if ($index -lt 0) { $index = 0 }
    }
    $screen = $Screens[$index]
    $bounds = $screen.Bounds
    $fullScreen = -not $Windowed
    if ($fullScreen) {
        $width, $height = $bounds.Width, $bounds.Height
        $x, $y = $bounds.X, $bounds.Y
    } else {
        $width = [int]($bounds.Width * 0.6)
        $height = [int]($bounds.Height * 0.75)
        $x = $bounds.X + [int](($bounds.Width - $width) / 2)
        $y = $bounds.Y + [int](($bounds.Height - $height) / 2)
    }
    return [pscustomobject]@{ Index = $index; FullScreen = $fullScreen; X = $x; Y = $y; Width = $width; Height = $height }
}

function Grant-MediaAccess {

    param(
        [Parameter(Mandatory = $true)][string]$ProfileDir,
        [Parameter(Mandatory = $true)][string]$Origin
    )
    $preferences = Join-Path $ProfileDir 'Default\Preferences'
    $kinds = @('media_stream_mic', 'media_stream_camera')
    $pattern = "$Origin,*"
    $utf8 = [System.Text.UTF8Encoding]::new($false)
    if (-not (Test-Path -LiteralPath $preferences)) {
        $null = New-Item -ItemType Directory -Force -Path (Split-Path -Parent $preferences)
        $grants = ($kinds | ForEach-Object { '"' + $_ + '":{"' + $pattern + '":{"setting":1}}' }) -join ','
        [System.IO.File]::WriteAllText($preferences, '{"profile":{"content_settings":{"exceptions":{' + $grants + '}}}}', $utf8)
        return $true
    }
    try {

        Add-Type -AssemblyName System.Web.Extensions
        $serializer = New-Object System.Web.Script.Serialization.JavaScriptSerializer
        $serializer.MaxJsonLength = [int]::MaxValue
        $serializer.RecursionLimit = 1000
        $root = $serializer.DeserializeObject([System.IO.File]::ReadAllText($preferences, $utf8))
        $node = $root
        foreach ($key in @('profile', 'content_settings', 'exceptions')) {
            if (-not ($node -is [System.Collections.Generic.IDictionary[string, object]])) { return $false }
            if ($null -eq $node[$key]) { $node[$key] = [System.Collections.Generic.Dictionary[string, object]]::new() }
            $node = $node[$key]
        }
        if (-not ($node -is [System.Collections.Generic.IDictionary[string, object]])) { return $false }
        $added = $false
        foreach ($kind in $kinds) {
            if ($null -eq $node[$kind]) { $node[$kind] = [System.Collections.Generic.Dictionary[string, object]]::new() }
            $exceptions = $node[$kind]
            if (-not ($exceptions -is [System.Collections.Generic.IDictionary[string, object]])) { continue }
            if ($exceptions.ContainsKey($pattern)) { continue }
            $grant = [System.Collections.Generic.Dictionary[string, object]]::new()
            $grant['setting'] = 1
            $exceptions[$pattern] = $grant
            $added = $true
        }
        if (-not $added) { return $false }
        $temporary = "$preferences.jotahcron"
        [System.IO.File]::WriteAllText($temporary, $serializer.Serialize($root), $utf8)
        [System.IO.File]::Replace($temporary, $preferences, [NullString]::Value)
        return $true
    } catch {
        Write-Warning "No pude dar permiso de cámara al perfil del holograma; Chrome lo pedirá la primera vez: $($_.Exception.Message)"
        return $false
    }
}

function Get-HologramArguments {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$ProfileDir,
        [Parameter(Mandatory = $true)][object]$Placement
    )

    $arguments = @(
        "--app=$Url",
        ('--user-data-dir="{0}"' -f $ProfileDir),
        '--autoplay-policy=no-user-gesture-required',
        '--use-fake-ui-for-media-stream',
        '--no-first-run',
        '--no-default-browser-check',
        '--disable-features=Translate,MediaRouter,OptimizationHints,CalculateNativeWinOcclusion',
        '--disable-background-networking',
        '--disable-component-update',
        '--disable-sync',
        '--disable-domain-reliability',
        '--no-pings',
        '--disable-background-timer-throttling',
        '--disable-renderer-backgrounding',
        '--disable-backgrounding-occluded-windows',
        '--disable-direct-composition',
        ('--window-position={0},{1}' -f $Placement.X, $Placement.Y),
        ('--window-size={0},{1}' -f $Placement.Width, $Placement.Height)
    )
    if ($Placement.FullScreen) { $arguments += '--kiosk' }
    return $arguments
}

function Open-Windows {
    param([string]$BaseUrl)
    $browser = Find-Browser
    if ($browser) {
        $placement = Get-HologramPlacement -Screens (Get-Screens) -Display $Display -Windowed:$Windowed
        $mode = if ($placement.FullScreen) { 'pantalla completa' } else { 'ventana' }
        Write-Host ("Holograma en la pantalla {0} ({1})." -f $placement.Index, $mode)
        $profileDir = Join-Path $Root '.chrome-profile'
        $null = Grant-MediaAccess -ProfileDir $profileDir -Origin $BaseUrl

        $page = if ($placement.FullScreen) { "$BaseUrl/?kiosk" } else { "$BaseUrl/?windowed" }
        $arguments = Get-HologramArguments -Url $page -ProfileDir $profileDir -Placement $placement
        Start-Process -FilePath $browser -ArgumentList $arguments | Out-Null
    } else {
        Write-Warning 'No encuentro Chrome ni Edge: abro el holograma en el navegador por defecto.'
        Start-Process "$BaseUrl/" | Out-Null
    }
    Write-Host 'En el holograma, S abre el panel y ? muestra las teclas. Alt+F4 lo cierra.'
}

function Start-Jotahcron {
    $baseUrl = "http://127.0.0.1:$Port"
    $statusUrl = "$baseUrl/api/status"
    $null = Start-OllamaIfNeeded
    $server = $null
    try {
        if (Test-Http $statusUrl) {
            Write-Host "El servidor ya responde en el puerto $Port."
        } else {
            if (-not (Test-Path -LiteralPath $Python)) { throw 'Falta el entorno .venv: ejecuta antes setup.ps1.' }
            $env:PYTHONPATH = Join-Path $Root 'server'
            $env:PYTHONUTF8 = '1'
            $env:PYTHONIOENCODING = 'utf-8'
            Write-Host "Arrancando el servidor en $baseUrl ..."
            $server = Start-Process -FilePath $Python -ArgumentList @('-m', 'jotahcron', '--port', "$Port") `
                -WorkingDirectory $Root -NoNewWindow -PassThru
            $ready = Wait-Until { $server.HasExited -or (Test-Http $statusUrl) } 60
            if ($server.HasExited -or -not $ready) { throw 'El servidor no arrancó; revisa los mensajes de arriba.' }
        }
        if (-not $NoBrowser) { Open-Windows -BaseUrl $baseUrl }
        if ($server) {
            Write-Host 'jotahcron está en marcha. Pulsa Ctrl+C para detenerlo.'
            while (-not $server.HasExited) { Start-Sleep -Milliseconds 500 }
        }
    } finally {
        if ($server -and -not $server.HasExited) {
            Write-Host 'Deteniendo el servidor...'

            if (-not $server.WaitForExit(20000)) { & taskkill.exe /PID $server.Id /T /F | Out-Null }
        }
    }
}

if ($MyInvocation.InvocationName -ne '.') { Start-Jotahcron }
