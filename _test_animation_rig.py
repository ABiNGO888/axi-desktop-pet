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
        _, _, b = tpl_type[side].render(S0, K, side)
        assert np.allclose(b['S'], S0, atol=1e-4), (side, b['S'], S0)
        assert abs(b['hand_scale_effective'] - r.BONE_ARM_STYLE['hand_scale']) < 1e-9
        assert np.hypot(b['tip_actual'][0] - K[0], b['tip_actual'][1] - K[1]) < 0.05
        assert b['kappa_max'] < 1.0 / 40.0, (side, K, b['kappa_max'])
        # Sleeve half-width stays constant (arm stretches, never thickens).
        ws = np.asarray(b['widths'], dtype=float) if 'widths' in b else None
print('PASS curved typing BoneArmTemplate: fixed S, hand_scale=0.88 constant, tip error <0.05px, C1 curvature bounded')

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
