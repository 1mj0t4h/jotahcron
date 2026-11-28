param(
    [Parameter(Mandatory = $true)][ValidateSet('start', 'stop', 'status', 'firewall', 'lanfirewall')][string]$Action,
    [string]$Ssid = '',
    [string]$Passphrase = '',
    [string]$Ports = '8766,8767',
    [string]$Address = '192.168.137.1'
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
$RuleName = 'jotahcron - telefono'

function Write-Result([hashtable]$Result) {
    Write-Output ($Result | ConvertTo-Json -Compress)
}

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$extensions = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
$script:AsTaskOperation = $extensions | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$script:AsTaskAction = $extensions | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1

function Wait-Result($Operation, [Type]$Type) {
    $task = $script:AsTaskOperation.MakeGenericMethod($Type).Invoke($null, @($Operation))
    if (-not $task.Wait(30000)) { throw 'timeout' }
    return $task.Result
}

function Wait-Done($Operation) {
    $task = $script:AsTaskAction.Invoke($null, @($Operation))
    if (-not $task.Wait(30000)) { throw 'timeout' }
}

$null = [Windows.Networking.Connectivity.NetworkInformation, Windows.Networking.Connectivity, ContentType = WindowsRuntime]
$null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager, Windows.Networking.NetworkOperators, ContentType = WindowsRuntime]
$ResultType = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult, Windows.Networking.NetworkOperators, ContentType = WindowsRuntime]
$Tethering = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]

function Get-Managers {

    $info = [Windows.Networking.Connectivity.NetworkInformation]
    $all = @($info::GetConnectionProfiles())
    $ordered = New-Object System.Collections.ArrayList
    $internet = $info::GetInternetConnectionProfile()
    if ($internet) { [void]$ordered.Add($internet) }
    foreach ($p in $all) { if ("$($p.GetNetworkConnectivityLevel())" -ne 'None') { [void]$ordered.Add($p) } }
    foreach ($p in $all) { if ("$($p.GetNetworkConnectivityLevel())" -eq 'None') { [void]$ordered.Add($p) } }
    $seen = @{}
    foreach ($p in $ordered) {
        if ($seen.ContainsKey($p.ProfileName)) { continue }
        $seen[$p.ProfileName] = $true
        try {
            if ("$($Tethering::GetTetheringCapabilityFromConnectionProfile($p))" -eq 'Enabled') {
                [pscustomobject]@{ Name = $p.ProfileName; Manager = $Tethering::CreateFromConnectionProfile($p) }
            }
        } catch { }
    }
}

function Start-Hotspot {
    if (-not $Ssid -or $Passphrase.Length -lt 8) { return @{ ok = $false; code = 'bad_args' } }
    $candidates = @(Get-Managers)
    if (-not $candidates.Count) { return @{ ok = $false; code = 'no_connection' } }
    $details = @()
    foreach ($candidate in $candidates) {
        $manager = $candidate.Manager
        try {
            $on = "$($manager.TetheringOperationalState)" -eq 'On'
            $config = $manager.GetCurrentAccessPointConfiguration()
            if ($config.Ssid -ne $Ssid -or $config.Passphrase -ne $Passphrase) {
                if ($on) { $null = Wait-Result ($manager.StopTetheringAsync()) $ResultType; $on = $false }
                $config.Ssid = $Ssid
                $config.Passphrase = $Passphrase
                Wait-Done ($manager.ConfigureAccessPointAsync($config))
            }
            if ($on) { return @{ ok = $true } }
            $result = Wait-Result ($manager.StartTetheringAsync()) $ResultType
            if ("$($result.Status)" -eq 'Success') { return @{ ok = $true } }

            if ("$($result.Status)" -eq 'WiFiDeviceOff') { return @{ ok = $false; code = 'wifi_direct_off' } }
            $details += "$("$($result.Status) $($result.AdditionalErrorMessage)".Trim())"
        } catch {
            $details += $_.Exception.Message
        }
    }

    @{ ok = $false; code = 'start_failed'; detail = (@($details | Select-Object -Unique) -join '; ') }
}

function Stop-Hotspot {
    foreach ($candidate in @(Get-Managers)) {
        $manager = $candidate.Manager
        try {
            if ("$($manager.TetheringOperationalState)" -eq 'On') { $null = Wait-Result ($manager.StopTetheringAsync()) $ResultType }
            return @{ ok = $true }
        } catch { }
    }
    @{ ok = $true }
}

function Get-Status {
    foreach ($candidate in @(Get-Managers)) {
        $manager = $candidate.Manager
        $config = $manager.GetCurrentAccessPointConfiguration()
        return @{ ok = $true; state = "$($manager.TetheringOperationalState)"; ssid = $config.Ssid; clients = $manager.ClientCount }
    }
    @{ ok = $true; state = 'Unavailable' }
}

function Add-FirewallRule {
    if (Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue) { return @{ ok = $true; created = $false } }
    $ip = [System.Net.IPAddress]::Parse($Address).ToString()
    $portList = (@($Ports -split ',') | ForEach-Object { [int]$_ }) -join ','
    $remote = ($ip -replace '\.\d+$', '.0') + '/24'
    $command = "New-NetFirewallRule -DisplayName '$RuleName' -Description 'jotahcron: solo el telefono conectado al WiFi propio de la PC (docs/TELEFONO.md).' " +
        "-Direction Inbound -Action Allow -Protocol TCP -LocalPort $portList -LocalAddress $ip -RemoteAddress $remote -Profile Any | Out-Null"
    $encoded = [Convert]::ToBase64String([System.Text.Encoding]::Unicode.GetBytes($command))
    try {
        $process = Start-Process -FilePath 'powershell.exe' -Verb RunAs -WindowStyle Hidden -Wait -PassThru `
            -ArgumentList @('-NoProfile', '-NonInteractive', '-EncodedCommand', $encoded)
    } catch {
        return @{ ok = $false; code = 'denied' }
    }
    if (Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue) { return @{ ok = $true; created = $true } }
    @{ ok = $false; code = 'firewall_failed'; detail = "$($process.ExitCode)" }
}

function Add-LanFirewallRule {
    $name = 'jotahcron - espectadores'
    if (Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue) { return @{ ok = $true; created = $false } }
    $portList = (@($Ports -split ',') | ForEach-Object { [int]$_ }) -join ','
    $command = "New-NetFirewallRule -DisplayName '$name' -Description 'jotahcron: ver y oir desde la red local, sin microfono.' " +
        "-Direction Inbound -Action Allow -Protocol TCP -LocalPort $portList -RemoteAddress LocalSubnet -Profile Any | Out-Null"
    $encoded = [Convert]::ToBase64String([System.Text.Encoding]::Unicode.GetBytes($command))
    try {
        $process = Start-Process -FilePath 'powershell.exe' -Verb RunAs -WindowStyle Hidden -Wait -PassThru `
            -ArgumentList @('-NoProfile', '-NonInteractive', '-EncodedCommand', $encoded)
    } catch {
        return @{ ok = $false; code = 'denied' }
    }
    if (Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue) { return @{ ok = $true; created = $true } }
    @{ ok = $false; code = 'firewall_failed'; detail = "$($process.ExitCode)" }
}

try {
    switch ($Action) {
        'start' { Write-Result (Start-Hotspot) }
        'stop' { Write-Result (Stop-Hotspot) }
        'status' { Write-Result (Get-Status) }
        'firewall' { Write-Result (Add-FirewallRule) }
        'lanfirewall' { Write-Result (Add-LanFirewallRule) }
    }
} catch {
    Write-Result @{ ok = $false; code = 'error'; detail = $_.Exception.Message }
}
