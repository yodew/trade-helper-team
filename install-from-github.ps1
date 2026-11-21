param(
    [ValidateSet("codex", "claude", "qwen", "kimi", "cursor")]
    [string]$Client,
    [switch]$All,
    [switch]$ConfigureEmail,
    [switch]$Json,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$RepoUrl = if ($env:TRADE_HELPER_REPO_URL) { $env:TRADE_HELPER_REPO_URL } else { "https://github.com/yodew/trade-helper.git" }
$Ref = if ($env:TRADE_HELPER_REF) { $env:TRADE_HELPER_REF } else { "main" }
$TradeHome = if ($env:TRADE_HELPER_HOME) { $env:TRADE_HELPER_HOME } else { Join-Path $HOME ".trade-helper" }
$SourceDir = if ($env:TRADE_HELPER_SOURCE_DIR) { $env:TRADE_HELPER_SOURCE_DIR } else { Join-Path $TradeHome "source" }

$git = Get-Command git -ErrorAction SilentlyContinue
if (-not $git) {
    Write-Error "未找到 Git。请先安装 Git，然后重新运行 GitHub 安装命令。"
    exit 10
}

function Invoke-GitLogged([string[]]$GitArgs) {
    $PreviousPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        $Output = & $git.Source @GitArgs 2>&1
        $Code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $PreviousPreference }
    foreach ($Line in $Output) { [Console]::Error.WriteLine($Line) }
    return $Code
}

$gitDir = Join-Path $SourceDir ".git"
if (Test-Path $gitDir) {
    $currentOrigin = (& $git.Source -C $SourceDir remote get-url origin).Trim()
    if ($LASTEXITCODE -ne 0 -or $currentOrigin -ne $RepoUrl) {
        Write-Error "安装目录已关联其他仓库，为保护现有文件已停止。"
        exit 11
    }
    $localChanges = & $git.Source -C $SourceDir status --porcelain
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if ($localChanges) {
        Write-Error "安装目录包含本地修改，为保护现有文件已停止。请先处理这些修改后重试。"
        exit 15
    }
} elseif ((Test-Path $SourceDir) -and (Get-ChildItem -Force $SourceDir | Select-Object -First 1)) {
    Write-Error "安装目录已存在且不是 Trade Helper Git 仓库：$SourceDir"
    exit 12
} else {
    New-Item -ItemType Directory -Force -Path $SourceDir | Out-Null
    $Code = Invoke-GitLogged -GitArgs @("-C", $SourceDir, "init")
    if ($Code -ne 0) { exit $Code }
    $Code = Invoke-GitLogged -GitArgs @("-C", $SourceDir, "remote", "add", "origin", $RepoUrl)
    if ($Code -ne 0) { exit $Code }
}

[Console]::Error.WriteLine("正在从 GitHub 获取 Trade Helper：$Ref")
$Code = Invoke-GitLogged -GitArgs @("-C", $SourceDir, "fetch", "--depth", "1", "origin", $Ref)
if ($Code -ne 0) { exit $Code }
$Code = Invoke-GitLogged -GitArgs @("-C", $SourceDir, "checkout", "--detach", "FETCH_HEAD")
if ($Code -ne 0) { exit $Code }

$PluginDir = Join-Path $SourceDir "plugins/trade-helper"
$Installer = Join-Path $PluginDir "scripts/install.py"
if (-not (Test-Path $Installer)) {
    Write-Error "GitHub 仓库内容不完整，缺少 Trade Helper 安装器。"
    exit 13
}

$InstallerArgs = @("--install-missing")
if ($Client) { $InstallerArgs += @("--client", $Client) }
if ($All) { $InstallerArgs += "--all" }
if ($ConfigureEmail) { $InstallerArgs += "--configure-email" }
if ($Json) { $InstallerArgs += "--json" }
if ($DryRun) { $InstallerArgs += "--dry-run" }

Push-Location $PluginDir
try {
    & (Join-Path $PluginDir "scripts/bootstrap-run.ps1") @InstallerArgs
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
