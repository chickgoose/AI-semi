param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("ai-semi-supervisor", "ai-semi-agents", "ai-semi-ops")]
    [string]$Session,

    [ValidateRange(3, 300)]
    [int]$RetrySeconds = 5
)

Set-StrictMode -Version Latest
$Host.UI.RawUI.WindowTitle = $Session

while ($true) {
    & "$env:WINDIR\System32\wsl.exe" `
        -d Ubuntu `
        --cd /home/chickgoose/projects/a1 `
        -- bash -lc "exec tmux attach-session -t $Session"

    $exitCode = $LASTEXITCODE
    if ($exitCode -eq 0 -or $exitCode -eq 130) {
        exit 0
    }

    Write-Host (
        "tmux connection exited (code {0}). Reattaching {1} in {2}s." -f `
            $exitCode, $Session, $RetrySeconds
    ) -ForegroundColor Yellow
    Start-Sleep -Seconds $RetrySeconds
}

