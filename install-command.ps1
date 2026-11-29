$ErrorActionPreference = 'Stop'
$bin = Join-Path $PSScriptRoot 'bin'
$current = [Environment]::GetEnvironmentVariable('Path', 'User')
$parts = @($current -split ';' | Where-Object { $_ })
if ($parts -notcontains $bin) {
    [Environment]::SetEnvironmentVariable('Path', (($parts + $bin) -join ';'), 'User')
    Write-Host "Añadido al PATH: $bin"
} else {
    Write-Host "Ya estaba en el PATH: $bin"
}
Write-Host 'Abre una terminal nueva y escribe: jotahcron'
