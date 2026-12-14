[CmdletBinding()]
param(
    [switch]$SkipAgy,
    [switch]$SkipPi,
    [switch]$SkipProfile,
    [switch]$SkipHerdrConfig,
    [string]$ProfilePath
)

$ErrorActionPreference = 'Stop'

$RepoRoot = $PSScriptRoot
$InstallRoot = Join-Path $env:LOCALAPPDATA 'herdr-session-restore'
$Utf8Bom = New-Object System.Text.UTF8Encoding($true)
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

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

function Remove-ExistingDirectorySafely([string]$TargetDir) {
    if (-not (Test-Path -LiteralPath $TargetDir)) {
        return
    }
    $item = Get-Item -LiteralPath $TargetDir -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        [IO.Directory]::Delete($TargetDir, $false)
        Write-Info "已解绑旧目录软链/联接: $TargetDir"
        return
    }
    $resolvedTarget = (Resolve-Path -LiteralPath $TargetDir).Path.TrimEnd('\').ToLowerInvariant()
    $resolvedRepo = (Resolve-Path -LiteralPath $RepoRoot).Path.TrimEnd('\').ToLowerInvariant()
    if ($resolvedTarget -eq $resolvedRepo) {
        throw "安全保护：安装目标与源仓库路径相同 ($TargetDir)，已中止。"
    }
    Remove-Item -LiteralPath $TargetDir -Recurse -Force
}

function Install-RuntimeFiles {
    $scriptsDir = Join-Path $InstallRoot 'scripts'
    $shellDir = Join-Path $InstallRoot 'shell'
    New-Item -ItemType Directory -Path $scriptsDir, $shellDir -Force | Out-Null

    Copy-Item -LiteralPath (Join-Path $RepoRoot 'scripts\herdr-restore.py') -Destination (Join-Path $scriptsDir 'herdr-restore.py') -Force
    Copy-Item -LiteralPath (Join-Path $RepoRoot 'shell\herdr-session-restore.ps1') -Destination (Join-Path $shellDir 'herdr-session-restore.ps1') -Force
    Copy-Item -LiteralPath (Join-Path $RepoRoot 'uninstall.ps1') -Destination (Join-Path $InstallRoot 'uninstall.ps1') -Force

    # 确保复制到本地的 PowerShell 脚本带有 UTF-8 BOM（兼容 Windows PowerShell 5.1）
    foreach ($psFile in @(
        (Join-Path $shellDir 'herdr-session-restore.ps1'),
        (Join-Path $InstallRoot 'uninstall.ps1')
    )) {
        $text = [IO.File]::ReadAllText($psFile, [Text.Encoding]::UTF8)
        [IO.File]::WriteAllText($psFile, $text, $Utf8Bom)
    }

    Write-Info "已安装运行时文件到: $InstallRoot"
}

function Install-AgyPlugin {
    if ($SkipAgy) {
        Write-Info '已跳过 Antigravity 插件安装 (-SkipAgy)。'
        return
    }

    $geminiConfigDir = Join-Path $env:USERPROFILE '.gemini\config'
    $agyCmd = Get-Command agy -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not (Test-Path -LiteralPath $geminiConfigDir) -and -not $agyCmd) {
        Write-Warn '未检测到 ~/.gemini/config 或 agy 命令，跳过 Antigravity 插件安装。'
        return
    }

    $pluginsDir = Join-Path $geminiConfigDir 'plugins'
    $targetDir = Join-Path $pluginsDir 'herdr-session-restore'
    New-Item -ItemType Directory -Path $pluginsDir -Force | Out-Null

    Remove-ExistingDirectorySafely $targetDir
    New-Item -ItemType Directory -Path (Join-Path $targetDir 'scripts') -Force | Out-Null

    Copy-Item -LiteralPath (Join-Path $RepoRoot 'plugin.json') -Destination (Join-Path $targetDir 'plugin.json') -Force
    Copy-Item -LiteralPath (Join-Path $RepoRoot 'hooks.json') -Destination (Join-Path $targetDir 'hooks.json') -Force
    Copy-Item -LiteralPath (Join-Path $RepoRoot 'scripts\bind-agy.py') -Destination (Join-Path $targetDir 'scripts\bind-agy.py') -Force
    Write-Info "已同步 Antigravity 实体插件目录: $targetDir"

    if ($agyCmd) {
        & $agyCmd.Source plugin enable herdr-session-restore *> $null
        if ($LASTEXITCODE -eq 0) {
            Write-Info '已启用 Antigravity 插件: herdr-session-restore'
        } else {
            Write-Warn '执行 agy plugin enable 返回非 0，请手动运行 agy plugin list 确认。'
        }

        $validateOut = & $agyCmd.Source plugin validate $targetDir 2>&1
        if ($LASTEXITCODE -eq 0) {
            Write-Info 'Antigravity 插件校验通过 (agy plugin validate)。'
        } else {
            Write-Warn "agy plugin validate 提示: $($validateOut -join ' ')"
        }
    } else {
        Write-Warn '未在 PATH 中找到 agy，已复制插件目录；安装 agy 后会自动发现或运行 agy plugin enable herdr-session-restore。'
    }

    # 清理旧版全局 ~/.gemini/config/hooks.json 中的硬编码 herdr-session-bind 项（不动其他 hook）
    $globalHooksPath = Join-Path $geminiConfigDir 'hooks.json'
    if (Test-Path -LiteralPath $globalHooksPath) {
        try {
            $raw = [IO.File]::ReadAllText($globalHooksPath, [Text.Encoding]::UTF8)
            if (-not [string]::IsNullOrWhiteSpace($raw)) {
                $obj = $raw | ConvertFrom-Json
                if ($obj -and ($obj.PSObject.Properties.Name -contains 'herdr-session-bind')) {
                    $obj.PSObject.Properties.Remove('herdr-session-bind')
                    $remaining = @($obj.PSObject.Properties)
                    $newJson = if ($remaining.Count -eq 0) {
                        "{}`n"
                    } else {
                        ($obj | ConvertTo-Json -Depth 10) + "`n"
                    }
                    [IO.File]::WriteAllText($globalHooksPath, $newJson, $Utf8NoBom)
                    Write-Info "已从全局 hooks.json 移除旧版硬编码项 herdr-session-bind: $globalHooksPath"
                }
            }
        } catch {
            Write-Warn "读取/清理旧版全局 hooks.json 失败，请手动检查 $globalHooksPath : $_"
        }
    }
}

function Install-PiExtension {
    if ($SkipPi) {
        Write-Info '已跳过 Pi 扩展安装 (-SkipPi)。'
        return
    }

    $piAgentDir = Join-Path $env:USERPROFILE '.pi\agent'
    if (-not (Test-Path -LiteralPath $piAgentDir)) {
        Write-Warn '未检测到 ~/.pi/agent，跳过 Pi 扩展安装。'
        return
    }

    $extDir = Join-Path $piAgentDir 'extensions'
    New-Item -ItemType Directory -Path $extDir -Force | Out-Null
    $targetFile = Join-Path $extDir 'herdr-session-bind.ts'
    Copy-Item -LiteralPath (Join-Path $RepoRoot 'pi\herdr-session-bind.ts') -Destination $targetFile -Force
    Write-Info "已安装 Pi 实体扩展: $targetFile"
}

function Install-PowerShellProfileBlock {
    if ($SkipProfile) {
        Write-Info '已跳过 PowerShell Profile 配置 (-SkipProfile)。'
        return
    }

    $targetProfile = Resolve-TargetProfilePath
    $profileDir = Split-Path -Parent $targetProfile
    if (-not (Test-Path -LiteralPath $profileDir)) {
        New-Item -ItemType Directory -Path $profileDir -Force | Out-Null
    }

    $beginMarker = '# >>> herdr-session-restore >>>'
    $endMarker = '# <<< herdr-session-restore <<<'
    $loaderBlock = @(
        $beginMarker,
        'if (Test-Path -LiteralPath "$env:LOCALAPPDATA\herdr-session-restore\shell\herdr-session-restore.ps1") {',
        '    . "$env:LOCALAPPDATA\herdr-session-restore\shell\herdr-session-restore.ps1"',
        '}',
        $endMarker
    ) -join "`r`n"

    $existing = ''
    if (Test-Path -LiteralPath $targetProfile) {
        $existing = [IO.File]::ReadAllText($targetProfile, [Text.Encoding]::UTF8)
    }

    $pattern = '(?s)# >>> herdr-session-restore >>>.*?# <<< herdr-session-restore <<<'
    if ([regex]::IsMatch($existing, $pattern)) {
        $updated = [regex]::Replace($existing, $pattern, [Text.RegularExpressions.MatchEvaluator]{ param($m) $loaderBlock })
    } elseif ([string]::IsNullOrWhiteSpace($existing)) {
        $updated = $loaderBlock + "`r`n"
    } else {
        $updated = $existing.TrimEnd("`r", "`n") + "`r`n`r`n" + $loaderBlock + "`r`n"
    }

    [IO.File]::WriteAllText($targetProfile, $updated, $Utf8Bom)
    Write-Info "已写入 PowerShell Profile 托管加载块: $targetProfile"
}

function Ensure-HerdrCoreConfig {
    if ($SkipHerdrConfig) {
        Write-Info '已跳过 herdr-core config.toml 检查 (-SkipHerdrConfig)。'
        return
    }

    $cfgDir = Join-Path $env:APPDATA 'herdr-core'
    $hcCmd = Get-Command hc -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not (Test-Path -LiteralPath $cfgDir) -and -not $hcCmd) {
        Write-Warn '未检测到 herdr-core，跳过 config.toml 配置。'
        return
    }

    New-Item -ItemType Directory -Path $cfgDir -Force | Out-Null
    $cfgPath = Join-Path $cfgDir 'config.toml'
    if (-not (Test-Path -LiteralPath $cfgPath)) {
        [IO.File]::WriteAllText($cfgPath, "restore_screen = true`n", $Utf8NoBom)
        Write-Info "已创建 herdr-core 配置并开启 restore_screen = true: $cfgPath"
        return
    }

    $content = [IO.File]::ReadAllText($cfgPath, [Text.Encoding]::UTF8)
    if ($content -match '(?m)^\s*restore_screen\s*=') {
        Write-Info "保留已有 herdr-core restore_screen 配置: $cfgPath"
    } else {
        $newContent = if ([string]::IsNullOrWhiteSpace($content)) {
            "restore_screen = true`n"
        } else {
            $content.TrimEnd("`r", "`n") + "`nrestore_screen = true`n"
        }
        [IO.File]::WriteAllText($cfgPath, $newContent, $Utf8NoBom)
        Write-Info "已向 herdr-core 配置追加 restore_screen = true: $cfgPath"
    }
}

if (-not (Get-Command python -CommandType Application -ErrorAction SilentlyContinue)) {
    Write-Warn '未在 PATH 中检测到 python，安装将继续，但运行 agy 绑定钩子与 hc-restore 需要 Python 3。'
}

Install-RuntimeFiles
Install-AgyPlugin
Install-PiExtension
Install-PowerShellProfileBlock
Ensure-HerdrCoreConfig

Write-Info '全部安装完成！此仓库目录与运行环境已完全解耦，可随时重新打开终端或运行 . $PROFILE 生效。'
