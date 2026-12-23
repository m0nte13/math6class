# Упаковывает сайт в архив math-site.tar.gz для загрузки на сервер.
#
#   powershell -ExecutionPolicy Bypass -File deploy\pack.ps1            # только код (для обновления)
#   powershell -ExecutionPolicy Bypass -File deploy\pack.ps1 -WithData  # код + база учеников и тестов
#
# В архив никогда не попадают: .venv, .env (секретный ключ), резервные копии,
# файл с паролем учителя и списки паролей учеников (instance/credentials).
param([switch]$WithData)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$skip = @(".venv", "venv", ".env", ".claude", ".vscode", ".idea", ".pytest_cache", "__pycache__", "math-site.tar.gz")
if (-not $WithData) { $skip += "instance" }
$items = Get-ChildItem -Force | Where-Object { $skip -notcontains $_.Name } | ForEach-Object { $_.Name }

$exclude = @(
    "--exclude=__pycache__", "--exclude=*.pyc",
    "--exclude=instance/backups", "--exclude=instance/credentials",
    "--exclude=instance/*.txt", "--exclude=instance/*.log"
)

if (Test-Path "math-site.tar.gz") { Remove-Item "math-site.tar.gz" }
# tar.exe встроен в Windows 10/11; относительные пути — без кириллицы в архиве
& tar.exe -czf "math-site.tar.gz" @exclude @items
if ($LASTEXITCODE -ne 0) { throw "Не удалось создать архив" }

$size = [math]::Round((Get-Item "math-site.tar.gz").Length / 1KB)
Write-Host "Готово: math-site.tar.gz ($size КБ)"
if ($WithData) {
    Write-Host "В архиве есть база (instance/app.db). Перед упаковкой остановите локальный сервер."
}
