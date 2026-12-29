# -*- coding: utf-8 -*-
"""阿蜥自動更新：跟隨 GitHub 最新 Release，背景下載預載，套用前一律詢問使用者。

流程：
  1. 背景執行緒呼叫 check_for_update() 查 GitHub /releases/latest。
  2. 若遠端 tag 與本機 version.json 的 release_tag 不同 → download_and_stage()
     把 ZIP 背景下載到 updates/cache/，解壓到 updates/staged/<tag>/ 並驗證。
  3. UI 執行緒跳出詢問視窗；使用者按「立即更新並重啟」才 spawn 本檔 --apply。
  4. --apply 等主程式結束、寫 .axi_stop 讓看門狗停下、覆蓋程式與素材
     （config.json / 使用者資料 / models / .venv / .git 永不覆蓋），
     再移除 .axi_stop 並重新啟動看門狗。

不依賴第三方套件，只用 Python 標準庫；可在 UI 外單獨測試。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

REPO_DEFAULT = "ABiNGO888/axi-desktop-pet"
API_DEFAULT = "https://api.github.com"
PROXY_PREFIX = "https://gh-proxy.com/"
USER_AGENT = "axi-desktop-pet-auto-update/1.0"

DEFAULT_SETTINGS = {
    "enabled": True,
    "repo": REPO_DEFAULT,
    "check_interval_hours": 6,
    "startup_delay_seconds": 20,
    "ask_before_update": True,
    "mirror_fallback": True,
}

# 這些路徑屬於使用者資料 / 執行環境，更新包就算帶了也絕不覆蓋。
PROTECTED_DIRS = (
    ".git", ".venv", "models", "task_notifications", "characters",
    "wake_keywords", "logs_archive", "updates", "__pycache__", ".pytest_cache",
)
PROTECTED_NAMES = (
    "config.json", "axi_persona.txt", "alarms.json",
    "voice_actions_music_state.json", ".axi_stop", ".axi_guard_state.json",
    "run_log.txt", "run_err.txt",
)
PROTECTED_SUFFIXES = (
    ".log", ".log.old", ".pyc", ".pyo",
)

_LOCK = threading.RLock()
_CHUNK = 128 * 1024


class UpdateError(RuntimeError):
    """更新流程的可預期錯誤（網路、資產、ZIP、套用失敗）。"""


# ---------------------------------------------------------------- 設定
def ensure_settings(cfg):
    """補齊 updates 設定；ask_before_update 永遠強制為 True。回傳是否有改動。"""
    if not isinstance(cfg, dict):
        return False
    changed = False
    u = cfg.setdefault("updates", {})
    if not isinstance(u, dict):
        u = cfg["updates"] = {}
        changed = True
    for key, value in DEFAULT_SETTINGS.items():
        if key not in u:
            u[key] = value
            changed = True
    if u.get("ask_before_update") is not True:
        u["ask_before_update"] = True
        changed = True
    repo = str(u.get("repo") or "").strip()
    if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", repo):
        u["repo"] = REPO_DEFAULT
        changed = True
    try:
        hours = float(u.get("check_interval_hours", 6))
    except (TypeError, ValueError):
        hours = 6.0
    hours = max(0.25, min(168.0, hours))
    if float(u.get("check_interval_hours", 6)) != hours:
        u["check_interval_hours"] = hours
        changed = True
    try:
        delay = float(u.get("startup_delay_seconds", 20))
    except (TypeError, ValueError):
        delay = 20.0
    delay = max(3.0, min(300.0, delay))
    if float(u.get("startup_delay_seconds", 20)) != delay:
        u["startup_delay_seconds"] = delay
        changed = True
    return changed


# ---------------------------------------------------------------- 路徑 / 狀態
def updates_root(base):
    return Path(base) / "updates"


def cache_dir(base):
    return updates_root(base) / "cache"


def staged_root(base):
    return updates_root(base) / "staged"


def backup_root(base):
    return updates_root(base) / "backup"


def state_path(base):
    return updates_root(base) / "state.json"


def _safe_tag(tag):
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", str(tag or "").strip()).strip("._")
    return safe[:100] or "unknown"


def load_state(base):
    path = state_path(base)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def update_state(base, **fields):
    """原子更新 updates/state.json（行程內加鎖、先寫暫存再 replace）。"""
    with _LOCK:
        st = load_state(base)
        st.update(fields)
        path = state_path(base)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        try:
            tmp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
        return st


def local_identity(base):
    """本機目前版本：讀 version.json；沒有時退回 VERSION_LABEL 推測。"""
    path = Path(base) / "version.json"
    ident = {"version": "2.6.17", "release_tag": "", "commit": ""}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for key in ("version", "release_tag", "commit"):
                if data.get(key):
                    ident[key] = str(data[key])
    except Exception:
        pass
    return ident


# ---------------------------------------------------------------- GitHub API
def _http_json(url, timeout=20):
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            raise UpdateError("GitHub API 拒絕（可能查詢次數暫滿，稍後會自動重試）") from exc
        if exc.code == 404:
            raise UpdateError("找不到 GitHub Release（repo 或 release 尚未建立）") from exc
        raise UpdateError("GitHub API 回應 HTTP %s" % exc.code) from exc
    except urllib.error.URLError as exc:
        raise UpdateError("無法連線 GitHub：%s" % getattr(exc, "reason", exc)) from exc
    except Exception as exc:
        raise UpdateError("讀取 GitHub Release 失敗：%s" % str(exc)[:120]) from exc


def parse_release(payload):
    """把 GitHub /releases/latest 的 JSON 轉成更新器需要的精簡資料。"""
    if not isinstance(payload, dict):
        raise UpdateError("GitHub Release 格式錯誤")
    tag = str(payload.get("tag_name") or "").strip()
    if not tag:
        raise UpdateError("最新 Release 沒有版本標籤")
    assets = []
    for raw in payload.get("assets") or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "")
        url = str(raw.get("browser_download_url") or raw.get("url") or "")
        if not name or not url:
            continue
        assets.append({
            "name": name,
            "url": url,
            "size": int(raw.get("size") or 0),
            "digest": str(raw.get("digest") or ""),
        })
    zips = [a for a in assets if a["name"].lower().endswith(".zip")]
    if not zips:
        raise UpdateError("最新 Release 沒有 ZIP 更新包")
    zips.sort(key=lambda a: (0 if a["name"].startswith("AXI_") else 1, a["name"]))
    asset = zips[0]
    return {
        "tag": tag,
        "name": str(payload.get("name") or tag),
        "body": str(payload.get("body") or ""),
        "html_url": str(payload.get("html_url") or ""),
        "published_at": str(payload.get("published_at") or ""),
        "asset_name": asset["name"],
        "asset_url": asset["url"],
        "asset_size": asset["size"],
        "asset_digest": asset["digest"],
    }


def fetch_latest_release(repo, timeout=20, api_base=API_DEFAULT):
    repo = str(repo or REPO_DEFAULT).strip()
    if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", repo):
        raise UpdateError("GitHub repo 設定格式錯誤")
    payload = _http_json("%s/repos/%s/releases/latest" % (api_base.rstrip("/"), repo), timeout=timeout)
    return parse_release(payload)


def is_update_available(local, remote_tag):
    remote_tag = str(remote_tag or "").strip()
    if not remote_tag:
        return False
    local_tag = str((local or {}).get("release_tag") or "").strip()
    return local_tag != remote_tag


def check_for_update(base, settings=None, fetch=None):
    """比對本機 version.json 與 GitHub 最新 Release；不寫任何檔案。"""
    settings = dict(settings or {})
    repo = settings.get("repo") or REPO_DEFAULT
    release = (fetch or fetch_latest_release)(repo)
    local = local_identity(base)
    available = is_update_available(local, release.get("tag"))
    return {
        "available": available,
        "local": local,
        "release": release,
        "repo": repo,
    }


# ---------------------------------------------------------------- 下載 / 預載
def _download_one(url, dest_part, expected_size, digest, progress, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    hasher = hashlib.sha256()
    received = 0
    total = int(expected_size or 0)
    last_emit = 0.0
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        try:
            length = int(resp.headers.get("Content-Length") or 0)
            if length > 0:
                total = length
        except Exception:
            pass
        with open(dest_part, "wb") as f:
            while True:
                chunk = resp.read(_CHUNK)
                if not chunk:
                    break
                f.write(chunk)
                hasher.update(chunk)
                received += len(chunk)
                now = time.monotonic()
                if progress and (now - last_emit >= 0.25):
                    last_emit = now
                    _emit(progress, "download", received=received, total=total,
                          percent=int(received * 100 / total) if total else 0)
            f.flush()
    if expected_size and received != int(expected_size):
        raise UpdateError("下載大小不符（收到 %d，預期 %d）" % (received, int(expected_size)))
    want = str(digest or "").strip().lower()
    if want.startswith("sha256:"):
        want = want[7:]
    if re.match(r"^[0-9a-f]{64}$", want) and hasher.hexdigest() != want:
        raise UpdateError("更新包 SHA256 校驗失敗")
    _emit(progress, "download", received=received, total=total or received, percent=100)
    return received


def _download_zip(url, dest, expected_size, digest, progress, timeout, mirror_fallback):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    urls = [url]
    if mirror_fallback and url.startswith("https://github.com/"):
        urls.append(PROXY_PREFIX + url)
    errors = []
    for candidate in urls:
        try:
            _emit(progress, "download", received=0, total=int(expected_size or 0), percent=0)
            _download_one(candidate, part, expected_size, digest, progress, timeout)
            os.replace(part, dest)
            return dest
        except Exception as exc:
            errors.append("%s: %s" % (candidate.split("/")[2] if "://" in candidate else candidate,
                                      str(exc)[:100]))
            try:
                part.unlink(missing_ok=True)
            except Exception:
                pass
    raise UpdateError("下載更新包失敗（%s）" % "；".join(errors))


def _emit(progress, phase, **payload):
    if progress is None:
        return
    try:
        data = {"phase": phase}
        data.update(payload)
        progress(data)
    except Exception:
        pass


def _zip_safe_rel(name):
    """回傳 ZIP 路徑中相對於更新包根目錄的安全相對路徑；不安全則回傳 None。"""
    norm = str(name).replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        return None
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    if parts[0] == "__MACOSX":
        return None
    return parts


def _extract_zip(zip_path, tmp_dir, progress=None):
    with zipfile.ZipFile(zip_path) as zf:
        bad = zf.testzip()
        if bad:
            raise UpdateError("更新包 ZIP 損壞：%s" % bad)
        infos = [i for i in zf.infolist() if not i.is_dir()]
        parsed = []
        for info in infos:
            parts = _zip_safe_rel(info.filename)
            if parts:
                parsed.append((info, parts))
        # 找更新包根目錄：最短路徑的 main.py 即為根
        mains = [(parts, info) for info, parts in parsed if parts[-1] == "main.py"]
        if not mains:
            raise UpdateError("更新包內容不完整（缺少 main.py）")
        mains.sort(key=lambda item: len(item[0]))
        prefix = mains[0][0][:-1]
        tmp_dir = Path(tmp_dir)
        count = 0
        skipped = 0
        for info, parts in parsed:
            if parts[:len(prefix)] != prefix or len(parts) <= len(prefix):
                continue
            rel_parts = parts[len(prefix):]
            rel = PurePosixPath(*rel_parts).as_posix()
            if rel == ".ready.json":
                continue
            if rel_parts[0] in (".git", "__pycache__") or "__pycache__" in rel_parts:
                skipped += 1
                continue
            if rel.endswith((".pyc", ".pyo")):
                skipped += 1
                continue
            # 拒絕 symlink
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                skipped += 1
                continue
            dest = tmp_dir.joinpath(*rel_parts)
            try:
                common = os.path.commonpath([str(tmp_dir.resolve()), str(dest.resolve())])
            except ValueError:
                continue
            if common != str(tmp_dir.resolve()):
                skipped += 1
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out, length=1024 * 1024)
            count += 1
        if not (tmp_dir / "main.py").is_file():
            raise UpdateError("更新包解壓後缺少 main.py")
    _emit(progress, "extract", count=count, skipped=skipped)
    return count


def _existing_ready(base, tag):
    safe = _safe_tag(tag)
    ready = staged_root(base) / safe / ".ready.json"
    if not ready.is_file():
        return None
    try:
        data = json.loads(ready.read_text(encoding="utf-8"))
    except Exception:
        return None
    if data.get("tag") != tag:
        return None
    stage_dir = staged_root(base) / safe
    if not (stage_dir / "main.py").is_file():
        return None
    data = dict(data)
    data["staged_dir"] = str(stage_dir)
    return data


def _prune_old_staged(base, keep_safe):
    parent = staged_root(base)
    if not parent.is_dir():
        return
    for child in parent.iterdir():
        if child.is_dir() and child.name != keep_safe:
            shutil.rmtree(child, ignore_errors=True)
    cache = cache_dir(base)
    if cache.is_dir():
        for zpath in cache.glob("*.zip"):
            if zpath.stem != keep_safe and not zpath.stem.startswith(keep_safe + "_"):
                try:
                    zpath.unlink()
                except Exception:
                    pass


def download_and_stage(base, release, settings=None, progress=None, timeout=60):
    """下載 GitHub Release 的 ZIP 並解壓成預載目錄；已預載過同 tag 直接重用。"""
    settings = dict(settings or {})
    tag = str(release.get("tag") or "").strip()
    if not tag:
        raise UpdateError("Release 缺少版本標籤")
    asset_url = str(release.get("asset_url") or "").strip()
    if not asset_url:
        raise UpdateError("Release 缺少 ZIP 下載網址")
    safe = _safe_tag(tag)
    cached = _existing_ready(base, tag)
    if cached:
        update_state(base, remote_tag=tag, staged_tag=tag, staged_dir=cached["staged_dir"],
                     staged_at=float(cached.get("staged_at") or time.time()),
                     release_url=release.get("html_url", ""),
                     release_name=release.get("name", tag), last_status="staged",
                     last_error="")
        return dict(cached, tag=tag, cached=True)
    zip_name = _safe_tag(release.get("asset_name") or (safe + ".zip"))
    if not zip_name.lower().endswith(".zip"):
        zip_name += ".zip"
    zip_path = cache_dir(base) / (safe + "_" + zip_name)
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    expected_size = int(release.get("asset_size") or 0)
    need_download = True
    if zip_path.is_file():
        try:
            if expected_size and zip_path.stat().st_size != expected_size:
                raise ValueError("size")
            with zipfile.ZipFile(zip_path) as zf:
                if zf.testzip() is not None:
                    raise ValueError("crc")
            need_download = False
        except Exception:
            need_download = True
    if need_download:
        _download_zip(asset_url, zip_path, expected_size,
                      release.get("asset_digest") or "", progress, timeout,
                      bool(settings.get("mirror_fallback", True)))
    else:
        _emit(progress, "download", received=zip_path.stat().st_size,
              total=zip_path.stat().st_size, percent=100)
    tmp_dir = staged_root(base) / (safe + ".tmp")
    shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        count = _extract_zip(zip_path, tmp_dir, progress)
        meta = {
            "tag": tag,
            "name": str(release.get("name") or tag),
            "release_url": str(release.get("html_url") or ""),
            "asset_name": str(release.get("asset_name") or ""),
            "asset_size": int(expected_size or zip_path.stat().st_size),
            "staged_at": time.time(),
            "file_count": count,
            "zip_file": zip_path.name,
        }
        (tmp_dir / ".ready.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        final_dir = staged_root(base) / safe
        if final_dir.exists():
            shutil.rmtree(final_dir, ignore_errors=True)
        os.rename(tmp_dir, final_dir)
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    _prune_old_staged(base, safe)
    meta["staged_dir"] = str(final_dir)
    meta["cached"] = False
    update_state(base, remote_tag=tag, staged_tag=tag, staged_dir=str(final_dir),
                 staged_at=meta["staged_at"], release_url=meta["release_url"],
                 release_name=meta["name"], last_status="staged", last_error="")
    _emit(progress, "done", tag=tag, files=count)
    return meta


def get_staged(base):
    """取得目前已預載完成、可套用的更新資訊；沒有則回傳 None。"""
    st = load_state(base)
    tag = str(st.get("staged_tag") or "").strip()
    if tag:
        ready = _existing_ready(base, tag)
        if ready:
            return ready
    parent = staged_root(base)
    if parent.is_dir():
        best = None
        for child in parent.iterdir():
            if not child.is_dir() or child.name.endswith(".tmp"):
                continue
            ready_file = child / ".ready.json"
            if not ready_file.is_file() or not (child / "main.py").is_file():
                continue
            try:
                data = json.loads(ready_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            data["staged_dir"] = str(child)
            if best is None or float(data.get("staged_at") or 0) > float(best.get("staged_at") or 0):
                best = data
        return best
    return None


# ---------------------------------------------------------------- 套用
def is_protected(rel):
    """更新時永不覆蓋的使用者檔案 / 目錄。"""
    rel = str(rel).replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    if not rel:
        return True
    parts = PurePosixPath(rel).parts
    if not parts or ".." in parts:
        return True
    if parts[0] in PROTECTED_DIRS:
        return True
    name = parts[-1]
    if name in PROTECTED_NAMES:
        return True
    if name.startswith("config.json.") or name.startswith("config.axi.bak"):
        return True
    if name == ".ready.json":
        return True
    low = name.lower()
    for suffix in PROTECTED_SUFFIXES:
        if low.endswith(suffix) or (suffix == ".log" and ".log." in low):
            return True
    if parts[0] == "task_notifications":
        return True
    return False


def _same_file(a, b):
    """用大小 + SHA256 判斷兩檔是否完全相同。"""
    try:
        a = Path(a)
        b = Path(b)
        if a.stat().st_size != b.stat().st_size:
            return False
        if a.stat().st_size > 8 * 1024 * 1024:
            return a.resolve() == b.resolve()
        ha = hashlib.sha256()
        hb = hashlib.sha256()
        for path, hasher in ((a, ha), (b, hb)):
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(1024 * 1024)
                    if not chunk:
                        break
                    hasher.update(chunk)
        return ha.digest() == hb.digest()
    except Exception:
        return False


def _prune_backups(base, keep=2):
    root = backup_root(base)
    if not root.is_dir():
        return
    dirs = sorted([d for d in root.iterdir() if d.is_dir()], key=lambda d: d.name)
    for old in dirs[:-keep]:
        shutil.rmtree(old, ignore_errors=True)


def apply_staged(base, staging_dir, progress=None):
    """把預載目錄覆蓋到安裝目錄；保留使用者設定與資料，失敗自動回滾。"""
    base = Path(base).resolve()
    stage = Path(staging_dir).resolve()
    ready_file = stage / ".ready.json"
    try:
        meta = json.loads(ready_file.read_text(encoding="utf-8"))
    except Exception as exc:
        raise UpdateError("找不到預載更新資訊（.ready.json）") from exc
    tag = str(meta.get("tag") or "")
    if not tag:
        raise UpdateError("預載更新缺少版本標籤")
    if not (stage / "main.py").is_file():
        raise UpdateError("預載更新不完整（缺少 main.py）")
    backup_dir = backup_root(base) / ("%s_%s" % (_safe_tag(tag), time.strftime("%Y%m%d_%H%M%S")))
    copied = []
    backed = []
    unchanged = 0
    skipped_protected = 0
    files = []
    for src in sorted(stage.rglob("*")):
        if not src.is_file():
            continue
        rel = src.relative_to(stage).as_posix()
        if rel == ".ready.json":
            continue
        files.append((src, rel))
    _emit(progress, "apply", total=len(files))
    try:
        for index, (src, rel) in enumerate(files):
            if "__pycache__" in rel.split("/"):
                continue
            if is_protected(rel):
                skipped_protected += 1
                continue
            dst = (base / rel).resolve()
            try:
                common = os.path.commonpath([str(base), str(dst)])
            except ValueError:
                continue
            if common != str(base):
                continue
            if dst.exists() and _same_file(src, dst):
                unchanged += 1
                continue
            if dst.exists():
                bak = backup_dir / rel
                bak.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dst, bak)
                backed.append(rel)
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".axi_new")
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
            copied.append(rel)
            if progress and index % 20 == 0:
                _emit(progress, "apply", done=index + 1, total=len(files))
        update_state(base, last_applied_tag=tag, applied_at=time.time(),
                     last_status="applied", last_error="",
                     staged_tag="", staged_dir="", release_url=str(meta.get("release_url") or ""))
        if backed:
            _prune_backups(base, keep=2)
        else:
            shutil.rmtree(backup_dir, ignore_errors=True)
        return {
            "ok": True, "tag": tag, "copied": copied, "backed_up": backed,
            "unchanged": unchanged, "skipped_protected": skipped_protected,
            "backup_dir": str(backup_dir) if backed else "",
            "file_count": len(files),
        }
    except Exception as exc:
        rollback_errors = []
        for rel in reversed(copied):
            dst = base / rel
            try:
                if rel in backed:
                    shutil.copy2(backup_dir / rel, dst)
                else:
                    dst.unlink(missing_ok=True)
            except Exception as rexc:
                rollback_errors.append("%s: %s" % (rel, str(rexc)[:60]))
        update_state(base, last_status="apply_failed",
                     last_error="套用更新失敗，已回滾：" + str(exc)[:240]
                     + (("；rollback: " + "; ".join(rollback_errors[:3])) if rollback_errors else ""))
        raise UpdateError("套用更新失敗，已回滾：%s" % str(exc)[:160]) from exc


def cleanup_staged(base, staging_dir=None, zip_file=None):
    """成功套用後清掉已用的預載目錄與 ZIP，保留備份。"""
    try:
        if staging_dir:
            shutil.rmtree(Path(staging_dir), ignore_errors=True)
        if zip_file:
            zp = Path(zip_file)
            if zp.is_file():
                zp.unlink(missing_ok=True)
    except Exception:
        pass


# ---------------------------------------------------------------- 套用後重啟
def _pid_alive(pid):
    try:
        pid = int(pid)
    except Exception:
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        SYNCHRONIZE = 0x00100000
        handle = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, pid)
        if not handle:
            return False
        try:
            return ctypes.windll.kernel32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False


def _guard_pid(base):
    try:
        data = json.loads((Path(base) / ".axi_guard_state.json").read_text(encoding="utf-8"))
        return int(data.get("guard_pid") or 0)
    except Exception:
        return 0


def _wait_guard_gone(base, timeout=8.0):
    """等舊看門狗退出，避免套用後新舊看門狗同時拉起造成重複啟動。"""
    state = Path(base) / ".axi_guard_state.json"
    if not state.is_file():
        return True
    deadline = time.time() + timeout
    while time.time() < deadline:
        pid = _guard_pid(base)
        if not pid or not _pid_alive(pid):
            return True
        time.sleep(0.25)
    return False


def _wait_pid_gone(pid, timeout=30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.15)
    return not _pid_alive(pid)


def _detach_flags():
    if os.name == "nt":
        return 0x00000008 | 0x00000200 | 0x01000000 | 0x08000000
    return 0


def _kill_pid(pid):
    """最後手段：只在使用者已確認更新、主程式超過 30 秒仍不退時才用。"""
    try:
        if os.name == "nt":
            import ctypes
            PROCESS_TERMINATE = 0x0001
            handle = ctypes.windll.kernel32.OpenProcess(PROCESS_TERMINATE, False, int(pid))
            if handle:
                try:
                    ctypes.windll.kernel32.TerminateProcess(handle, 0)
                finally:
                    ctypes.windll.kernel32.CloseHandle(handle)
        else:
            import signal
            os.kill(int(pid), signal.SIGTERM)
    except Exception:
        pass


def _choose_pythonw(executable=None):
    py = Path(executable or sys.executable)
    if os.name == "nt":
        pyw = py.with_name("pythonw.exe")
        if pyw.is_file():
            return pyw
    return py


def spawn_apply(base, staging_dir, pid, executable=None):
    """spawn 脫離目前行程的 --apply 更新器（主程式接著關閉即可）。"""
    base = Path(base)
    py = _choose_pythonw(executable)
    script = base / "auto_update.py"
    if not script.is_file():
        script = Path(__file__).resolve()
    log_dir = updates_root(base)
    log_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(py), str(script), "--apply", str(staging_dir), "--base", str(base),
           "--wait-pid", str(int(pid))]
    kwargs = dict(cwd=str(base), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                  stdin=subprocess.DEVNULL, close_fds=True)
    flags = _detach_flags()
    if flags:
        kwargs["creationflags"] = flags
    try:
        return subprocess.Popen(cmd, **kwargs)
    except OSError:
        if flags:
            kwargs["creationflags"] = 0x00000008 | 0x08000000
        return subprocess.Popen(cmd, **kwargs)


def spawn_guard(base, executable=None):
    """套用完成後重新拉起看門狗（沒有看門狗時直接開 main.py）。"""
    base = Path(base)
    py = _choose_pythonw(executable)
    guard = base / "_guard_launch.py"
    if guard.is_file():
        cmd = [str(py), str(guard)]
    else:
        cmd = [str(py), str(base / "main.py")]
    kwargs = dict(cwd=str(base), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                  stdin=subprocess.DEVNULL, close_fds=True)
    flags = _detach_flags()
    if flags:
        kwargs["creationflags"] = flags
    try:
        return subprocess.Popen(cmd, **kwargs)
    except OSError:
        if flags:
            kwargs["creationflags"] = 0x00000008 | 0x08000000
        return subprocess.Popen(cmd, **kwargs)


def apply_and_restart(base, staging_dir, wait_pid=0, restart=True, log=None):
    """--apply 進入點：等主程式退出 → 套用 → 清預載 → 重啟看門狗。"""
    base = Path(base).resolve()
    staging_dir = Path(staging_dir).resolve()

    def write_log(msg):
        line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
        if log:
            log(line)
        try:
            log_dir = updates_root(base)
            log_dir.mkdir(parents=True, exist_ok=True)
            with open(log_dir / "apply.log", "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    stop_flag = base / ".axi_stop"
    wrote_stop = False
    meta = {}
    try:
        try:
            meta = json.loads((staging_dir / ".ready.json").read_text(encoding="utf-8"))
        except Exception:
            meta = {}
        if wait_pid:
            # 先寫停止旗標，避免看門狗在套用途中又拉起舊版主程式。
            try:
                stop_flag.write_text(str(int(time.time())), encoding="utf-8")
                wrote_stop = True
                write_log("已通知看門狗停止，等待主程式 PID %s 退出" % wait_pid)
            except Exception as exc:
                write_log("寫 .axi_stop 失敗（繼續等待主程式）：%s" % exc)
            if not _wait_pid_gone(wait_pid, timeout=30.0):
                write_log("主程式 30 秒未退出，嘗試關閉 PID %s" % wait_pid)
                _kill_pid(wait_pid)
                if not _wait_pid_gone(wait_pid, timeout=5.0):
                    raise UpdateError("主程式仍在執行，取消套用")
            time.sleep(0.3)
            # 舊看門狗要真的看到 .axi_stop 並退出，外層 _guard_launch 也會跟著收工；
            # 這樣套用完移除 .axi_stop 後再 spawn_guard 才不會變成雙看門狗。
            guard_gone = _wait_guard_gone(base, timeout=8.0)
            write_log("舊看門狗已退出" if guard_gone else "等待舊看門狗逾時（繼續套用）")
            time.sleep(0.8)
        if restart and not wrote_stop:
            try:
                stop_flag.write_text(str(int(time.time())), encoding="utf-8")
                wrote_stop = True
            except Exception:
                pass
        write_log("開始套用預載更新 %s" % meta.get("tag", ""))
        result = apply_staged(base, staging_dir)
        write_log("套用成功：%s（更新 %d、未變 %d、保留 %d、備份 %d）" % (
            result["tag"], len(result["copied"]), result["unchanged"],
            result["skipped_protected"], len(result["backed_up"])))
        zip_name = str(meta.get("zip_file") or "")
        cleanup_staged(base, staging_dir, cache_dir(base) / zip_name if zip_name else None)
        try:
            stop_flag.unlink(missing_ok=True)
        except Exception:
            pass
        wrote_stop = False
        if restart:
            time.sleep(0.3)
            spawn_guard(base)
            write_log("已重新啟動阿蜥（看門狗）")
        return 0
    except Exception as exc:
        write_log("更新失敗：%s" % str(exc)[:300])
        try:
            if wrote_stop:
                stop_flag.unlink(missing_ok=True)
        except Exception:
            pass
        if restart:
            try:
                spawn_guard(base)
                write_log("已重新啟動舊版阿蜥")
            except Exception as rexc:
                write_log("重啟失敗：%s" % str(rexc)[:120])
        return 1


# ---------------------------------------------------------------- UI 文案
def format_prompt(release, staged):
    """組出詢問視窗的標題與內容（更新前一律詢問）。"""
    tag = str(release.get("tag") or staged.get("tag") or "")
    name = str(release.get("name") or staged.get("name") or tag)
    count = int(staged.get("file_count") or 0)
    size_mb = float(staged.get("asset_size") or release.get("asset_size") or 0) / (1024 * 1024)
    lines = [
        "GitHub 已發布新版本，阿蜥已在背景完成下載與預載。",
        "",
        "新版本：%s" % name,
        "版本標籤：%s" % tag,
    ]
    if count or size_mb:
        lines.append("預載內容：%d 個檔案%s" % (count, ("（%.1f MB）" % size_mb) if size_mb else ""))
    body = str(release.get("body") or "").strip()
    if body:
        excerpt = body[:420] + ("…" if len(body) > 420 else "")
        lines += ["", "更新內容：", excerpt]
    lines += [
        "",
        "要現在更新並重啟阿蜥嗎？按「立即更新並重啟」才會套用。",
        "選「稍後再說」會保留預載檔，不會先套用；下次啟動或下次檢查時再問你。",
        "（你的人物設定、對話記憶、模型與各項設定都會保留。）",
    ]
    return "發現新版本：%s" % tag, "\n".join(lines)


def describe_status(base, settings=None):
    """給「查看更新狀態」用的文字。"""
    ident = local_identity(base)
    st = load_state(base)
    staged = get_staged(base)
    lines = [
        "目前版本：%s（%s）" % (ident.get("version") or "?", ident.get("release_tag") or "尚未標記"),
        "GitHub 倉庫：%s" % ((settings or {}).get("repo") or REPO_DEFAULT),
        "自動跟隨：%s" % ("開啟" if (settings or {}).get("enabled", True) else "關閉"),
        "更新前詢問：一律先詢問，不會自動套用",
        "檢查週期：每 %s 小時" % (settings or {}).get("check_interval_hours", 6),
    ]
    if st.get("last_check"):
        try:
            lines.append("上次檢查：%s" % time.strftime("%Y-%m-%d %H:%M", time.localtime(float(st["last_check"]))))
        except Exception:
            pass
    if staged:
        lines.append("已預載：%s（%d 個檔案）" % (staged.get("tag"), int(staged.get("file_count") or 0)))
    else:
        lines.append("已預載：無")
    status = st.get("last_status")
    if status == "up_to_date":
        lines.append("狀態：已是最新版本")
    elif status == "staged":
        lines.append("狀態：新版本已預載，等待你確認")
    elif status == "applied":
        lines.append("上次更新：%s" % st.get("last_applied_tag", ""))
    elif status == "error":
        lines.append("上次錯誤：%s" % str(st.get("last_error") or "")[:120])
    elif status == "apply_failed":
        lines.append("上次套用失敗：%s" % str(st.get("last_error") or "")[:120])
    return "\n".join(lines)


# ---------------------------------------------------------------- CLI
def main(argv=None):
    parser = argparse.ArgumentParser(description="阿蜥自動更新")
    parser.add_argument("--apply", metavar="STAGED_DIR")
    parser.add_argument("--base", default=str(Path(__file__).resolve().parent))
    parser.add_argument("--wait-pid", type=int, default=0)
    parser.add_argument("--no-restart", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--stage", action="store_true")
    args = parser.parse_args(argv)
    base = Path(args.base).resolve()
    if args.apply:
        return apply_and_restart(base, args.apply, wait_pid=args.wait_pid, restart=not args.no_restart)
    if args.check or args.stage:
        settings = dict(DEFAULT_SETTINGS)
        try:
            cfg = json.loads((base / "config.json").read_text(encoding="utf-8"))
            settings.update(cfg.get("updates") or {})
        except Exception:
            pass
        try:
            result = check_for_update(base, settings)
            print(json.dumps({k: v for k, v in result.items() if k != "release"}, ensure_ascii=False))
            print("remote:", result["release"]["tag"], result["release"]["asset_name"])
            if args.stage and result["available"]:
                staged = download_and_stage(base, result["release"], settings,
                                            progress=lambda ev: print(ev, flush=True))
                print("staged:", staged["staged_dir"])
            return 0
        except UpdateError as exc:
            print("ERROR:", exc, file=sys.stderr)
            return 2
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())