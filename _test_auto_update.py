# -*- coding: utf-8 -*-
"""auto_update.py 與 main.py 自動更新接線的單元測試（不連外網、不碰真實安裝目錄）。"""
import hashlib
import http.server
import io
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import auto_update as au

HERE = Path(__file__).resolve().parent


def _make_zip(path, files, prefix="axi_v2617/"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, data in files.items():
            zf.writestr(prefix + rel, data)
    return path


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class _LocalServer:
    def __init__(self, directory):
        self.directory = str(directory)
        self.httpd = None
        self.thread = None

    def __enter__(self):
        handler = lambda *a, **kw: _QuietHandler(*a, directory=self.directory, **kw)
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return "http://127.0.0.1:%d" % self.httpd.server_address[1]

    def __exit__(self, *exc):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass
        try:
            self.thread.join(timeout=3)
        except Exception:
            pass


class AutoUpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="axi_auto_update_test_")
        self.base = Path(self.tmp) / "install"
        self.base.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # 1
    def test_01_settings_defaults_and_ask_before_update_forced(self):
        cfg = {}
        self.assertTrue(au.ensure_settings(cfg))
        u = cfg["updates"]
        self.assertTrue(u["enabled"])
        self.assertEqual(u["repo"], au.REPO_DEFAULT)
        self.assertEqual(u["check_interval_hours"], 6)
        self.assertEqual(u["startup_delay_seconds"], 20)
        self.assertIs(u["ask_before_update"], True)
        self.assertFalse(au.ensure_settings(cfg))
        cfg2 = {"updates": {"enabled": False, "ask_before_update": False,
                            "check_interval_hours": 999, "startup_delay_seconds": -5,
                            "repo": "not a repo"}}
        au.ensure_settings(cfg2)
        u2 = cfg2["updates"]
        self.assertFalse(u2["enabled"])              # 使用者可關閉自動跟隨
        self.assertIs(u2["ask_before_update"], True)  # 但更新前詢問永遠強制
        self.assertEqual(u2["check_interval_hours"], 168.0)
        self.assertEqual(u2["startup_delay_seconds"], 3.0)
        self.assertEqual(u2["repo"], au.REPO_DEFAULT)

    # 2
    def test_02_parse_release_picks_axi_zip_and_rejects_empty(self):
        payload = {
            "tag_name": "v-test-9",
            "name": "阿蜥測試版",
            "body": "更新內容",
            "html_url": "https://github.com/x/y/releases/tag/v-test-9",
            "published_at": "2026-12-29T00:00:00Z",
            "assets": [
                {"name": "notes.txt", "browser_download_url": "https://e/notes.txt", "size": 1},
                {"name": "other.zip", "browser_download_url": "https://e/other.zip", "size": 2},
                {"name": "AXI_V2.6.17_test_v9.zip", "browser_download_url": "https://e/axi.zip",
                 "size": 123, "digest": "sha256:abcd"},
            ],
        }
        rel = au.parse_release(payload)
        self.assertEqual(rel["tag"], "v-test-9")
        self.assertEqual(rel["asset_name"], "AXI_V2.6.17_test_v9.zip")
        self.assertEqual(rel["asset_url"], "https://e/axi.zip")
        self.assertEqual(rel["asset_size"], 123)
        self.assertEqual(rel["asset_digest"], "sha256:abcd")
        with self.assertRaises(au.UpdateError):
            au.parse_release({"tag_name": "v-x", "assets": []})

    # 3
    def test_03_check_for_update_compares_version_json(self):
        (self.base / "version.json").write_text(json.dumps(
            {"version": "2.6.17", "release_tag": "v-old"}), encoding="utf-8")
        remote = {"tag": "v-old", "name": "old", "asset_name": "a.zip", "asset_url": "http://e/a.zip"}
        res = au.check_for_update(self.base, {"repo": "a/b"}, fetch=lambda repo: remote)
        self.assertFalse(res["available"])
        self.assertEqual(res["local"]["release_tag"], "v-old")
        remote2 = dict(remote, tag="v-new")
        res2 = au.check_for_update(self.base, {"repo": "a/b"}, fetch=lambda repo: remote2)
        self.assertTrue(res2["available"])
        # 沒有 version.json 的舊安裝 → 視為需要更新
        empty = Path(self.tmp) / "empty"
        empty.mkdir()
        res3 = au.check_for_update(empty, {"repo": "a/b"}, fetch=lambda repo: remote2)
        self.assertTrue(res3["available"])

    # 4
    def test_04_download_stage_over_http_progress_cached_and_asset_kept(self):
        files = {
            "main.py": "print('new')\n",
            "auto_update.py": "# updater\n",
            "version.json": json.dumps({"version": "2.6.17", "release_tag": "v-test-2"}),
            "assets/ips/loonbao/expr/happy.png": b"PNGDATA" * 50,
            "config.json": "{}",  # 更新包帶了預設 config，套用時必須跳过（保留用戶的）
            "__pycache__/main.cpython-311.pyc": b"junk",
        }
        web = Path(self.tmp) / "web"
        zip_path = _make_zip(web / "AXI_test_v2.zip", files, prefix="axi_v2617/")
        raw = zip_path.read_bytes()
        digest = "sha256:" + hashlib.sha256(raw).hexdigest()
        with _LocalServer(web) as url:
            release = {
                "tag": "v-test-2", "name": "測試版 v2", "body": "修正口型",
                "html_url": "https://github.com/a/b/releases/tag/v-test-2",
                "asset_name": "AXI_test_v2.zip", "asset_url": url + "/AXI_test_v2.zip",
                "asset_size": len(raw), "asset_digest": digest,
            }
            progress = []
            staged = au.download_and_stage(self.base, release,
                                           {"mirror_fallback": True}, progress=progress.append)
            self.assertFalse(staged["cached"])
            self.assertEqual(staged["tag"], "v-test-2")
            stage_dir = Path(staged["staged_dir"])
            self.assertTrue((stage_dir / "main.py").is_file())
            self.assertTrue((stage_dir / "assets/ips/loonbao/expr/happy.png").is_file())
            self.assertFalse((stage_dir / "__pycache__").exists())
            self.assertTrue((stage_dir / ".ready.json").is_file())
            phases = [e["phase"] for e in progress]
            self.assertIn("download", phases)
            self.assertIn("extract", phases)
            self.assertIn("done", phases)
            # ZIP 保留在 cache，供套用後清理；舊 staged 才會被 prune
            cache_zips = list(au.cache_dir(self.base).glob("*.zip"))
            self.assertEqual(len(cache_zips), 1)
            st = au.load_state(self.base)
            self.assertEqual(st["staged_tag"], "v-test-2")
            got = au.get_staged(self.base)
            self.assertEqual(got["tag"], "v-test-2")
            # 第二次同 tag：直接重用，不重新下載
            progress2 = []
            staged2 = au.download_and_stage(self.base, release, {}, progress=progress2.append)
            self.assertTrue(staged2["cached"])
            self.assertEqual(progress2, [])

    # 5
    def test_05_stage_rejects_zip_traversal_and_bad_digest(self):
        web = Path(self.tmp) / "web2"
        web.mkdir()
        # 含 ../ 路徑穿越的 ZIP：只允許安全檔案寫入 staging，不可逃出
        zpath = web / "evil.zip"
        with zipfile.ZipFile(zpath, "w") as zf:
            zf.writestr("axi_v2617/main.py", "ok")
            zf.writestr("axi_v2617/../evil.txt", "bad")
            zf.writestr("/abs_evil.txt", "bad")
        raw = zpath.read_bytes()
        with _LocalServer(web) as url:
            rel = {"tag": "v-evil", "name": "evil", "asset_name": "evil.zip",
                   "asset_url": url + "/evil.zip", "asset_size": len(raw),
                   "asset_digest": "sha256:" + "0" * 64}
            with self.assertRaises(au.UpdateError):
                au.download_and_stage(self.base, rel, {"mirror_fallback": False})
        # 正確 digest 但含穿越路徑：安全檔案可進 staging、穿越檔被忽略
        rel2 = {"tag": "v-evil", "name": "evil", "asset_name": "evil.zip",
                "asset_url": url + "/evil.zip", "asset_size": len(raw),
                "asset_digest": "sha256:" + hashlib.sha256(raw).hexdigest()}
        with _LocalServer(web) as url:
            rel2["asset_url"] = url + "/evil.zip"
            staged = au.download_and_stage(self.base, rel2, {"mirror_fallback": False})
            stage_dir = Path(staged["staged_dir"])
            self.assertTrue((stage_dir / "main.py").is_file())
            self.assertFalse((stage_dir / "evil.txt").exists())
            self.assertFalse((Path(self.tmp) / "evil.txt").exists())
            self.assertFalse(Path("/abs_evil.txt").exists())

    # 6
    def test_06_apply_staged_preserves_user_data_backs_up_and_cleans_state(self):
        b = self.base
        (b / "config.json").write_text('{"scale": 9, "user": "keep"}', encoding="utf-8")
        (b / "axi_persona.txt").write_text("我的個性", encoding="utf-8")
        (b / "models").mkdir(); (b / "models/model.bin").write_bytes(b"MODEL")
        (b / "task_notifications").mkdir(); (b / "task_notifications/x.json").write_text("{}", encoding="utf-8")
        (b / ".git").mkdir(); (b / ".git/HEAD").write_text("ref", encoding="utf-8")
        (b / "main.py").write_text("OLD MAIN", encoding="utf-8")
        (b / "assets").mkdir(); (b / "assets/old.txt").write_text("old", encoding="utf-8")
        (b / "same.txt").write_text("same", encoding="utf-8")
        (b / "version.json").write_text('{"release_tag":"v-old"}', encoding="utf-8")
        stage = b / "updates/staged/v-new"
        (stage / "assets/expr").mkdir(parents=True)
        (stage / "main.py").write_text("NEW MAIN", encoding="utf-8")
        (stage / "assets/expr/happy.png").write_bytes(b"PNG")
        (stage / "same.txt").write_text("same", encoding="utf-8")
        (stage / "version.json").write_text('{"release_tag":"v-new"}', encoding="utf-8")
        (stage / ".ready.json").write_text(json.dumps(
            {"tag": "v-new", "name": "new", "file_count": 5, "asset_size": 10}), encoding="utf-8")
        # 更新包惡意攜帶的使用者資料（都必須被跳過）
        (stage / "config.json").write_text('{"scale": 1}', encoding="utf-8")
        (stage / "axi_persona.txt").write_text("被覆蓋", encoding="utf-8")
        (stage / "models").mkdir(); (stage / "models/model.bin").write_bytes(b"EVIL")
        (stage / "task_notifications").mkdir(); (stage / "task_notifications/x.json").write_text("EVIL", encoding="utf-8")
        (stage / ".git").mkdir(); (stage / ".git/HEAD").write_text("EVIL", encoding="utf-8")
        result = au.apply_staged(b, stage)
        self.assertTrue(result["ok"])
        self.assertEqual((b / "main.py").read_text(encoding="utf-8"), "NEW MAIN")
        self.assertEqual((b / "assets/expr/happy.png").read_bytes(), b"PNG")
        self.assertEqual((b / "version.json").read_text(encoding="utf-8"), '{"release_tag":"v-new"}')
        self.assertGreaterEqual(result["unchanged"], 1)
        self.assertEqual((b / "config.json").read_text(encoding="utf-8"), '{"scale": 9, "user": "keep"}')
        self.assertEqual((b / "axi_persona.txt").read_text(encoding="utf-8"), "我的個性")
        self.assertEqual((b / "models/model.bin").read_bytes(), b"MODEL")
        self.assertEqual((b / "task_notifications/x.json").read_text(encoding="utf-8"), "{}")
        self.assertEqual((b / ".git/HEAD").read_text(encoding="utf-8"), "ref")
        self.assertIn("main.py", result["backed_up"])
        backup_dir = Path(result["backup_dir"])
        self.assertEqual((backup_dir / "main.py").read_text(encoding="utf-8"), "OLD MAIN")
        self.assertEqual((backup_dir / "config.json").exists(), False)
        st = au.load_state(b)
        self.assertEqual(st["last_applied_tag"], "v-new")
        self.assertEqual(st["staged_tag"], "")

    # 7
    def test_07_apply_failure_rolls_back(self):
        b = self.base
        (b / "main.py").write_text("OLD MAIN", encoding="utf-8")
        (b / "assets").mkdir(); (b / "assets/old.txt").write_text("old", encoding="utf-8")
        (b / "zzz").write_text("i am a file blocking dir", encoding="utf-8")
        stage = b / "updates/staged/v-bad"
        (stage / "assets/expr").mkdir(parents=True)
        (stage / "zzz").mkdir(parents=True)
        (stage / "main.py").write_text("NEW MAIN", encoding="utf-8")
        (stage / "assets/expr/new.png").write_bytes(b"PNG")
        (stage / "zzz/new.txt").write_text("cannot create", encoding="utf-8")
        (stage / ".ready.json").write_text(json.dumps({"tag": "v-bad", "file_count": 4}), encoding="utf-8")
        with self.assertRaises(au.UpdateError):
            au.apply_staged(b, stage)
        self.assertEqual((b / "main.py").read_text(encoding="utf-8"), "OLD MAIN")
        self.assertFalse((b / "assets/expr/new.png").exists())
        self.assertEqual((b / "zzz").read_text(encoding="utf-8"), "i am a file blocking dir")
        st = au.load_state(b)
        self.assertEqual(st["last_status"], "apply_failed")
        self.assertIn("回滾", st["last_error"])

    # 8
    def test_08_protected_rules(self):
        for rel in ("config.json", "config.json.bak", "config.axi.bak.json",
                    "models/a.bin", ".venv/Scripts/python.exe", ".git/HEAD",
                    "task_notifications/x.json", "updates/state.json",
                    "music_detect.log", "music_detect.log.old", "axi_persona.txt",
                    "alarms.json", "main.pyc", "__pycache__/x.pyc"):
            self.assertTrue(au.is_protected(rel), rel)
        for rel in ("main.py", "assets/expr/happy.png", "version.json",
                    "README.md", "auto_update.py", "characters_guide.md"):
            self.assertFalse(au.is_protected(rel), rel)

    # 9
    def test_09_prompt_and_status_copy_always_mentions_asking(self):
        release = {"tag": "v11", "name": "阿蜥 v11", "body": "表情導演更新",
                   "asset_size": 10 * 1024 * 1024}
        staged = {"tag": "v11", "file_count": 400, "asset_size": 10 * 1024 * 1024}
        title, text = au.format_prompt(release, staged)
        self.assertIn("v11", title)
        self.assertIn("現在更新並重啟", text)
        self.assertIn("稍後再說", text)
        self.assertIn("不會先套用", text)
        self.assertIn("都會保留", text)
        st = au.describe_status(self.base, {"enabled": True, "check_interval_hours": 6})
        self.assertIn("一律先詢問", st)
        self.assertIn("不會自動套用", st)

    # 10
    def test_10_cli_apply_no_restart_end_to_end(self):
        b = self.base
        (b / "main.py").write_text("OLD", encoding="utf-8")
        (b / "config.json").write_text('{"keep": true}', encoding="utf-8")
        stage = b / "updates/staged/v-cli"
        stage.mkdir(parents=True)
        (stage / "main.py").write_text("NEW", encoding="utf-8")
        (stage / "config.json").write_text('{"keep": false}', encoding="utf-8")
        (stage / "version.json").write_text('{"release_tag":"v-cli"}', encoding="utf-8")
        (stage / ".ready.json").write_text(json.dumps({"tag": "v-cli", "file_count": 3}), encoding="utf-8")
        proc = subprocess.run([sys.executable, str(HERE / "auto_update.py"), "--apply", str(stage),
                               "--base", str(b), "--no-restart"],
                              cwd=str(b), capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((b / "main.py").read_text(encoding="utf-8"), "NEW")
        self.assertEqual((b / "config.json").read_text(encoding="utf-8"), '{"keep": true}')
        self.assertFalse(stage.exists())
        self.assertFalse((b / ".axi_stop").exists())
        self.assertEqual(au.load_state(b)["last_applied_tag"], "v-cli")
        self.assertIn("套用成功", (b / "updates/apply.log").read_text(encoding="utf-8"))

    # 11
    def test_11_pid_helpers_and_spawn_apply_command(self):
        self.assertTrue(au._pid_alive(os.getpid()))
        self.assertFalse(au._pid_alive(99999999))
        self.assertTrue(au._wait_pid_gone(99999999, timeout=0.5))
        # 舊看門狗 PID 不存在時可立即判定已退出；存在時仍存活
        (self.base / ".axi_guard_state.json").write_text(json.dumps({"guard_pid": 99999999}), encoding="utf-8")
        self.assertTrue(au._wait_guard_gone(self.base, timeout=0.5))
        (self.base / ".axi_guard_state.json").write_text(json.dumps({"guard_pid": os.getpid()}), encoding="utf-8")
        self.assertFalse(au._wait_guard_gone(self.base, timeout=0.35))
        with mock.patch("auto_update.subprocess.Popen") as popen:
            popen.return_value = object()
            au.spawn_guard(self.base, executable=sys.executable)
            gcmd = popen.call_args[0][0]
            self.assertTrue(gcmd[1].endswith("_guard_launch.py") or gcmd[1].endswith("main.py"))
        with mock.patch("auto_update.subprocess.Popen") as popen:
            popen.return_value = object()
            au.spawn_apply(self.base, self.base / "updates/staged/v1", 1234, executable=sys.executable)
            cmd = popen.call_args[0][0]
            self.assertIn(Path(cmd[0]).name.lower(), (Path(sys.executable).name.lower(), "pythonw.exe"))
            self.assertTrue(cmd[1].endswith("auto_update.py"))
            self.assertIn("--apply", cmd)
            self.assertIn("--wait-pid", cmd)
            self.assertIn("1234", cmd)

    # 12
    def test_12_main_menu_poll_tick_logic_without_gui(self):
        class FakePoll:
            def __init__(self): self.stopped = False
            def stop(self): self.stopped = True
        class Dummy:
            def __init__(self):
                self._update_events = queue.Queue()
                self._update_busy = True
                self._update_manual = False
                self._update_prompted_tags = set()
                self._update_applying = False
                self._update_poll = FakePoll()
                self.quiet = []; self.notices = []; self.prompts = []
            def _update_quiet_tip(self, text, show=False): self.quiet.append(text)
            def _notice_chat(self, text, sec=3.): self.notices.append(text)
            def _show_update_prompt(self, rel, staged, force=False): self.prompts.append((rel["tag"], force))

        d = Dummy()
        rel = {"tag": "v-test-9", "name": "n", "asset_name": "a.zip", "asset_url": "http://e/a.zip"}
        d._update_events.put(("result", {"kind": "downloading", "release": rel}))
        d._update_events.put(("progress", 42, "v-test-9"))
        d._update_events.put(("result", {"kind": "staged", "release": rel,
                                          "staged": {"tag": "v-test-9", "staged_dir": "x"}}))
        d._update_events.put(("done",))
        main_mod = _import_main_for_test()
        main_mod.PetWindow._update_poll_tick(d)
        self.assertFalse(d._update_busy)
        self.assertTrue(d._update_poll.stopped)
        self.assertEqual(d.prompts, [("v-test-9", False)])
        self.assertTrue(any("42%" in q for q in d.quiet))
        # 手動檢查已最新 → 明確提示
        d._update_busy = True; d._update_manual = True; d._update_poll.stopped = False
        d._update_events.put(("result", {"kind": "up_to_date", "tag": "v-test-9"}))
        d._update_events.put(("done",))
        main_mod.PetWindow._update_poll_tick(d)
        self.assertTrue(any("已是最新版本" in n for n in d.notices))
        # 自動檢查錯誤 → 安靜處理、不洗版
        d._update_busy = True; d._update_manual = False; d._update_poll.stopped = False
        d._update_events.put(("result", {"kind": "error", "error": "HTTP 403"}))
        d._update_events.put(("done",))
        main_mod.PetWindow._update_poll_tick(d)
        self.assertEqual(d.notices.count("檢查更新失敗：HTTP 403"), 0)
        # 自動檢查預載好同 tag（本次 session 已問過）→ 不再重複問
        d._update_prompted_tags.add("v-test-9")
        d._update_busy = True; d._update_poll.stopped = False
        d._update_events.put(("result", {"kind": "staged", "release": rel,
                                          "staged": {"tag": "v-test-9", "staged_dir": "x"}}))
        d._update_events.put(("done",))
        main_mod.PetWindow._update_poll_tick(d)
        self.assertEqual(len(d.prompts), 1)

    # 13
    def test_13_main_source_wiring_and_defaults(self):
        src = (HERE / "main.py").read_text(encoding="utf-8")
        for needle in ("import auto_update", "auto_update.ensure_settings(cfg)",
                       "self._init_auto_update()", "GitHub 自動更新",
                       "自動跟隨 GitHub 更新（預載，更新前詢問）", "更新設定（檢查間隔 / 狀態）",
                       "立即檢查更新（預載後詢問）", "auto_update.describe_status",
                       "_show_update_prompt", "auto_update.spawn_apply", "QApplication.instance().quit",
                       "self._voice_session is not None or getattr(self, '_ai_open', False)"):
            self.assertIn(needle, src, needle)
        cfg = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
        self.assertIs(cfg.get("updates", {}).get("enabled"), True)
        self.assertIs(cfg.get("updates", {}).get("ask_before_update"), True)
        ident = json.loads((HERE / "version.json").read_text(encoding="utf-8"))
        self.assertTrue(str(ident.get("release_tag", "")).startswith("v2.6.17-"))
        self.assertEqual(ident.get("version"), "2.6.17")


def _import_main_for_test():
    if "main" in sys.modules:
        return sys.modules["main"]
    return __import__("main")


if __name__ == "__main__":
    unittest.main(verbosity=2)