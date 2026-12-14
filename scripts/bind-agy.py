#!/usr/bin/env python3
"""Antigravity CLI hook: bind current conversation ID to Herdr terminal labels."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HC_FALLBACK = Path.home() / "AppData" / "Local" / "Programs" / "herdr-core" / "hc.exe"
CORE_LOCK = Path.home() / "AppData" / "Local" / "herdr-core" / "default" / "core.lock"


def cache_path_for(term_id: str) -> Path:
    safe_id = re.sub(r"[^a-zA-Z0-9._-]", "_", term_id)
    return Path(tempfile.gettempdir()) / f"herdr-session-bind-{safe_id}.json"


def resolve_hc() -> str | None:
    found = shutil.which("hc")
    if found:
        return found
    if HC_FALLBACK.is_file():
        return str(HC_FALLBACK)
    return None


def get_core_boot_mtime() -> float:
    try:
        return CORE_LOCK.stat().st_mtime
    except OSError:
        return 0.0


def load_cache(cache_path: Path) -> dict:
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_cache(cache_path: Path, data: dict) -> None:
    try:
        tmp = cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cache_path)
    except Exception:
        pass


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw and raw.strip() else {}
    except Exception:
        payload = {}

    term_id = (os.environ.get("HC_TERMINAL_ID") or "").strip()
    if not term_id:
        print("{}")
        return 0

    conv_id = str(payload.get("conversationId") or os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or "").strip()
    root_id = str(payload.get("rootConversationId") or "").strip()
    event = str(payload.get("hookEventName") or "").strip()

    # 跳过内部子代理，避免覆盖主标签页绑定
    if conv_id and root_id and conv_id != root_id:
        print("{}")
        return 0

    target_conv = root_id or conv_id
    if not target_conv:
        print("{}")
        return 0

    boot_mtime = get_core_boot_mtime()
    cache_path = cache_path_for(term_id)
    cached = load_cache(cache_path)

    # PreInvocation 命中同一绑定且 core 未重启时直接跳过，避免每轮调用子进程
    if (
        event != "SessionStart"
        and cached.get("agent") == "agy"
        and cached.get("conv") == target_conv
        and float(cached.get("ts") or 0) >= boot_mtime
    ):
        print("{}")
        return 0

    hc_bin = resolve_hc()
    if not hc_bin:
        print("{}")
        return 0

    try:
        res = subprocess.run(
            [hc_bin, "label", term_id, "hc_agent=agy", f"hc_conv={target_conv}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
            check=False,
        )
        if res.returncode == 0:
            save_cache(
                cache_path,
                {
                    "agent": "agy",
                    "conv": target_conv,
                    "ts": time.time(),
                },
            )
    except Exception:
        pass

    print("{}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
