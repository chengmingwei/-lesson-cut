# ============================================================
# 从 gyan.dev 拉取 FFmpeg release-essentials static build 到 vendor/ffmpeg/bin/
# 使用方式：powershell -ExecutionPolicy Bypass -File scripts\fetch_ffmpeg.ps1
# 支持参数：-Version <string>   指定版本，默认 latest
#           -KeepZip            保留下载 zip 便于复用
# ============================================================
param(
    [string]$Version = "latest",
    [switch]$KeepZip
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$VendorDir = Join-Path $ProjectRoot "vendor\ffmpeg\bin"
$TmpDir = Join-Path $ProjectRoot "build\tmp\ffmpeg"

New-Item -ItemType Directory -Force -Path $VendorDir | Out-Null
New-Item -ItemType Directory -Force -Path $TmpDir | Out-Null

if ($Version -eq "latest") {
    $Url = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
    Write-Host "[fetch_ffmpeg] 目标版本：latest (release-essentials)"
} else {
    $Url = "https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-$Version-essentials_build.zip"
    Write-Host "[fetch_ffmpeg] 目标版本：$Version"
}

$ZipPath = Join-Path $TmpDir "ffmpeg.zip"
Write-Host "[fetch_ffmpeg] 下载 $Url"
Invoke-WebRequest -Uri $Url -OutFile $ZipPath -UseBasicParsing

Write-Host "[fetch_ffmpeg] 解压 $ZipPath"
Expand-Archive -Path $ZipPath -DestinationPath $TmpDir -Force

# 解压后目录结构为 ffmpeg-N.N-essentials_build/bin/ffmpeg.exe
$Extracted = Get-ChildItem $TmpDir -Directory | Where-Object { $_.Name -like "ffmpeg-*" } | Select-Object -First 1
if ($null -eq $Extracted) {
    throw "[fetch_ffmpeg] 未找到解压后的 ffmpeg-* 目录"
}
$SrcBin = Join-Path $Extracted.FullName "bin"
foreach ($exe in @("ffmpeg.exe", "ffprobe.exe")) {
    $srcFile = Join-Path $SrcBin $exe
    if (-not (Test-Path $srcFile)) {
        throw "[fetch_ffmpeg] 缺少 $exe，检查压缩包完整性"
    }
    Copy-Item -Path $srcFile -Destination (Join-Path $VendorDir $exe) -Force
    Write-Host "[fetch_ffmpeg] 已复制 -> vendor\ffmpeg\bin\$exe"
}

if (-not $KeepZip) {
    Remove-Item -Recurse -Force $TmpDir
    Write-Host "[fetch_ffmpeg] 已清理临时目录 $TmpDir"
}

Write-Host "[fetch_ffmpeg] 完成"
