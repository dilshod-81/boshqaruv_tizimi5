# Django + zrok2 ishga tushirish skripti
# Ishlatishdan oldin zrok2 (yoki zrok) o'rnatilgan va enable qilingan bo'lishi kerak.
param(
    [int]$Port = 8001,
    [string]$Name = "davomat-kamera",
    [switch]$Headless
)

$ErrorActionPreference = "Stop"

$zrokBin = $null
foreach ($candidate in @(
    "zrok2",
    "zrok",
    (Join-Path $PSScriptRoot "zrok2.exe"),
    (Join-Path $PSScriptRoot "zrok.exe"),
    "C:\Users\Fenix_Systems\Documents\SIRTQI\online_test\zrok2.exe"
)) {
    $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
    if ($cmd) {
        $zrokBin = $cmd.Source
        break
    }
    if (Test-Path $candidate) {
        $zrokBin = $candidate
        break
    }
}

if (-not $zrokBin) {
    Write-Host "zrok2/zrok topilmadi. Avval o'rnating yoki exe faylni loyiha papkasiga qo'ying." -ForegroundColor Yellow
    exit 1
}

$pythonExe = Join-Path $PSScriptRoot ".venv_win\Scripts\python.exe"
if (-not (Test-Path $pythonExe)) {
    $pythonExe = "python"
}

$targetUrl = "http://127.0.0.1:$Port"
Write-Host "Django server $Port-portda ishga tushirilmoqda..." -ForegroundColor Cyan
$djangoArgs = @("manage.py", "runserver", "127.0.0.1:$Port")
if ($Headless) {
    $djangoArgs += "--noreload"
}
$prevZrokDisable = $env:ZROK_DISABLE
$env:ZROK_DISABLE = "1"
$djangoProc = Start-Process -FilePath $pythonExe -ArgumentList $djangoArgs -WorkingDirectory $PSScriptRoot -NoNewWindow -PassThru
$env:ZROK_DISABLE = $prevZrokDisable

try {
    Start-Sleep -Seconds 2
    if ($djangoProc.HasExited) {
        throw "Django server ishga tushmadi (exit code: $($djangoProc.ExitCode))."
    }

    Write-Host "zrok tunnel ishga tushirilmoqda ($targetUrl)..." -ForegroundColor Green
    $zrokArgs = @("share", "public")
    if ($Name) {
        $nameSelection = if ($Name -match ":") { $Name } else { "public:$Name" }
        $zrokArgs += @("-n", $nameSelection)
    }
    if ($Headless) {
        $zrokArgs += "--headless"
    }
    $zrokArgs += $targetUrl
    & $zrokBin @zrokArgs
} finally {
    if ($djangoProc -and -not $djangoProc.HasExited) {
        Stop-Process -Id $djangoProc.Id -Force -ErrorAction SilentlyContinue
    }
}
