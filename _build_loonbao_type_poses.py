# -*- coding: utf-8 -*-
"""Bake pre-composed whole-arm typing keyframe nodes for Loon Bao.

Run from repo root:
    python _build_loonbao_type_poses.py

Each node is a complete shoulder-to-paw drawing with a smooth C-curved elbow
(no sharp joint, no wrist kink) and a fixed 0.80 paw. At runtime only the node
for (hand side, key code) is selected and drawn rigidly.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication
from PIL import Image
import numpy as np

_QAPP = QApplication.instance() or QApplication(sys.argv[:1])

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import arm_keyframe_poses as akp  # noqa: E402
import hand_animation as ha  # noqa: E402


def load_kb_cfg() -> dict:
    cfg = json.loads((ROOT / 'config.json').read_text(encoding='utf-8'))
    return cfg['props']['keyboard']


def reference_key_source_points(meta: dict) -> dict:
    """Key-cap centres expressed in the IP's 1x source canvas coordinates.

    Matches main._key_pos geometry on the reference window used by Loonbao
    (content_w=255, window_h=386). Loonbao scale/dx/dy come from _assets.
    """
    kb = load_kb_cfg()
    import loonbao_ip
    st = loonbao_ip._assets(315, 386, 255)
    w, h = 255.0, 386.0
    kw = round(w * kb.get('scale_w', 0.56))
    kh = round(h * kb.get('scale_h', 0.102))
    left = round(kb.get('x', 0.5) * w - kw / 2.0)
    top = round(kb.get('y', 0.912) * h - kh / 2.0)
    out = {}
    for code in ha.KEYS:
        uv = ha.key_uv(code, kb)
        if uv is None:
            continue
        kx = left + uv[0] * kw
        ky = top + uv[1] * kh
        sx = (kx - st['dx']) / st['scale']
        sy = (ky - st['dy']) / st['scale']
        out[code] = [round(sx, 2), round(sy, 2)]
    return out


def body_yellow_cover_mask(meta: dict, ip_dir: Path) -> np.ndarray:
    """Binary torso yellow mask (excludes white belly) for hiding shoulder cap."""
    import cv2
    body = np.array(Image.open(ip_dir / 'body.png').convert('RGBA'))
    alpha = body[..., 3] > 128
    r = body[..., 0].astype(np.int16)
    g = body[..., 1].astype(np.int16)
    b = body[..., 2].astype(np.int16)
    yellow = alpha & (r > 180) & (g > 135) & (b < 135) & ((r - b) > 75)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21))
    dil = cv2.dilate(yellow.astype(np.uint8), kernel)
    blur = cv2.GaussianBlur(dil.astype(np.float32), (0, 0), 4.0)
    return np.clip(blur, 0.0, 1.0)


def build(out_dir: Path | None = None) -> dict:
    ip_dir = ROOT / 'assets' / 'ips' / 'loonbao'
    meta = json.loads((ip_dir / 'meta.json').read_text(encoding='utf-8'))
    out_dir = Path(out_dir or (ip_dir / 'poses_type'))
    out_dir.mkdir(parents=True, exist_ok=True)

    skel = meta['skeleton']['arms']
    shoulders = {s: skel[s]['shoulder'] for s in ('left', 'right')}
    key_pts = reference_key_source_points(meta)
    cover = body_yellow_cover_mask(meta, ip_dir)

    tmpls = {s: akp.prepare_arm_templates(meta, ip_dir, s, 'type', sleeve_scale=0.82, ss=2)
             for s in ('left', 'right')}

    poses = {}
    for side in ('left', 'right'):
        S = shoulders[side]
        tmpl = tmpls[side]
        for code in sorted(key_pts.keys()):
            K = key_pts[code]
            try:
                fi = loonbao_fi(code, side, len(tmpl['fcs']))
            except Exception:
                fi = 1
            img, info = akp.bake_pose(tmpl, S, K, code, fi, hand_scale=0.80)
            fn = 'arm_%s_%s.png' % (side, code)
            info['file'] = fn
            Image.fromarray(img, 'RGBA').save(out_dir / fn, optimize=True)
            poses['%s:%s' % (side, code)] = info
            print('baked', side, code, 'kmax=%.5f' % info['kappa_max'], flush=True)

    manifest = {
        'format': 'axi-arm-keyframe-poses-v1',
        'ip': 'loonbao',
        'sleeve_scale': 0.82,
        'hand_scale': 0.80,
        'shoulders': shoulders,
        'ref_key_src': key_pts,
        'poses': poses,
    }
    (out_dir / 'manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    return manifest


def loonbao_fi(code: str, side: str, n: int) -> int:
    fi = int(ha.finger_for(str(code or ''), side))
    if side == 'right':
        fi -= 1
    return max(0, min(n - 1, fi))


if __name__ == '__main__':
    m = build()
    print('done nodes:', len(m['poses']))
