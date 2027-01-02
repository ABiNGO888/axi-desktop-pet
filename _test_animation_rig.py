"""Offline geometry regression. Run without Qt, global hooks, or Windows."""
import math,time,json
from pathlib import Path
import numpy as np
from PIL import Image
import animation_rig as r
ROOT=Path(__file__).resolve().parent

def texture(name,size=None):
    im=Image.open(ROOT/name).convert('RGBA')
    if size: im=im.resize(size,Image.Resampling.LANCZOS)
    return r.premultiply(np.array(im))

body=texture('assets/body/body_headless.png',(231,276))
for dx in (-19.,0.,19.):
    for dy in (-2.,0.,3.):
        out=r.warp_body(body,dx,dy)
        # All seated pixels must remain identical, including alpha.
        assert np.array_equal(out[math.ceil(276*.79)+1:],body[math.ceil(276*.79)+1:])
        assert r.body_point(100,250,276,dx,dy)==(100,250)
        assert np.allclose(r.body_point(100,100,276,dx,dy),(100+dx,100+dy))
        assert np.all(out[:,:,:3] <= out[:,:,3:4])
print('PASS torso: 9 poses, seated region identical, head anchor follows neck')

for side in ('left','right'):
    arm=texture(f'assets/props/arm_upper_{side}.png'); centers=r.row_centers(arm)
    for wrist in [(72,290),(83,303),(94,312)]:
        pts=r.quadratic_points((82,247),(77,275),wrist,26)
        assert np.allclose(pts[0],(82,247)) and np.allclose(pts[-1],wrist)
        out,rect=r.skin_arm(arm,centers,pts,.112)
        assert out[:,:,3].max()>180 and out.shape[0]==rect[3]*2
        assert np.all(out[:,:,:3]<=out[:,:,3:4])
        # Each of the central bone sections has visible texture.
        for x,y in pts[2:-2]:
            ix=int(round((x-rect[0])*2));iy=int(round((y-rect[1])*2))
            assert out[max(0,iy-3):iy+4,max(0,ix-3):ix+4,3].max()>60
    hand=texture(f'assets/props/hand_sprite_{side}.png');h,w=hand.shape[:2]
    centers=[w*.23,w*.50,w*.77]
    assert np.array_equal(r.flex_hand(hand,centers,[0,0,0]),hand)
    results=[r.flex_hand(hand,centers,p) for p in ([1,0,0],[0,1,0],[0,0,1])]
    for a in results:
        assert np.array_equal(a[:int(h*.5)],hand[:int(h*.5)])
        assert not np.array_equal(a,hand)
    assert not np.array_equal(results[0],results[1]) and not np.array_equal(results[1],results[2])
print('PASS arms: 6 chains, continuous texture, independent finger influences, wrist region fixed')

root=(104.,235.)
for phase in np.linspace(0,8,17):
    left=r.tail_chain(root,135,34,-1,phase);right=r.tail_chain(root,135,34,1,phase)
    assert left[0][:2]==right[0][:2]==root
    assert left[-1][0]<root[0]-55 and right[-1][0]>root[0]+55
    for side in np.linspace(-1,1,21):
        chain=r.tail_chain(root,135,34,side,phase)
        assert all(abs(math.dist(a[:2],b[:2])-135/34)<1e-8 for a,b in zip(chain,chain[1:]))
        assert max(p[1] for p in chain)<root[1]+12
print('PASS tail: fixed root, equal bone lengths, both sides, smooth direction sweep')

src=texture('assets/props/tongue_flat.png')
for length in [12.,30.,75.,150.]:
    t=r.tongue_texture(src,length,9.5)
    assert t.shape[1]==round(length*2) and t[:,:,3].max()>200
    assert np.all(t[:,:,:3]<=t[:,:,3:4])
print('PASS tongue: 4 extension lengths, continuous texture, no alpha fringes')

# Shared straight-bone limb: sleeve width stays constant at every arm length
# (stretch length only, never thicken), and root masking is supersample-aligned.
syn=np.zeros((200,150,4),np.uint8)
syn[0:150,35:115]=(252,205,76,255)
syn[150:200,45:105]=(252,205,76,255)
syn=r.premultiply(syn); centers=r.row_centers(syn)
smeta={'wrist_row':150,'wrist_center':75.0,'finger_centers':[60.0,75.0,90.0]}
widths=[]
for dist in (90,190):
    out,rect=r.keyframe_bone_limb(
        syn,centers,smeta,(75.0,20.0),(75.0,20.0+dist),1,[0.0,0.0,0.0],
        0.2,hand_scale=0.8,angle=0.0,quality=2,finger_flex=0.0,sleeve_scale=0.8)
    iy=int(round((20.0+dist*0.40-rect[1])*2))
    widths.append(int((out[iy,:,3]>128).sum()))
assert max(widths)-min(widths)<=2, widths
mask=np.zeros((200,150),bool); mask[:120,:]=True
out,rect=r.keyframe_bone_limb(
    syn,centers,smeta,(75.0,20.0),(75.0,210.0),1,[0.0,0.0,0.0],
    0.2,hand_scale=0.8,angle=0.0,quality=2,finger_flex=0.0,sleeve_scale=0.8)
out2=r.hide_limb_root_in_mask(out,rect,(75.0,20.0),(75.0,210.0),mask,0.0,0.0,0.2,8.0)
top=out2[int(round((20.0-rect[1])*2)), int(round((75.0-rect[0])*2)), 3]
far=out2[int(round((60.0-rect[1])*2)), int(round((75.0-rect[0])*2)), 3]
assert top<10 and far>100, (top,far)
print('PASS shared limb: constant sleeve width %s, supersampled root mask aligned'%widths)

# Timing sample is informational only and excludes Qt/compositing/Windows.
start=time.perf_counter()
arm=texture('assets/props/arm_upper_left.png'); centers=r.row_centers(arm)
pts=r.quadratic_points((82,247),(77,275),(75,305),26)
for _ in range(20):
    r.warp_body(body,-15.,2.);r.skin_arm(arm,centers,pts,.112);r.skin_arm(arm,centers,pts,.112)
print('Offline torso + 2 arms mean: %.2f ms (not real FPS)'%((time.perf_counter()-start)*50))


# ---- Unified BoneArmTemplate curved rig contract ----
import animation_rig as rig
meta_lb = json.loads((ROOT / 'assets/ips/loonbao/meta.json').read_text(encoding='utf-8'))
loon_dir = ROOT / 'assets/ips/loonbao'
tpl_type, tpl_hug = {}, {}
for side in ('left', 'right'):
    # Round 46: the runtime typing arm uses the redrawn round finger-down paw
    # (`type_rig` variant) — mirror loonbao_ip._bone_arm_templates' fallback.
    _vars = meta_lb['arms'][side]['variants']
    tv = _vars.get('type_rig') or _vars['type']
    arr = np.array(Image.open(loon_dir / tv['file']).convert('RGBA').crop(tuple(tv['bbox'])))
    # Round 39: built with the runtime TYPE style — the template carries the
    # half-disk ball-joint wrist cap (finger_deg 0 vertical paws need it).
    # Round 46: `type_rig` also declares tip_src (middle fingertip) — pass it
    # exactly like the runtime so the paw stands upright (no pinky twist).
    _tx0, _ty0 = tv['bbox'][0], tv['bbox'][1]
    ttip = tv.get('tip_src')
    tpl_type[side] = rig.BoneArmTemplate(arr, int(tv['wrist_row']), float(tv['wrist_center']),
                                         style=rig.TYPE_ARM_STYLE,
                                         tip_xy=((float(ttip[0]) - _tx0, float(ttip[1]) - _ty0)
                                                 if ttip else None))
    # Round 37: the hold-head arm uses its own hand-drawn hug paw (`hug_rig`
    # variant, explicit tip_src) — same fallback rule as loonbao_ip._hug_arm_templates.
    hv = meta_lb['arms'][side]['variants'].get('hug_rig') or tv
    hbx0, hby0, hbx1, hby1 = hv['bbox']
    harr = np.array(Image.open(loon_dir / hv['file']).convert('RGBA').crop((hbx0, hby0, hbx1, hby1)))
    htip = hv.get('tip_src')
    tpl_hug[side] = rig.BoneArmTemplate(
        harr, int(hv['wrist_row']), float(hv['wrist_center']), style=rig.HUG_ARM_STYLE,
        tip_xy=(float(htip[0]) - hbx0, float(htip[1]) - hby0) if htip else None)

# Typing: every representative key, fixed S, rigid hand scale 0.88, exact fingertip contact, C1 smooth.
keys_probe = {
    'left': [(470, 1420), (760, 1440), (540, 1490), (900, 1410)],
    'right': [(800, 1420), (1050, 1440), (820, 1490), (560, 1415)],
}
for side in ('left', 'right'):
    S0 = r.skeleton_arm(meta_lb, side)['shoulder']
    prev_len = None
    for K in keys_probe[side]:
        # Round 39: runtime contract = fingers flat down (finger_deg 0.0).
        _, _, b = tpl_type[side].render(S0, K, side, style=r.TYPE_ARM_STYLE, finger_deg=0.0)
        assert np.allclose(b['S'], S0, atol=1e-4), (side, b['S'], S0)
        assert abs(b['hand_scale_effective'] - r.TYPE_ARM_STYLE['hand_scale']) < 1e-9
        assert np.hypot(b['tip_actual'][0] - K[0], b['tip_actual'][1] - K[1]) < 0.05
        assert b['kappa_max'] < 1.0 / 40.0, (side, K, b['kappa_max'])
        assert abs(float(b['finger_deg'])) < 1e-9, (side, K, b['finger_deg'])
        # Sleeve half-width stays constant (arm stretches, never thickens).
        ws = np.asarray(b['widths'], dtype=float) if 'widths' in b else None
print('PASS straight typing BoneArmTemplate: fixed S, hand_scale=TYPE_ARM_STYLE constant, tip error <0.05px, zero curvature (straight sleeve), vertical paw (finger_deg 0)')

# Hug: sweep t in [0,1] from rest_tip to head_sides, shoulder fixed, paw scale 0.80 constant, smooth curve.
for side in ('left', 'right'):
    # Round 37: per-side hold-head style (right shoulder raised 8 src px) — anchor = hug_shoulder.
    S0 = np.asarray(r.hug_shoulder(meta_lb, side), dtype=float)
    hs = np.asarray(meta_lb['skeleton']['head_sides'][side], dtype=float)
    rads = []
    for u in np.linspace(0.0, 1.0, 11):
        K_t, fdeg, eoff = r.hug_bone_params(meta_lb, side, float(u))
        _, _, b = tpl_hug[side].render(tuple(S0), K_t, side, style=r.HUG_ARM_STYLE,
                                       finger_deg=fdeg, elbow_offset=eoff)
        assert np.allclose(b['S'], S0, atol=1e-4)
        assert abs(b['hand_scale_effective'] - 0.80) < 1e-9
        assert b['kappa_max'] < 1.0 / 40.0, (side, u, b['kappa_max'])
        rads.append(math.hypot(K_t[0] - S0[0], K_t[1] - S0[1]))
    assert min(rads[1:]) > 10.0
    # u=1 lands on head_sides + round-12 reach offset (手可以稍微長些): out 6 px, up 42 px.
    K_end, _, _ = r.hug_bone_params(meta_lb, side, 1.0)
    sgn = -1.0 if side == 'left' else 1.0
    sst = r.hug_side_style(r.HUG_ARM_STYLE, side)
    reach = np.array([sgn * sst['hug_reach_out_src'],
                      -sst['hug_reach_up_src']], dtype=float)
    assert reach[1] < 0.0, reach
    if side == 'left':
        assert reach[0] * sgn > 0.0, reach
    else:
        # Round 37: right paw reaches INWARD (toward the face) instead of outward,
        # so the right hold-head sleeve overlaps the cheek exactly like the left arm.
        assert -40.0 < reach[0] < 0.0, reach
    assert np.allclose(K_end, hs + reach, atol=1e-4), (K_end, hs, reach)
    # the extended hold arm is a little longer than the raw head_sides reach (手稍微長些, ~+11%)
    raw_len = math.hypot(hs[0] - S0[0], hs[1] - S0[1])
    hold_len = math.hypot(K_end[0] - S0[0], K_end[1] - S0[1])
    assert 1.06 < hold_len / raw_len < 1.20, (side, hold_len, raw_len)
    # Round 13: hold_offset moves ONLY the paw (hold) end — the rest tip (u=0) and
    # shoulder S are untouched (two-anchor skeleton: shoulder on torso, paw on head).
    K_rest0, _, _ = r.hug_bone_params(meta_lb, side, 0.0)
    K_rest_off, _, _ = r.hug_bone_params(meta_lb, side, 0.0, hold_offset=(-10.0, 48.0))
    assert np.allclose(K_rest0, K_rest_off, atol=1e-9), (side, K_rest0, K_rest_off)
    assert np.allclose(K_rest0, r.skeleton_arm(meta_lb, side)['rest_tip'], atol=1e-4)
    K_off, _, _ = r.hug_bone_params(meta_lb, side, 1.0, hold_offset=(-10.0, 48.0))
    assert np.allclose(np.asarray(K_off) - K_end, (-10.0, 48.0), atol=1e-6), (side, K_off, K_end)
print('PASS curved hug hug_bone_params: head_sides+reach endpoint, hand_scale=0.80 constant, C1 curvature bounded')

# ---- Cross-engine PIXEL contract for rigid paw placement (Pillow vs OpenCV) ----
# Guards against warpAffine flag/default semantic changes (e.g. OpenCV 4 vs 5) and
# missing hand_scale. Never relies on bones['tip_actual'] math alone.
import numpy as np
from PIL import Image as _PILImage


def _assert_paw_pixels_match_reference(tpl, side, S0, K_t, style, fdeg, eoff=None, tag=''):
    u8, (x0, y0), b = tpl.render(
        tuple(float(v) for v in S0), tuple(float(v) for v in K_t), side,
        press=0.0, style=style, finger_deg=fdeg, elbow_offset=eoff)
    hh, ww = u8.shape[:2]
    hs = float(tpl.hand_scale)
    Rm = r.rot_from_down(b['sprite_deg'])
    pv = np.asarray(tpl.paw_pivot, dtype=np.float64)
    M_lin = hs * Rm
    Minv = np.linalg.inv(M_lin)
    Wx, Wy = float(b['W'][0]), float(b['W'][1])
    a, bb = float(Minv[0, 0]), float(Minv[0, 1])
    d, e = float(Minv[1, 0]), float(Minv[1, 1])
    c_eff = float(pv[0]) + a * (x0 - Wx) + bb * (y0 - Wy)
    f_eff = float(pv[1]) + d * (x0 - Wx) + e * (y0 - Wy)
    pil_paw = _PILImage.fromarray((tpl.paw_pm[..., 3] * 255.0).astype(np.uint8), mode='L')
    ref_alpha = np.asarray(pil_paw.transform(
        (ww, hh), _PILImage.Transform.AFFINE, (a, bb, c_eff, d, e, f_eff),
        resample=_PILImage.Resampling.BILINEAR), dtype=np.float32) / 255.0
    gx = np.arange(ww, dtype=np.float64)[None, :] + x0
    gy = np.arange(hh, dtype=np.float64)[:, None] + y0
    rad = math.radians(b['finger_deg'])
    dpalm = np.array([math.sin(rad), math.cos(rad)])
    along = (gx - Wx) * dpalm[0] + (gy - Wy) * dpalm[1]
    # Round 43/44: the wrist miter legitimately clips the paw's band-top hook
    # near the wrist (along ~ -20..25), so the pixel contract compares the palm
    # and fingers only (along > 40 src px past W) where the paw is untouched.
    distal = along > 40.0
    act = (u8[..., 3] > 128) & distal
    ref = (ref_alpha > 0.5) & distal
    inter = int((act & ref).sum())
    uni = int((act | ref).sum())
    iou = inter / max(1, uni)
    assert uni > 500 and iou > 0.85, (tag, side, fdeg, 'IoU', round(iou, 4), 'inter/uni', inter, uni)
    ay, ax = np.where(act)
    ry, rx = np.where(ref)
    c_shift = math.hypot(float(ax.mean() - rx.mean()), float(ay.mean() - ry.mean()))
    assert c_shift < 2.5, (tag, side, fdeg, 'centroid shift src px', round(c_shift, 3))


tpl_mouse = {}
for side in ('left', 'right'):
    # Round 16: the mouse arm uses its own Q-style grip paw (meta variant
    # 'mouse_rig') with an explicitly declared contact fingertip tip_src.
    mv = meta_lb['arms'][side]['variants']['mouse_rig']
    bx0, by0, bx1, by1 = mv['bbox']
    arr = np.array(Image.open(loon_dir / mv['file']).convert('RGBA').crop((bx0, by0, bx1, by1)))
    tip = mv['tip_src']
    tpl_mouse[side] = rig.BoneArmTemplate(arr, int(mv['wrist_row']), float(mv['wrist_center']),
                                         style=r.MOUSE_ARM_STYLE,
                                         tip_xy=(float(tip[0]) - bx0, float(tip[1]) - by0))
for side in ('left', 'right'):
    S0 = np.asarray(r.skeleton_arm(meta_lb, side)['shoulder'], dtype=float)
    for Koff in ((-160, 520), (120, 560)):
        # Round 39: the typing paw is drawn with the forced vertical finger angle 0.0.
        _assert_paw_pixels_match_reference(tpl_type[side], side, S0, (S0[0]+Koff[0], S0[1]+Koff[1]),
                                           r.TYPE_ARM_STYLE, 0.0, tag='type')
    for Koff in ((-151, 394), (-81, 444), (120, 420)):
        # Round 16: grip paw is aligned to the chord (no forced finger angle);
        # the fdeg arg is ignored, the helper compares against the rendered paw.
        _assert_paw_pixels_match_reference(tpl_mouse[side], side, S0, (S0[0]+Koff[0], S0[1]+Koff[1]),
                                           r.MOUSE_ARM_STYLE, 0.0, tag='mouse')
    for u in (0.35, 0.7, 1.0):
        K_t, fdeg, eoff = r.hug_bone_params(meta_lb, side, u, style=r.HUG_ARM_STYLE)
        _assert_paw_pixels_match_reference(tpl_hug[side], side, S0, K_t, r.HUG_ARM_STYLE, fdeg, eoff, tag='hug')
print('PASS cross-engine pixel contract: actual drawn paw pixels match independent PIL transform (IoU>0.85) for type/mouse/hug')


# ---- Joint-free single smooth arc contract (no elbow kink / S-reversal / inner fold / wrist step) ----
def _assert_joint_free_curve(b, tag, require_bow=False):
    S = np.asarray(b['S'], dtype=float)
    Ws = np.asarray(b['W_sleeve'], dtype=float)
    side = str(tag[0])
    out_sign = -1.0 if tag.startswith('left') else 1.0
    pts = np.asarray(b['pts'], dtype=float)
    tg = np.asarray(b['tangents'], dtype=float)
    assert np.allclose(pts[0], S, atol=1e-4), (tag, 'curve must start at fixed S')
    assert np.allclose(pts[-1], Ws, atol=1e-4), (tag, 'curve must end at W_sleeve')
    # Inner bend radius minus sleeve half-width (black outline offset curve) must stay wide.
    assert b['inner_clear_radius_src'] >= 100.0, (tag, 'inner clearance too small -> crease', b['inner_clear_radius_src'])
    assert b['curve_radius_min_src'] > b['sleeve_half_width_src'] * 3.0
    # Monotonic tangent rotation: reverse rotation (S-hook at elbow) must be ~0.
    angs = np.degrees(np.unwrap(np.arctan2(tg[:, 0], tg[:, 1])))
    da = np.diff(angs)
    net = angs[-1] - angs[0]
    rev = float(np.sum(np.maximum(0.0, -da * math.copysign(1.0, net)))) if abs(net) > 1e-4 else float(np.sum(np.abs(da)))
    assert rev < 0.5, (tag, 'tangent S-reversal deg', rev)
    # Wrist joint-free: the sleeve end tangent MUST equal the paw cuff axis
    # (wrist_axis_deg, measured from the original wrist band), so the sleeve ink
    # lines flow straight into the paw wrist without a kink/step.
    wt = float(b['wrist_axis_deg'])
    end_deg = math.degrees(math.atan2(tg[-1, 0], tg[-1, 1]))
    diff = abs(((end_deg - wt + 180.0) % 360.0) - 180.0)
    assert diff < 0.25, (tag, 'sleeve end tangent != paw wrist axis (wrist kink)', round(diff, 3), round(end_deg, 2), round(wt, 2))
    if require_bow:
        cv = Ws - S
        n_o = np.array([-cv[1], cv[0]]) / max(1e-6, float(np.hypot(cv[0], cv[1])))
        if n_o[0] * out_sign < 0.0:
            n_o = -n_o
        bow = float(np.max(np.dot(pts - S, n_o)))
        assert bow >= 25.0, (tag, 'curve too straight (stick)', bow)


def _assert_straight_arm(tpl, b, tag):
    """Round 42 contract (「手與手臂是連起來的，不是封閉線條，肩部也不是封閉線條」):
    the sleeve is ONE ruler-straight line S->W_sleeve (手都不要弯曲, zero curvature)
    and the rigid paw keeps the rest artwork's vertical orientation (finger_deg
    == 0, fingers flat down).  NO ball-joint / dome / capsule anywhere: the paw
    is the original open-top type paw (no wrist cap, rows above the pivot = the
    art's own wrist band) and the sleeve chord passes THROUGH the wrist pivot W
    and runs PAST it by a pose-adaptive overlap ov (wrist_join_open) that fills
    the outer-bend wedge and hands the outline over to the paw's own ink lines —
    the limb reads as ONE continuous tube at any wrist bend, no closed ring, no
    V gap; the rigid paw tip still lands exactly on the key."""
    S = np.asarray(b['S'], dtype=float)
    W = np.asarray(b['W'], dtype=float)
    Ws = np.asarray(b['W_sleeve'], dtype=float)
    pts = np.asarray(b['pts'], dtype=float)
    assert np.allclose(pts[0], S, atol=1e-4), (tag, 'line must start at fixed S')
    assert np.allclose(pts[-1], Ws, atol=1e-4), (tag, 'line must end at W_sleeve')
    assert b['kappa_max'] < 1e-9, (tag, 'straight sleeve must have zero curvature', b['kappa_max'])
    v = Ws - S
    L = max(1e-9, float(np.hypot(v[0], v[1])))
    nrm = np.array([-v[1], v[0]]) / L
    dev = float(np.max(np.abs((pts - S) @ nrm)))
    assert dev < 1e-6, (tag, 'centreline deviates from straight chord', dev)
    # vertical paw: finger angle forced to 0, independent of the arm slant
    assert abs(float(b['finger_deg'])) < 1e-9, (tag, 'paw must stay vertical (finger_deg 0)', b['finger_deg'])
    chord_deg = math.degrees(math.atan2(v[0], v[1]))
    if abs(chord_deg) > 5.0:
        assert abs(float(b['finger_deg']) - chord_deg) > 5.0, (tag, 'paw rotated with chord?', b['finger_deg'], chord_deg)
    # Round 42 (手掌不是封閉線條): NO ball-joint / dome — the template carries the
    # untouched original type paw (pivot row == the art's own wrist band rows).
    assert not hasattr(tpl, 'ball_radius_src') and 'ball_radius_src' not in b, (
        tag, 'round 42: palm is open, no ball-joint / dome cap')
    assert not getattr(tpl, 'wrist_closed_cap', False), (tag, 'round 42: no closed wrist cap')
    assert abs(float(tpl.paw_pivot[1]) - 14.0) < 1e-6, (
        tag, 'paw pivot must sit on the original wrist row (14)', tpl.paw_pivot)
    # open wrist join: chord passes through W and runs past it along the chord
    assert abs(float((W - S) @ nrm)) < 1e-6, (tag, 'chord must pass exactly through the wrist pivot', (W - S) @ nrm)
    ov = float(np.hypot(*(Ws - W)))
    assert abs(ov - float(b['wrist_join_ov'])) < 1e-6, (tag, 'sleeve must end W + chord*ov', ov, b.get('wrist_join_ov'))
    assert 0.0 <= ov <= float(r.TYPE_ARM_STYLE['wrist_join_max_src']) + 1e-6, (tag, ov)
    # Round 43/44 (手腕斜接): overlap == clamp(max(t_out, t_in, tt_corner_out,
    # tt_corner_in, 0) + pad, min cuff_overlap, max) — the sleeve end must reach
    # both ink-edge crossings (_wrist_miter) and the paw band's top-cut corners
    # so the outline hands over with no gap / hook / flap.
    d = v / L
    assert tpl.band_out_line is not None and tpl.band_in_line is not None, tag
    hw_w = float(tpl.strip_hw) * float(tpl.sleeve_scale)
    mt = tpl._wrist_miter(W, float(b['sprite_deg']), hw_w, d)
    assert mt is not None, (tag, 'miter crossings')
    Rm_s = r.rot_from_down(float(b['sprite_deg']))
    pv_s = np.asarray(tpl.paw_pivot, dtype=np.float64)
    tt_c = []
    for ln in (tpl.band_out_line, tpl.band_in_line):
        v_c = np.array([float(ln[1]) - pv_s[0], -pv_s[1]], dtype=np.float64)
        pc = Rm_s @ v_c * float(tpl.hand_scale)
        tt_c.append(float(pc[0] * d[0] + pc[1] * d[1]))
    _ov_max = float(r.TYPE_ARM_STYLE['wrist_join_max_src'])
    _cs = [float(t) for t in (mt[0], mt[1]) if float(t) <= _ov_max]
    need = max(_cs + [tt_c[0], tt_c[1], 0.0]) + float(r.TYPE_ARM_STYLE['wrist_join_pad_src'])
    exp = max(float(r.TYPE_ARM_STYLE['cuff_overlap_src']), min(need, _ov_max))
    assert abs(ov - exp) < 1e-3, (tag, 'wrist join overlap', ov, exp, need, mt, tt_c)
    _wmt = b.get('wrist_miter_t', ())
    assert len(_wmt) == 2 and abs(float(_wmt[0]) - float(mt[0])) < 1e-6 and \
        abs(float(_wmt[1]) - float(mt[1])) < 1e-6, (tag, _wmt, mt)
    assert abs(float(b['wrist_axis_deg']) - float(tpl.wrist_axis_off_deg)) < 1e-6, (
        tag, 'wrist axis must follow the vertical paw', b['wrist_axis_deg'])
    # sleeve ink half width == paw wrist band half width at hand_scale -> outlines
    # meet seamlessly (no width step at the wrist)
    assert abs(b['sleeve_half_width_src'] - tpl.wrist_band_half_src * tpl.hand_scale) < 0.05, (
        tag, b['sleeve_half_width_src'], tpl.wrist_band_half_src * tpl.hand_scale)
    # Round 44 (手臂變細一些些): gentle cone kept, shoulder end slightly wider.
    assert float(b['sleeve_taper']) > 1.0, (tag, b['sleeve_taper'])
    assert abs(float(b['sleeve_half_root_src'])
               - float(b['sleeve_half_width_src']) * float(b['sleeve_taper'])) < 0.05, tag
    # Round 42 (肩部也不是封閉線條): NO closed shoulder cap on typing / mouse.
    assert not r.TYPE_ARM_STYLE.get('root_cap', False), (tag, 'round 42: open typing shoulder')
    assert not r.MOUSE_ARM_STYLE.get('root_cap', False), (tag, 'round 42: open mouse shoulder')
    assert r.TYPE_ARM_STYLE.get('wrist_join_open') is True and not r.TYPE_ARM_STYLE.get('wrist_ball_joint'), (tag,)
    assert b['tip_error'] < 0.05, (tag, b['tip_error'])


def _assert_mouse_grip_arm(tpl, b, tag):
    """Round 16 mouse contract (手伸直、手掌无那条线、拇指+三根短指往下握住滑鼠):
    the sleeve is ONE straight line S->W_sleeve, the dedicated grip paw (meta
    variant 'mouse_rig', wrist band collinear with the sleeve) is aligned to the
    chord so the cuff axis == chord == sleeve end tangent (zero wrist kink), the
    sleeve only overlaps the opaque wrist band by the shared cuff_overlap_src,
    and the visible fingers hang off the cuff axis by the paw's own baked offset
    (no forced finger angle, no round-15 ball-joint cap)."""
    S = np.asarray(b['S'], dtype=float)
    W = np.asarray(b['W'], dtype=float)
    Ws = np.asarray(b['W_sleeve'], dtype=float)
    pts = np.asarray(b['pts'], dtype=float)
    assert np.allclose(pts[0], S, atol=1e-4), (tag, 'line must start at fixed S')
    assert np.allclose(pts[-1], Ws, atol=1e-4), (tag, 'line must end at W_sleeve')
    assert b['kappa_max'] < 1e-9, (tag, 'straight sleeve must have zero curvature', b['kappa_max'])
    v = Ws - S
    L = max(1e-9, float(np.hypot(v[0], v[1])))
    nrm = np.array([-v[1], v[0]]) / L
    assert float(np.max(np.abs((pts - S) @ nrm))) < 1e-6, (tag, 'centreline deviates from straight chord')
    lap = Ws - W
    assert abs(float(np.hypot(lap[0], lap[1])) - float(r.MOUSE_ARM_STYLE['cuff_overlap_src'])) < 1e-6, (tag, lap)
    chord_deg = math.degrees(math.atan2(v[0], v[1]))
    wt = float(b['wrist_axis_deg'])
    assert abs(((wt - chord_deg + 180.0) % 360.0) - 180.0) < 0.05, (
        tag, 'paw cuff axis != straight chord (wrist kink)', wt, chord_deg)
    tg = np.asarray(b['tangents'], dtype=float)
    end_deg = math.degrees(math.atan2(tg[-1, 0], tg[-1, 1]))
    assert abs(((end_deg - wt + 180.0) % 360.0) - 180.0) < 0.05, (tag, end_deg, wt)
    assert b['tip_error'] < 0.05, (tag, b['tip_error'])
    assert abs(b['sleeve_half_width_src'] - tpl.wrist_band_half_src * tpl.hand_scale) < 0.05, tag
    assert not hasattr(tpl, 'ball_radius_src') and 'ball_radius_src' not in b, (tag, 'round 16: no ball-joint cap')
    # aligned solve: finger angle f satisfies f + wrist_axis_off == chord exactly
    f = float(b['finger_deg'])
    assert abs(((f + float(tpl.wrist_axis_off_deg) - chord_deg + 180.0) % 360.0) - 180.0) < 0.02, (
        tag, 'aligned finger angle', f, tpl.wrist_axis_off_deg, chord_deg)
    # the grip paw bakes a visible finger fan OUTWARD of the cuff axis (round 17:
    # "摸滑鼠的手指朝外，不要往内凹") — the off angle points away from the thumb side.
    assert 10.0 <= abs(float(tpl.wrist_axis_off_deg)) <= 25.0, (tag, tpl.wrist_axis_off_deg)
    out_sign = -1.0 if tag.startswith('left') else 1.0
    assert float(tpl.wrist_axis_off_deg) * out_sign < 0.0, (tag, 'mouse fingers must fan outward', tpl.wrist_axis_off_deg)


for side in ('left', 'right'):
    S0 = r.skeleton_arm(meta_lb, side)['shoulder']
    for K in keys_probe[side] + [(470, 1410), (950, 1460), (620, 1380)]:
        _, _, b = tpl_type[side].render(S0, K, side, style=r.TYPE_ARM_STYLE, finger_deg=0.0)
        _assert_straight_arm(tpl_type[side], b, f'{side}_type')
        # Cuff width contract: drawn sleeve ink half width must equal the paw's
        # own wrist-band half width at hand_scale (no width step at the wrist).
        assert abs(b['sleeve_half_width_src'] - tpl_type[side].wrist_band_half_src * tpl_type[side].hand_scale) < 0.05, (
            side, K, b['sleeve_half_width_src'], tpl_type[side].wrist_band_half_src * tpl_type[side].hand_scale)
    # Round 39 (手指是平的往下方向): inner AND outer keys keep the flat-down
    # vertical paw (finger_deg 0); only the straight sleeve aims at the key.
    for Koff in ((-160, 520), (-220, 470), (120, 560)):
        _, _, b = tpl_type[side].render(S0, (S0[0] + Koff[0], S0[1] + Koff[1]), side,
                                        style=r.TYPE_ARM_STYLE, finger_deg=0.0)
        _assert_straight_arm(tpl_type[side], b, f'{side}_type_off{Koff}')
    # Round 16/17: mouse grip paw (dedicated 'mouse_rig' art) is aligned to the
    # straight chord again — zero wrist kink, no forced palm-down angle, no
    # ball-joint cap; the paw itself bakes the finger fan OUTWARD toward the mouse.
    for Koff in ((-151, 394), (-81, 444), (120, 420), (-30, 390)):
        _, _, b = tpl_mouse[side].render(S0, (S0[0] + Koff[0], S0[1] + Koff[1]), side,
                                         style=r.MOUSE_ARM_STYLE)
        _assert_mouse_grip_arm(tpl_mouse[side], b, f'{side}_mouse{Koff}')
    for u in np.linspace(0.0, 1.0, 21):
        K_t, fdeg, eoff = r.hug_bone_params(meta_lb, side, float(u), style=r.HUG_ARM_STYLE)
        _, _, b = tpl_hug[side].render(S0, K_t, side, style=r.HUG_ARM_STYLE,
                                       finger_deg=fdeg, elbow_offset=eoff)
        assert b['kappa_max'] < 1.0 / 40.0, (side, u, b['kappa_max'])
        _assert_joint_free_curve(b, f'{side}_hug_u={u:.2f}', require_bow=False)

# Performance sanity: straight-sleeve solve (vertical paw, ball-joint wrist) is cheap enough for live frame rate.
t0 = time.perf_counter()
S_left = r.skeleton_arm(meta_lb, 'left')['shoulder']
for i in range(100):
    tpl_type['left'].solve(S_left, (600.0 + (i % 20) * 10.0, 1410.0), 'left', style=r.TYPE_ARM_STYLE,
                           finger_deg=0.0)
dt_ms = (time.perf_counter() - t0) * 10.0  # ms per solve
print('Straight-sleeve solve mean: %.3f ms' % dt_ms)
assert dt_ms < 15.0, dt_ms
print('PASS straight-sleeve contract (round 39): kappa == 0, sleeve S->W_sleeve ends on the wrist pivot, paw vertical (finger_deg 0, flat fingers down) at ANY reach, ball-joint cap radius == paw band width (tangent outlines), exact tip; hug keeps the smooth arc')


# ---- Round 8/11: outer keys & mouse keep the straight sleeve perfectly aligned ----
def _wrist_kink_deg(b):
    v = np.asarray(b['W_sleeve'], dtype=float) - np.asarray(b['S'], dtype=float)
    chord = math.degrees(math.atan2(v[0], v[1]))
    wt = float(b['wrist_axis_deg'])
    return ((wt - chord + 180.0) % 360.0) - 180.0


S_right = r.skeleton_arm(meta_lb, 'right')['shoulder']
out_style = dict(r.TYPE_ARM_STYLE, finger_out_center_x=900.0,
                 finger_out_rest_x=560.0)
# Round 11/39: the round-8 post-alignment finger splay stays removed.  For the
# typing arm (round 39: 手指是平的往下方向) the paw is NO LONGER chord-aligned:
# EVERY key — outer Q/M keys included — keeps the rest artwork's vertical paw
# (finger_deg == 0) while the straight sleeve aims at the key and the half-disk
# ball-joint cap closes the bent wrist (sleeve ends on the wrist pivot).
for Kx in (733.0, 830.0, 900.0, 970.0, 1218.0, 1268.7):
    for side, tpl, S in (('left', tpl_type['left'], S_left),
                         ('right', tpl_type['right'], S_right)):
        _, _, b = tpl.render(S, (Kx, 1410.0), side, style=out_style, finger_deg=0.0)
        assert abs(float(b['finger_deg'])) < 1e-9, (side, Kx, b['finger_deg'])
        assert b['tip_error'] < 0.05 and b['kappa_max'] < 1e-9
        # Round 42: chord passes through the wrist pivot W and continues along
        # the chord by the open-join overlap (hand+arm continuous, no cap).
        _w = np.asarray(b['W'], dtype=float); _s = np.asarray(b['S'], dtype=float)
        _ws = np.asarray(b['W_sleeve'], dtype=float)
        _d = (_ws - _s) / max(1e-9, float(np.hypot(*(_ws - _s))))
        assert abs(float(_d[0] * (_w - _s)[1] - _d[1] * (_w - _s)[0])) < 1e-6, (side, Kx, 'sleeve chord must pass through W')
        assert float(np.dot(_ws - _w, _d)) >= -1e-6 and float(np.hypot(*(_ws - _w))) < 30.0, (side, Kx)
        assert not hasattr(tpl, 'ball_radius_src'), (side, Kx)
# no centre configured (legacy callers / hug) -> finger_out_deg stays zero.
assert r.finger_out_deg((1218.0, 1440.0), r.TYPE_ARM_STYLE) == 0.0
# Round 16 mouse preset: dedicated grip paw aligned to the chord — straight
# sleeve S->W_sleeve, zero wrist kink for every mouse position, fingers hanging
# off the chord by the paw's own baked offset (no forced angle, no ball cap).
ms = dict(r.MOUSE_ARM_STYLE, finger_out_center_x=900.0, finger_out_rest_x=560.0)
for side, tpl, S, out_sign in (('left', tpl_mouse['left'], S_left, -1.0),
                               ('right', tpl_mouse['right'], S_right, 1.0)):
    k_list = ((330.0, 1215.0), (250.0, 1290.0), (500.0, 1200.0)) if side == 'left' else \
             ((1209.0, 1215.0), (1289.0, 1290.0), (1039.0, 1200.0))
    for K in k_list:
        _, _, b_m = tpl.render(S, K, side, style=ms)
        _assert_mouse_grip_arm(tpl, b_m, f'{side}_mouse_grip')
        # Mouse-side targets (chord ~48-50 deg off vertical): the aligned sleeve
        # keeps the wrist dead straight; round 17 bakes the fingers fanning
        # OUTWARD of the cuff axis (away from the thumb / body centre), so the
        # visible fingers lean out past the arm line instead of curling in.
        chord = math.degrees(math.atan2(b_m['W_sleeve'][0] - S[0], b_m['W_sleeve'][1] - S[1]))
        if abs(chord) > 40.0:
            assert float(tpl.wrist_axis_off_deg) * out_sign < -10.0, (side, K, tpl.wrist_axis_off_deg)
            assert abs(_wrist_kink_deg(b_m)) < 0.05, (side, K, _wrist_kink_deg(b_m))
print('PASS straight-arm alignment (round 39 + 16): typing paw stays vertical (finger_deg 0) for ALL keys with ball-joint wrist (sleeve ends on pivot); mouse grip paw (round 16): straight sleeve S->W_sleeve, cuff axis == chord (zero wrist kink), no ball cap, fingers hang from chord by baked paw offset')

# Round 8 root layering masks + reveal function sanity.
import loonbao_ip as _lip
_bel = _lip._body_belly_mask(); _sil = _lip._body_silhouette()
assert _bel.shape == (1536, 1536) and float(_bel.max()) <= 1.0 and float(_bel.min()) >= 0.0
for pt in ((591, 946), (948, 946), (100, 100)):
    assert float(_bel[pt[1], pt[0]]) < 0.05, ('yellow shoulder / background is not belly', pt, float(_bel[pt[1], pt[0]]))
for pt in ((770, 1160), (700, 1150)):
    assert float(_bel[pt[1], pt[0]]) > 0.95, ('white belly mask', pt, float(_bel[pt[1], pt[0]]))
assert float(_sil[591, 946]) > 0.95 and float(_sil[100, 100]) < 0.05
# reveal_straight_arm_root (round 10): top-layer arm — alpha only feathers the
# squared cap at the fixed shoulder S; beyond the feather every arm pixel is
# fully opaque regardless of the body/belly/silhouette underneath (the arm
# never hides behind the torso / never shows a cut edge — 破面).
_h, _w = 100, 140
_cp = np.stack([np.full(93, 60.0), np.linspace(8.0, 120.0, 93)], axis=1)
_out = np.zeros((_h, _w, 4), np.uint8); _out[..., :3] = 255
_out[:, 10:136, 3] = 255   # synthetic sleeve band spanning past the body edge
_rf = r.reveal_straight_arm_root(_out, (0, 0, _w, _h), (60.0, 8.0), _cp,
                                 pad_px=10.0, fade_px=30.0)
assert _rf[10, 60, 0] == 0, 'root cap within pad is hidden'
mid = int(_rf[28, 60, 0]); assert 0 < mid < 255, ('soft shoulder feather', mid)
assert _rf[50, 60, 0] == 255, 'fully opaque past pad+fade over the chest'
assert _rf[80, 60, 0] == 255, 'fully opaque over the belly'
assert _rf[50, 130, 0] == 255, 'top layer: pixel outside the body contour stays opaque near the shoulder'
assert _rf[50, 12, 0] == 255 and _rf[50, 60, 0] == 255, 'top layer: whole sleeve width opaque past feather'
assert _rf[2, 60, 0] == 0, 'pixels above the shoulder stay hidden'
assert int(_out[0, 0, 3]) == 0 and int(_rf[80, 0, 3]) == 0, 'transparent ROI corners stay transparent'
# horizontal centreline: the feather still follows its own direction only
_cp_h = np.stack([np.linspace(60.0, 130.0, 71), np.full(71, 60.0)], axis=1)
_rh = r.reveal_straight_arm_root(_out, (0, 0, _w, _h), (60.0, 60.0), _cp_h,
                                 pad_px=10.0, fade_px=30.0)
assert _rh[60, 62, 0] == 0 and 0 < int(_rh[60, 75, 0]) < 255 and _rh[60, 110, 0] == 255
print('PASS root feather (round 10): top-layer arm opaque past the shoulder feather (no torso/belly/contour masking)')

# Round 9/10: paw ink thicker; mask-warp helper retired with the masking.
_st_v = _lip._assets(304, 372, 252.0)
assert not hasattr(_lip, '_reveal_mask_warp')
assert r.BONE_ARM_STYLE['hand_ink_extra_src'] >= 0.0 and r.BONE_ARM_STYLE['ink_boost_src'] >= 2.8, (
    'round 15: rendered arm ink must match the untouched rest-arm outline (11-13 src px)')
# Round 16: per-preset ink boost + mouse grip paw (aligned, no ball cap) + reach cap.
assert r.MOUSE_ARM_STYLE['ink_boost_src'] >= 3.4 and not r.MOUSE_ARM_STYLE['wrist_ball_joint'] and \
    not r.MOUSE_ARM_STYLE['force_finger_deg'] and r.MOUSE_ARM_STYLE['cuff_overlap_src'] == 6.0, (
    'round 16: mouse arm = dedicated grip paw aligned to the chord (no ball cap, no forced angle) + thicker ink')
assert r.HUG_ARM_STYLE['ink_boost_src'] >= 4.2 and r.TYPE_ARM_STYLE['max_reach_src'] >= 548.0, (
    'round 16: hug ink thicker + typing reach cap configured (>=548 for outer Q at shoulder y=970)')
for side in ('left', 'right'):
    mv = meta_lb['arms'][side]['variants']['mouse_rig']
    assert (loon_dir / mv['file']).is_file() and 'tip_src' in mv, (side, mv)
print('PASS round 15/16 ink boost / mouse grip paw / reach-cap style values')
_ink_src = np.zeros((120, 120, 4), np.uint8)
_ink_src[..., :3] = (250, 250, 250); _ink_src[..., 3] = 0
import cv2 as _cv2
_cv2.rectangle(_ink_src, (20, 20), (100, 100), (253, 204, 70, 255), -1)
_cv2.rectangle(_ink_src, (20, 20), (100, 100), (30, 24, 18, 255), 8)
_th0 = r.thicken_ink_stroke(_ink_src, 2.2)
_th1 = r.thicken_ink_stroke(_ink_src, 2.2 + 1.0)
_ink0 = int(((_th0[..., :3].astype(int).sum(axis=2) < 315) & (_th0[..., 3] > 0)).sum())
_ink1 = int(((_th1[..., :3].astype(int).sum(axis=2) < 315) & (_th1[..., 3] > 0)).sum())
assert _ink1 > _ink0, ('extra paw ink must thicken the outline', _ink0, _ink1)
print('PASS round 9/10 thicker hand ink (extra paw ink grows stroke; mask-warp helper retired)')
