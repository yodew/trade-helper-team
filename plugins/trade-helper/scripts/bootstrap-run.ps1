param([Parameter(ValueFromRemainingArguments = $true)][string[]]$InstallerArgs)
$ErrorActionPreference = "Stop"
$TradeHome = if ($env:TRADE_HELPER_HOME) { $env:TRADE_HELPER_HOME } else { Join-Path $HOME ".trade-helper" }
$TradeHome = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($TradeHome)
$Action = "install"
$Clients = @()
$Invalid = $false
for ($Index = 0; $Index -lt $InstallerArgs.Count; $Index++) {
    if ($InstallerArgs[$Index] -eq "--action" -and $Index + 1 -lt $InstallerArgs.Count) { $Action = $InstallerArgs[++$Index] }
    elseif ($InstallerArgs[$Index] -like "--action=*") { $Action = $InstallerArgs[$Index].Substring(9) }
    elseif ($InstallerArgs[$Index] -eq "--client" -and $Index + 1 -lt $InstallerArgs.Count) { $Clients += $InstallerArgs[++$Index] }
    elseif ($InstallerArgs[$Index] -like "--client=*") { $Clients += $InstallerArgs[$Index].Substring(9) }
    elseif ($InstallerArgs[$Index] -eq "--all") { $Clients = @("codex", "claude", "qwen", "kimi", "cursor") }
    elseif ($InstallerArgs[$Index] -notin @("--json", "--dry-run", "--install-missing", "--configure-email", "--help", "-h")) { $Invalid = $true }
}
$JsonRequested = $InstallerArgs -contains "--json"
$DryRun = $InstallerArgs -contains "--dry-run"
$Allow = $InstallerArgs -contains "--install-missing"
$Version = ((Select-String -Path (Join-Path $PSScriptRoot "../pyproject.toml") -Pattern '^version = "([0-9.]+)"' | Select-Object -First 1).Matches.Groups[1].Value)
function Write-BootstrapResult([string]$Status, [string]$Runtime, [string]$Next, [string]$Code = "") {
    if ($JsonRequested) {
        $Issues = if ($Code) { @(@{code=$Code;message="受管依赖不可用，未切换原运行环境。";stage="bootstrap"}) } else { @() }
        $Verification = if ($Status -eq "planned") { "planned" } else { "not_run" }
        @{status=$Status;version=$Version;clients=@($Clients);runtime=@{status=$Runtime};registration=@{};verification=@{status=$Verification;checks=@{}};warnings=@();errors=@($Issues);next_action=$Next} | ConvertTo-Json -Depth 6 -Compress
    } else { Write-Output "外贸助手引导状态：$Status；未切换原运行环境。" }
}
function Invoke-PythonInstall([bool]$Mirror) {
    $NativeArgs = @("--no-config", "python", "install", "3.12", "--no-bin", "--no-registry")
    if ($Mirror) { $NativeArgs += @("--mirror", "https://registry.npmmirror.com/-/binary/python-build-standalone") }
    $PreviousPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        $Output = & $Uv @NativeArgs 2>&1
        $Code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $PreviousPreference }
    foreach ($Line in $Output) { [Console]::Error.WriteLine($Line) }
    return $Code
}
if ($InstallerArgs -contains "--help" -or $InstallerArgs -contains "-h") {
    Write-Output "外贸助手受管引导：--action install|status|repair|update|uninstall --client CLIENT --install-missing --dry-run --json"
    exit 0
}
if ($Action -notin @("install", "status", "repair", "update", "uninstall") -or @($Clients | Where-Object { $_ -notin @("codex", "claude", "qwen", "kimi", "cursor") }).Count -gt 0) { $Invalid = $true }
if ($Invalid) { $Clients = @(); Write-BootstrapResult "failed" "not_checked" "retry" "INVALID_ARGUMENTS"; exit 2 }
if ($DryRun) { Write-BootstrapResult "planned" "planned" "run_install"; exit 0 }
$Keys = @("TRADE_HELPER_MANAGED_UV", "UV_PYTHON_INSTALL_DIR", "UV_PYTHON_BIN_DIR", "UV_CACHE_DIR", "UV_MANAGED_PYTHON", "UV_PYTHON", "UV_NO_MANAGED_PYTHON", "UV_PYTHON_DOWNLOADS_JSON_URL")
$Previous = @{}
foreach ($Key in $Keys) { $Previous[$Key] = [Environment]::GetEnvironmentVariable($Key, "Process") }
$ResultCode = 1
try {
    $Uv = Join-Path $TradeHome "tools/uv/0.13.1/uv.exe"
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $TradeHome "tools/python"
    $env:UV_PYTHON_BIN_DIR = Join-Path $TradeHome "tools/bin"
    $env:UV_CACHE_DIR = Join-Path $TradeHome "cache/uv"
    $env:UV_MANAGED_PYTHON = "true"
    $env:UV_PYTHON = "3.12"
    Remove-Item Env:UV_NO_MANAGED_PYTHON,Env:UV_PYTHON_DOWNLOADS_JSON_URL -ErrorAction SilentlyContinue
    $Python = $null
    if ($Action -eq "status" -or -not $Allow) {
        if (Test-Path $Uv -PathType Leaf) {
            try {
                $Python = & $Uv --no-config --no-cache python find --managed-python --no-python-downloads --no-project 3.12 2>$null
                if ($LASTEXITCODE -ne 0) { $Python = $null }
            } catch { $Python = $null }
        }
        if (-not $Python) {
            $Candidates = @((Join-Path $TradeHome "runtime/Scripts/python.exe"))
            $Candidates += @(Get-ChildItem (Join-Path $TradeHome "runtimes/*/runtime/Scripts/python.exe") -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
            $Python = $Candidates | Where-Object { Test-Path $_ -PathType Leaf } | Select-Object -First 1
        }
        if (-not $Python) {
            if ($Action -eq "status" -and -not (Test-Path (Join-Path $TradeHome "runtime-state.json")) -and -not (Test-Path (Join-Path $TradeHome "runtime"))) {
                Write-BootstrapResult "not_installed" "missing" "run_install"
                $ResultCode = 0
            } else { Write-BootstrapResult "failed" "missing" "repair" "BOOTSTRAP_PYTHON_UNAVAILABLE" }
        }
    } else {
        $Uv = & (Join-Path $PSScriptRoot "bootstrap-uv.ps1")
        if ($LASTEXITCODE -ne 0 -or $Uv -isnot [string]) { throw "BOOTSTRAP_UV_FAILED" }
        $Code = Invoke-PythonInstall $true
        if ($Code -ne 0) { $Code = Invoke-PythonInstall $false }
        if ($Code -ne 0) { throw "BOOTSTRAP_PYTHON_FAILED" }
        $Python = & $Uv --no-config python find --managed-python --no-project 3.12
        if ($LASTEXITCODE -ne 0 -or -not $Python) { throw "BOOTSTRAP_PYTHON_UNAVAILABLE" }
    }
    if ($Python) {
        if (Test-Path $Uv -PathType Leaf) { $env:TRADE_HELPER_MANAGED_UV = $Uv }
        & $Python (Join-Path $PSScriptRoot "install.py") @InstallerArgs
        $ResultCode = $LASTEXITCODE
    }
} catch {
    $FailureCode = $_.Exception.Data["TradeHelperCode"]
    if ($FailureCode -isnot [string] -or $FailureCode -notmatch '^BOOTSTRAP_[A-Z_]+$') { $FailureCode = "BOOTSTRAP_FAILED" }
    Write-BootstrapResult "failed" "failed" "repair" $FailureCode
    Write-Error $_ -ErrorAction Continue
} finally {
    foreach ($Key in $Keys) { [Environment]::SetEnvironmentVariable($Key, $Previous[$Key], "Process") }
}
exit $ResultCode
