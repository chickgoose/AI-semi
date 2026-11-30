$aiSemiRepo = Join-Path $env:USERPROFILE "AI-semi"
$system32 = Join-Path $env:WINDIR "System32"

if (
    (Test-Path -LiteralPath $aiSemiRepo) -and
    ((Get-Location).Path -ieq $system32)
) {
    Set-Location -LiteralPath $aiSemiRepo
}

$aiSemiLauncher = Join-Path $aiSemiRepo "scripts\Start-AISemiCodex.ps1"
if (Test-Path -LiteralPath $aiSemiLauncher) {
    . $aiSemiLauncher
}

