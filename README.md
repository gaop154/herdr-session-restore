# herdr-session-restore

在 Windows 上使用 [Herdr](https://herdr.dev) 运行 Antigravity CLI（`agy`）和 Pi（`pi`）时，系统重启或异常断电后，Herdr 会自动恢复标签页与工作目录，但不会自动重新拉起或提示中断前的 Agent 会话 ID。

本工具通过「**实时打标 + 正常退出清标 + 重启后终端提示 / 一键调出 / 批量恢复**」补齐重启后的会话上下文恢复体验，并采用**全实体安装**方式，安装完成后即使删除本仓库目录也完全不受影响。

## 核心能力

- **实时会话绑定**：
  - `agy`：通过标准 Antigravity 插件钩子（`SessionStart` / `PreInvocation`）将 `hc_agent=agy` 与 `hc_conv=<conversationId>` 实时写入 Herdr 标签（`terminals.json`），不怕突然断电。
  - `pi`：通过 Pi 扩展（`session_start` / `agent_start`）自动写入 `hc_agent=pi` 与 `hc_conv=<sessionId>`。
- **正常退出自动清标**：在 Herdr 窗格内包装 `agy` / `pi`，正常手动退出时自动清理标签；系统重启/异常中断不走 `finally`，天然保留中断前的会话绑定。
- **重启后无感提示 + 按 `↑` 直接调出**：
  - 重启打开 Herdr 标签页时，若该标签页上次有未退出的 Agent 会话，自动在顶部打印恢复命令（例如 `[上次会话] agy --conversation=<id>  (按 ↑ 直接调出)`）。
  - 刚打开标签页、空行按 `↑` 即可直接将恢复命令填入命令行，回车手动恢复；不写入全局 `ConsoleHost_history.txt`，避免多标签并发启动时历史串台。
- **批量查看与交互恢复（`hc-restore`）**：保留命令行工具，支持按需查看所有标签状态、批量恢复、按目录猜测历史会话以及给旧会话补打标签。

## 环境要求

- Windows 10 / 11 + Windows PowerShell 5.1（或 PowerShell 7+）
- Python 3（在 `PATH` 中可通过 `python` 调用，仅使用标准库，零第三方依赖）
- Herdr Core（`hc`）
- Antigravity CLI（`agy`）和/或 Pi（`pi`）

## 一键安装

```powershell
git clone https://github.com/<your-username>/herdr-session-restore.git
cd herdr-session-restore
.\install.ps1
```

安装完成后，**重新打开终端**或执行 `. $PROFILE` 生效。

> 安装脚本是幂等的，拉取新版后再次执行 `.\install.ps1` 即可原地更新；安装后可安全删除克隆的源码目录。

### 可选参数

```powershell
.\install.ps1 -SkipAgy          # 跳过 Antigravity 插件安装
.\install.ps1 -SkipPi           # 跳过 Pi 扩展安装
.\install.ps1 -SkipProfile      # 跳过 PowerShell Profile 注入
.\install.ps1 -SkipHerdrConfig  # 跳过 herdr-core config.toml 检查
```

## 安装落地位置（全部实体文件，与源仓库解耦）

| 组件 | 安装目标路径 |
| --- | --- |
| Antigravity 插件 | `%USERPROFILE%\.gemini\config\plugins\herdr-session-restore\` |
| Pi 扩展 | `%USERPROFILE%\.pi\agent\extensions\herdr-session-bind.ts` |
| CLI / Shell 模块 / 卸载脚本 | `%LOCALAPPDATA%\herdr-session-restore\` |
| PowerShell Profile | `$PROFILE`（仅写入带起止标记的 3 行加载块） |
| Herdr Core 配置 | `%APPDATA%\herdr-core\config.toml`（缺失时补 `restore_screen = true`） |

## 日常使用

### 1. 重启后单个标签手动恢复（最常用）
重启电脑打开 Herdr 后，切到之前跑过 `agy` 或 `pi` 的标签页：
1. 顶部会直接显示：`[上次会话] agy --conversation=<id>  (按 ↑ 直接调出)`
2. 直接按 **`↑`** 调出命令，按 **回车** 即可继续原对话；如果不想恢复，直接输入其他命令即可，之后 `↑` 自动恢复正常历史翻页。

### 2. 批量查看 / 恢复 / 补打标
```powershell
hc-restore                # 交互式列出并选择恢复已绑定空壳标签页
hc-restore --dry-run --all # 只读查看全部运行中与可恢复标签页
hc-restore --guess        # 对未绑定标签页按目录推测最近历史会话
hc-restore --bind-now     # 为当前运行中且带会话参数的 agy/pi 标签补打标签
hc-restore --unbind       # 交互清理空壳标签页上的残留绑定
```

### 3. 配合 Herdr 屏幕历史恢复（可选）
关机/重启前执行一次 `hc server stop`，可让 `herdr-core` 将活跃终端的屏幕快照落盘，配合 `restore_screen = true` 在开机后向上滚动查看重启前的终端输出。

## 卸载

无论源码目录是否还在，均可直接运行：

```powershell
& "$env:LOCALAPPDATA\herdr-session-restore\uninstall.ps1"
```
