param([switch]$NoBrowser,[switch]$NoBuild)
& (Join-Path $PSScriptRoot 'infra/bestplaces.ps1') -Action Start -NoBrowser:$NoBrowser -NoBuild:$NoBuild
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
