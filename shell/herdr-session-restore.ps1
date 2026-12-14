# Herdr 会话重启恢复 Shell 模块（由 install.ps1 托管加载，不依赖源码仓库路径）

$script:HerdrRestoreScript = Join-Path (Split-Path -Parent $PSScriptRoot) 'scripts\herdr-restore.py'

function hc-restore {
    python $script:HerdrRestoreScript @args
}

# 仅在 Herdr 交互式窗格内：Agent 正常退出时清理 hc_agent/hc_conv 绑定及单终端缓存（异常重启不走 finally，天然保留绑定）
function Clear-HcSessionBind {
    if (-not $env:HC_TERMINAL_ID -or [Console]::IsOutputRedirected) {
        return
    }
    $savedExit = $LASTEXITCODE
    try {
        $hc = (Get-Command hc -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
        if (-not $hc -and $env:LOCALAPPDATA) {
            $fallback = Join-Path $env:LOCALAPPDATA 'Programs\herdr-core\hc.exe'
            if (Test-Path -LiteralPath $fallback) { $hc = $fallback }
        }
        if ($hc) {
            & $hc label $env:HC_TERMINAL_ID hc_agent= hc_conv= *> $null
        }
        $safeId = $env:HC_TERMINAL_ID -replace '[^a-zA-Z0-9._-]', '_'
        $cacheFile = Join-Path ([System.IO.Path]::GetTempPath()) "herdr-session-bind-$safeId.json"
        Remove-Item -LiteralPath $cacheFile -Force -ErrorAction SilentlyContinue
    } catch {
        # 清理失败不影响 shell 正常返回
    } finally {
        $global:LASTEXITCODE = $savedExit
    }
}

# 仅在 Herdr 交互式窗格内：agy 退出时补发 OSC 7501 state=clear 并清理会话绑定（不污染普通 shell 与管道输出）
function agy {
    $exe = (Get-Command agy -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    try {
        & $exe @args
    } finally {
        if ($env:HC_TERMINAL_ID -and -not [Console]::IsOutputRedirected) {
            [Console]::Write("$([char]27)]7501;state=clear$([char]27)\")
            Clear-HcSessionBind
        }
    }
}

# 仅在 Herdr 交互式窗格内：pi 正常退出时清理会话绑定（优先走 pi.ps1，避免 pi.cmd 触发批处理中断提示）
function pi {
    $cmd = Get-Command pi -CommandType ExternalScript, Application -ErrorAction Stop | Select-Object -First 1
    try {
        & $cmd.Source @args
    } finally {
        Clear-HcSessionBind
    }
}

# 仅在 Herdr 交互式窗格内：重启恢复后提示上次未退出的 Agent 会话，并支持空行按 ↑ 直接调出恢复命令
function Initialize-HcResumeHint {
    if (-not $env:HC_TERMINAL_ID -or [Console]::IsOutputRedirected -or -not $env:LOCALAPPDATA) {
        return
    }
    try {
        $statePath = Join-Path $env:LOCALAPPDATA 'herdr-core\default\terminals.json'
        if (-not (Test-Path -LiteralPath $statePath)) {
            return
        }
        $raw = [System.IO.File]::ReadAllText($statePath, [System.Text.Encoding]::UTF8)
        $state = $raw | ConvertFrom-Json
        if (-not $state -or -not $state.terminals) {
            return
        }

        $term = $null
        foreach ($prop in $state.terminals.PSObject.Properties) {
            if ($prop.Value -and $prop.Value.address -eq $env:HC_TERMINAL_ID) {
                $term = $prop.Value
                break
            }
        }
        if (-not $term -or -not $term.labels -or -not $term.labels.hc_conv) {
            return
        }

        $conv = [string]$term.labels.hc_conv
        $agent = [string]$term.labels.hc_agent
        $resumeCmd = if ($agent -eq 'pi') {
            "pi --session $conv"
        } else {
            "agy --conversation=$conv"
        }

        $global:__hcResumeCmd = $resumeCmd
        Write-Host "[上次会话] $resumeCmd  (按 ↑ 直接调出)" -ForegroundColor Cyan

        if (-not (Get-Module PSReadLine)) {
            Import-Module PSReadLine -ErrorAction SilentlyContinue
        }
        if (Get-Command Set-PSReadLineKeyHandler -ErrorAction SilentlyContinue) {
            Set-PSReadLineKeyHandler -Key UpArrow -ScriptBlock {
                param($key, $arg)
                if ($global:__hcResumeCmd -and (Get-History).Count -eq 0) {
                    $line = $null
                    $cursor = 0
                    [Microsoft.PowerShell.PSConsoleReadLine]::GetBufferState([ref]$line, [ref]$cursor)
                    if ([string]::IsNullOrEmpty($line)) {
                        [Microsoft.PowerShell.PSConsoleReadLine]::Insert($global:__hcResumeCmd)
                        return
                    }
                }
                [Microsoft.PowerShell.PSConsoleReadLine]::PreviousHistory($key, $arg)
            }
        }
    } catch {
        # 读取失败不影响 shell 正常启动
    }
}

Initialize-HcResumeHint
