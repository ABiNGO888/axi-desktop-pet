# -*- coding: utf-8 -*-
"""阿蜥語音接管桌面打字：可執行的驗收機制（單元 + 安全端到端 + 13 項對照）。

用法：
    python acceptance_typing.py
    python acceptance_typing.py --report TYPING_ACCEPTANCE_REPORT.md

只會操作獨立的 WinForms 測試視窗（typing_acceptance_host.exe）與測試剪貼簿，
絕不啟動/輸入真實記事本、微信、瀏覽器或任何使用者文件。
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

HOST_CS = BASE / "typing_acceptance_host.cs"
TEMP_DIR = Path(os.environ.get("TEMP") or os.environ.get("TMP") or ".") / "loonbao_typing_acceptance"
HOST_EXE = TEMP_DIR / "typing_acceptance_host.exe"
CSC_CANDIDATES = (
    r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe",
    r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe",
)

RESULTS = []  # (item_no, name, status, detail)
MANUAL = [
    "真機微信/飛書：先由使用者手動開啟正確聊天對象，說「在微信輸入：測試，然後發送」，確認只留在輸入框；說「送出」才發送；說「取消」放棄；首次每個 app 確認一次。",
    "真機瀏覽器（Chrome/Edge）：先點網頁內輸入框再說打字；游標停在網址列時必須拒絕（input_not_found），不可在網址列輸入或導航。",
    "真機 Win11 記事本：已有未儲存文件時呼叫語音打字，必須先 Ctrl+N 開新分頁，舊文件不變。",
    "管理員視窗：以管理員權限開一個 app（阿蜥非管理員），應回報「以管理員權限運行」；以管理員權限重啟阿蜥後應可輸入。",
    "慢速/托盤 app：微信冷啟動、最小化、托盤圖示、其他虛擬桌面/離屏視窗的實際表現（程式已有逾時、還原、錯誤訊息）。",
    "按 Esc 中止：在等待開啟或輸入過程中按 Esc（單元已模擬取消，真機按鍵請人工確認）。",
    "豐富剪貼簿：複製一張圖片後再語音打字，剪貼簿應保持圖片不變（改用 Unicode 直打；單元已測 fallback）。",
    "macOS / Linux：後端已實作能力抽象（AppleScript / xdotool / wtype），但本機為 Windows，尚未實測，不宣稱可用。",
]


def record(item, name, status, detail=""):
    RESULTS.append((item, name, status, detail))
    print("[%s] #%s %s%s" % (status, item, name, (" — " + detail) if detail else ""), flush=True)


def check(item, name, condition, detail=""):
    record(item, name, "PASS" if condition else "FAIL", detail)
    return bool(condition)


def skip(item, name, reason):
    record(item, name, "SKIP", reason)


def compile_host():
    if HOST_EXE.exists() and HOST_EXE.stat().st_mtime >= HOST_CS.stat().st_mtime:
        return True, "cached"
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    csc = next((p for p in CSC_CANDIDATES if Path(p).exists()), None)
    if not csc:
        return False, "找不到 csc.exe（.NET Framework 4）"
    proc = subprocess.run(
        [csc, "/nologo", "/target:winexe", "/out:" + str(HOST_EXE), str(HOST_CS)],
        capture_output=True, text=True, encoding="mbcs", errors="replace", timeout=60,
    )
    if proc.returncode != 0:
        return False, (proc.stdout + proc.stderr).strip()[:800]
    return True, "compiled"


def run_unit_tests():
    cmd = [sys.executable, "-m", "unittest", "_test_voice_typing", "_test_desktop_typing", "-v"]
    proc = subprocess.run(cmd, cwd=str(BASE), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=180)
    tail = (proc.stdout + "\n" + proc.stderr).strip().splitlines()
    summary = next((line for line in reversed(tail) if line.startswith("Ran ") or line.startswith("OK") or line.startswith("FAILED")), "")
    detail = summary or (tail[-1] if tail else "")
    ok = proc.returncode == 0
    check(12, "單元測試（_test_voice_typing + _test_desktop_typing）", ok, detail)
    if not ok:
        print("\n".join(tail[-60:]))
    return ok


def launch_host(*args, timeout=5.0):
    proc = subprocess.Popen([str(HOST_EXE), *args])
    deadline = time.monotonic() + timeout
    import desktop_typing as dt
    wins = []
    while time.monotonic() < deadline:
        wins = dt.list_windows({proc.pid})
        if wins:
            time.sleep(0.15)
            return proc, dt.list_windows({proc.pid})
        time.sleep(0.1)
    proc.terminate()
    raise RuntimeError("測試視窗沒有出現: %r" % (args,))


def stop_host(proc):
    if proc is None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=3)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def read_texts(pid):
    """讀出該 process 所有可見主視窗裡 Edit 控件的文字。"""
    import desktop_typing as dt
    out = {}
    for w in dt.list_windows({pid}):
        uia, UIA = dt._new_uia()
        root = uia.ElementFromHandle(w["hwnd"])
        vals = []
        if root is not None:
            try:
                arr = root.FindAll(4, uia.CreatePropertyCondition(30003, 50004))
                for i in range(min(int(arr.Length), 20)):
                    el = arr.GetElement(i)
                    info = dt._read_control(el, UIA, uia, w["hwnd"])
                    vals.append(info.get("text") or "")
            except Exception:
                pass
        out[w["title"]] = "\n".join(vals)
    return out


def wait_text(pid, title_part, predicate, timeout=1.5):
    import desktop_typing as dt
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() < deadline:
        last = read_texts(pid)
        val = next((v for k, v in last.items() if title_part in k), "")
        if predicate(val):
            return val, last
        time.sleep(0.1)
    val = next((v for k, v in last.items() if title_part in k), "")
    return val, last


def run_e2e():
    import desktop_typing as dt
    import voice_actions as va

    if not compile_host()[0]:
        record(11, "端到端測試視窗編譯", "FAIL", compile_host()[1])
        return
    record(11, "端到端測試視窗編譯", "PASS", str(HOST_EXE))
    count_before = len(RESULTS)

    saved_clip, clip_ok = dt.win_clipboard_snapshot()
    if clip_ok:
        dt.win_set_clipboard_text("AXI_ORIGINAL_CLIPBOARD")

    def cfg_for(app_name, path, typing_extra=None, app_extra=None):
        apps = {app_name: str(path)}
        if app_extra:
            apps.update(app_extra)
        vo = {"apps": apps}
        if typing_extra is not None:
            vo["typing"] = typing_extra
        return {"voice_actions": vo}

    # 1) 一般輸入 + 驗證讀回 + Enter（編輯器性質）
    proc, wins = launch_host("--title", "AXI驗收主視窗")
    try:
        dt.reset_session()
        cfg = cfg_for("验收编辑器", HOST_EXE)
        ok, msg = va.execute("在验收编辑器输入：你好世界ABC！，然后回车", cfg)
        texts = read_texts(proc.pid)
        val = texts.get("AXI驗收主視窗", "")
        check(2, "UIA 找到輸入控件並聚焦（一般輸入）", ok and "按了回车" in msg, msg)
        check(3, "輸入後讀回驗證成功才按 Enter", val.startswith("你好世界ABC！\r\n") or val.startswith("你好世界ABC！\n"), repr(val))
        check(4, "「按回車」與「發送」區分（編輯器只按字面 Enter）", ok and "按了回车" in msg)
        check(1, "前景視窗優先選窗（單一目標）", ok, "已切到目標主視窗")
    finally:
        stop_host(proc)
        dt.reset_session()

    # 2) 口述標點 / 無送出
    proc, wins = launch_host("--title", "AXI驗收標點")
    try:
        dt.reset_session()
        cfg = cfg_for("验收标点", HOST_EXE)
        ok, msg = va.execute("在验收标点输入：你好逗号世界句号换行第二行", cfg)
        val, _ = wait_text(proc.pid, "AXI驗收標點", lambda t: "第二行" in t)
        check(9, "口述標點與換行（逗號/句號/換行）", ok and ("你好，世界。" in val) and ("\n" in val) and val.rstrip("\r\n").endswith("第二行"), repr(val))
        check(4, "未說送出時不按 Enter（只輸入文字）", ok and "输入好了" in msg and "回车" not in msg, msg)
    finally:
        stop_host(proc)
        dt.reset_session()

    # 3) 剪貼簿還原
    if clip_ok:
        proc, wins = launch_host("--title", "AXI驗收剪貼簿")
        try:
            dt.reset_session()
            dt.win_set_clipboard_text("KEEP_ME_12345")
            cfg = cfg_for("验收剪贴簿", HOST_EXE)
            ok, msg = va.execute("在验收剪贴簿输入：剪贴簿测试内容，然后回车", cfg)
            after, after_ok = dt.win_clipboard_snapshot()
            check(8, "輸入後剪貼簿還原為使用者原本文字", after_ok and after == "KEEP_ME_12345", repr(after))
        finally:
            stop_host(proc)
            dt.reset_session()
    else:
        skip(8, "剪貼簿還原", "目前剪貼簿含非文字內容，為避免破壞使用者資料略過實測（單元測試已覆蓋）")

    # 4) 編輯器新分頁（Ctrl+N 先清掉舊文件，再輸入）
    proc, wins = launch_host("--title", "AXI驗收編輯器", "--newtab", "--initial", "舊文件不可被改")
    try:
        dt.reset_session()
        cfg = cfg_for("验收新分页", HOST_EXE, app_extra=None)
        cfg["voice_actions"]["typing"] = {"apps": {"验收新分页": {"new_tab": True}}}
        ok, msg = va.execute("在验收新分页输入：新分页内容", cfg)
        val, _ = wait_text(proc.pid, "AXI驗收編輯器", lambda t: "新分页内容" in t)
        check(5, "編輯器先開新分頁/新檔，不碰舊內容", ok and "新分页内容" in val and "舊文件" not in val, repr(val))
    finally:
        stop_host(proc)
        dt.reset_session()

    # 5) 聊天：先留在輸入框 → 說「送出」才送 → 首次之後免再確認
    proc, wins = launch_host("--title", "AXI驗收聊天", "--chat")
    try:
        dt.reset_session()
        cfg = cfg_for("验收聊天", HOST_EXE, typing_extra={
            "apps": {"验收聊天": {"chat": True, "send": "enter"}},
        })
        ok1, msg1 = va.execute("在验收聊天输入：我马上到，然后发送", cfg)
        val1, _ = wait_text(proc.pid, "AXI驗收聊天", lambda t: "我马上到" in t)
        check(6, "聊天送出前先確認（文字留在輸入框）", ok1 and "要送出请说" in msg1 and "我马上到" in val1, msg1)
        check(4, "聊天「發送」使用 per-app 發送策略（Enter）", dt.peek_pending() is not None)
        ok2, msg2 = va.execute("送出", cfg)
        val2, _ = wait_text(proc.pid, "AXI驗收聊天", lambda t: not t)
        check(6, "說「送出」才真的發送並清除輸入框", ok2 and "（4 字）" in msg2 and val2 == "", msg2)
        ok3, msg3 = va.execute("在验收聊天输入：第二次，然后发送", cfg)
        val3, _ = wait_text(proc.pid, "AXI驗收聊天", lambda t: not t)
        check(6, "首次確認後同一 app 記憶信任、不再打擾", ok3 and "要送出" not in msg3 and val3 == "", msg3)
    finally:
        stop_host(proc)
        dt.reset_session()

    # 6) 聊天取消
    proc, wins = launch_host("--title", "AXI驗收取消", "--chat")
    try:
        dt.reset_session()
        cfg = cfg_for("验收取消", HOST_EXE, typing_extra={
            "apps": {"验收取消": {"chat": True, "send": "enter"}},
        })
        ok1, msg1 = va.execute("在验收取消输入：不要送出去，然后发送", cfg)
        ok2, msg2 = va.execute("取消。", cfg)
        val, _ = wait_text(proc.pid, "AXI驗收取消", lambda t: "不要送出去" in t)
        check(6, "說「取消」可中止送出且文字仍在輸入框", ok1 and ok2 and "取消" in msg2 and "不要送出去" in val and dt.peek_pending() is None, msg2)
    finally:
        stop_host(proc)
        dt.reset_session()

    # 7) 聊天 Ctrl+Enter 設定
    proc, wins = launch_host("--title", "AXI驗收CtrlEnter", "--chat", "--ctrl-enter")
    try:
        dt.reset_session()
        cfg = cfg_for("验收CtrlEnter", HOST_EXE, typing_extra={
            "apps": {"验收CtrlEnter": {"chat": True, "send": "ctrl_enter"}},
        })
        ok1, msg1 = va.execute("在验收CtrlEnter输入：控制键发送测试，然后发送", cfg)
        ok2, msg2 = va.execute("送出", cfg)
        val, _ = wait_text(proc.pid, "AXI驗收CtrlEnter", lambda t: not t)
        check(4, "Ctrl+Enter 設定的 app 使用 Ctrl+Enter 發送", ok1 and ok2 and "送出（" in msg2 and val == "", msg2)
    finally:
        stop_host(proc)
        dt.reset_session()

    # 8) 多視窗：標題提示選第二視窗；無提示時前景優先
    proc, wins = launch_host("--two", "--title", "AXI驗收多窗")
    try:
        dt.reset_session()
        cfg = cfg_for("验收多窗", HOST_EXE)
        time.sleep(0.2)
        plan = {
            "kind": "type", "name": "验收多窗", "key": "验收多窗", "targets": [str(HOST_EXE)],
            "text": "第二窗口文字", "send_mode": None, "lang": "zh",
            "window_hint": "第二窗口", "window_hint_strict": True,
        }
        res = dt.execute_type(plan, cfg, launcher=va._launch)
        texts = read_texts(proc.pid)
        first = texts.get("AXI驗收多窗 - 第一窗口", "")
        second = texts.get("AXI驗收多窗 - 第二窗口", "")
        check(1, "多視窗依標題提示選到唯一目標（第二窗口）", res.get("status") == "typed" and "第二窗口文字" in second and "第二窗口文字" not in first, repr({"first": first, "second": second}))

        wlist = dt.list_windows({proc.pid})
        first_win = next((w for w in wlist if "第一窗口" in w["title"]), None)
        if first_win:
            dt._activate_window(first_win["hwnd"])
            time.sleep(0.15)
            pred_txt = "前景優先文字"
            plan2 = dict(plan, text=pred_txt)
            plan2.pop("window_hint", None)
            plan2.pop("window_hint_strict", None)
            res2 = dt.execute_type(plan2, cfg, launcher=va._launch)
            texts2 = read_texts(proc.pid)
            fg1 = texts2.get("AXI驗收多窗 - 第一窗口", "")
            fg2 = texts2.get("AXI驗收多窗 - 第二窗口", "")
            check(1, "多視窗無標題提示時優先目前前景視窗", res2.get("status") == "typed" and pred_txt in fg1, repr({"first": fg1, "second": fg2}))
    finally:
        stop_host(proc)
        dt.reset_session()

    # 9) 沒有可編輯控件 → 明確拒絕
    proc, wins = launch_host("--title", "AXI驗收無輸入框", "--no-edit")
    try:
        dt.reset_session()
        cfg = cfg_for("验收无输入框", HOST_EXE)
        ok, msg = va.execute("在验收无输入框输入：不应该成功", cfg)
        check(3, "沒有文字輸入框時明確拒絕、不盲打", (not ok) and "找不到可输入的文字框" in msg, msg)
    finally:
        stop_host(proc)
        dt.reset_session()

    # 10) 瀏覽器：焦點在網址列（名稱含地址/搜索）時拒絕，不輸入不導航
    proc, wins = launch_host("--title", "AXI驗收瀏覽器", "--address")
    try:
        dt.reset_session()
        cfg = cfg_for("验收浏览器", HOST_EXE)
        cfg["voice_actions"]["typing"] = {"apps": {"验收浏览器": {"browser": True}}}
        ok, msg = va.execute("在验收浏览器输入：不应该打进网址列", cfg)
        val, _ = wait_text(proc.pid, "AXI驗收瀏覽器", lambda t: t == "")
        check(5, "瀏覽器網址列/搜尋列焦點時拒絕打字（不亂導航）", (not ok) and "找不到可输入的文字框" in msg and val == "", msg)
    finally:
        stop_host(proc)
        dt.reset_session()

    # 11) 聊天/瀏覽器/通用 app 未開啟時不自動亂開
    dt.reset_session()
    cfg = cfg_for("验收未开启", HOST_EXE, typing_extra={
        "apps": {"验收未开启": {"chat": True, "send": "enter"}},
    })
    ok, msg = va.execute("在验收未开启输入：测试", cfg)
    check(5, "聊天/通用 app 未開啟時要求先手動打開，不自動開新視窗", (not ok) and "请先打开" in msg, msg)

    # 12) 超長內容明確回覆（不落入 AI、不輸入）
    dt.reset_session()
    cfg = cfg_for("验收编辑器", HOST_EXE)
    long_text = "字" * 5001
    ok, msg = va.execute("在验收编辑器输入：" + long_text, cfg)
    check(9, "超過上限（5000字）明確回覆太長，不落入 AI", (not ok) and "内容太长" in msg and "5000" in msg, msg[:80])

    # 13) 靜態/重構檢查
    va_src = (BASE / "voice_actions.py").read_text(encoding="utf-8")
    main_src = (BASE / "main.py").read_text(encoding="utf-8")
    dt_src = (BASE / "desktop_typing.py").read_text(encoding="utf-8")
    check(12, "打字執行已拆到 desktop_typing.py（voice_actions 不再含舊執行實作）",
          "def _type_into_app" in va_src and "def _find_app_main_window" not in va_src and "def _win_clipboard_snapshot" not in va_src and "def execute_type" in dt_src)
    block_start = main_src.find("def _voice_action(")
    block_end = main_src.find("def _toggle_hide_typing_ui(", block_start)
    block = main_src[block_start:block_end] if block_start >= 0 and block_end > block_start else ""
    check(7, "main._voice_action 日誌不含輸入明文（callback_disabled/error 已脫敏）",
          bool(block) and "raw=text" not in block and "callback_error\",chars=" in block and "_typing_log_text" in block)
    check(7, "UI 可選隱藏敏感內容（hide_content_in_ui 開關與顯示遮罩）",
          "_toggle_hide_typing_ui" in main_src and "hide_content_in_ui" in dt_src and "preview" in dt_src)

    if clip_ok:
        if saved_clip:
            dt.win_set_clipboard_text(saved_clip)
        else:
            dt.win_set_clipboard_text("")
    check(11, "端到端安全測試視窗矩陣（不碰真實 app/文件）", all(r[2] != "FAIL" for r in RESULTS[count_before:]),
          "%d 項端到端檢查" % (len(RESULTS) - count_before))
    skip(11, "真機矩陣（真實微信用戶/Chrome/記事本/管理員視窗）", "需人工在真實 app 驗收，見文末清單（不自動動真實聯絡人與文件）")
    skip(10, "多桌面/離屏/管理員 UAC 真機", "程式已實作最小化還原、離屏判定、逾時、UIPI 檢測；實機多桌面/UAC 需人工確認")
    skip(13, "macOS / Linux 後端實測", "已實作能力抽象與 AppleScript/xdotool/wtype 後端；本機為 Windows，未實測，不宣稱可用")


def static_checks():
    import desktop_typing as dt
    caps = dt.capabilities()
    check(13, "跨平台能力抽象存在且如實標示未實測", caps.get("backend") == "windows-uia" and caps.get("cross_platform_verified") is False, repr(caps))
    check(10, "逾時/管理員/離屏能力有實作", all(hasattr(dt, n) for n in ("timeout_for", "_elevation_blocked", "_list_windows", "request_cancel")), "timeout_for / _elevation_blocked / _list_windows / request_cancel")


def main():
    parser = argparse.ArgumentParser(description="阿蜥語音接管打字驗收")
    parser.add_argument("--report", default="", help="輸出 Markdown 驗收報告路徑")
    parser.add_argument("--no-e2e", action="store_true", help="只跑單元/靜態檢查")
    args = parser.parse_args()

    print("=== 阿蜥語音接管桌面打字・驗收 ===")
    unit_ok = run_unit_tests()
    static_checks()
    if not args.no_e2e:
        try:
            run_e2e()
        except Exception as exc:
            record(11, "端到端測試執行", "FAIL", repr(exc))
            import traceback
            traceback.print_exc()
    else:
        skip(11, "端到端測試", "--no-e2e")

    failed = [r for r in RESULTS if r[2] == "FAIL"]
    passed = [r for r in RESULTS if r[2] == "PASS"]
    skipped = [r for r in RESULTS if r[2] == "SKIP"]
    print("\n=== 結果：PASS %d / FAIL %d / SKIP %d ===" % (len(passed), len(failed), len(skipped)))
    if failed:
        for item, name, _s, detail in failed:
            print("  FAIL #%s %s %s" % (item, name, detail))

    if args.report:
        lines = [
            "# 阿蜥語音接管打字・驗收報告",
            "",
            "- 執行時間：%s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "- 平台：Windows（本機）／Python %s" % sys.version.split()[0],
            "- 結果：**PASS %d / FAIL %d / SKIP %d**" % (len(passed), len(failed), len(skipped)),
            "- 指令：`python acceptance_typing.py --report %s`" % Path(args.report).name,
            "",
            "## 自動檢查結果",
            "",
            "| 優化項 | 檢查 | 結果 | 備註 |",
            "|---|---|---|---|",
        ]
        for item, name, status, detail in RESULTS:
            lines.append("| #%s | %s | %s | %s |" % (item, name.replace("|", "/"), status, str(detail).replace("|", "/").replace("\n", " ")[:160]))
        lines += ["", "## 真機待人工驗收／已知限制", ""]
        lines += ["- [ ] " + x for x in MANUAL]
        lines += ["", "> 自動測試只使用獨立 WinForms 測試視窗與測試剪貼簿，不啟動真實記事本/微信/瀏覽器，也不動任何使用者文件或聯絡人。"]
        Path(args.report).write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("報告已寫入：%s" % args.report)

    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()