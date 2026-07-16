param(
  [string]$ProjectRoot = (Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = "Stop"
$parentApi = Join-Path $ProjectRoot "..\api.txt"
$localApi = Join-Path $ProjectRoot "api.txt"

function Get-ApiPairs([string]$Path) {
  $pairs = @()
  $pendingUrl = $null
  Get-Content -LiteralPath $Path | ForEach-Object {
    $line = $_.Trim()
    if ($line -match '^https?://') {
      $pendingUrl = $line.TrimEnd('/')
    } elseif ($line -match '(sk-[A-Za-z0-9_-]+)') {
      $pairs += [PSCustomObject]@{ Url = $pendingUrl; Key = $Matches[1] }
      $pendingUrl = $null
    }
  }
  return $pairs
}

$localPairs = Get-ApiPairs $localApi
$parentPairs = Get-ApiPairs $parentApi
$generator = $localPairs | Where-Object { $_.Url -eq "https://www.niubiapi.com/v1" } | Select-Object -First 1
$solvers = $parentPairs | Select-Object -First 1
if (-not $generator -or -not $solvers) {
  throw "Could not find the niubiapi pair and the first parent api.txt pair."
}

@("OPENAI_BASE_URL=$($generator.Url)", "OPENAI_API_KEY=$($generator.Key)") |
  Set-Content -LiteralPath (Join-Path $ProjectRoot ".env.generator") -Encoding UTF8
@("OPENAI_BASE_URL=$($solvers.Url)", "OPENAI_API_KEY=$($solvers.Key)") |
  Set-Content -LiteralPath (Join-Path $ProjectRoot ".env.solvers") -Encoding UTF8

Write-Output "Created .env.generator and .env.solvers."
