param(
  [string]$Config = "",
  [string]$EnvFile = "",
  [int]$RequestTimeoutMs = 0,
  [Parameter(ValueFromRemainingArguments = $true)]
  [string[]]$PromptfooArgs
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $projectRoot

if (-not $Config) {
  $Config = ".\promptfooconfig.yaml"
}
if (-not $EnvFile) {
  $EnvFile = Join-Path $projectRoot ".env.solvers"
}
if (-not [System.IO.Path]::IsPathRooted($EnvFile)) {
  $EnvFile = Join-Path $projectRoot $EnvFile
}
if (-not (Test-Path -LiteralPath $EnvFile)) {
  throw "Environment file not found: $EnvFile"
}

Get-Content -LiteralPath $EnvFile | ForEach-Object {
  $line = $_.Trim()
  if (-not $line -or $line.StartsWith("#") -or -not $line.Contains("=")) {
    return
  }
  $key, $value = $line.Split("=", 2)
  $key = $key.Trim()
  $value = $value.Trim()
  if ($value.Length -ge 2 -and (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'")))) {
    $value = $value.Substring(1, $value.Length - 2)
  }
  if ($key) {
    [Environment]::SetEnvironmentVariable($key, $value, "Process")
  }
}

$env:PROMPTFOO_CONFIG_DIR = Join-Path $projectRoot ".promptfoo"
$env:PROMPTFOO_DISABLE_WAL_MODE = "true"
$env:PROMPTFOO_DISABLE_TELEMETRY = "true"
$env:PROMPTFOO_DISABLE_UPDATE = "true"

if (-not $env:OPENAI_BASE_URL -or -not $env:OPENAI_API_KEY) {
  throw "OPENAI_BASE_URL and OPENAI_API_KEY must be set in $EnvFile."
}

# Promptfoo 0.121.17's openai:chat provider reads REQUEST_TIMEOUT_MS directly
# and ignores provider-level timeoutMs in YAML. A caller can therefore impose
# the platform-like solve budget without changing the diagnostic env file.
if ($RequestTimeoutMs -gt 0) {
  $env:REQUEST_TIMEOUT_MS = $RequestTimeoutMs.ToString()
}
if (-not $env:REQUEST_TIMEOUT_MS -or [int]$env:REQUEST_TIMEOUT_MS -le 0) {
  throw "REQUEST_TIMEOUT_MS must be a positive integer."
}

Write-Host "Promptfoo request timeout: $($env:REQUEST_TIMEOUT_MS)ms"

promptfoo eval -c $Config --no-progress-bar --max-concurrency 1 @PromptfooArgs
