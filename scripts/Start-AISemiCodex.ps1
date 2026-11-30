Set-StrictMode -Version Latest

function Start-AISemiCodex {
    [CmdletBinding()]
    param(
        [ValidateSet("Resume", "New")]
        [string]$Mode = "Resume",

        [ValidateRange(3, 300)]
        [int]$RetrySeconds = 8
    )

    $windowsRepo = Join-Path $env:USERPROFILE "AI-semi"
    if (Test-Path -LiteralPath $windowsRepo) {
        Set-Location -LiteralPath $windowsRepo
    }

    $linuxRepo = "/home/chickgoose/projects/a1"
    $codexCommand = if ($Mode -eq "Resume") {
        "exec codex resume --last"
    }
    else {
        "exec codex"
    }

    while ($true) {
        & "$env:WINDIR\System32\wsl.exe" `
            -d Ubuntu `
            --cd $linuxRepo `
            -- bash -lc $codexCommand

        $exitCode = $LASTEXITCODE
        if ($exitCode -eq 130) {
            return
        }

        Write-Host (
            "Codex exited (code {0}). Resuming in {1}s; press Ctrl+C to stop." -f `
                $exitCode, $RetrySeconds
        ) -ForegroundColor Yellow

        try {
            Start-Sleep -Seconds $RetrySeconds
        }
        catch {
            return
        }
    }
}

function global:codex {
    Start-AISemiCodex -Mode Resume
}

function global:codex-new {
    Start-AISemiCodex -Mode New
}

Set-Alias -Name ai-codex -Value Start-AISemiCodex -Scope Global

