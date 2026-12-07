param(
    [ValidateSet("vllm", "baseline")]
    [string]$Engine = "vllm"
)

$ErrorActionPreference = "Stop"
$repositoryRoot = Split-Path -Parent $PSScriptRoot

Push-Location $repositoryRoot
try {
    $cleanupCompose = @(
        "--project-name", "omniserve",
        "-f", "docker-compose.yml",
        "-f", "docker-compose.baseline.yml"
    )
    & docker compose @cleanupCompose down --remove-orphans
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to stop the existing OmniServe stack."
    }

    $composeFile = if ($Engine -eq "baseline") {
        "docker-compose.baseline.yml"
    }
    else {
        "docker-compose.yml"
    }

    & docker compose --project-name omniserve -f $composeFile up --build -d
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to start the $Engine stack."
    }
}
finally {
    Pop-Location
}
