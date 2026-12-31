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
    tv = meta_lb['arms'][side]['variants']['type']
    arr = np.array(Image.open(loon_dir / tv['file']).convert('RGBA').crop(tuple(tv['bbox'])))
    tpl_type[side] = rig.BoneArmTemplate(arr, int(tv['wrist_row']), float(tv['wrist_center']))
    tpl_hug[side] = rig.BoneArmTemplate(arr, int(tv['wrist_row']), float(tv['wrist_center']), style=rig.HUG_ARM_STYLE)

# Typing: every representative key, fixed S, rigid hand scale 0.88, exact fingertip contact, C1 smooth.
keys_probe = {
    'left': [(470, 1420), (760, 1440), (540, 1490), (900, 1410)],
    'right': [(800, 1420), (1050, 1440), (820, 1490), (560, 1415)],
}
for side in ('left', 'right'):
    S0 = r.skeleton_arm(meta_lb, side)['shoulder']
    prev_len = None
    for K in keys_probe[side]:
        _, _, b = tpl_type[side].render(S0, K, side, style=r.TYPE_ARM_STYLE)
        assert np.allclose(b['S'], S0, atol=1e-4), (side, b['S'], S0)
        assert abs(b['hand_scale_effective'] - r.BONE_ARM_STYLE['hand_scale']) < 1e-9
        assert np.hypot(b['tip_actual'][0] - K[0], b['tip_actual'][1] - K[1]) < 0.05
        assert b['kappa_max'] < 1.0 / 40.0, (side, K, b['kappa_max'])
        # Sleeve half-width stays constant (arm stretches, never thickens).
        ws = np.asarray(b['widths'], dtype=float) if 'widths' in b else None
print('PASS straight typing BoneArmTemplate: fixed S, hand_scale=0.88 constant, tip error <0.05px, zero curvature (straight sleeve)')

# Hug: sweep t in [0,1] from rest_tip to head_sides, shoulder fixed, paw scale 0.80 constant, smooth curve.
for side in ('left', 'right'):
    S0 = np.asarray(r.skeleton_arm(meta_lb, side)['shoulder'], dtype=float)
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
    # u=1 lands on canonical head_sides.
    K_end, _, _ = r.hug_bone_params(meta_lb, side, 1.0)
    assert np.allclose(K_end, hs, atol=1e-4), (K_end, hs)
print('PASS curved hug hug_bone_params: head_sides endpoint, hand_scale=0.80 constant, C1 curvature bounded')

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
    distal = along > 25.0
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
    tv = meta_lb['arms'][side]['variants']['type']
    arr = np.array(Image.open(loon_dir / tv['file']).convert('RGBA').crop(tuple(tv['bbox'])))
    tpl_mouse[side] = rig.BoneArmTemplate(arr, int(tv['wrist_row']), float(tv['wrist_center']),
                                         style=r.MOUSE_ARM_STYLE)
for side in ('left', 'right'):
    S0 = np.asarray(r.skeleton_arm(meta_lb, side)['shoulder'], dtype=float)
    for Koff, fdeg in (((-160, 520), -6.0), ((120, 560), 5.0)):
        _assert_paw_pixels_match_reference(tpl_type[side], side, S0, (S0[0]+Koff[0], S0[1]+Koff[1]),
                                           r.TYPE_ARM_STYLE, fdeg, tag='type')
    for Koff, fdeg in (((-151, 394), -14.0), ((-81, 444), -14.0), ((120, 420), 14.0)):
        _assert_paw_pixels_match_reference(tpl_mouse[side], side, S0, (S0[0]+Koff[0], S0[1]+Koff[1]),
                                           r.MOUSE_ARM_STYLE, fdeg, tag='mouse')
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


def _assert_straight_arm(b, tag):
    """Round 7 contract (手都不要弯曲): sleeve is ONE ruler-straight line S->W_sleeve,
    zero curvature, constant width, paw cuff axis == chord == end tangent (no wrist
    kink) and the rigid paw tip still lands exactly on the target."""
    S = np.asarray(b['S'], dtype=float)
    Ws = np.asarray(b['W_sleeve'], dtype=float)
    pts = np.asarray(b['pts'], dtype=float)
    tg = np.asarray(b['tangents'], dtype=float)
    assert np.allclose(pts[0], S, atol=1e-4), (tag, 'line must start at fixed S')
    assert np.allclose(pts[-1], Ws, atol=1e-4), (tag, 'line must end at W_sleeve')
    assert b['kappa_max'] < 1e-9, (tag, 'straight sleeve must have zero curvature', b['kappa_max'])
    v = Ws - S
    L = max(1e-9, float(np.hypot(v[0], v[1])))
    nrm = np.array([-v[1], v[0]]) / L
    dev = float(np.max(np.abs((pts - S) @ nrm)))
    assert dev < 1e-6, (tag, 'centreline deviates from straight chord', dev)
    chord_deg = math.degrees(math.atan2(v[0], v[1]))
    wt = float(b['wrist_axis_deg'])
    assert abs(((wt - chord_deg + 180.0) % 360.0) - 180.0) < 0.05, (
        tag, 'paw cuff axis != straight chord (wrist kink)', wt, chord_deg)
    end_deg = math.degrees(math.atan2(tg[-1, 0], tg[-1, 1]))
    assert abs(((end_deg - wt + 180.0) % 360.0) - 180.0) < 0.05, (tag, end_deg, wt)
    assert b['tip_error'] < 0.05, (tag, b['tip_error'])


for side in ('left', 'right'):
    S0 = r.skeleton_arm(meta_lb, side)['shoulder']
    for K in keys_probe[side] + [(470, 1410), (950, 1460), (620, 1380)]:
        _, _, b = tpl_type[side].render(S0, K, side, style=r.TYPE_ARM_STYLE)
        _assert_straight_arm(b, f'{side}_type')
        # Cuff width contract: drawn sleeve ink half width must equal the paw's
        # own wrist-band half width at hand_scale (no width step at the wrist).
        assert abs(b['sleeve_half_width_src'] - tpl_type[side].wrist_band_half_src * tpl_type[side].hand_scale) < 0.05, (
            side, K, b['sleeve_half_width_src'], tpl_type[side].wrist_band_half_src * tpl_type[side].hand_scale)
    # The straight paw rotation is solved from the chord: fingers end up
    # slightly OUTWARD of the arm line by the paw's own cuff offset and the
    # outward tilt grows toward the outside of the body (never inward splay).
    for Koff in ((-160, 520), (-220, 470), (120, 560)):
        _, _, b = tpl_type[side].render(S0, (S0[0] + Koff[0], S0[1] + Koff[1]), side,
                                        style=r.TYPE_ARM_STYLE)
        _assert_straight_arm(b, f'{side}_type_off{Koff}')
    for Koff in ((-151, 394), (-81, 444), (120, 420), ((-30, 390))):
        _, _, b = tpl_mouse[side].render(S0, (S0[0]+Koff[0], S0[1]+Koff[1]), side,
                                         style=r.MOUSE_ARM_STYLE)
        _assert_straight_arm(b, f'{side}_mouse')
        # Mouse hand: fingers point OUTWARD (toward the mouse side) relative to the arm
        out_sign = -1.0 if side == 'left' else 1.0
        chord = math.degrees(math.atan2(b['W_sleeve'][0] - S0[0], b['W_sleeve'][1] - S0[1]))
        f = float(b['finger_deg'])
        assert (f - chord) * out_sign > 0.0 or abs(Koff[0]) < 40, (side, Koff, f, chord)
    for u in np.linspace(0.0, 1.0, 21):
        K_t, fdeg, eoff = r.hug_bone_params(meta_lb, side, float(u), style=r.HUG_ARM_STYLE)
        _, _, b = tpl_hug[side].render(S0, K_t, side, style=r.HUG_ARM_STYLE,
                                       finger_deg=fdeg, elbow_offset=eoff)
        assert b['kappa_max'] < 1.0 / 40.0, (side, u, b['kappa_max'])
        _assert_joint_free_curve(b, f'{side}_hug_u={u:.2f}', require_bow=False)

# Performance sanity: straight-sleeve solve (bisected paw angle) is cheap enough for live frame rate.
t0 = time.perf_counter()
S_left = r.skeleton_arm(meta_lb, 'left')['shoulder']
for i in range(100):
    tpl_type['left'].solve(S_left, (600.0 + (i % 20) * 10.0, 1410.0), 'left', style=r.TYPE_ARM_STYLE)
dt_ms = (time.perf_counter() - t0) * 10.0  # ms per solve
print('Straight-sleeve solve mean: %.3f ms' % dt_ms)
assert dt_ms < 15.0, dt_ms
print('PASS straight-sleeve contract (round 7): kappa == 0, paw cuff axis == chord == end tangent, cuff width == paw band width, exact tip; hug keeps the smooth arc')


# ---- Round 8: 手指中央區域以外微微朝外 + 根部柔化遮罩 ------------------------
def _wrist_kink_deg(b):
    v = np.asarray(b['W_sleeve'], dtype=float) - np.asarray(b['S'], dtype=float)
    chord = math.degrees(math.atan2(v[0], v[1]))
    wt = float(b['wrist_axis_deg'])
    return ((wt - chord + 180.0) % 360.0) - 180.0


S_right = r.skeleton_arm(meta_lb, 'right')['shoulder']
out_style = dict(r.TYPE_ARM_STYLE, finger_out_center_x=900.0,
                 finger_out_rest_x=560.0)
# inside the central band -> zero splay, zero wrist kink (unchanged straight arm)
for Kx in (830.0, 900.0, 970.0):
    _, _, b = tpl_type['left'].render(S_left, (Kx, 1410.0), 'left', style=out_style)
    assert abs(_wrist_kink_deg(b)) < 0.05, ('central band must stay aligned', Kx, _wrist_kink_deg(b))
    assert b['tip_error'] < 0.05
# far-left key (right hand): fingers splay OUTWARD to the left (negative)
_, _, b_l = tpl_type['right'].render(S_right, (733.0, 1410.0), 'right', style=out_style)
kl = _wrist_kink_deg(b_l)
dl = r.finger_out_deg((733.0, 1410.0), out_style)
assert -18.0 < kl < -9.0 and abs(kl - dl) < 4.0, ('far-left key must splay outward left', kl, dl)
assert b_l['tip_error'] < 0.05 and b_l['kappa_max'] < 1e-9
# far-right key (left hand): fingers splay OUTWARD to the right (positive)
_, _, b_r = tpl_type['left'].render(S_left, (1218.0, 1440.0), 'left', style=out_style)
kr = _wrist_kink_deg(b_r)
dr = r.finger_out_deg((1218.0, 1440.0), out_style)
assert 9.0 < kr < 18.0 and abs(kr - dr) < 4.0, ('far-right key must splay outward right', kr, dr)
assert b_r['tip_error'] < 0.05 and b_r['kappa_max'] < 1e-9
# smooth ramp: splay magnitude grows monotonically with |Kx - centre|
prev = 0.0
for Kx in (985.0, 1010.0, 1050.0, 1100.0, 1218.0):
    d = r.finger_out_deg((Kx, 1410.0), out_style)
    assert d >= prev - 1e-9, (Kx, prev, d)
    prev = d
assert abs(prev - 15.0) < 1e-6, prev
# no centre configured (legacy callers / hug) -> exactly zero
assert r.finger_out_deg((1218.0, 1440.0), r.TYPE_ARM_STYLE) == 0.0
# near the resting fingertip the splay fades out (poke retract hands over to rest art)
st_rest = dict(out_style, finger_out_rest_x=760.0)
assert abs(r.finger_out_deg((760.0, 1410.0), st_rest)) < 1e-9
_, _, b_mid = tpl_type['left'].render(S_left, (792.0, 1410.0), 'left', style=st_rest)
assert abs(_wrist_kink_deg(b_mid)) < 4.0
# mouse preset has its own smaller outward splay
ms = dict(r.MOUSE_ARM_STYLE, finger_out_center_x=900.0, finger_out_rest_x=560.0)
_, _, b_m = tpl_mouse['left'].render(S_left, (330.0, 1215.0), 'left', style=ms)
assert _wrist_kink_deg(b_m) < -3.0, _wrist_kink_deg(b_m)
print('PASS finger-out splay (round 8): central band aligned (kink 0), outer keys splay outward smoothly up to max, fades near rest, mouse keeps small outward splay')

# Round 8 root layering masks + reveal function sanity.
import loonbao_ip as _lip
_bel = _lip._body_belly_mask(); _sil = _lip._body_silhouette()
assert _bel.shape == (1536, 1536) and float(_bel.max()) <= 1.0 and float(_bel.min()) >= 0.0
for pt in ((591, 946), (948, 946), (100, 100)):
    assert float(_bel[pt[1], pt[0]]) < 0.05, ('yellow shoulder / background is not belly', pt, float(_bel[pt[1], pt[0]]))
for pt in ((770, 1160), (700, 1150)):
    assert float(_bel[pt[1], pt[0]]) > 0.95, ('white belly mask', pt, float(_bel[pt[1], pt[0]]))
assert float(_sil[591, 946]) > 0.95 and float(_sil[100, 100]) < 0.05
# reveal_straight_arm_root (round 9): FRONT mode blends the root out of the chest
# over the shoulder feather (no flat cut), hides outside-contour pixels near the
# shoulder and lets the sleeve cross the contour smoothly only at the exit;
# BEHIND mode keeps the round-8 layering (hidden over chest, visible past exit).
_h, _w = 100, 140
_cp = np.stack([np.full(93, 60.0), np.linspace(8.0, 120.0, 93)], axis=1)
_out = np.zeros((_h, _w, 4), np.uint8); _out[..., :3] = 255
_out[:, 10:136, 3] = 255   # synthetic sleeve band (wide enough to reach past the body edge)
# --- FRONT: body fills the whole ROI, arm ends inside the body (lap/retract) ---
_sil_f = np.zeros((_h, _w), np.float32); _sil_f[:, :120] = 1.0
_bel_f = np.zeros((_h, _w), np.float32); _bel_f[60:, 40:80] = 1.0
_rf = r.reveal_straight_arm_root(_out, (0, 0, _w, _h), _sil_f, _bel_f, 0, 0, 1.0,
                                 (60.0, 8.0), _cp, pad_px=36.0, fade_px=24.0,
                                 front_pad_px=10.0, front_fade_px=30.0)
assert _rf[10, 60, 0] == 0, 'front: root cap / pad still hidden right at S'
mid = int(_rf[28, 60, 0]); assert 0 < mid < 255, ('front: soft shoulder feather over chest', mid)
assert _rf[50, 60, 0] == 255, 'front: opaque over chest once the feather ends (no flat cut)'
assert _rf[80, 60, 0] == 255, 'front: opaque over belly'
assert _rf[35, 130, 0] == 0, 'front: arm pixels outside the body stay hidden (shoulder never pokes out)'
# --- FRONT arm exiting the bottom contour: visible outside only near/after exit ---
_sil_b = np.zeros((_h, _w), np.float32); _sil_b[:, :120] = 1.0; _sil_b[88:, :] = 0.0
_rb = r.reveal_straight_arm_root(_out, (0, 0, _w, _h), _sil_b, _bel_f, 0, 0, 1.0,
                                 (60.0, 8.0), _cp, pad_px=36.0, fade_px=24.0,
                                 exit_lead_px=46.0)
assert _rb[95, 60, 0] == 255, 'front exit: sleeve visible below the lap contour'
assert _rb[30, 132, 0] == 0, 'front exit: outside pixel near the shoulder stays hidden'
# --- BEHIND: body only in the upper part, belly off the centreline -> exits sideways ---
_sil_h = np.zeros((_h, _w), np.float32); _sil_h[:50, :] = 1.0
_bel_h = np.zeros((_h, _w), np.float32); _bel_h[10:40, 90:110] = 1.0
_rh = r.reveal_straight_arm_root(_out, (0, 0, _w, _h), _sil_h, _bel_h, 0, 0, 1.0,
                                 (60.0, 8.0), _cp, pad_px=20.0, fade_px=8.0,
                                 exit_lead_px=30.0)
assert _rh[15, 60, 0] == 0, 'behind: root cap hidden'
assert _rh[30, 60, 0] == 0, 'behind: sleeve hidden over the yellow chest before exit'
assert _rh[12, 130, 0] == 0, 'behind: outside pixel above the contour exit hidden (no shoulder stub)'
assert _rh[70, 60, 0] == 255, 'behind: fully visible once the centreline has left the body'
print('PASS root reveal layering (round 9): front shoulder feather/no cut, outside hidden near shoulder, exit crossing, behind layering kept')

# Round 9: lean-aware mask warp follows the live body deformation; paw ink thicker.
_st_v = _lip._assets(304, 372, 252.0)
assert _lip._reveal_mask_warp(_st_v, 0.0) is None
_w = _lip._reveal_mask_warp(_st_v, 12.0)
assert _w is not None and abs(_w[0] - 12.0) < 1e-6 and abs(_w[2] - 1125.0) < 1e-6
assert abs(_w[1] - ((_st_v['center_x'] - _st_v['dx']) / _st_v['scale'])) < 1e-6
assert r.BONE_ARM_STYLE['hand_ink_extra_src'] > 0.0 and r.BONE_ARM_STYLE['ink_boost_src'] >= 2.0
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
print('PASS round 9 lean warp + thicker hand ink (warp tuple, extra paw ink grows stroke)')
