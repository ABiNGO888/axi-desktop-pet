# -*- coding: utf-8 -*-
"""阿蜥 v11 GitHub 自動更新驗收：本地離線模擬 + 可選真實 GitHub Release 預載。

用法：
  python acceptance_auto_update.py --report report.md
  python acceptance_auto_update.py --report report.md --real-download
"""
import argparse
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import auto_update as au

BASE = Path(__file__).resolve().parent
RESULTS = []


def check(name, fn):
    try:
        detail = fn()
        RESULTS.append(("PASS", name, str(detail or "")))
        print("[PASS] %s%s" % (name, (" — " + str(detail)) if detail else ""))
    except Exception as exc:
        RESULTS.append(("FAIL", name, str(exc)[:300]))
        print("[FAIL] %s — %s" % (name, str(exc)[:200]))


def skip(name, reason):
    RESULTS.append(("SKIP", name, reason))
    print("[SKIP] %s — %s" % (name, reason))


def make_zip(path, files, prefix="axi_v2617/"):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, data in files.items():
            zf.writestr(prefix + rel, data)
    return path


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


class Server:
    def __init__(self, directory): self.directory = str(directory)
    def __enter__(self):
        self.httpd = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), lambda *a, **kw: _Quiet(*a, directory=self.directory, **kw))
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True); self.t.start()
        return "http://127.0.0.1:%d" % self.httpd.server_address[1]
    def __exit__(self, *a):
        self.httpd.shutdown(); self.httpd.server_close(); self.t.join(timeout=3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", default="")
    ap.add_argument("--real-download", action="store_true")
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="axi_update_accept_"))
    try:
        base = tmp / "install"
        base.mkdir()
        (base / "version.json").write_text(json.dumps({"version": "2.6.17", "release_tag": "v-old"}), encoding="utf-8")

        # 1 設定
        def t_settings():
            cfg = {}
            changed = au.ensure_settings(cfg)
            u = cfg["updates"]
            assert changed and u["enabled"] is True and u["ask_before_update"] is True
            c2 = {"updates": {"enabled": False, "ask_before_update": False, "check_interval_hours": 999}}
            au.ensure_settings(c2)
            assert c2["updates"]["ask_before_update"] is True
            assert c2["updates"]["enabled"] is False
            assert c2["updates"]["check_interval_hours"] == 168.0
            return "預設開啟自動跟隨；ask_before_update 無法關閉；間隔上限 168 小時"
        check("設定預設與更新前詢問強制開啟", t_settings)

        # 2 Release 解析
        def t_parse():
            rel = au.parse_release({"tag_name": "v-accept", "name": "驗收版", "assets": [
                {"name": "readme.txt", "browser_download_url": "http://e/r.txt", "size": 1},
                {"name": "AXI_accept.zip", "browser_download_url": "http://e/a.zip", "size": 9}]})
            assert rel["tag"] == "v-accept" and rel["asset_name"] == "AXI_accept.zip"
            return "tag=v-accept asset=AXI_accept.zip"
        check("GitHub Release JSON 解析與 ZIP 資產選擇", t_parse)

        # 3 版本比對
        def t_compare():
            remote = {"tag": "v-old", "name": "old", "asset_name": "a.zip", "asset_url": "http://e/a.zip"}
            assert au.check_for_update(base, {"repo": "a/b"}, fetch=lambda repo: remote)["available"] is False
            remote2 = dict(remote, tag="v-new")
            assert au.check_for_update(base, {"repo": "a/b"}, fetch=lambda repo: remote2)["available"] is True
            return "同 tag 不更新；不同 tag 視為可更新"
        check("version.json 與 GitHub 最新 tag 比對", t_compare)

        # 4 本地 HTTP 背景下載 + 預載 + 快取
        web = tmp / "web"; web.mkdir()
        zip_files = {
            "main.py": "print('v-accept')\n",
            "auto_update.py": (BASE / "auto_update.py").read_text(encoding="utf-8"),
            "version.json": json.dumps({"version": "2.6.17", "release_tag": "v-accept"}),
            "assets/ips/loonbao/expr/happy.png": b"NEWHAPPY" * 100,
            "config.json": '{"fake": true}',
            "models/evil.bin": b"EVIL",
            "task_notifications/evil.json": "{}",
            "axi_persona.txt": "EVIL PERSONA",
            "README.md": "NEW README",
            "same.txt": "same",
        }
        zpath = make_zip(web / "AXI_V2.6.17_accept.zip", zip_files)
        raw = zpath.read_bytes()
        release = {
            "tag": "v-accept", "name": "阿蜥 v11 驗收版", "body": "新增自動跟隨更新；表情導演口型更新。",
            "html_url": "https://github.com/ABiNGO888/axi-desktop-pet/releases/tag/v-accept",
            "asset_name": "AXI_V2.6.17_accept.zip", "asset_url": "",
            "asset_size": len(raw), "asset_digest": "sha256:" + hashlib.sha256(raw).hexdigest(),
        }

        def t_download():
            with Server(web) as url:
                release["asset_url"] = url + "/AXI_V2.6.17_accept.zip"
                progress = []
                staged = au.download_and_stage(base, release, {"mirror_fallback": False}, progress=progress.append)
                stage_dir = Path(staged["staged_dir"])
                assert (stage_dir / "main.py").is_file()
                assert (stage_dir / "assets/ips/loonbao/expr/happy.png").is_file()
                assert (stage_dir / ".ready.json").is_file()
                assert [p["phase"] for p in progress].count("download") >= 1
                assert any(p["phase"] == "extract" for p in progress)
                prog2 = []
                staged2 = au.download_and_stage(base, release, {}, progress=prog2.append)
                assert staged2["cached"] is True and prog2 == []
                assert au.get_staged(base)["tag"] == "v-accept"
                return "下載 %d bytes、預載 %d 檔、第二次快取重用" % (len(raw), staged["file_count"])
        check("背景下載 ZIP、解壓預載、進度回報與快取重用", t_download)

        # 5 安全：digest 錯誤拒絕 + 路徑穿越忽略
        def t_safety():
            badrel = dict(release, tag="v-bad-digest", asset_digest="sha256:" + "0" * 64)
            with Server(web) as url:
                badrel["asset_url"] = url + "/AXI_V2.6.17_accept.zip"
                try:
                    au.download_and_stage(tmp / "safety", badrel, {"mirror_fallback": False})
                    raise AssertionError("錯誤 digest 竟被接受")
                except au.UpdateError:
                    pass
            evil = web / "evil.zip"
            with zipfile.ZipFile(evil, "w") as zf:
                zf.writestr("axi_v2617/main.py", "ok")
                zf.writestr("axi_v2617/../escaped.txt", "bad")
            er = evil.read_bytes()
            rel = {"tag": "v-evil", "name": "evil", "asset_name": "evil.zip", "asset_url": "",
                   "asset_size": len(er), "asset_digest": "sha256:" + hashlib.sha256(er).hexdigest()}
            sb = tmp / "safety2"; sb.mkdir()
            with Server(web) as url:
                rel["asset_url"] = url + "/evil.zip"
                staged = au.download_and_stage(sb, rel, {"mirror_fallback": False})
                assert not (Path(staged["staged_dir"]) / "escaped.txt").exists()
                assert not (sb / "escaped.txt").exists()
            return "錯誤 SHA256 拒收；../ 路徑穿越檔不落地"
        check("更新包安全：SHA256 校驗與 ZIP 路徑穿越防護", t_safety)

        # 6 準備正式套用測試的本機檔案
        (base / "config.json").write_text('{"scale": 9, "user": "keep"}', encoding="utf-8")
        (base / "axi_persona.txt").write_text("我的個性設定", encoding="utf-8")
        (base / "models").mkdir(exist_ok=True); (base / "models/model.bin").write_bytes(b"REAL MODEL")
        (base / "task_notifications").mkdir(exist_ok=True)
        (base / "task_notifications/keep.json").write_text('{"keep":1}', encoding="utf-8")
        (base / ".git").mkdir(exist_ok=True); (base / ".git/HEAD").write_text("ref", encoding="utf-8")
        (base / ".venv").mkdir(exist_ok=True); (base / ".venv/marker").write_text("venv", encoding="utf-8")
        (base / "main.py").write_text("OLD MAIN", encoding="utf-8")
        (base / "same.txt").write_text("same", encoding="utf-8")
        (base / "music_detect.log").write_text("user log", encoding="utf-8")
        (base / "version.json").write_text(json.dumps({"version": "2.6.17", "release_tag": "v-old"}), encoding="utf-8")
        stage_dir = au.get_staged(base)["staged_dir"]

        def t_protect():
            for rel in ("config.json", "axi_persona.txt", "models/model.bin", ".venv/marker",
                        ".git/HEAD", "task_notifications/keep.json", "music_detect.log"):
                assert au.is_protected(rel), rel
            assert not au.is_protected("assets/ips/loonbao/expr/happy.png")
            return "config、人物設定、models、.venv、.git、通知、log 共 7 類受保護"
        check("使用者資料保護清單", t_protect)

        # 7 套用（差異覆蓋 + 備份 + 保留）
        def t_apply():
            res = au.apply_staged(base, stage_dir)
            assert res["ok"] and res["tag"] == "v-accept"
            assert (base / "main.py").read_text(encoding="utf-8") == "print('v-accept')\n"
            assert (base / "assets/ips/loonbao/expr/happy.png").read_bytes() == b"NEWHAPPY" * 100
            assert json.loads((base / "version.json").read_text(encoding="utf-8"))["release_tag"] == "v-accept"
            assert (base / "config.json").read_text(encoding="utf-8") == '{"scale": 9, "user": "keep"}'
            assert (base / "axi_persona.txt").read_text(encoding="utf-8") == "我的個性設定"
            assert (base / "models/model.bin").read_bytes() == b"REAL MODEL"
            assert (base / ".venv/marker").read_text(encoding="utf-8") == "venv"
            assert (base / ".git/HEAD").read_text(encoding="utf-8") == "ref"
            assert (base / "task_notifications/keep.json").read_text(encoding="utf-8") == '{"keep":1}'
            assert (base / "music_detect.log").read_text(encoding="utf-8") == "user log"
            assert "same.txt" not in res["copied"] and res["unchanged"] >= 1
            assert "main.py" in res["backed_up"]
            backup = Path(res["backup_dir"])
            assert (backup / "main.py").read_text(encoding="utf-8") == "OLD MAIN"
            assert not (backup / "config.json").exists()
            assert au.load_state(base)["last_applied_tag"] == "v-accept"
            return "更新 %d、未變 %d、保留 %d、備份 %d；config/人物/models/.venv/.git/通知/log 全保留" % (
                len(res["copied"]), res["unchanged"], res["skipped_protected"], len(res["backed_up"]))
        check("套用預載更新：差異覆蓋、先備份、保留使用者資料", t_apply)

        # 8 套用失敗自動回滾
        def t_rollback():
            rb = tmp / "rollback"; (rb / "assets").mkdir(parents=True)
            (rb / "main.py").write_text("OLD", encoding="utf-8")
            (rb / "blocked").write_text("file", encoding="utf-8")
            st = rb / "updates/staged/v-fail"; (st / "assets").mkdir(parents=True); (st / "blocked").mkdir()
            (st / "main.py").write_text("NEW", encoding="utf-8")
            (st / "assets/new.txt").write_text("new", encoding="utf-8")
            (st / "blocked/x.txt").write_text("x", encoding="utf-8")
            (st / ".ready.json").write_text(json.dumps({"tag": "v-fail"}), encoding="utf-8")
            try:
                au.apply_staged(rb, st)
                raise AssertionError("應失敗但成功")
            except au.UpdateError:
                pass
            assert (rb / "main.py").read_text(encoding="utf-8") == "OLD"
            assert not (rb / "assets/new.txt").exists()
            assert au.load_state(rb)["last_status"] == "apply_failed"
            return "覆蓋中途失敗 → main.py 還原 OLD、新檔移除、狀態 apply_failed 含回滾訊息"
        check("套用失敗自動回滾", t_rollback)

        # 9 等待主程式退出 + .axi_stop + CLI 套用（--no-restart，模擬看門狗流程）
        def t_wait_cli():
            wb = tmp / "wait_install"; wb.mkdir()
            (wb / "main.py").write_text("OLD CLI", encoding="utf-8")
            (wb / "config.json").write_text('{"keep":true}', encoding="utf-8")
            st = wb / "updates/staged/v-cli"; st.mkdir(parents=True)
            (st / "main.py").write_text("NEW CLI", encoding="utf-8")
            (st / "version.json").write_text('{"release_tag":"v-cli"}', encoding="utf-8")
            (st / "config.json").write_text('{"keep":false}', encoding="utf-8")
            (st / ".ready.json").write_text(json.dumps({"tag": "v-cli", "file_count": 3}), encoding="utf-8")
            dummy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(2.0)"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            t0 = time.time()
            proc = subprocess.run([sys.executable, str(BASE / "auto_update.py"), "--apply", str(st),
                                   "--base", str(wb), "--wait-pid", str(dummy.pid), "--no-restart"],
                                  cwd=str(wb), capture_output=True, text=True, timeout=30)
            elapsed = time.time() - t0
            dummy.wait(timeout=5)
            assert proc.returncode == 0, proc.stderr
            assert elapsed >= 1.4, elapsed
            assert (wb / "main.py").read_text(encoding="utf-8") == "NEW CLI"
            assert (wb / "config.json").read_text(encoding="utf-8") == '{"keep":true}'
            assert not (wb / ".axi_stop").exists()
            assert not st.exists()
            log = (wb / "updates/apply.log").read_text(encoding="utf-8")
            assert "等待主程式" in log and "套用成功" in log
            return "等待 PID 退出 %.1fs；.axi_stop 已清除；預載目錄已清理；config 保留" % elapsed
        check("等待主程式退出 → 套用 → 清預載 → 清停止旗標（CLI）", t_wait_cli)

        # 10 提示文案
        def t_copy():
            title, text = au.format_prompt(release, au.get_staged(base) or {"tag": "v-accept", "file_count": 10, "asset_size": len(raw)})
            for needle in ("立即更新並重啟", "稍後再說", "不會先套用", "都會保留", "v-accept"):
                assert needle in title + text, needle
            st = au.describe_status(base, {"enabled": True, "check_interval_hours": 6})
            assert "一律先詢問" in st and "不會自動套用" in st
            return "詢問窗含立即更新／稍後／保留承諾；狀態明示更新前一律詢問"
        check("更新前詢問文案與狀態文字", t_copy)

        # 11 main.py 選單 / 輪詢 / 延後對話接線
        def t_wiring():
            src = (BASE / "main.py").read_text(encoding="utf-8")
            for needle in ("self._init_auto_update()", "GitHub 自動更新",
                           "自動跟隨 GitHub 更新（預載，更新前詢問）",
                           "更新設定（檢查間隔 / 狀態）", "立即檢查更新（預載後詢問）",
                           "_update_poll_tick", "auto_update.spawn_apply",
                           "self._voice_session is not None or getattr(self, '_ai_open', False)",
                           "QApplication.instance().quit()"):
                assert needle in src, needle
            assert "import auto_update" in src and "auto_update.ensure_settings(cfg)" in src
            return "選單 3 項、背景輪詢、語音中延後詢問、確認後 spawn_apply 並退出重啟皆已接線"
        check("main.py 設定選單與自動更新流程接線", t_wiring)

        # 12 真實 GitHub API（可選）
        real_tag = ""
        try:
            rel = au.fetch_latest_release("ABiNGO888/axi-desktop-pet", timeout=20)
            assert rel["tag"] and rel["asset_name"].lower().endswith(".zip") and rel["asset_url"]
            real_tag = rel["tag"]
            RESULTS.append(("PASS", "真實 GitHub API：取得最新 Release", "%s / %s / %d bytes" % (
                rel["tag"], rel["asset_name"], rel["asset_size"])))
            print("[PASS] 真實 GitHub API：%s / %s" % (rel["tag"], rel["asset_name"]))
        except Exception as exc:
            skip("真實 GitHub API：取得最新 Release", str(exc)[:120])

        # 13 真實 Release ZIP 下載預載（可選）
        if args.real_download and real_tag:
            def t_real():
                rb = tmp / "real_install"; rb.mkdir()
                (rb / "version.json").write_text(json.dumps({"version": "2.6.17", "release_tag": "v0"}), encoding="utf-8")
                res = au.check_for_update(rb, {"repo": "ABiNGO888/axi-desktop-pet"}, fetch=lambda repo: rel)
                assert res["available"]
                t0 = time.time()
                staged = au.download_and_stage(rb, res["release"], {"mirror_fallback": True},
                                               progress=lambda ev: None)
                sd = Path(staged["staged_dir"])
                for name in ("main.py", "auto_update.py", "version.json"):
                    assert (sd / name).is_file(), name
                assert "_wait_guard_gone" in (sd / "auto_update.py").read_text(encoding="utf-8"), "舊版 updater"
                ver = json.loads((sd / "version.json").read_text(encoding="utf-8"))
                assert ver.get("release_tag") == real_tag, (ver.get("release_tag"), real_tag)
                assert (sd / "assets/ips/loonbao/expr").is_dir()
                return "真實下載 %s（%.1f MB）→ 預載 %d 檔，耗時 %.1fs，version=%s" % (
                    real_tag, raw_size(sd), staged["file_count"], time.time() - t0, ver.get("release_tag"))
            check("真實 GitHub Release：下載並預載最新日期包", t_real)
        elif args.real_download:
            skip("真實 GitHub Release：下載並預載最新日期包", "GitHub API 不可用")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for s, _, _ in RESULTS if s == "PASS")
    failed = sum(1 for s, _, _ in RESULTS if s == "FAIL")
    skipped = sum(1 for s, _, _ in RESULTS if s == "SKIP")
    lines = ["# 阿蜥 v11・GitHub 自動跟隨更新驗收報告", "",
             "時間：%s" % time.strftime("%Y-%m-%d %H:%M:%S"),
             "結果：**PASS %d / FAIL %d / SKIP %d**" % (passed, failed, skipped), "",
             "| 結果 | 項目 | 說明 |", "|---|---|---|"]
    for status, name, detail in RESULTS:
        lines.append("| %s | %s | %s |" % (status, name.replace("|", "\\|"), detail.replace("|", "\\|").replace("\n", " ")))
    report = "\n".join(lines) + "\n"
    print("\nRESULT: PASS %d / FAIL %d / SKIP %d" % (passed, failed, skipped))
    if args.report:
        rp = Path(args.report); rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(report, encoding="utf-8")
        print("REPORT:", rp)
    return 1 if failed else 0


def raw_size(stage_dir):
    total = sum(p.stat().st_size for p in Path(stage_dir).rglob("*") if p.is_file())
    return total / (1024 * 1024)


if __name__ == "__main__":
    sys.exit(main())