$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
function Stop-Bootstrap([string]$Code) {
    $Failure = [System.Exception]::new($Code)
    $Failure.Data["TradeHelperCode"] = $Code
    throw $Failure
}
$Version = "0.13.1"
$TradeHome = if ($env:TRADE_HELPER_HOME) { $env:TRADE_HELPER_HOME } else { Join-Path $HOME ".trade-helper" }
$TradeHome = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($TradeHome)
$TargetDir = Join-Path $TradeHome "tools/uv/$Version"
$Target = Join-Path $TargetDir "uv.exe"
if ((Test-Path $Target -PathType Leaf) -and -not ((Get-Item $Target).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    try {
        $installed = & $Target --version 2>$null
        $Usable = $LASTEXITCODE -eq 0 -and $installed -match '^uv 0\.13\.1(?:\s|$)'
    } catch { $Usable = $false }
    if ($Usable) { Write-Output $Target; exit 0 }
}
$Architecture = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
$Platform = "Windows-$Architecture"
$Asset = Import-Csv -Delimiter "`t" (Join-Path $PSScriptRoot "bootstrap-assets.tsv") | Where-Object { $_.platform -eq $Platform } | Select-Object -First 1
if (-not $Asset) { Write-Error "BOOTSTRAP_PLATFORM_UNSUPPORTED: 当前系统架构没有已校验的引导包。"; exit 20 }
if ($Asset.sha256 -notmatch '^[a-f0-9]{64}$' -or $Asset.archive -notmatch '^uv-[a-z0-9_-]+\.zip$') { exit 21 }
$Tools = Join-Path $TradeHome "tools/uv"
New-Item -ItemType Directory -Force $Tools | Out-Null
$Staging = Join-Path $Tools (".download-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory $Staging | Out-Null
try {
    $Archive = Join-Path $Staging "uv.zip"
    if ($env:TRADE_HELPER_BOOTSTRAP_ARCHIVE) {
        Copy-Item -LiteralPath $env:TRADE_HELPER_BOOTSTRAP_ARCHIVE -Destination $Archive
    } else {
        [Console]::Error.WriteLine("正在下载受管 uv；不会修改系统 PATH 或注册表。")
        Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/astral-sh/uv/releases/download/$Version/$($Asset.archive)" -OutFile $Archive -TimeoutSec 180
    }
    if ((Get-FileHash -Algorithm SHA256 $Archive).Hash.ToLowerInvariant() -ne $Asset.sha256) {
        Stop-Bootstrap "BOOTSTRAP_CHECKSUM_MISMATCH"
    }
    Expand-Archive -LiteralPath $Archive -DestinationPath (Join-Path $Staging "extracted")
    $Candidates = @(Get-ChildItem (Join-Path $Staging "extracted") -Recurse -Filter uv.exe -File)
    if ($Candidates.Count -ne 1 -or ($Candidates[0].Attributes -band [IO.FileAttributes]::ReparsePoint)) { Stop-Bootstrap "BOOTSTRAP_ARCHIVE_INVALID" }
    $Candidate = $Candidates[0].FullName
    $reported = & $Candidate --version
    if ($LASTEXITCODE -ne 0 -or $reported -notmatch '^uv 0\.13\.1(?:\s|$)') { Stop-Bootstrap "BOOTSTRAP_VERSION_MISMATCH" }
    New-Item -ItemType Directory -Force $TargetDir | Out-Null
    if ((Test-Path $Target) -and ((Test-Path $Target -PathType Container) -or ((Get-Item $Target).Attributes -band [IO.FileAttributes]::ReparsePoint))) { Stop-Bootstrap "BOOTSTRAP_TARGET_CONFLICT" }
    # Replacement is within one managed volume; no shell profile or global installation.
    if (Test-Path $Target) { [IO.File]::Replace($Candidate, $Target, $null) } else { [IO.File]::Move($Candidate, $Target) }
    Write-Output $Target
} finally {
    Remove-Item -LiteralPath $Staging -Recurse -Force -ErrorAction SilentlyContinue
}
