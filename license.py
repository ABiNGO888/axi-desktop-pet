"""Local licensing: 7-day trial per IP, permanent buy-out, all-access handled by the store.

Design rules (deliberate, see 三只角色_制作规格):
  * AXI is always free and always owned.
  * Every other IP gets ONE 7-day trial, and only one IP may be in trial at a time.
  * Expiry never deletes data: the character simply stops being selectable.
  * The file is HMAC-signed and bound to the machine; it is tamper-evident, not DRM.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import uuid
from pathlib import Path

TRIAL_DAYS = 7
FREE_KEYS = ('axi',)
_SECRET = b'axi-ip-licence-2026-11'
_NAME = 'license.json'
FIELDS = ('machine', 'owned', 'trials')


def machine_id() -> str:
    if os.name == 'nt':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Cryptography') as k:
                value, _ = winreg.QueryValueEx(k, 'MachineGuid')
                if value:
                    return str(value)
        except OSError:
            pass
    return '%012x' % uuid.getnode()


def _signature(data: dict) -> str:
    body = json.dumps({k: data.get(k) for k in FIELDS}, sort_keys=True, ensure_ascii=False)
    return hmac.new(_SECRET, body.encode('utf-8'), hashlib.sha256).hexdigest()


def _empty() -> dict:
    return {'machine': machine_id(), 'owned': list(FREE_KEYS), 'trials': {}, 'sig': ''}


def path_for(root) -> Path:
    return Path(root) / _NAME


def load(root) -> dict:
    try:
        data = json.loads(path_for(root).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return _empty()
    if not isinstance(data, dict) or data.get('sig') != _signature(data):
        return _empty()
    if data.get('machine') != machine_id():
        return _empty()
    data.setdefault('owned', list(FREE_KEYS))
    data.setdefault('trials', {})
    return data


def save(root, data: dict) -> None:
    data = dict(data)
    data['machine'] = machine_id()
    data['sig'] = _signature(data)
    target = path_for(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(target)


def status(root, key: str, now: float | None = None) -> tuple[str, int]:
    """('owned'|'trial'|'available'|'expired', days_left)"""
    now = time.time() if now is None else now
    data = load(root)
    if key in FREE_KEYS or key in data.get('owned', []):
        return 'owned', 0
    started = data.get('trials', {}).get(key)
    if not started:
        return 'available', TRIAL_DAYS
    left = TRIAL_DAYS - (now - float(started)) / 86400.0
    if left <= 0:
        return 'expired', 0
    return 'trial', max(1, int(left + 0.999))


def start_trial(root, key: str, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    data = load(root)
    state, _ = status(root, key, now)
    if state != 'available':
        return False
    for other, started in data.get('trials', {}).items():
        if other != key and TRIAL_DAYS - (now - float(started)) / 86400.0 > 0:
            return False  # only one trial at a time
    data.setdefault('trials', {})[key] = now
    save(root, data)
    return True


def grant(root, key: str) -> None:
    """Mark an IP as bought (called by the store/activation flow)."""
    data = load(root)
    owned = data.setdefault('owned', list(FREE_KEYS))
    if key not in owned:
        owned.append(key)
    save(root, data)


def resolve_start(root, wanted: str) -> str:
    """Startup guard: never boot into an IP the user cannot use."""
    if not wanted or wanted in FREE_KEYS:
        return 'axi'
    state, _ = status(root, wanted)
    return wanted if state in ('owned', 'trial') else 'axi'
