#!/usr/bin/env python3
"""Herdr 通用会话重启恢复工具（支持 agy / pi 及后续其他 Agent）。"""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HC_FALLBACK = Path.home() / "AppData" / "Local" / "Programs" / "herdr-core" / "hc.exe"
AGY_BRAIN_DIR = Path.home() / ".gemini" / "antigravity-cli" / "brain"
PI_SESSIONS_DIR = Path.home() / ".pi" / "agent" / "sessions"
TZ = datetime.timezone(datetime.timedelta(hours=8))

SHELL_NAMES = {
    "powershell.exe",
    "pwsh.exe",
    "cmd.exe",
    "bash.exe",
    "nu.exe",
    "sh",
    "bash",
    "zsh",
    "fish",
    "nu",
}
NOISE_MSGS = {"hi", "ping", "hello", "who are you"}


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def resolve_hc() -> str:
    found = shutil.which("hc")
    if found:
        return found
    if HC_FALLBACK.is_file():
        return str(HC_FALLBACK)
    raise RuntimeError("未找到 hc 可执行文件，请确认 herdr-core 已安装。")


def run_hc_json(hc_bin: str, args: list[str]) -> dict | list:
    res = subprocess.run(
        [hc_bin, *args, "--json"],
        capture_output=True,
        timeout=10,
        check=False,
    )
    out = res.stdout.decode("utf-8-sig", errors="replace").strip()
    if res.returncode != 0:
        err = res.stderr.decode("utf-8-sig", errors="replace").strip() or out
        raise RuntimeError(f"hc {' '.join(args)} 执行失败: {err}")
    return json.loads(out)


def norm_path(p: str) -> str:
    if not p:
        return ""
    return os.path.normcase(os.path.normpath(p.strip()))


def fmt_time(ts: float) -> str:
    if not ts:
        return "-"
    return datetime.datetime.fromtimestamp(ts, tz=TZ).strftime("%m-%d %H:%M")


def shorten(text: str, limit: int = 48) -> str:
    s = re.sub(r"\s+", " ", (text or "")).strip()
    if len(s) > limit:
        return s[: limit - 1] + "…"
    return s


def extract_live_conv_from_argv(argv: list[str] | None) -> tuple[str, str] | None:
    if not argv:
        return None
    exe = Path(argv[0]).name.lower()
    args = argv[1:]
    if "agy" in exe:
        for i, tok in enumerate(args):
            if tok in ("-r", "--resume", "--conversation") and i + 1 < len(args):
                return ("agy", args[i + 1].strip())
            if tok.startswith("--conversation="):
                return ("agy", tok.split("=", 1)[1].strip())
            if tok.startswith("--resume="):
                return ("agy", tok.split("=", 1)[1].strip())
    if exe in ("pi", "pi.cmd", "pi.exe") or any("pi-coding-agent" in a.lower() for a in argv[:2]):
        for i, tok in enumerate(args):
            if tok in ("--session", "--session-id") and i + 1 < len(args):
                val = args[i + 1].strip()
                if val.endswith(".jsonl"):
                    val = Path(val).stem.split("_", 1)[-1]
                return ("pi", val)
            if tok.startswith("--session="):
                val = tok.split("=", 1)[1].strip()
                if val.endswith(".jsonl"):
                    val = Path(val).stem.split("_", 1)[-1]
                return ("pi", val)
    return None


def read_agy_summary(conv_id: str) -> tuple[float, str]:
    log_path = AGY_BRAIN_DIR / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
    if not log_path.is_file():
        return (0.0, "")
    mtime = log_path.stat().st_mtime
    first_msg = ""
    last_msg = ""
    try:
        with log_path.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if '"USER_EXPLICIT"' not in line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if obj.get("type") == "USER_INPUT" and obj.get("source") == "USER_EXPLICIT":
                    raw = obj.get("content") or ""
                    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw, re.S)
                    msg = re.sub(r"\s+", " ", (m.group(1) if m else raw)).strip()
                    if msg:
                        if not first_msg:
                            first_msg = msg
                        last_msg = msg
    except OSError:
        pass
    summary = first_msg
    if last_msg and last_msg != first_msg:
        summary = f"{shorten(first_msg, 28)} | 末: {shorten(last_msg, 20)}"
    return (mtime, summary)


def extract_pi_text(content) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text" and item.get("text"):
                parts.append(str(item["text"]))
        return " ".join(parts).strip()
    return ""


def read_pi_session_info(jsonl_path: Path) -> dict | None:
    try:
        mtime = jsonl_path.stat().st_mtime
    except OSError:
        return None
    sess_id = ""
    cwd = ""
    first_msg = ""
    last_msg = ""
    try:
        with jsonl_path.open("r", encoding="utf-8", errors="ignore") as f:
            for idx, line in enumerate(f):
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if idx == 0 and obj.get("type") == "session":
                    sess_id = str(obj.get("id") or "").strip()
                    cwd = str(obj.get("cwd") or "").strip()
                    continue
                if obj.get("type") == "message":
                    msg_obj = obj.get("message") or {}
                    if msg_obj.get("role") == "user":
                        raw_text = extract_pi_text(msg_obj.get("content"))
                        raw_text = re.sub(r"<system-reminder>.*?</system-reminder>", "", raw_text, flags=re.S)
                        text = re.sub(r"\s+", " ", raw_text).strip()
                        if text and not text.startswith("<conversation_history>"):
                            if not first_msg:
                                first_msg = text
                            last_msg = text
    except OSError:
        return None
    if not sess_id:
        return None
    summary = first_msg
    if last_msg and last_msg != first_msg:
        summary = f"{shorten(first_msg, 28)} | 末: {shorten(last_msg, 20)}"
    return {
        "agent": "pi",
        "conv": sess_id,
        "cwd": cwd,
        "mtime": mtime,
        "summary": summary,
        "path": str(jsonl_path),
    }


def index_pi_sessions(max_age_hours: float | None = None) -> tuple[dict[str, dict], dict[str, list[dict]]]:
    by_id: dict[str, dict] = {}
    by_cwd: dict[str, list[dict]] = {}
    if not PI_SESSIONS_DIR.is_dir():
        return by_id, by_cwd
    now = datetime.datetime.now().timestamp()
    for jsonl in PI_SESSIONS_DIR.rglob("*.jsonl"):
        info = read_pi_session_info(jsonl)
        if not info:
            continue
        by_id[info["conv"]] = info
        if info["conv"].startswith(("herdr-", "trellis-review-")):
            continue
        if max_age_hours is not None and (now - info["mtime"]) > max_age_hours * 3600:
            continue
        key = norm_path(info["cwd"])
        if key:
            by_cwd.setdefault(key, []).append(info)
    for items in by_cwd.values():
        items.sort(key=lambda x: x["mtime"], reverse=True)
    return by_id, by_cwd


def index_agy_sessions_by_repo(target_cwds: set[str], max_age_hours: float | None) -> dict[str, list[dict]]:
    """按目标 cwd 的路径尾部（如 parent/repo）为未打标终端提供 agy 兜底候选。"""
    result: dict[str, list[dict]] = {c: [] for c in target_cwds}
    if not target_cwds or not AGY_BRAIN_DIR.is_dir():
        return result

    now = datetime.datetime.now().timestamp()
    cwd_tokens: dict[str, tuple[str, str]] = {}
    for c in target_cwds:
        p = Path(c)
        repo = p.name.lower()
        pair = f"{p.parent.name.lower()}/{repo}" if p.parent.name else repo
        cwd_tokens[c] = (pair, repo)

    for entry in os.scandir(AGY_BRAIN_DIR):
        if not entry.is_dir():
            continue
        log_path = Path(entry.path) / ".system_generated" / "logs" / "transcript.jsonl"
        if not log_path.is_file():
            continue
        try:
            mtime = log_path.stat().st_mtime
        except OSError:
            continue
        if max_age_hours is not None and (now - mtime) > max_age_hours * 3600:
            continue
        try:
            content = log_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        # 统计 transcript 中出现的绝对路径项目，找出主仓库
        path_hits: dict[str, int] = {}
        for m in re.finditer(r"[/\\]([a-zA-Z0-9._-]+)[/\\]+([a-zA-Z0-9._-]+)[/\\]", content):
            pair = f"{m.group(1).lower()}/{m.group(2).lower()}"
            path_hits[pair] = path_hits.get(pair, 0) + 1
        if not path_hits:
            continue

        matched_cwds = []
        for c, (pair, repo) in cwd_tokens.items():
            # 优先精准匹配 parent/repo
            hits = path_hits.get(pair, 0)
            if hits > 0:
                matched_cwds.append((c, hits))
        if not matched_cwds:
            continue

        # 取命中最高的主 cwd
        best_cwd, best_hits = max(matched_cwds, key=lambda x: x[1])
        if best_hits < 2:
            continue

        _, summary = read_agy_summary(entry.name)
        low_sum = summary.lower().strip()
        if not summary or low_sum in NOISE_MSGS or summary.startswith("<conversation_history>") or summary.startswith("<hc "):
            continue

        result[best_cwd].append({
            "agent": "agy",
            "conv": entry.name,
            "cwd": best_cwd,
            "mtime": mtime,
            "summary": summary,
        })

    for items in result.values():
        items.sort(key=lambda x: x["mtime"], reverse=True)
    return result


def parse_selection(raw: str, max_idx: int) -> list[int]:
    s = raw.strip().lower()
    if not s or s in ("q", "quit", "n", "no"):
        return []
    indices: list[int] = []
    for part in re.split(r"[,\s]+", s):
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            if a.isdigit() and b.isdigit():
                lo, hi = int(a), int(b)
                for idx in range(min(lo, hi), max(lo, hi) + 1):
                    if 1 <= idx <= max_idx and idx not in indices:
                        indices.append(idx)
        elif part.isdigit():
            idx = int(part)
            if 1 <= idx <= max_idx and idx not in indices:
                indices.append(idx)
    return indices


def build_restore_cmd(agent: str, conv: str) -> str:
    if agent == "agy":
        return f"agy -r {conv}"
    if agent == "pi":
        return f"pi --session {conv}"
    return ""


def clear_bind_cache(term_id: str) -> None:
    safe_id = re.sub(r"[^a-zA-Z0-9._-]", "_", term_id)
    cache_path = Path(tempfile.gettempdir()) / f"herdr-session-bind-{safe_id}.json"
    try:
        cache_path.unlink(missing_ok=True)
    except OSError:
        pass


def main() -> int:
    configure_stdio()
    parser = argparse.ArgumentParser(description="Herdr 多 Agent 会话重启一键恢复工具（支持 agy / pi）")
    parser.add_argument("--all", action="store_true", help="同时显示已在运行的 Agent 标签页（仅查看，不发送恢复）")
    parser.add_argument("--dry-run", action="store_true", help="仅列出清单，不询问也不执行变更")
    parser.add_argument("--guess", action="store_true", help="对未绑定空壳标签页启用按目录推测历史会话（默认仅列出[已绑定]）")
    parser.add_argument("--hours", type=float, default=None, help="配合 --guess 时仅扫描最近 N 小时内的历史会话")
    parser.add_argument("--bind-now", action="store_true", help="为当前正在运行中的带参 agy/pi 标签页立即补打 hc label")
    parser.add_argument("--unbind", action="store_true", help="交互清理当前空壳标签页上残留的 hc_agent/hc_conv 绑定")
    args = parser.parse_args()

    try:
        hc_bin = resolve_hc()
        ls_data = run_hc_json(hc_bin, ["ls"])
    except Exception as e:
        print(f"[错误] {e}", file=sys.stderr)
        return 1

    terminals = ls_data.get("terminals", []) if isinstance(ls_data, dict) else []
    details: list[dict] = []
    for item in terminals:
        if item.get("state") != "live":
            continue
        addr = item.get("address")
        if not addr:
            continue
        try:
            det = run_hc_json(hc_bin, ["get", addr])
            if isinstance(det, dict):
                details.append(det)
        except Exception:
            continue

    if args.bind_now:
        bound_count = 0
        for det in details:
            addr = det.get("address", "")
            fg = det.get("foreground") or {}
            extracted = extract_live_conv_from_argv(fg.get("argv"))
            if not extracted:
                continue
            agent, conv = extracted
            labels = det.get("labels") or {}
            if labels.get("hc_agent") == agent and labels.get("hc_conv") == conv:
                continue
            res = subprocess.run(
                [hc_bin, "label", addr, f"hc_agent={agent}", f"hc_conv={conv}"],
                capture_output=True,
                timeout=5,
                check=False,
            )
            where = labels.get("where") or det.get("cwd") or ""
            if res.returncode == 0:
                bound_count += 1
                print(f"[已补标] {addr:<4} ({where}) -> {agent} : {conv}")
            else:
                print(f"[失败]   {addr:<4} ({where}) -> {res.stderr.decode('utf-8-sig', errors='replace').strip()}")
        print(f"完成，共为 {bound_count} 个运行中标签页补打标签。")
        return 0

    # 收集当前已在运行中的会话 ID，避免兜底推测重复分配
    active_convs: set[tuple[str, str]] = set()
    shell_terms: list[dict] = []
    running_terms: list[dict] = []

    for det in details:
        fg = det.get("foreground") or {}
        fg_name = (fg.get("name") or "").lower()
        extracted = extract_live_conv_from_argv(fg.get("argv"))
        if extracted:
            active_convs.add(extracted)
        labels = det.get("labels") or {}
        if fg_name not in SHELL_NAMES and labels.get("hc_agent") and labels.get("hc_conv"):
            active_convs.add((labels["hc_agent"], labels["hc_conv"]))

        if fg_name in SHELL_NAMES:
            shell_terms.append(det)
        else:
            running_terms.append(det)

    enable_guess = args.guess and not args.unbind
    has_bound_pi = any(
        ((det.get("labels") or {}).get("hc_agent") or "").strip() == "pi"
        and ((det.get("labels") or {}).get("hc_conv") or "").strip()
        for det in shell_terms
    )
    pi_by_id, pi_by_cwd = index_pi_sessions(args.hours) if (enable_guess or has_bound_pi) else ({}, {})

    unbound_cwds: set[str] = set()
    if enable_guess:
        for det in shell_terms:
            labels = det.get("labels") or {}
            if not (labels.get("hc_agent") and labels.get("hc_conv")):
                cwd = norm_path((det.get("foreground") or {}).get("cwd") or det.get("cwd") or "")
                if cwd:
                    unbound_cwds.add(cwd)

    agy_by_cwd = index_agy_sessions_by_repo(unbound_cwds, args.hours) if enable_guess else {}

    # 先把所有已绑定的会话也加入已占用集合，避免兜底重复分配
    used_convs = set(active_convs)
    for det in shell_terms:
        labels = det.get("labels") or {}
        if labels.get("hc_agent") and labels.get("hc_conv"):
            used_convs.add((labels["hc_agent"], labels["hc_conv"]))

    plan: list[dict] = []
    skipped_unbound = 0
    for det in shell_terms:
        addr = det.get("address", "")
        labels = det.get("labels") or {}
        where = labels.get("where") or ""
        raw_cwd = (det.get("foreground") or {}).get("cwd") or det.get("cwd") or ""
        cwd_key = norm_path(raw_cwd)

        hc_agent = (labels.get("hc_agent") or "").strip()
        hc_conv = (labels.get("hc_conv") or "").strip()

        if not (hc_agent and hc_conv) and not enable_guess:
            skipped_unbound += 1
            continue

        entry = {
            "addr": addr,
            "where": where or Path(raw_cwd).name,
            "cwd": raw_cwd,
            "mode": "未匹配",
            "agent": "-",
            "conv": "",
            "cmd": "",
            "mtime": 0.0,
            "summary": "",
        }

        if hc_agent and hc_conv:
            entry["mode"] = "已绑定"
            entry["agent"] = hc_agent
            entry["conv"] = hc_conv
            entry["cmd"] = build_restore_cmd(hc_agent, hc_conv)
            if hc_agent == "agy":
                mtime, summary = read_agy_summary(hc_conv)
                entry["mtime"] = mtime
                entry["summary"] = summary
            elif hc_agent == "pi":
                info = pi_by_id.get(hc_conv)
                if info:
                    entry["mtime"] = info["mtime"]
                    entry["summary"] = info["summary"]
        else:
            # 仅在 --guess 下兜底：综合该 cwd 下的 pi + agy 候选，按最新时间挑未占用的
            candidates = []
            for item in pi_by_cwd.get(cwd_key, []):
                if (item["agent"], item["conv"]) not in used_convs:
                    candidates.append(item)
            for item in agy_by_cwd.get(cwd_key, []):
                if (item["agent"], item["conv"]) not in used_convs:
                    candidates.append(item)
            candidates.sort(key=lambda x: x["mtime"], reverse=True)
            if candidates:
                best = candidates[0]
                used_convs.add((best["agent"], best["conv"]))
                entry["mode"] = "目录推测"
                entry["agent"] = best["agent"]
                entry["conv"] = best["conv"]
                entry["cmd"] = build_restore_cmd(best["agent"], best["conv"])
                entry["mtime"] = best["mtime"]
                entry["summary"] = best["summary"]

        plan.append(entry)

    # 已绑定的排前面，其次按最近活跃时间倒序
    plan.sort(key=lambda x: (0 if x["mode"] == "已绑定" else (1 if x["mode"] == "目录推测" else 2), -x["mtime"]))

    if args.all and running_terms:
        print("=== 当前已在运行的 Agent 标签页（不会重复恢复） ===")
        for det in running_terms:
            labels = det.get("labels") or {}
            fg = det.get("foreground") or {}
            where = labels.get("where") or det.get("cwd") or ""
            bound = f"{labels.get('hc_agent')}:{labels.get('hc_conv')[:8]}" if labels.get("hc_conv") else "未打标"
            print(f"  {det.get('address',''):<4} | {where:<36} | fg={fg.get('name',''):<10} | {bound}")
        print()

    if not plan:
        if args.unbind:
            print("当前没有残留绑定的空壳标签页，无需清理。")
        elif skipped_unbound > 0:
            print(f"当前没有[已绑定]的空壳标签页需要恢复（另有 {skipped_unbound} 个未绑定空壳标签页已跳过；如需按目录推测请加 --guess）。")
        else:
            print("当前 Herdr 中没有停留在空 Shell 的标签页，无需恢复。")
        return 0

    header = "=== 可清理残留绑定的 Herdr 空壳标签页 ===" if args.unbind else "=== 可恢复的 Herdr 空壳标签页 ==="
    print(header)
    for idx, item in enumerate(plan, 1):
        tag = f"[{item['mode']}]"
        t_str = fmt_time(item["mtime"])
        print(f" {idx:>2}. {item['addr']:<4} | {tag:<6} | {item['agent']:<3} | {t_str:<11} | {item['where']}")
        if item["cmd"]:
            print(f"     命令: {item['cmd']}")
        if item["summary"]:
            print(f"     摘要: {shorten(item['summary'], 72)}")
        elif not item["cmd"]:
            print(f"     目录: {item['cwd']}（未找到历史 agy/pi 会话）")

    if skipped_unbound > 0 and not args.unbind:
        print(f"\n提示：另有 {skipped_unbound} 个未绑定空壳标签页已跳过（如需按目录推测历史会话，请加 --guess）。")

    if args.dry_run:
        return 0

    if args.unbind:
        print()
        print("请输入要清理残留绑定的编号（如 1,3,5 或 1-4；输入 all 清理全部；直接回车取消）：")
        try:
            choice = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已取消。")
            return 0
        low = choice.lower()
        if low in ("all", "a"):
            selected = list(range(1, len(plan) + 1))
        else:
            selected = parse_selection(choice, len(plan))
        if not selected:
            print("未选择任何标签页，已退出。")
            return 0
        cleared = 0
        for idx in selected:
            item = plan[idx - 1]
            try:
                fresh = run_hc_json(hc_bin, ["get", item["addr"]])
                fg_name = ((fresh.get("foreground") or {}).get("name") or "").lower()
                if fg_name not in SHELL_NAMES:
                    print(f"[跳过] #{idx} {item['addr']} 当前已非空壳（正在运行 {fg_name}）")
                    continue
            except Exception as e:
                print(f"[跳过] #{idx} {item['addr']} 状态复核失败: {e}")
                continue
            res = subprocess.run(
                [hc_bin, "label", item["addr"], "hc_agent=", "hc_conv="],
                capture_output=True,
                timeout=5,
                check=False,
            )
            if res.returncode == 0:
                clear_bind_cache(item["addr"])
                cleared += 1
                print(f"[已清理] {item['addr']} ({item['where']})")
            else:
                err = res.stderr.decode("utf-8-sig", errors="replace").strip()
                print(f"[失败]   {item['addr']} ({item['where']}): {err}")
        print(f"\n残留绑定清理完成：{cleared}/{len(selected)}。")
        return 0

    bound_indices = [i for i, it in enumerate(plan, 1) if it["mode"] == "已绑定" and it["cmd"]]
    guess_indices = [i for i, it in enumerate(plan, 1) if it["mode"] == "目录推测" and it["cmd"]]

    print()
    if guess_indices:
        print("请输入要恢复的编号（如 1,3,5 或 1-4；输入 all / bound 仅恢复[已绑定]；输入 all-guess 含[目录推测]全部恢复；直接回车取消）：")
    else:
        print("请输入要恢复的编号（如 1,3,5 或 1-4；输入 all 恢复全部[已绑定]项；直接回车取消）：")
    try:
        choice = input("> ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\n已取消。")
        return 0

    low = choice.lower()
    if low in ("all", "a", "bound", "b"):
        selected = bound_indices
    elif low in ("all-guess", "ag"):
        selected = [i for i, it in enumerate(plan, 1) if it["cmd"]]
    else:
        selected = parse_selection(choice, len(plan))

    if not selected:
        print("未选择任何标签页，已退出。")
        return 0

    ok = 0
    for idx in selected:
        item = plan[idx - 1]
        if not item["cmd"]:
            print(f"[跳过] #{idx} {item['addr']} 无可用恢复命令")
            continue
        # 发送前二次确认该终端仍为空 Shell，防止误向正在运行的 Agent 发送文本
        try:
            fresh = run_hc_json(hc_bin, ["get", item["addr"]])
            fg_name = ((fresh.get("foreground") or {}).get("name") or "").lower()
            if fg_name not in SHELL_NAMES:
                print(f"[跳过] #{idx} {item['addr']} 当前已非空壳（正在运行 {fg_name}）")
                continue
        except Exception as e:
            print(f"[跳过] #{idx} {item['addr']} 状态复核失败: {e}")
            continue

        res = subprocess.run(
            [hc_bin, "send", item["addr"], item["cmd"]],
            capture_output=True,
            timeout=10,
            check=False,
        )
        if res.returncode == 0:
            ok += 1
            print(f"[已发送] {item['addr']} ({item['where']}) <- {item['cmd']}")
        else:
            err = res.stderr.decode("utf-8-sig", errors="replace").strip()
            print(f"[失败]   {item['addr']} ({item['where']}): {err}")

    print(f"\n恢复指令发送完成：{ok}/{len(selected)}。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
