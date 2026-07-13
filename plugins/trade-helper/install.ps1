$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { $python = Get-Command py -ErrorAction SilentlyContinue }
if (-not $python) {
    Write-Host "未找到 Python。请先安装 Python 3.8 或更高版本。"
    Read-Host "按回车键关闭"
    exit 1
}
& $python.Source scripts/install.py --install-missing --configure-email
if ($LASTEXITCODE -ne 0) {
    Write-Host "外贸助手安装或验收失败，请保留上方错误信息。"
    Read-Host "按回车键关闭"
    exit $LASTEXITCODE
}
Read-Host "安装完成，按回车键关闭"
