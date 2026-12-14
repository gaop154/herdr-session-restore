[CmdletBinding()]
param(
    [string]$ProfilePath
)

$ErrorActionPreference = 'Stop'

$InstallRoot = Join-Path $env:LOCALAPPDATA 'herdr-session-restore'
$Utf8Bom = New-Object System.Text.UTF8Encoding($true)

function Write-Info([string]$Message) {
    Write-Host "[herdr-session-restore] $Message" -ForegroundColor Cyan
}

function Write-Warn([string]$Message) {
    Write-Host "[herdr-session-restore] $Message" -ForegroundColor Yellow
}

function Resolve-TargetProfilePath {
    if ($ProfilePath) {
        return $ProfilePath
    }
    if ($PROFILE -and $PROFILE.CurrentUserCurrentHost) {
        return [string]$PROFILE.CurrentUserCurrentHost
    }
    if ($PROFILE) {
        return [string]$PROFILE
    }
    $docs = [Environment]::GetFolderPath('MyDocuments')
    if ($PSVersionTable.PSEdition -eq 'Core') {
        return Join-Path $docs 'PowerShell\Microsoft.PowerShell_profile.ps1'
    }
    return Join-Path $docs 'WindowsPowerShell\Microsoft.PowerShell_profile.ps1'
}

# 1. 清理 PowerShell Profile 中的托管块
$targetProfile = Resolve-TargetProfilePath
if (Test-Path -LiteralPath $targetProfile) {
    $existing = [IO.File]::ReadAllText($targetProfile, [Text.Encoding]::UTF8)
    $pattern = '(?s)(\r?\n)*# >>> herdr-session-restore >>>.*?# <<< herdr-session-restore <<<(\r?\n)*'
    if ([regex]::IsMatch($existing, $pattern)) {
        $cleaned = [regex]::Replace($existing, $pattern, "`r`n").Trim()
        if ($cleaned) {
            $cleaned += "`r`n"
        }
        [IO.File]::WriteAllText($targetProfile, $cleaned, $Utf8Bom)
        Write-Info "已从 PowerShell Profile 移除托管加载块: $targetProfile"
    }
}

# 2. 停用并删除 Antigravity 实体插件目录
$agyPluginDir = Join-Path $env:USERPROFILE '.gemini\config\plugins\herdr-session-restore'
$agyCmd = Get-Command agy -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if ($agyCmd) {
    & $agyCmd.Source plugin disable herdr-session-restore *> $null
}
if (Test-Path -LiteralPath $agyPluginDir) {
    Remove-Item -LiteralPath $agyPluginDir -Recurse -Force
    Write-Info "已删除 Antigravity 插件目录: $agyPluginDir"
}

# 3. 删除 Pi 实体扩展
$piExtFile = Join-Path $env:USERPROFILE '.pi\agent\extensions\herdr-session-bind.ts'
if (Test-Path -LiteralPath $piExtFile) {
    Remove-Item -LiteralPath $piExtFile -Force
    Write-Info "已删除 Pi 扩展: $piExtFile"
}

# 4. 删除本地运行时安装目录
if (Test-Path -LiteralPath $InstallRoot) {
    try {
        Remove-Item -LiteralPath $InstallRoot -Recurse -Force
        Write-Info "已删除运行时安装目录: $InstallRoot"
    } catch {
        Write-Warn "运行时目录未能完全删除（可能当前文件被占用），可手动删除: $InstallRoot"
    }
}

Write-Info '卸载完成（已保留 %APPDATA%\herdr-core\config.toml 中的通用配置）。'
