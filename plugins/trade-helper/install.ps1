$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
& (Join-Path $PSScriptRoot "scripts/bootstrap-run.ps1") --install-missing
$installExitCode = $LASTEXITCODE
if ($installExitCode -ne 0) {
    Write-Host "外贸助手安装或验收失败，请保留上方错误信息。"
    Read-Host "按回车键关闭"
    exit $installExitCode
}
Read-Host "安装完成，按回车键关闭"
