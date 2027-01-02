"""Continuous 2D texture skinning. No GUI or input dependencies.
Coordinates: body local pixels for torso, window logical pixels for limbs.
All resampling uses premultiplied RGBA to avoid dark transparent fringes.
"""
import math
import numpy as np
import cv2


def ease(rate, dt):
    return 1.0 - math.exp(-max(0., rate)*max(0., min(dt, .1)))


def smoothstep(t):
    t = np.clip(t, 0., 1.)
    return t*t*(3.-2.*t)


def skeleton_arm(meta, side):
    """Canonical rest-pose arm skeleton for an IP (single source of truth).

    ``meta['skeleton']['arms'][side]`` stores the fixed shoulder pivot and the
    resting fingertip measured on the original standing/sitting art. Every
    animation (typing, mouse, hold-head, later poses) must read the shoulder
    from here instead of defining its own; legacy ``arms[side]`` values are
    only a fallback for older meta files.
    """
    sk = ((meta.get('skeleton') or {}).get('arms') or {}).get(side) or {}
    legacy = (meta.get('arms') or {}).get(side) or {}
    sh = sk.get('shoulder') or legacy.get('shoulder')
    tip = sk.get('rest_tip') or legacy.get('rest_tip')
    if sh is None:
        raise ValueError('missing canonical shoulder for arm %r' % (side,))
    out = {'shoulder': [float(sh[0]), float(sh[1])]}
    if tip is not None:
        out['rest_tip'] = [float(tip[0]), float(tip[1])]
    return out


def skeleton_head_sides(meta):
    """Canonical palm targets at the two sides of the fixed head."""
    raw = (meta.get('skeleton') or {}).get('head_sides') or {}
    out = {}
    for side in ('left', 'right'):
        if side in raw:
            out[side] = (float(raw[side][0]), float(raw[side][1]))
    return out


def skeleton_spine(meta, waist_y=1125.0, upper_rigid_y=1000.0, hips_fixed_y=1190.0):
    """Canonical waist/upper-body/hips rows; hips stay planted, head rigid."""
    sp = (meta.get('skeleton') or {}).get('spine') or {}
    return (float(sp.get('waist_y', waist_y)),
            float(sp.get('upper_rigid_y', upper_rigid_y)),
            float(sp.get('hips_fixed_y', hips_fixed_y)))


def body_weight(y, bh, neck=.43, seat=.79):
    return smoothstep((seat - np.asarray(y)/max(1., bh))/(seat-neck))


def body_point(x,y,bh,dx,dy,neck=.43,seat=.79):
    f = float(body_weight(y,bh,neck,seat))
    return x+dx*f,y+dy*f


def premultiply(rgba):
    out=np.asarray(rgba,dtype=np.uint8).copy()
    out[:,:,:3]=np.round(out[:,:,:3].astype(np.float32)*out[:,:,3:4]/255.).astype(np.uint8)
    return out


def remap(src,x,y):
    return cv2.remap(src,np.asarray(x,np.float32),np.asarray(y,np.float32),cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_CONSTANT,borderValue=(0,0,0,0))


def warp_body(src,dx,dy,neck=.43,seat=.79):
    h,w=src.shape[:2]
    yy,xx=np.mgrid[:h,:w].astype(np.float32)
    rows=np.arange(h,dtype=np.float32)
    forward=rows+dy*body_weight(rows,h,neck,seat)
    sy=np.interp(yy,forward,rows,left=-100.,right=h+100.)
    sx=xx-dx*body_weight(sy,h,neck,seat)
    return remap(src,sx,sy)


def row_centers(src):
    h,w=src.shape[:2]; vals=np.full(h,np.nan)
    for i,r in enumerate(src[:,:,3]):
        nz=np.flatnonzero(r>45)
        if len(nz): vals[i]=(nz[0]+nz[-1])/2.
    ok=np.flatnonzero(np.isfinite(vals))
    if not len(ok): return np.full(h,w/2.)
    return np.interp(np.arange(h),ok,vals[ok])


def quadratic_points(a,c,b,n=30):
    t=np.linspace(0.,1.,n+1)[:,None]
    return (1-t)**2*np.asarray(a)+2*(1-t)*t*np.asarray(c)+t*t*np.asarray(b)


def skin_arm(src,centers,points,kx,quality=2,source_rows=None,width_profile=None):
    """Inverse skinning along a quadratic shoulder-elbow-wrist chain. One texture,
    one sample per output pixel, no repeated outlines between bone segments."""
    points=np.asarray(points,dtype=np.float32); h,w=src.shape[:2]
    pad=w*kx*.8+3
    x0,y0=np.floor(points.min(axis=0)-pad).astype(int)
    x1,y1=np.ceil(points.max(axis=0)+pad).astype(int)
    q=max(1,int(quality)); W=max(1,(x1-x0)*q); H=max(1,(y1-y0)*q)
    yy,xx=np.mgrid[:H,:W].astype(np.float32); xx=xx/q+x0; yy=yy/q+y0
    best=np.full((H,W),np.inf,np.float32); axial=np.zeros_like(best); normal=np.zeros_like(best)
    n=len(points)-1
    for i,(a,b) in enumerate(zip(points[:-1],points[1:])):
        v=b-a; length=max(1e-5,float(np.linalg.norm(v)))
        dx=xx-a[0];dy=yy-a[1]; proj=(dx*v[0]+dy*v[1])/(length*length)
        t=np.clip(proj,0,1)
        d=(dx-v[0]*t)**2+(dy-v[1]*t)**2
        take=d<best;best[take]=d[take]
        # Positive normal is screen right for an arm pointing down.
        norm=(dx*v[1]-dy*v[0])/length
        # Extend source coordinates beyond endpoints so round ends do not smear.
        along=np.where((i==0)&(proj<0),proj,np.where((i==n-1)&(proj>1),proj,t))
        if source_rows is None:
            axial[take]=((i+along[take])/n)*(h-1)
        else:
            axial[take]=source_rows[i]+along[take]*(source_rows[i+1]-source_rows[i])
        normal[take]=norm[take]
    scale=kx if width_profile is None else np.interp(axial,np.arange(h),width_profile)
    sx=np.interp(axial,np.arange(h),centers)+normal/np.maximum(.001,scale)
    out=remap(src,sx,axial)
    return out,(int(x0),int(y0),(x1-x0),(y1-y0))


def flex_hand(src,centers,presses,root_y=.60,strength=.28,hinge_deg=6.):
    """Three smoothly blended finger-joint influences; wrist/palm fixed.
    Inverse vertical flex on a single texture avoids detached cut edges."""
    h,w=src.shape[:2];yy,xx=np.mgrid[:h,:w].astype(np.float32)
    weights=np.stack([np.exp(-.5*((xx-c)/max(2.,w*.13))**2) for c in centers])
    weights/=np.maximum(1e-6,weights.sum(axis=0))
    flex=np.sum(weights*np.asarray(presses,dtype=np.float32)[:,None,None],axis=0)
    u=np.maximum(0.,yy-root_y*h)
    # Each finger has its own hinge; small lateral rotation plus foreshortening.
    # Smooth influence ramps across the root and neighboring fingers.
    turns=np.linspace(-1.,1.,len(centers),dtype=np.float32)*np.asarray(presses,dtype=np.float32)*math.radians(hinge_deg)
    sx=xx+u*np.sum(weights*turns[:,None,None],axis=0)
    sy=yy+u*flex*strength
    return remap(src,sx,sy)


def tail_chain(root,length,n,side,phase,curl=1.15,amp=.22):
    """A fixed-root traveling bend. side=-1 left, +1 right; passes through
    an upward/rear-facing pose when changing sides rather than mirroring."""
    side=float(np.clip(side,-1,1)); a0=-math.pi/2+side*1.42
    x,y=root; pts=[(x,y,a0)]
    for i in range(1,n+1):
        t=(i-.5)/n
        a=a0-side*curl*t+amp*(t**1.5)*math.sin(phase-t*4.1)+amp*.45*t*math.sin(phase*.43+t*2.)
        x+=math.cos(a)*length/n;y+=math.sin(a)*length/n
        pts.append((x,y,a))
    return pts


def tongue_texture(src,length,thick,core=160.,fork_start=.83,quality=2):
    """Straight extensible shaft and non-stretched fork, in one resampling.
    Returns texture whose horizontal axis is mouth -> fork tip."""
    h,w=src.shape[:2];q=max(1,int(quality)); L=max(2,int(round(length*q)))
    k=thick/max(1.,core); H=max(2,int(math.ceil(h*k*q)))
    yy,xx=np.mgrid[:H,:L].astype(np.float32)
    split=(w-1)*fork_start; tip=min(L*.46,(w-1-split)*k*q); shaft=max(1.,L-1-tip)
    sx=np.where(xx<=shaft,xx/shaft*split,split+(xx-shaft)/max(1.,L-1-shaft)*(w-1-split))
    # center the original shaft; preserve the fork's original shape and center.
    # original tongue art slopes slightly; its centerline is straightened before extension.
    center=np.interp(sx,[0,split,w-1],[h*.60,h*.43,h*.43])
    sy=(yy-(H-1)/2)/max(.001,k*q)+center
    return remap(src,sx,sy)


def anchor_on_body(u,v,w,h,bw,bh,ps,dx,dy,neck=.43,seat=.79):
    """Point on the same texture/field as the torso, in final window pixels."""
    bx,by=body_point((w-bw)//2+u*bw,v*bh,bh,dx,dy,neck,seat)
    return (w*.5+(bx-w*.5)*ps,h+(by-h)*ps)


def limb_geometry(shoulder,wrist,side,bend,hand_length,angle=0.,n=24,root_pin=0.):
    """Continuous shoulder/elbow/wrist/palm centerline. Palm size independent
    of shoulder-to-wrist distance. Angle is a small natural wrist rotation.

    ``root_pin`` (cubic root-tangent pin) keeps the shoulder attachment pixels
    fixed and makes the wrist arrive along the palm direction, so typing arms
    stay one smooth curve with no visible elbow/wrist joint.
    """
    sx,sy=shoulder; wx,wy=wrist
    ang=math.radians(angle)
    if bend < 0 and root_pin:
        # Typing: fixed shoulder socket (identical pixels for every key) + cubic
        # curve to the wrist. End tangent equals palm direction -> no elbow or
        # wrist joint kink, smooth one-piece arm.
        a=np.asarray(shoulder,dtype=float); b=np.asarray(wrist,dtype=float)
        dist=max(1.,float(np.linalg.norm(b-a)))
        u0=np.array([side*0.06,0.998],dtype=float); u0/=max(1e-6,float(np.linalg.norm(u0)))
        u1=np.array([math.sin(ang),math.cos(ang)],dtype=float)
        m=max(2,min(4,int(n*.13)))  # fixed socket sample count
        root_lock=min(dist*.40,hand_length*.55)
        arm=np.empty((n+1,2),dtype=float)
        for i in range(m+1):
            arm[i]=a+u0*(root_lock*i/m)
        anchor=a+u0*root_lock
        c1=anchor+u0*(max(1.,float(np.linalg.norm(b-anchor)))*.55)
        c2=b-u1*(max(1.,float(np.linalg.norm(b-anchor)))*.55)
        ts=np.linspace(0.,1.,n-m+1)[1:,None]
        arm[m+1:]=((1-ts)**3)*anchor+3*((1-ts)**2)*ts*c1+3*(1-ts)*(ts**2)*c2+(ts**3)*b
    elif bend < 0:
        # Hold-head / leg-raising: distinct upper/forearm directions with a
        # rounded elbow. Negative bend is outward (side=+1 screen-left arm).
        a=np.asarray(shoulder,dtype=float); b=np.asarray(wrist,dtype=float)
        spread=min(-bend*.72,max(2.,abs(wy-sy)*.38))
        elbow=a+(b-a)*.52+np.array([-side*spread,0.])
        pre=elbow+(a-elbow)*.32; post=elbow+(b-elbow)*.32
        # Sample a tangent-continuous rounded polyline; endpoints remain exact.
        # The two straight runs meet a quadratic fillet with matching tangents.
        ts=np.linspace(0,1,n+1); arm=[]
        for t in ts:
            if t<=.34: pt=a+(pre-a)*(t/.34)
            elif t>=.66: pt=post+(b-post)*((t-.66)/.34)
            else:
                u=(t-.34)/.32
                pt=(1-u)**2*pre+2*u*(1-u)*elbow+u*u*post
            arm.append(pt)
        # Blend through neutral so entering/leaving typing never jumps.
        blend=float(smoothstep(-bend/5.))
        neutral=quadratic_points(shoulder,(wx+(sx-wx)*.16,sy+(wy-sy)*.55),wrist,n)
        arm=neutral*(1-blend)+np.asarray(arm)*blend
    else:
        # Rest: retain the relaxed side-lane pose, no forced typing bend.
        c=(wx+(sx-wx)*.16+side*bend,sy+(wy-sy)*.55)
        arm=quadratic_points(shoulder,c,wrist,n)
    tip=np.asarray(wrist)+hand_length*np.array([math.sin(ang),math.cos(ang)])
    # Wrist tangent transitions into the palm, without a second cut texture.
    tangent=arm[-1]-arm[-2]; tangent/=max(1e-5,np.linalg.norm(tangent))
    control=np.asarray(wrist)+tangent*hand_length*.28
    palm=quadratic_points(wrist,control,tip,8)
    return np.concatenate((arm,palm[1:])),n


def skin_user_limb(src,centers,meta,shoulder,wrist,side,presses,kx,hand_scale=1.,bend=1.,angle=0.,quality=2,finger_flex=.22,root_pin=0.):
    """One unbroken texture from supplied original, independently sized palm.
    All four visible digits deform on that texture. No synthetic shoulder ball."""
    h,w=src.shape[:2]; cut=int(meta['wrist_row']); wc=float(meta['wrist_center'])
    digits=meta['finger_centers']; hand=src[cut:]
    hand=flex_hand(hand,digits,presses,.46,finger_flex,5.)
    tex=np.concatenate((src[:cut],hand),axis=0)
    hk=kx*hand_scale
    pts,n=limb_geometry(shoulder,wrist,side,bend,(h-1-cut)*hk,angle,root_pin=root_pin)
    rows=np.concatenate((np.linspace(0,cut,n+1),np.linspace(cut,h-1,9)[1:]))
    # Recenter the shaft using actual row centers, keep palm in its original frame.
    cs=np.asarray(centers).copy(); blend=smoothstep((np.arange(h)-(cut-35))/35.)
    cs=cs*(1-blend)+wc*blend
    # Narrow the wrist gently; preserve the original digit silhouette and palm size.
    ys=np.arange(h); profile=kx*(1-.13*np.exp(-((ys-cut)/65.)**2))
    profile=profile*(1-smoothstep((ys-cut)/45.))+hk*smoothstep((ys-cut)/45.)
    return skin_arm(tex,cs,pts,kx,quality,rows,profile)


def keyframe_bone_limb(src, centers, meta, shoulder, wrist, side, presses, kx,
                       hand_scale=1.0, angle=0.0, quality=2, finger_flex=0.22,
                       sleeve_scale=1.0):
    """Keyframe-driven two-bone limb deformation (shared by desktop-pet IPs).

    There is NO elbow / middle joint node: the arm is one straight bone from
    the fixed shoulder anchor to the wrist, with constant sleeve thickness;
    the hand is a second rigid bone from wrist to palm tip. Keyframed typing
    poses only move the wrist/angle over time; this deforms the original
    unbroken arm texture along those two bones. ``sleeve_scale`` keeps the
    sleeve as thin as the original rest arm (it stretches in length only and
    never thickens); the hand is never enlarged beyond ``hand_scale``.
    """
    h, w = src.shape[:2]
    cut = int(meta['wrist_row'])
    wc = float(meta['wrist_center'])
    digits = meta['finger_centers']
    hand = flex_hand(src[cut:], digits, presses, .46, finger_flex, 5.)
    tex = np.concatenate((src[:cut], hand), axis=0)
    hk = kx * hand_scale
    ws = kx * float(sleeve_scale)
    hand_len = (h - 1 - cut) * hk
    S = np.asarray(shoulder, dtype=float)
    W = np.asarray(wrist, dtype=float)
    a = math.radians(float(angle))
    P = W + hand_len * np.array([math.sin(a), math.cos(a)], dtype=float)
    n = 24
    arm = np.linspace(S, W, n + 1)          # single straight arm bone
    palm = np.linspace(W, P, 9)[1:]          # rigid hand bone
    pts = np.concatenate((arm, palm))
    rows = np.concatenate((np.linspace(0, cut, n + 1),
                           np.linspace(cut, h - 1, 9)[1:]))
    cs = np.asarray(centers).copy()
    blend = smoothstep((np.arange(h) - (cut - 35)) / 35.)
    cs = cs * (1 - blend) + wc * blend
    ys = np.arange(h)
    # Constant sleeve gauge along its whole length: extending the arm never
    # changes its thickness. Blend to the rigid (small) palm at the wrist.
    profile = (ws * (1 - smoothstep((ys - cut) / 45.))
               + hk * smoothstep((ys - cut) / 45.))
    return skin_arm(tex, cs, pts, ws, quality, rows, profile)


def hide_limb_root_in_mask(out, rect, shoulder, wrist, cover_mask, dx, dy, kx,
                           fade_px=9.0):
    """Merge a limb root seamlessly into a same-coloured torso region.

    ``cover_mask`` is a boolean source-canvas mask of the flat torso fill.
    Where the top of the limb lies over that fill, the limb pixels are hidden
    (same colour -> merges into the torso, no cut cap or outline stubs). Over
    white belly / background the limb is left fully opaque, so it never looks
    transparent or broken. Shared by all IPs using ``keyframe_bone_limb``.
    """
    if fade_px <= 0.01 or cover_mask is None:
        return out
    rx, ry, rw, rh = rect
    # ``out`` is supersampled (quality q) while rect is in window pixels.
    oh, ow = out.shape[:2]
    qx = max(1e-5, float(ow) / max(1e-5, float(rw)))
    qy = max(1e-5, float(oh) / max(1e-5, float(rh)))
    sx, sy = float(shoulder[0]), float(shoulder[1])
    bvx, bvy = float(wrist[0]) - sx, float(wrist[1]) - sy
    bl = max(1e-3, math.hypot(bvx, bvy))
    # 1D separable coords + active-row crop: only the shoulder neighbourhood
    # near ``fade_px`` can have zone > 0, so never rasterize the far sleeve.
    xs = (np.arange(ow, dtype=np.float32) + np.float32(0.5)) / np.float32(qx)
    ys = (np.arange(oh, dtype=np.float32) + np.float32(0.5)) / np.float32(qy)
    wx1 = (np.float32(rx) + xs).astype(np.float32)
    wy1 = (np.float32(ry) + ys).astype(np.float32)
    # Conservative upper bound per row of max proj across columns.
    wx2_full_min = float(min((wx1[0] - sx) * bvx, (wx1[-1] - sx) * bvx)) / bl
    wy2_proj = ((wy1 - sy) * bvy) / bl
    active_y = np.nonzero(wy2_proj + wx2_full_min < float(fade_px))[0]
    if active_y.size == 0:
        return out
    y0, y1 = int(active_y[0]), int(active_y[-1]) + 1
    wx_a = wx1[None, :]
    wy_a = wy1[y0:y1][:, None]
    proj = ((wx_a - sx) * bvx + (wy_a - sy) * bvy) / bl
    u = np.clip(1.0 - proj / float(fade_px), 0.0, 1.0)
    zone = u * u * (3.0 - 2.0 * u)
    mh, mw = cover_mask.shape[:2]
    bx = np.clip(np.rint((wx1 - dx) / max(1e-5, float(kx))).astype(int), 0, mw - 1)
    by = np.clip(np.rint((wy1[y0:y1] - dy) / max(1e-5, float(kx))).astype(int), 0, mh - 1)
    keep = 1.0 - zone * cover_mask[by[:, None], bx[None, :]].astype(np.float32)
    res = out.copy()
    res[y0:y1] = (out[y0:y1].astype(np.float32) * keep[..., None]).astype(np.uint8)
    return np.ascontiguousarray(res)


def tongue_contact_texture(src, root, tips, thickness=9.5, quality=2, extension=1.):
    """Existing tongue art, continuous shaft and affine fork with two measured tip anchors.
    tips are screen-left and screen-right contact points (window coordinates).
    A shared mesh edge joins the straight shaft to the fork, sampled once.
    """
    h,w=src.shape[:2]; q=max(1,int(quality)); root=np.asarray(root,float)
    tips=np.asarray(tips,float); mid=tips.mean(axis=0); vec=mid-root; length=np.linalg.norm(vec)
    if length<3: return None
    axis=vec/length; normal=np.array([-axis[1],axis[0]])
    # The upper source fork maps to the tip on the negative-normal side.
    order=np.argsort((tips-mid)@normal); upper,lower=tips[order]
    # Keep the shaft perpendicular to its axis all the way to the fork.
    # Rectify the artist's sloped centerline before extending the texture.
    # Only the fork itself fans toward the two actual button contacts.
    k=thickness/160.*290./h
    jx=1160./1397*w; jy=118./290*h
    def center_y(x):
        return np.interp(x/w*1397.,[0,20,100,200,400,600,800,1000,1160,1397],
                         [177,177,180,177,166,153,140,128,118,103])*h/290.
    tip_x=np.array([1355.,1386.])/1397*w
    tip_y=np.array([28.,164.])/290*h
    tip_v=tip_y-center_y(tip_x)
    # Allow enough room for the fork even when the button pair is oblique.
    span=abs(float((upper-lower)@axis))
    setback=min(max(12.*extension,span*.5+7.*extension),length*.58)
    joint=mid-axis*setback
    source=np.float32([[0,0],[tip_x[0]-jx,tip_v[0]],[tip_x[1]-jx,tip_v[1]]])
    dest=np.float32([joint,upper,lower]); mat=cv2.getAffineTransform(source,dest)
    if abs(np.linalg.det(mat[:,:2]))<1e-7: return None
    # Smooth, densely sampled cross sections eliminate the triangular kink
    # in the previous six-section mesh. No affine shear on the shaft.
    xs=np.unique(np.r_[np.linspace(0,jx,18),np.linspace(jx,w-1.,20),tip_x,20./1397*w])
    src_rows=[]; dst_rows=[]
    for x in xs:
        cy=center_y(x)
        if x<=jx:
            u=(x-20./1397*w)/(jx-20./1397*w)
            center=root+(joint-root)*u
            cross=normal*k
        else:
            d=x-jx; blend=float(smoothstep(d/(tip_x[0]-jx)))
            # Centerline tangent stays aligned at the base, then joins the
            # two-tip transform. The fork's cross section fans gradually.
            forward=float(mat[:,0]@axis)
            center=joint+axis*forward*d+(mat[:,0]-axis*forward)*d*blend
            cross=normal*k*(1-blend)+mat[:,1]*blend
        src_rows.append([(x,0.),(x,h-1.)]); dst_rows.append([center-cross*cy,center+cross*(h-1.-cy)])
    allp=np.asarray(dst_rows); lo=np.floor(allp.min(axis=(0,1))-2).astype(int); hi=np.ceil(allp.max(axis=(0,1))+2).astype(int)
    W,H=(hi-lo)*q
    yy,xx=np.mgrid[:H,:W].astype(np.float32); xx=xx/q+lo[0]; yy=yy/q+lo[1]
    mx=np.full((H,W),-100.,np.float32); my=mx.copy()
    for i in range(len(src_rows)-1):
        for inds in [(0,1,2),(1,3,2)]:
            a=np.float32(src_rows[i]+src_rows[i+1])[list(inds)]; b=np.float32(dst_rows[i]+dst_rows[i+1])[list(inds)]
            if abs(float((b[1,0]-b[0,0])*(b[2,1]-b[0,1])-(b[1,1]-b[0,1])*(b[2,0]-b[0,0])))<1e-5: continue
            # Rasterize only the triangle's bounding box, not the full canvas.
            blo=np.maximum(0,np.floor((b.min(axis=0)-lo)*q).astype(int))
            bhi=np.minimum([W,H],np.ceil((b.max(axis=0)-lo)*q).astype(int)+1)
            if np.any(bhi<=blo): continue
            sl=(slice(blo[1],bhi[1]),slice(blo[0],bhi[0])); X=xx[sl]; Y=yy[sl]
            inv=cv2.getAffineTransform(b,a); sx=inv[0,0]*X+inv[0,1]*Y+inv[0,2]; sy=inv[1,0]*X+inv[1,1]*Y+inv[1,2]
            v=b[1]-b[0]; z=b[2]-b[0]; det=v[0]*z[1]-v[1]*z[0]; dx=X-b[0,0]; dy=Y-b[0,1]
            t=(dx*z[1]-dy*z[0])/det; s=(v[0]*dy-v[1]*dx)/det
            mask=(t>=-1e-5)&(s>=-1e-5)&(t+s<=1.00001); mx[sl][mask]=sx[mask]; my[sl][mask]=sy[mask]
    return remap(src,mx,my),(int(lo[0]),int(lo[1]),int(hi[0]-lo[0]),int(hi[1]-lo[1]))


def mouse_contacts(center,size,rotation=0.,uv=((.23,.68),(.63,.66))):
    """Two button centres in the existing reversed mouse artwork, after prop rotation."""
    a=math.radians(rotation); c,s=math.cos(a),math.sin(a); w,h=size; x,y=center
    return [(x+c*(u-.5)*w-s*(v-.5)*h,y+s*(u-.5)*w+c*(v-.5)*h) for u,v in uv]


def sleep_z_layout(head, window, scale, elapsed, cfg):
    """Small glyphs beside head, in final window pixels. No body-scale double count."""
    bx,by=head; w,h=window; sc=max(.1,float(scale)); out=[]
    cycle=max(.3,float(cfg.get('cycle',2.55)))
    for i in range(3):
        t=((elapsed+i*cfg.get('stagger',.85))%cycle)/cycle
        size=max(8,round((cfg.get('font_px',11.)+3*t)*sc))
        x=bx+(cfg.get('gap_px',3.)+i*cfg.get('x_step',5.)+t*cfg.get('x_drift',3.))*sc
        y=by-(i*cfg.get('y_step',3.)+t*cfg.get('y_drift',5.))*sc
        # Full text box fits; vertical center stays near the face, not above it.
        box_w=size*1.1; box_h=size*1.35
        x=float(np.clip(x,0,max(0,w-box_w)))
        y=float(np.clip(y-box_h/2,0,max(0,h-box_h)))
        alpha=(1-t)*min(1,t/.1)
        out.append((x,y,box_w,box_h,size,alpha))
    return out


# ---------------------------------------------------------------------------
# Shared "listening to music" groove rules (all IPs share these formulas)
# ---------------------------------------------------------------------------
# Axi's displayed character height at the default window: body_h 304 * person_scale 0.6.
# Every IP converts Axi's window-px groove amplitudes by its own displayed height
# so both characters rock by the same visual proportion.
AXI_REF_CHAR_H = 182.4
# Axi body source height that config "nod_px" is expressed against (nod offset
# in Axi = nod_px * body_h / AXI_REF_BODY_H); Loonbao reuses the same ratio.
AXI_REF_BODY_H = 304.0


def music_px_scale(char_h, ref_char_h=AXI_REF_CHAR_H):
    """Amplitude scale: Axi window px -> another IP's window px (by displayed height)."""
    try:
        return max(0.05, float(char_h)) / max(1.0, float(ref_char_h))
    except Exception:
        return 1.0


def music_sway_degrees(sway_px, char_h, radius_px, phase, ref_char_h=AXI_REF_CHAR_H):
    """Body sway angle (deg) equal to Axi's lateral head travel for the same phase.

    Axi translates the body by ``sway_px * sin(music_phase)`` window px.
    Loonbao sits planted on the floor and rotates around its ground pivot, so
    the same lateral displacement at head height is converted to a rotation.
    """
    eff = float(sway_px) * music_px_scale(char_h, ref_char_h)
    r = max(1.0, float(radius_px))
    amp = math.degrees(math.asin(max(-0.9, min(0.9, eff / r))))
    return math.sin(float(phase)) * amp


def music_nod_wave(mono, *, music_t, beat_sync, beat_tracker, nod_hit_at,
                   nod_beat_interval, nod_phase, nod_px, nod_up_ratio=1.0,
                   px_scale=1.0):
    """Beat-driven head nod offset (px) — the exact rule Axi's head uses.

    Beat: fast dip + slow return over 0.55 * beat interval (never above rest).
    No beat: fixed-period nod (fallback nod_seconds); up_ratio controls the
    optional upward half when beat_sync is disabled.
    """
    mt = float(music_t or 0.0)
    if mt <= 0.0:
        return 0.0
    amp = float(nod_px) * max(0.1, float(px_scale))
    if beat_sync and beat_tracker:
        since = float(mono) - float(nod_hit_at if nod_hit_at is not None else -99.0)
        if since <= 2.6:
            dur = min(0.38, max(0.16, float(nod_beat_interval or 0.0) * 0.55))
            u = min(1.0, max(0.0, since / dur))
            wave = math.sin(math.pi * u) * amp
        else:
            wave = max(0.0, math.sin(float(nod_phase))) * amp
    else:
        nod = math.sin(float(nod_phase))
        up_ratio = float(nod_up_ratio)
        wave = nod * amp * (up_ratio if nod < 0 else 1.0)
    return mt * wave


def idea_bulb_anim(age, life):
    """Shared think-idea lightbulb envelope -> (alpha, scale)."""
    try:
        age = float(age)
        life = float(life)
    except Exception:
        return 0.0, 1.0
    if age < 0.0 or age > life:
        return 0.0, 1.0
    if age < 0.13:
        u = max(0.0, age) / 0.13
        alpha = min(1.0, u * 1.4)
        sc = 0.45 + 0.55 * smoothstep(u)
    elif age < 0.26:
        u = (age - 0.13) / 0.13
        alpha = 1.0
        sc = 1.0 + 0.16 * math.sin(math.pi * u)
    elif age < 0.44:
        u = (age - 0.26) / 0.18
        alpha = 1.0
        sc = 1.0 + 0.035 * (1.0 - smoothstep(u))
    else:
        alpha = 1.0
        sc = 1.0 + 0.016 * math.sin(age * 6.2)
    if age > life - 0.32:
        alpha *= max(0.0, min(1.0, (life - age) / 0.32))
    return max(0.0, min(1.0, alpha)), sc


# ---------------------------------------------------------------------------
# Shared whistle mouth spec: a clean handwritten "3" digit (all IPs share this)
# ---------------------------------------------------------------------------

WHISTLE_MOUTH_STYLE = {
    'shape': 'digit_3',
    'stroke_rgb': (35, 29, 23),
    'stroke_width': 12.0,   # source-canvas px on 1536 canvas, matches mouth_neutral
}


def whistle_three_points(cx, cy, scale=1.0, samples_per_seg=28):
    """C1 Catmull-Rom smooth polyline of a classic '3' centred at (cx, cy).

    Open on the left, two rounded right-facing lobes, gentle waist pinch.
    Coordinates are in source-canvas pixels (multiply into any supersample).
    """
    knots = [
        (-15.0, -18.0),
        (-4.5, -23.5),
        (7.5, -22.5),
        (15.0, -15.5),
        (12.5, -7.0),
        (3.0, -3.2),
        (-2.0, 0.0),
        (3.0, 3.2),
        (12.5, 7.0),
        (15.0, 15.5),
        (7.5, 22.5),
        (-4.5, 23.5),
        (-15.0, 18.0),
    ]
    pts = [(float(cx) + kx * float(scale), float(cy) + ky * float(scale)) for kx, ky in knots]
    n = len(pts)
    ext = [pts[0]] + pts + [pts[-1]]
    out = []
    steps = max(4, int(samples_per_seg))
    for i in range(1, n):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for j in range(steps):
            t = j / float(steps)
            t2, t3 = t * t, t * t * t
            x = 0.5 * ((2.0 * p1[0]) + (-p0[0] + p2[0]) * t
                       + (2.0 * p0[0] - 5.0 * p1[0] + 4.0 * p2[0] - p3[0]) * t2
                       + (-p0[0] + 3.0 * p1[0] - 3.0 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2.0 * p1[1]) + (-p0[1] + p2[1]) * t
                       + (2.0 * p0[1] - 5.0 * p1[1] + 4.0 * p2[1] - p3[1]) * t2
                       + (-p0[1] + 3.0 * p1[1] - 3.0 * p2[1] + p3[1]) * t3)
            out.append((x, y))
    out.append(pts[-1])
    return out


# ---------------------------------------------------------------------------
# Shared unified two-bone arm rig: fixed shoulder -> elbow anchor -> wrist -> paw
# ---------------------------------------------------------------------------
# All IPs share these anchors and proportions; each IP only supplies its own
# canonical meta.skeleton shoulder, wrist row and original arm texture.
BONE_ARM_STYLE = {
    'hand_scale': 0.88,            # fixed rigid paw scale (never scaled by key distance)
    'sleeve_scale': 0.88,          # fixed cross-section scale (length only extends)
    'elbow_out_src': 20.0,         # canonical elbow lateral offset from shoulder (outward)
    'elbow_down_src': 176.0,       # canonical elbow vertical drop below shoulder
    'elbow_pull_x': 0.05,          # gentle elbow follow toward wrist (fraction)
    'elbow_pull_y': 0.04,
    'elbow_pull_max_x_src': 16.0,  # bounded excursion: elbow stays outside on body side
    'elbow_pull_max_y_src': 10.0,
    'palm_max_tilt_deg': 11.0,     # fingers always point downward within +/-11 deg of vertical
    'palm_tilt_gain': 0.045,       # gentle aim of fingers from shoulder to key (deg per src px)
    'wrist_dir_blend': 0.90,       # wrist end tangent aligns with palm/finger axis (zero cuff step)
    'cuff_overlap_src': 6.0,      # sleeve extends past wrist pivot inside opaque paw cuff (hidden)
    'press_dip_src': 8.0,          # rigid wrist tap dip at full key press (src px, no deformation)
    'root_fade_src': 0.0,          # root fade handled by IP torso-yellow mask (hide_limb_root_in_mask)
    'handle_ratio': 0.33,          # bezier handle fraction for C1 smooth elbow/wrist curves
    'sample_step_src': 3.0,        # arc-length spacing of sleeve cross sections (src px)
    'min_elbow_bow_src': 48.0,     # legacy anchor search parameter (not a visible joint)
    'max_elbow_bow_src': 135.0,
    # Joint-free single-arc sleeve centreline: ONE smooth cubic Bezier from shoulder
    # to sleeve end (no elbow anchor point on curve, zero S-reversal, inner bend
    # radius always far larger than sleeve half-width so outlines never fold).
    'arc_R_target_src': 600.0,     # target bend radius (src px): gentle slight bow (微微弯曲), never a big arc
    'arc_min_R_src': 155.0,        # hard floor on centreline bend radius (inner clearance >110 src px)
    'arc_bow_min_src': 14.0,       # minimum sagitta target (capped to 0.13*chord): keeps a slight bow, never stiff
    # Round 31 (畫面右邊的抱頭手臂不要有縫): optional cap on the outward sagitta
    # (src px, 0 = disabled). The single-arc search is an argmax over a discrete
    # (psi, a0, a1) grid, so tiny left/right paw-art asymmetries (the rigid paw
    # cuff axis differs between the mirrored paws) could tip the right arm to a
    # candidate ~32 src px MORE bowed than the left — its sleeve inner ink then
    # stands outside the torso silhouette and shows a wedge of background at the
    # armpit. Capping the bow keeps both arms hugging the body equally tight.
    'arc_bow_max_src': 0.0,
    # Round 15 (手每次变形后黑边太细): stroke thickening raised from 2.2 so the
    # rendered sleeve / paw outline (~12-13 src px at 684 window) matches the
    # untouched rest-arm artwork (arm_left/right.png ink 11-13 src px).
    'ink_boost_src': 2.9,          # outline stroke thickening (src px)
    'hand_ink_extra_src': 0.0,     # paw extra now folded into ink_boost_src (kept for compat)
    # Round 15 (抱胸只截到手臂 / 鼠标手掌朝下): when True the rigid paw sprite gets
    # a half-disk wrist cap (radius == wrist band half width, yellow + ink rim)
    # prepended above the wrist row and the sleeve ends exactly at the wrist
    # pivot, so the paw may rotate independently of the sleeve (bent wrist =
    # ball joint) with a continuous outline and no notch / broken face.
    'wrist_ball_joint': False,
    'arc_bow_frac_max': 0.19,      # maximum outward sagitta as fraction of chord length
    'arc_psi1_min_in_deg': 18.0,   # wrist tangent tapers inward by >=18 deg vs chord (no cuff hook)
    'arc_psi1_max_in_deg': 34.0,   # wrist tangent tapers inward by <=34 deg vs chord (soft handle)
    # Straight-sleeve mode (round 7: 手都不要弯曲): when True the sleeve is ONE
    # straight segment S -> W_sleeve (zero curvature, kappa == 0 everywhere) and the
    # rigid paw is rotated so its cuff axis EXACTLY equals that chord (zero wrist
    # kink). The finger angle is then solved from geometry, not clamped/passed in.
    'arc_straight': False,
    # Round 38 (手要在圖層最上面，不要被下巴線切掉): rounded shoulder cap.
    # When True the rendered sleeve gets a capsule root BEHIND the fixed
    # shoulder S: the sleeve's two ink side lines continue straight back
    # ``root_cap_ext_src`` source px (centre moves from S to C = S - dir*ext)
    # and close with a semicircular end (radius == sleeve outer ink half
    # width, same 12 src ink rim + same yellow fill as the sleeve strip).
    # The canvas then holds a COMPLETE arm silhouette (closed shoulder) that
    # is meant to be drawn as-is on the topmost layer — no root alpha ramp,
    # no silhouette clip, no inner-line melt. Typing enables it so the arm
    # visibly sits IN FRONT OF the chin/face outline instead of looking like
    # it is tucked behind the head (round 38 user screenshot: screen-right
    # arm reaching KeyS under the chin line).
    'root_cap': False,
    # Round 41 (肩部銜接處要是封閉線條): SIGNED.  >0 extends the two sleeve ink
    # lines straight behind S by ``ext`` px before closing with the semicircle;
    # <0 pushes the cap centre BELOW S (C = S + dir*|ext|) so the round cap
    # bulges out as a shoulder ball whose apex sits only (R - |ext|) above S.
    # Needed because the chin ink band bottom sits only ~46-50 src px above the
    # shoulder anchors: with ext > 0 and the r40 taper (R 52.6) the cap apex
    # climbed into that band and the cap arc merged with the chin line again
    # (looked "open"); ext = -10 puts the apex ~8 src px clear below the band
    # for every typing/mouse pose (all keys are within +/-37 deg of straight down).
    'root_cap_ext_src': 0.0,
    'root_cap_ink_src': 0.0,       # 0 = measured strip ink width (12 src px)
    # Round 40 (手臂要有些些粗細分別，越上臂越粗一些些，不是生硬的柱狀体): the
    # sleeve cross-section tapers linearly from half_wrist (== paw wrist band at
    # hand_scale) at the wrist to half_wrist * sleeve_taper at the fixed shoulder
    # S. 1.0 = the old constant-width cylinder.
    'sleeve_taper': 1.0,
}


def _bstyle(style=None):
    if not style:
        return dict(BONE_ARM_STYLE)
    out = dict(BONE_ARM_STYLE)
    out.update(style)
    return out


def angle_from_down_deg(v):
    """Angle of vector v=(x, y) measured from straight down (0,1); positive = screen-right."""
    return math.degrees(math.atan2(float(v[0]), float(v[1])))


def rot_from_down(deg):
    """Orthogonal matrix adding deg to angle_from_down: R @ (0,L) = (L*sin, L*cos)."""
    a = math.radians(float(deg))
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, s], [-s, c]], dtype=np.float64)


def _unit(v):
    v = np.asarray(v, dtype=np.float64)
    n = float(np.hypot(v[0], v[1]))
    if n < 1e-9:
        return np.array([0.0, 1.0], dtype=np.float64)
    return v / n


def _cubic_eval(p0, p1, p2, p3, n_dense=900, step=2.0):
    """Uniform arc-length samples of a cubic Bezier (ds in source px)."""
    t = np.linspace(0.0, 1.0, int(n_dense), dtype=np.float64)[:, None]
    u = 1.0 - t
    P = (u ** 3) * p0 + 3.0 * (u * u) * t * p1 + 3.0 * u * (t * t) * p2 + (t ** 3) * p3
    seg = np.hypot(np.diff(P[:, 0]), np.diff(P[:, 1]))
    s_dense = np.concatenate(([0.0], np.cumsum(seg)))
    total = max(1e-6, float(s_dense[-1]))
    n_out = max(4, int(round(total / max(0.5, float(step)))) + 1)
    s_t = np.linspace(0.0, total, n_out)
    tt = np.interp(s_t, s_dense, t.ravel())[:, None]
    uu = 1.0 - tt
    pts = (uu ** 3) * p0 + 3.0 * (uu * uu) * tt * p1 + 3.0 * uu * (tt * tt) * p2 + (tt ** 3) * p3
    d1 = 3.0 * (uu * uu) * (p1 - p0) + 6.0 * uu * tt * (p2 - p1) + 3.0 * (tt * tt) * (p3 - p2)
    d2 = 6.0 * uu * (p2 - 2.0 * p1 + p0) + 6.0 * tt * (p3 - 2.0 * p2 + p1)
    tang = d1 / np.maximum(1e-9, np.hypot(d1[:, 0], d1[:, 1])[:, None])
    speed = np.hypot(d1[:, 0], d1[:, 1])
    kappa = np.abs(d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]) / np.maximum(1e-12, speed ** 3)
    return pts, tang, s_t, kappa


def solve_two_bone_centerline(S, E, W_sleeve, finger_deg, style=None):
    """C1 smooth centreline passing exactly through S -> E -> W_sleeve.

    Piece 1 (upper arm) leaves shoulder along S->E (no sideways hook at shoulder)
    and arrives at the elbow anchor E with tangent t_E; piece 2 (forearm) leaves E
    with the SAME unit tangent t_E, so there is zero sharp angle at the elbow
    while the arm keeps a natural, softly curved joint bend. Tangent direction
    rotates monotonically from S->E to forearm direction (single C bend, never an
    S-wiggle). Ends at W_sleeve slightly inside the paw cuff.
    """
    st = _bstyle(style)
    S = np.asarray(S, dtype=np.float64)
    E = np.asarray(E, dtype=np.float64)
    W_sleeve = np.asarray(W_sleeve, dtype=np.float64)
    l1 = max(20.0, float(np.hypot(*(E - S))))
    l2 = max(20.0, float(np.hypot(*(W_sleeve - E))))
    d_upper = _unit(E - S)
    d_fore = _unit(W_sleeve - E)
    # Bisector tangent at elbow (if bones nearly collinear, use forearm direction)
    bis = d_upper + d_fore
    t_E = _unit(bis) if float(np.hypot(bis[0], bis[1])) > 1e-3 else d_fore
    hr = float(st['handle_ratio'])
    # Piece 1
    p0, p3 = S, E
    p1 = S + d_upper * (l1 * hr)
    p2 = E - t_E * (l1 * (hr - 0.02))
    # Piece 2: start tangent == t_E (C1 continuity); end tangent gently bends
    # toward palm direction for a soft wrist transition (no hook, no stiff stick).
    f_tilt = math.radians(float(finger_deg))
    d_palm = np.array([math.sin(f_tilt), math.cos(f_tilt)], dtype=np.float64)
    wb = float(st['wrist_dir_blend'])
    t_W = _unit(d_fore * (1.0 - wb) + d_palm * wb)
    q0, q3 = E, W_sleeve
    q1 = E + t_E * (l2 * (hr - 0.02))
    q2 = W_sleeve - t_W * (l2 * hr)
    pts1, tg1, s1, k1 = _cubic_eval(p0, p1, p2, p3, step=st['sample_step_src'])
    pts2, tg2, s2, k2 = _cubic_eval(q0, q1, q2, q3, step=st['sample_step_src'])
    # Concatenate without duplicating elbow anchor sample
    pts = np.vstack([pts1[:-1], pts2])
    tang = np.vstack([tg1[:-1], tg2])
    s_arc = np.concatenate([s1[:-1], s1[-1] + s2])
    kappa = np.concatenate([k1[:-1], k2])
    # Consistent cross-section normal perpendicular to tangent (screen x right, y down)
    normals = np.column_stack((tang[:, 1], -tang[:, 0]))
    return pts, tang, normals, s_arc, kappa


def solve_single_arc_centerline(S, W_sleeve, wrist_tangent_deg, side, style=None):
    """Joint-free smooth single-arc sleeve centreline from ``S`` to ``W_sleeve``.

    One cubic Bezier with NO intermediate elbow joint point. The wrist end tangent
    is EXACTLY the paw cuff axis (``wrist_tangent_deg``, angle from straight down)
    so the sleeve's side ink lines continue the paw's own wrist-band lines with
    zero kink / zero cuff step (no visible wrist joint).
      * with t1 fixed the start tangent angle psi0 (relative to the chord
        S->W_sleeve, positive = outward) and both handle lengths (a0, a1) are
        searched vectorised over a dense candidate grid;
      * feasible candidates need zero tangent rotation reversal (no S-hook),
        curvature radius >= arc_min_R_src everywhere and a non-stick sagitta
        (>= arc_bow_min_src, capped at 0.13*chord);
      * outward-bowing candidates are preferred; where the wrist-aligned tangent
        geometry makes an outward bow impossible, the best smooth convex arc on
        the other side (or the least-curved smooth solution) is taken instead.

    Returns ``(pts, tang, normals, s_arc, kappa)`` with uniform arc-length sampling
    and unsigned curvature magnitude (same contract as ``_cubic_eval``).
    """
    st = _bstyle(style)
    S = np.asarray(S, dtype=np.float64)
    Ws = np.asarray(W_sleeve, dtype=np.float64)
    c = Ws - S
    L = max(25.0, float(np.hypot(c[0], c[1])))
    u_c = c / L
    out_sign = -1.0 if str(side) == 'left' else 1.0
    n_out = np.array([-u_c[1], u_c[0]], dtype=np.float64)
    if float(n_out[0]) * out_sign < 0.0:
        n_out = -n_out

    th = math.radians(float(wrist_tangent_deg))
    t1 = np.array([math.sin(th), math.cos(th)], dtype=np.float64)

    R_target = float(st.get('arc_R_target_src', 265.0))
    R_floor = float(st.get('arc_min_R_src', 155.0))
    k_target = 1.0 / R_target
    k_floor = 1.0 / R_floor
    bow_min = min(float(st.get('arc_bow_min_src', 30.0)), 0.13 * L)

    psi_degs = np.linspace(-85.0, 89.0, 36)
    a_vals = np.linspace(0.10, 0.70, 8)
    f32 = np.float32
    psi = np.radians(psi_degs).astype(np.float64)
    t0c = np.cos(psi)[:, None].astype(f32)
    t0n = np.sin(psi)[:, None].astype(f32)
    uc32 = u_c.astype(f32); no32 = n_out.astype(f32); S32 = S.astype(f32); Ws32 = Ws.astype(f32)
    t132 = t1.astype(f32)
    dir_c = uc32[None, :] * t0c + no32[None, :] * t0n                   # (P, 2)
    A0 = (a_vals * L).astype(f32)[None, :, None]
    A1 = (a_vals * L).astype(f32)[None, None, :]
    P1 = S32[None, None, None, :] + dir_c[:, None, None, :] * A0[..., None]   # (P, A, 1, 2)
    P2 = Ws32[None, None, None, :] - t132[None, None, None, :] * A1[..., None]  # (1, 1, A, 2)

    n_t = 33
    tt = np.linspace(0.0, 1.0, n_t, dtype=f32)[None, None, None, :, None]
    uu = 1.0 - tt
    pts_b = (uu ** 3) * S32[None, None, None, None, :] \
        + 3.0 * (uu * uu) * tt * P1[:, :, :, None, :] \
        + 3.0 * uu * (tt * tt) * P2[:, :, :, None, :] \
        + (tt ** 3) * Ws32[None, None, None, None, :]
    d1 = 3.0 * (uu * uu) * (P1 - S32[None, None, None, :])[:, :, :, None, :] \
        + 6.0 * uu * tt * (P2 - P1)[:, :, :, None, :] \
        + 3.0 * (tt * tt) * (Ws32[None, None, None, :] - P2)[:, :, :, None, :]
    d2 = 6.0 * uu * (P2 - 2.0 * P1 + S32[None, None, None, :])[:, :, :, None, :] \
        + 6.0 * tt * (Ws32[None, None, None, :] - 2.0 * P2 + P1)[:, :, :, None, :]
    speed = np.hypot(d1[..., 0], d1[..., 1])
    cross = d1[..., 0] * d2[..., 1] - d1[..., 1] * d2[..., 0]
    kabs = np.abs(cross) / np.maximum(1e-12, speed ** 3)
    kmax = kabs.max(axis=3).astype(np.float64)                        # (P, A, A)

    tang_b = d1 / np.maximum(1e-9, speed)[..., None]
    angs = np.degrees(np.unwrap(np.arctan2(tang_b[..., 0], tang_b[..., 1]), axis=3))
    da = np.diff(angs, axis=3)
    net = angs[..., -1] - angs[..., 0]
    rev = np.where(np.abs(net) > 1e-4,
                   np.sum(np.maximum(0.0, -da * np.sign(net)[..., None]), axis=3),
                   np.sum(np.abs(da), axis=3)).astype(np.float64)      # (P, A, A)
    seg = np.hypot(np.diff(pts_b[..., 0], axis=3), np.diff(pts_b[..., 1], axis=3))
    ext = (seg.sum(axis=3) / L).astype(np.float64)
    bowv = (pts_b - S32[None, None, None, None, :]) @ no32
    bow = bowv.max(axis=3).astype(np.float64)
    babs = np.abs(bowv).max(axis=3).astype(np.float64)

    k_valid = kmax <= k_floor
    smooth = k_valid & (rev < 0.5)
    good = smooth & (babs >= 0.9 * bow_min)
    out = good & (bow > 0.5 * bow_min)
    if np.any(out):
        pool = out
    elif np.any(good):
        pool = good
    elif np.any(smooth):
        pool = smooth
    elif np.any(k_valid):
        pool = k_valid
    else:
        pool = np.ones_like(k_valid)
    bow_cap = float(st.get('arc_bow_max_src', 0.0) or 0.0)
    if bow_cap > 0.0:
        # Round 31: keep the arc within a maximum outward sagitta. Widen the
        # pool step by step (best -> good -> smooth -> valid) until a capped
        # candidate exists, so the result NEVER flips back to the wide bow on
        # frames where the dense pool happens to have no candidate under the
        # cap (that flicker showed up at one nod offset). Only the mid-arc
        # path changes; shoulder S, wrist W_sleeve and rigid paw stay untouched.
        for base in (pool, good, smooth, k_valid, np.ones_like(k_valid)):
            cand = base & (bow <= bow_cap)
            if np.any(cand):
                pool = cand
                break
    if np.any(k_valid):
        score = -np.abs(kmax - k_target) * 80000.0 - rev * 300.0 - np.abs(ext - 1.12) * 30.0
    else:
        score = -kmax * 1e6 - rev * 10.0
    score = np.where(pool, score, -1e18)
    bi = int(np.argmax(score))
    pi, a0i, a1i = np.unravel_index(bi, kmax.shape)

    p1 = S + dir_c[pi].astype(np.float64) * (a_vals[a0i] * L)
    p2 = Ws - t1 * (a_vals[a1i] * L)
    pts, tang, s_arc, kappa = _cubic_eval(S, p1, p2, Ws, step=float(st['sample_step_src']))
    normals = np.column_stack((tang[:, 1], -tang[:, 0]))
    return pts, tang, normals, s_arc, kappa


def solve_straight_centerline(S, W_sleeve, style=None):
    """Dead-straight sleeve centreline: ONE line segment ``S -> W_sleeve``.

    Round 7 (手都不要弯曲): the sleeve is a ruler-straight tube from the fixed
    shoulder to the sleeve end — zero curvature (kappa == 0) everywhere, uniform
    arc-length sampling, same return contract as ``solve_single_arc_centerline``
    so the renderer treats it identically (constant cross-section, no widening).
    """
    st = _bstyle(style)
    S = np.asarray(S, dtype=np.float64)
    Ws = np.asarray(W_sleeve, dtype=np.float64)
    v = Ws - S
    L = max(1e-6, float(np.hypot(v[0], v[1])))
    u = v / L
    n_out = max(4, int(round(L / max(0.5, float(st['sample_step_src'])))) + 1)
    s_arc = np.linspace(0.0, L, n_out)
    pts = S[None, :] + u[None, :] * s_arc[:, None]
    tang = np.broadcast_to(u, (n_out, 2)).astype(np.float64).copy()
    normals = np.column_stack((tang[:, 1], -tang[:, 0]))
    kappa = np.zeros(n_out, dtype=np.float64)
    return pts, tang, normals, s_arc, kappa


def finger_out_deg(target, style=None):
    """Outward finger splay (deg) for keys outside the central zone (中央区域以外微微朝外).

    Round 8: a hand pressing a key outside the central band should NOT stay a
    ruler-straight stick along the arm — its fingers tilt a little toward the
    OUTSIDE (away from the keyboard centre, sign follows target_x - centre_x),
    while keys inside the band keep the aligned direction (zero wrist kink).
    The splay blends in smoothly (smoothstep) across ``finger_out_ramp_src`` and
    fades out again near the resting fingertip so the poke retract animation has
    no pop when the rest artwork takes over.
    """
    st = _bstyle(style)
    cx = st.get('finger_out_center_x')
    mx = float(st.get('finger_out_max_deg', 0.0) or 0.0)
    if cx is None or mx <= 0.0:
        return 0.0
    K = np.asarray(target, dtype=np.float64)
    band = float(st.get('finger_out_band_src', 85.0))
    ramp = max(1.0, float(st.get('finger_out_ramp_src', 110.0)))
    ddx = float(K[0]) - float(cx)
    d = abs(ddx)
    if d <= band:
        return 0.0
    t = min(1.0, (d - band) / ramp)
    delta = math.copysign(mx * t * t * (3.0 - 2.0 * t), ddx)
    rx = st.get('finger_out_rest_x')
    if rx is not None:
        rw = min(1.0, abs(float(K[0]) - float(rx)) / max(1.0, float(st.get('finger_out_rest_ramp_src', 96.0))))
        delta *= rw * rw * (3.0 - 2.0 * rw)
    return float(delta)


def aligned_finger_deg(shoulder, target, side, wrist_to_tip, wrist_axis_off_deg,
                       style=None, iterations=44):
    """Finger angle so the rigid paw cuff axis EQUALS the straight chord S->W_sleeve.

    With a straight sleeve the centreline direction is the chord S -> W_sleeve.
    For the paw cuff (wrist band) to continue that line with zero kink, the paw
    rotation ``f`` must satisfy ``f + wrist_axis_off_deg == angle(S->W_sleeve(f))``.
    Rotating the rigid paw moves W around K so the chord angle itself depends on
    f; the residual is strictly increasing in f (d chord / df ~ hand_len/chord <
    0.3) so bisection finds the single root. Returns f in degrees from straight
    down (positive = screen-right).
    """
    st = _bstyle(style)
    S = np.asarray(shoulder, dtype=np.float64)
    K = np.asarray(target, dtype=np.float64)
    off = np.asarray(wrist_to_tip, dtype=np.float64)
    cuff = float(st.get('cuff_overlap_src', 6.0))

    def resid(f):
        b = solve_bone_chain(S, K, side, off, st, finger_deg=f)
        # Same sleeve end as BoneArmTemplate.solve: W + cuff overlap along the
        # wrist-band axis (NOT the palm axis) so the chord is what gets drawn.
        wd_deg = f + float(wrist_axis_off_deg)
        wd = np.array([math.sin(math.radians(wd_deg)),
                       math.cos(math.radians(wd_deg))], dtype=np.float64)
        chord = angle_from_down_deg(b['W'] + wd * cuff - b['S'])
        d = wd_deg - chord
        while d > 180.0:
            d -= 360.0
        while d < -180.0:
            d += 360.0
        return d

    lo, hi = -179.0, 179.0
    for _ in range(int(iterations)):
        mid = 0.5 * (lo + hi)
        if resid(mid) > 0.0:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


def solve_bone_chain(shoulder, target, side, wrist_to_tip, style=None,
                     finger_deg=None, elbow_offset=None):
    """Solve unified arm bone anchors so rigid paw fingertip lands exactly on target.

    All inputs/outputs are in ONE coordinate space (caller passes source-canvas
    coords; never mixes window, leaned and unleaned frames).
    - S: fixed canonical shoulder (never moves).
    - E: elbow bone anchor near canonical resting upper-arm elbow (bounded pull),
         or exact ``S + elbow_offset`` when ``elbow_offset`` is given (e.g. curved
         hold-head presets that swing around the outside of the head).
    - W: wrist bone anchor solved backwards from target K along palm direction,
         so fingertip W + R @ wrist_to_tip == K with ZERO error and unchanged
         hand bone length (paw never scales with key distance).
    - ``finger_deg`` overrides the default small downward key-aim tilt (pass an
         angle measured from straight down in degrees for curved poses such as
         hugging the head sides).
    """
    st = _bstyle(style)
    S = np.asarray(shoulder, dtype=np.float64)
    K = np.asarray(target, dtype=np.float64)
    off = np.asarray(wrist_to_tip, dtype=np.float64)
    out_sign = -1.0 if str(side) == 'left' else 1.0

    if finger_deg is None:
        gain = float(st['palm_tilt_gain'])
        fmax = float(st['palm_max_tilt_deg'])
        finger_deg = float(np.clip((K[0] - S[0]) * gain, -fmax, fmax))
    else:
        finger_deg = float(finger_deg)
    base_deg = angle_from_down_deg(off)
    sprite_deg = finger_deg - base_deg          # rigid rotation applied to paw sprite
    R = rot_from_down(sprite_deg)
    rot_off = R @ off
    W = K - rot_off                             # wrist anchor (exact rigid solve)

    # Elbow anchor: explicit offset if provided, else canonical resting elbow + bounded pull.
    if elbow_offset is not None:
        E_base = S + np.asarray(elbow_offset, dtype=np.float64)
        E = E_base.copy()
    else:
        e_out = float(st['elbow_out_src']) * out_sign
        e_down = float(st['elbow_down_src'])
        E_base = S + np.array([e_out, e_down], dtype=np.float64)
        d_ew = W - E_base
        mx = float(st['elbow_pull_max_x_src'])
        my = float(st['elbow_pull_max_y_src'])
        ex = float(np.clip(d_ew[0] * float(st['elbow_pull_x']), -mx, mx))
        ey = float(np.clip(d_ew[1] * float(st['elbow_pull_y']), -my, my))
        E = E_base + np.array([ex, ey], dtype=np.float64)
        # Guarantee a natural OUTWARD C-curve even when target lies along S->E_base
        # or inward of shoulder (e.g. Backspace/Space). Only adjusts perpendicular
        # distance of E from chord S->W, never shifts endpoints S or W.
        vx_c, vy_c = float(W[0] - S[0]), float(W[1] - S[1])
        ch_len = math.hypot(vx_c, vy_c)
        if ch_len > 1.0:
            nx, ny = -vy_c / ch_len, vx_c / ch_len
            if nx * out_sign < 0.0:
                nx, ny = -nx, -ny
            bow = (E[0] - S[0]) * nx + (E[1] - S[1]) * ny
            min_b = float(st.get('min_elbow_bow_src', 48.0))
            max_b = float(st.get('max_elbow_bow_src', 135.0))
            bow_new = min(max(bow, min_b), max_b)
            E = E + np.array([nx, ny], dtype=np.float64) * (bow_new - bow)

    # Sleeve extends past wrist along PALM/FINGER axis into the opaque paw cuff so
    # the sleeve's side ink lines run parallel and directly beneath the paw's own
    # original black outlines (no lateral offset, no wrist step or speck).
    d_palm = np.array([math.sin(math.radians(finger_deg)),
                       math.cos(math.radians(finger_deg))], dtype=np.float64)
    W_sleeve = W + d_palm * float(st['cuff_overlap_src'])
    return {
        'S': S, 'E': E, 'E_base': E_base, 'W': W, 'K': K, 'W_sleeve': W_sleeve,
        'off_rot': rot_off, 'tip_actual': W + rot_off,
        'finger_deg': finger_deg, 'base_deg': base_deg, 'sprite_deg': sprite_deg,
        'upper_len': float(np.hypot(*(E - S))),
        'forearm_len': float(np.hypot(*(W - E))),
    }


# Curved hold-head / dizzy arm preset (shared by all IPs; derived from meta.skeleton).
HUG_ARM_STYLE = {
    'hand_scale': 0.80,            # matches mouse hand scale: original paw never enlarged
    'sleeve_scale': 0.80,          # EXACTLY the paw scale so cuff width/ink matches the paw wrist band (no step)
    'handle_ratio': 0.42,
    'wrist_dir_blend': 0.90,
    'cuff_overlap_src': 6.0,
    'root_fade_src': 0.0,          # root merged into torso yellow via hide_limb_root_in_mask
    'sample_step_src': 3.0,
    'hug_finger_deg': 156.0,       # fingers point UP and ~24 deg INWARD toward head (left +156, right -156)
    'hug_elbow_out_scale': 1.88,   # elbow pushed outward so forearm wraps around outside of cheek
    'hug_elbow_up_frac': 0.28,     # elbow sits slightly below jaw height (S_y - up_frac*|dy_head|)
    # Round 12 (头晕抱头): 手可以稍微长些 — the hold paw may reach a little longer
    # / higher than the raw head_sides anchor so both paws cup the head sides at
    # temple height (fingertips level with the eyes): hold_K = head_sides +
    # (side_sign*hug_reach_out_src, -hug_reach_up_src). Style-driven -> shared by
    # every IP using the hug rig; set 0 to fall back to raw head_sides.
    'hug_reach_out_src': 6.0,
    'hug_reach_up_src': 42.0,
    # Round 14 (手臂與身體連接處下移些，固定錨點): the hold-head shoulder anchor
    # is the canonical skeleton shoulder DROPPED by hug_anchor_drop_src src px
    # (still one fixed anchor on the torso, above the rigid waist zone y=1000).
    # The junction where the sleeve outline meets the torso contour therefore
    # sits lower on the shoulder instead of right under the chin.
    # Round 15: the canonical shoulder itself moved down 40 src px (y 946 -> 986),
    # so the extra hug drop shrinks to 10 to keep the round-14 hold anchor at 996.
    # Round 16 (肩膀又掉得太下来了，再上去一点): canonical shoulder raised to 970,
    # hug drop = 26 keeps the same round-14/15 hold anchor y = 996.
    'hug_anchor_drop_src': 26.0,
    # Round 15 ink: 0.80 scale hug arm gets the same rendered outline (~12.5 src)
    # as the untouched rest-arm artwork.
    'ink_boost_src': 4.4,
    # Round 14 (胳肢窩線條收一些): radial (d0, d1) src px from the dropped anchor
    # inside which the sleeve's INNER half that lies inside the torso silhouette
    # is hidden — its inner ink line dissolves into the chest instead of drawing
    # a second line across it; tuned so the fade ends inside the torso outline /
    # chin-shadow band on each side.
    'hug_inner_hide_zone_src': {'left': (76.0, 96.0), 'right': (58.0, 76.0)},
    # Round 31 (畫面右邊的抱頭手臂不要有縫): cap the hold-head arc sagitta at the
    # left arm's solved bow (~53 src px). Without it the right arm picked an
    # 85 src bow (paw cuff-axis asymmetry) and its sleeve inner ink floated
    # ~24 src px outside the torso contour, leaving an orange background wedge
    # between arm and cheek/armpit. With the cap both arms hug the body tight.
    'arc_bow_max_src': 56.0,
    # Round 37 (畫面右邊的抱頭手臂不要有縫 + 肩膀稍微調高、剛好遮住一點點臉):
    # the hand-drawn body is not mirror-symmetric around the skeleton axis (left
    # shoulder sits ~23 src px closer to the body centre than the right one, and
    # blush centre = 758 vs skeleton centre = 769.5), so with identical style
    # values the RIGHT sleeve overlapped the face/cheek ~20-30 src px LESS than
    # the left arm (cheek rows 640-760 dipped to +2..+10 px -> background sliver).
    # Per-side style overrides keep the left (reference) arm untouched and pull
    # the right hold-head paw 18 src px further onto the cheek + raise the right
    # shoulder anchor 8 src px (drop 26 -> 18): right arm now hugs the cheek like
    # the left one (overlap at cheek rows 620-740 now 24..45 px, was 2..24).
    'hug_style_by_side': {
        'right': {'hug_reach_out_src': -12.0, 'hug_anchor_drop_src': 18.0},
    },
}


def hug_side_style(style, side):
    """Round 37: merged hug style for one side (applies ``hug_style_by_side``)."""
    st = dict(HUG_ARM_STYLE)
    if style:
        st.update(style)
    per = st.get('hug_style_by_side') or {}
    over = per.get(str(side))
    if over:
        st.update(over)
    return st


# Round 7: straight typing sleeve (手都不要弯曲) — same shared rig/proportions as
# BONE_ARM_STYLE, but the sleeve centreline is ONE straight line S->W_sleeve and
# the paw rotation is solved so its cuff axis continues the arm with zero kink.
TYPE_ARM_STYLE = {
    'arc_straight': True,
    # Round 15 (手的长度要有限制，按不到的就不按了): the arm never stretches past
    # this chord length (src px, shoulder -> target). A key farther than this from
    # its shoulder is simply not pressed (the hand stays at rest).
    # Round 22 (左半边按钮都要按得到 / 键盘一分为二 左右手各按一半): the user
    # rejected skipping keys just because the sleeve leaves the body outline, and
    # wants every key of the keyboard pressable. The farthest of the 60
    # calibrated keys is Backquote ≈ 603 src (Digit7 ≈ 597, Digit1 ≈ 578,
    # Digit8 ≈ 571, Tab ≈ 566, KeyU ≈ 563, Digit2 ≈ 556, Digit9 ≈ 550 from the
    # fixed shoulders; 250–1000 px windows all within 603). 610 keeps a small
    # margin so ALL 60 keys are pressed; only truly far targets (cross-body
    # PrintScreen 660, off-keyboard targets > 610) are still skipped.
    'max_reach_src': 610.0,
    # Round 8: keys outside the central keyboard band splay fingers outward a
    # little (中央区域以外微微手指朝外); centre x / rest x are filled per call.
    'finger_out_band_src': 85.0,
    'finger_out_ramp_src': 110.0,
    'finger_out_max_deg': 15.0,
    'finger_out_rest_ramp_src': 96.0,
    # Round 42 (「手與手臂是連起來的，不是封閉線條，肩部也不是封閉線條」「肩膀
    # 部位不要出身體外」): the closed capsule shoulder cap is GONE.  The sleeve
    # is a normal open-top tube again: its squared root at S is feathered by
    # loonbao_ip._draw_rig_arm (reveal_straight_arm_root pad 0 / fade 8) and
    # clipped to the body silhouette over the shoulder zone (_clip_arm_root,
    # _ARM_ROOT_CLIP_LEN_SRC) so the shoulder never pokes outside the torso
    # contour; the inner (chest-facing) ink line dissolves into the chest via
    # _arm_melt_inner_root.  No closed arc anywhere at the shoulder.
    'root_cap': False,
    # Round 39 (手指是平的往下方向 / 手變長時保持圖層在上面): the typing paw no
    # longer rotates with the arm chord.  The rigid paw keeps the REST artwork's
    # orientation — fingers flat, pointing straight DOWN (finger_deg == 0) — while
    # the ruler-straight sleeve still aims at the key.
    # Round 42 (手掌不是封閉線條): the r39 half-disk / r40 full-dome wrist cap is
    # GONE too — the palm is the untouched original type paw (rows hy0..h, open
    # top wrist band whose side ink lines run straight into the hand outline, no
    # ink ring around the palm → hand and sleeve read as ONE continuous limb).
    # The bent wrist (vertical paw + angled chord) is closed by letting the
    # sleeve run PAST the wrist pivot along its own chord by a pose-adaptive
    # overlap (wrist_join_open): the sleeve's own yellow + outer ink line fill
    # the outer-bend wedge and hand over to the paw's outline (no V gap, no
    # closed cap line).
    'force_finger_deg': True,
    'wrist_ball_joint': False,
    'cuff_overlap_src': 0.0,
    # Round 43/44/45 (「手臂按鈕時依然肩膀出框…手臂再收進來一點點」): the typing paw /
    # sleeve drops 0.88 → 0.75 → 0.71 (paw band half 51.5*0.71 = 36.6 src px, wrist
    # half width) with sleeve_taper 1.16 → 1.05 → 1.035 (root half 37.9), so the
    # sleeve's outer ink edge sits inside the torso flank instead of poking past
    # the shoulder contour; shoulder_in_src (below) tucks the shoulder anchor a
    # further 5 px inward.  _clip_arm_root's silhouette clip still trims the
    # first few px at the root (window from _arm_root_clip_len, capped at 60 px).
    'hand_scale': 0.71,
    'wrist_join_open': True,
    'wrist_join_pad_src': 1.0,
    'wrist_join_max_src': 26.0,
    # Round 40 (手臂要有些些粗細分別，越上臂越粗一些些，不是生硬的柱狀体): the
    # straight sleeve is a gentle cone — shoulder end wider than the wrist
    # end (wrist half width stays == paw band at hand_scale so the sleeve ink
    # lines meet the paw's wrist-band ink lines seamlessly).  Round 44 kept the
    # cone but slimmed it (1.16 → 1.05); round 45: 1.035.
    'sleeve_taper': 1.035,
    # Round 45 (手臂再收進來一點點): tuck the typing shoulder anchor toward the
    # body centre by this many src px (left +x, right -x; loonbao_ip.
    # _type_shoulder_src).  Canonical skeleton shoulder untouched for rest /
    # mouse / hug.  With 5 px the sleeve root outer edge sits ~2 px inside the
    # torso contour instead of riding its outline (visible arm ~5 px further in).
    'shoulder_in_src': 5.0,
    # Round 45 (「手的線要跟外面的黑框線一樣粗，現在太細了」): the hand_scale
    # reduction had shrunk the rendered sleeve/paw ink to ~9.5 effective src px
    # while the body contour is 12-14 src px (dark core ~2 px → 1.5 px on the
    # 304 window).  This post-render outline dilation adds k src px on every
    # side of the already-composed arm (sleeve + paw + wrist miter together),
    # so the visible stroke weight is independent of hand_scale and matches the
    # body contour.  Because it also grows the outer silhouette by k px, the
    # hand_scale above is compensated (template root half 37.9 + 2.1 = 40.0,
    # wrist half 36.6 + 2.1 = 38.7 — same visible outer width as r44, minus the
    # 5 px shoulder tuck).
    'outline_add_src': 2.1,
    # Round 53 (按鍵的手黑描線必須與手臂的一樣粗): the user-drawn typing paw's
    # own ink line is already ~14 src px thick vs the sleeve's ~8 px, so the
    # global ink_boost_src (2.9) made the paw stroke ~40% thicker than the
    # sleeve.  Keep the sleeve boost but only let pre-paw rows feed the ink
    # growth mask; the paw's own outline stays at its native weight (and the
    # two meet at the same ~13 src px after the shared outline_add pass).
    'paw_ink_from_row': 286,
    'hand_ink_extra_src': 0.0,
}


# Round 7: straight mouse-control arm preset (shared core; rigid original paw at
# fixed 0.80, slim sleeve that stretches in length only). 摸滑鼠的手要伸直（不要
# 弯曲）: sleeve is ONE straight line S->W_sleeve and the paw rotation is solved so
# its cuff axis continues the arm — fingers end up slightly OUTWARD on the mouse.
MOUSE_ARM_STYLE = {
    'hand_scale': 0.80,
    'min_elbow_bow_src': 56.0,
    'max_elbow_bow_src': 140.0,
    'sleeve_scale': 0.80,          # EXACTLY the paw scale so cuff width/ink matches the paw wrist band (no step)
    'handle_ratio': 0.30,
    'wrist_dir_blend': 0.90,
    'cuff_overlap_src': 6.0,
    'root_fade_src': 0.0,
    'sample_step_src': 3.0,
    'press_dip_src': 0.0,
    'palm_max_tilt_deg': 18.0,
    # Round 7: 摸滑鼠的手要伸直（不要弯曲）→ straight sleeve S->W_sleeve; the paw
    # rotation is solved so its cuff axis continues the arm, leaving the fingers
    # pointing slightly OUTWARD onto the mouse button (微微朝外按在滑鼠键上).
    'arc_straight': True,
    # Round 16 (手掌不会有那条线 / 大拇指+三根短指往下握住滑鼠): the mouse arm now
    # uses its OWN drawn Q-style grip paw (meta variant 'mouse_rig', baked by
    # _build_loonbao_idle_assets.build_mouse_rig_arms): the wrist band is drawn
    # collinear with the sleeve, the three short fingers already hang ~26° toward
    # the palm side and the thumb peeks out on the inner side. So the paw simply
    # aligns to the straight chord again (zero wrist kink, no ball-joint cap arc
    # across the palm, no forced finger angle) and only the shared cuff overlap
    # hides the sleeve end under the opaque wrist band.
    'force_finger_deg': False,
    'wrist_ball_joint': False,
    'cuff_overlap_src': 6.0,
    # Round 15 ink: mouse preset overrides the shared boost so the thinner
    # 0.80 sleeve/paw scales land at the same rendered ink as the rest arm.
    'ink_boost_src': 3.6,
    # Round 8: mouse is far outside the central band -> fingers keep a small
    # steady outward splay (微微朝外按在滑鼠键上).
    'finger_out_band_src': 85.0,
    'finger_out_ramp_src': 110.0,
    'finger_out_max_deg': 8.0,
    'finger_out_rest_ramp_src': 96.0,
    # Round 42: open shoulder again — same as typing: no closed capsule cap
    # (loonbao_ip._draw_mouse_arm runs the root feather + silhouette clip).
    'root_cap': False,
}


def hug_shoulder(meta, side, style=None):
    """Round 14: fixed hold-head shoulder anchor = canonical shoulder + hug drop.

    The hold-head arm keeps ONE fixed anchor on the torso (same every frame), but
    it sits ``hug_anchor_drop_src`` below the canonical ``meta.skeleton`` shoulder
    so the arm/torso junction is a little lower on the shoulder. The canonical
    shoulder itself is untouched for rest / typing / mouse / sign.
    """
    st = hug_side_style(style, side)
    S = np.asarray(skeleton_arm(meta, side)['shoulder'], dtype=np.float64).copy()
    S[1] += float(st.get('hug_anchor_drop_src', 0.0))
    return S


def hug_bone_params(meta, side, t, style=None, hold_offset=(0.0, 0.0)):
    """Curved hold-head keyframe target (K_src, finger_deg, elbow_offset) in source coords.

    Every anchor is derived from ``meta.skeleton`` via ``skeleton_arm`` and
    ``skeleton_head_sides`` — no per-animation shoulder or ad-hoc canvas point:
      * t=0: paw at resting fingertip, fingers hanging down, elbow at resting elbow.
      * t=1: paw cups head side at temple height (``head_sides`` + round-12 reach
        offsets ``hug_reach_out_src`` / ``hug_reach_up_src``), fingers point
        up-inward, elbow swung OUTSIDE the cheek so the C1 arm curve hugs the
        head from outside instead of cutting straight across the face/chin.
    Between 0 and 1 the fingertip swings on an outward polar arc around the fixed
    shoulder with monotonically growing radius (never crosses belly, never stubs).

    Round 13 (暈頭轉向：兩端分開的骨骼): ``hold_offset`` (canvas src px) moves ONLY
    the hold (paw-on-head) endpoint — the shoulder anchor S never moves. Callers
    pass the head-bone displacement expressed in the torso frame (e.g. the head
    nod translation) so the palm rides with the head while the sleeve root stays
    pinned to the body shoulder; the single-arc solve re-fits length/curvature
    from S to the moved target every frame. At t=0 the offset has no effect
    (rest tip is unchanged), so the rest pose still lines up with the rest arms.

    Round 14: S comes from ``hug_shoulder`` (fixed anchor dropped below the
    canonical shoulder); the hold target and the rest tip are unchanged.
    """
    st = hug_side_style(style, side)
    sk_arm = skeleton_arm(meta, side)
    S = hug_shoulder(meta, side, st)
    rest_tip = np.asarray(sk_arm['rest_tip'], dtype=np.float64)
    sign = -1.0 if str(side) == 'left' else 1.0
    out_sign = -1.0 if str(side) == 'left' else 1.0
    hs = skeleton_head_sides(meta).get(str(side))
    if hs is None:
        hs = (S[0] + sign * 110.0, S[1] - 352.0)
    # Round 12: hold paw reaches a little longer/higher (手可以稍微長些) than the
    # raw head_sides anchor — same side sign as the shoulder side, never moves S.
    hold_K = np.asarray(hs, dtype=np.float64) + np.array(
        [sign * float(st.get('hug_reach_out_src', 0.0)),
         -abs(float(st.get('hug_reach_up_src', 0.0)))], dtype=np.float64)
    # Round 13: head-bone offset (only the paw end follows the head).
    off = np.asarray(hold_offset if hold_offset is not None else (0.0, 0.0), dtype=np.float64)
    if off.shape != (2,):
        off = np.zeros(2, dtype=np.float64)
    hold_K = hold_K + off

    u = smoothstep(max(0.0, min(1.0, float(t))))
    rv = rest_tip - S
    hv = hold_K - S
    r0 = max(1.0, float(np.hypot(rv[0], rv[1])))
    r1 = max(r0, float(np.hypot(hv[0], hv[1])))
    p0 = math.atan2(float(rv[0]), float(rv[1]))
    p1 = math.atan2(float(hv[0]), float(hv[1]))
    while p1 - p0 > math.pi:
        p1 -= 2.0 * math.pi
    while p1 - p0 < -math.pi:
        p1 += 2.0 * math.pi
    # Force outward sweep: left side angle decreases (toward -x), right side increases (toward +x).
    if str(side) == 'left':
        while p1 > p0:
            p1 -= 2.0 * math.pi
        if p1 - p0 > -math.pi * 0.5:
            p1 -= 2.0 * math.pi
    else:
        while p1 < p0:
            p1 += 2.0 * math.pi
        if p1 - p0 < math.pi * 0.5:
            p1 += 2.0 * math.pi
    # Only smooth-sweep within reasonable (<1.5 turn) bounds
    phi = p0 + (p1 - p0) * u
    rad = r0 + (r1 - r0) * u
    K_t = S + np.array([rad * math.sin(phi), rad * math.cos(phi)], dtype=np.float64)

    target_fdeg = float(st['hug_finger_deg']) * (1.0 if str(side) == 'left' else -1.0)
    # Continuous angle sweep ALONG the outward lift (never clockwise fold-back across wrist):
    # left sweeps 0 -> -90 (outward) -> -180 (up) -> -204 (up-inward, == +156 mod 360);
    # right sweeps 0 -> +90 (outward) -> +180 (up) -> +204 (up-inward, == -156 mod 360).
    if str(side) == 'left' and target_fdeg > 0.0:
        target_cont = target_fdeg - 360.0
    elif str(side) == 'right' and target_fdeg < 0.0:
        target_cont = target_fdeg + 360.0
    else:
        target_cont = target_fdeg
    finger_deg = target_cont * u

    e_rest = np.array([float(BONE_ARM_STYLE['elbow_out_src']) * out_sign,
                       float(BONE_ARM_STYLE['elbow_down_src'])], dtype=np.float64)
    e_hug = np.array([float(hv[0]) * float(st['hug_elbow_out_scale']),
                      -abs(float(hv[1])) * float(st['hug_elbow_up_frac'])], dtype=np.float64)
    elbow_offset = e_rest * (1.0 - u) + e_hug * u
    return K_t, finger_deg, elbow_offset


def merge_root_behind_torso(out, rect, cover_mask, dx, dy, kx,
                            shoulder, wrist, max_merge_px, fade_px=24.0):
    """Merge a curved arm root behind the torso silhouette without inner black lines.

    Within root travel distance ``max_merge_px`` from ``shoulder`` toward ``wrist``,
    pixels lying inside ``cover_mask > 0.5`` (torso fill + torso line art) are hidden
    so the sleeve's own black side lines never draw across the chest, neck or face.
    Beyond ``max_merge_px`` the effect releases smoothly over ``fade_px``; pixels
    outside the torso silhouette (background / white belly) stay fully opaque, so
    the visible sleeve emerges cleanly at the body's outer shoulder contour with
    zero cut cap and zero stub.

    ``rect`` is ``(rx, ry, rw, rh)`` in the same pixel space as ``shoulder``/``wrist``
    (``dx, dy, kx`` map that space to ``cover_mask`` source-canvas coords); ``out`` is
    premultiplied RGBA uint8 (optionally supersampled relative to ``rect``).
    """
    if cover_mask is None or max_merge_px <= 0.0:
        return out
    rx, ry, rw, rh = [float(v) for v in rect]
    oh, ow = out.shape[:2]
    qx = max(1e-5, float(ow) / max(1e-5, rw))
    qy = max(1e-5, float(oh) / max(1e-5, rh))
    sx, sy = float(shoulder[0]), float(shoulder[1])
    bvx, bvy = float(wrist[0]) - sx, float(wrist[1]) - sy
    bl = max(1e-3, math.hypot(bvx, bvy))
    mh, mw = cover_mask.shape[:2]
    inv_kx = 1.0 / max(1e-5, float(kx))
    span = max(1.0, float(fade_px))
    lim_hi = float(max_merge_px + span)
    xs = (np.arange(ow, dtype=np.float32) + np.float32(0.5)) / np.float32(qx)
    ys = (np.arange(oh, dtype=np.float32) + np.float32(0.5)) / np.float32(qy)
    wx1 = (np.float32(rx) + xs).astype(np.float32)
    wy1 = (np.float32(ry) + ys).astype(np.float32)
    x_min_term = float(min((wx1[0] - sx) * bvx, (wx1[-1] - sx) * bvx)) / bl
    wy_proj = ((wy1 - sy) * bvy) / bl
    active_y = np.nonzero(wy_proj + x_min_term < lim_hi)[0]
    if active_y.size == 0:
        return out
    y0, y1 = int(active_y[0]), int(active_y[-1]) + 1
    bx = np.clip(np.rint((wx1 - dx) * inv_kx).astype(np.int32), 0, mw - 1)
    res = out.copy()
    for by0 in range(y0, y1, 64):
        by1 = min(y1, by0 + 64)
        wx_a = wx1[None, :]
        wy_a = wy1[by0:by1][:, None]
        proj = ((wx_a - sx) * bvx + (wy_a - sy) * bvy) * (1.0 / bl)
        t = np.clip((np.float32(lim_hi) - proj) / np.float32(span), 0.0, 1.0)
        ramp = (t * t * (np.float32(3.0) - np.float32(2.0) * t)).astype(np.float32)
        ramp = np.where(proj <= max_merge_px, 1.0, np.where(proj >= lim_hi, 0.0, ramp)).astype(np.float32)
        byi = np.clip(np.rint((wy1[by0:by1] - dy) * inv_kx).astype(np.int32), 0, mh - 1)
        inside = (cover_mask[byi[:, None], bx[None, :]] >= 0.5).astype(np.float32)
        keep = (1.0 - ramp * inside).astype(np.float32)
        sub = np.clip(out[by0:by1].astype(np.float32) * keep[:, :, None], 0.0, 255.0)
        res[by0:by1] = np.rint(sub).astype(np.uint8)
    return np.ascontiguousarray(res)


def clip_root_outside_silhouette(out, rect, sil, dx, dy, kx, shoulder,
                                 center_pts, fade_px=16.0, root_len_src=120.0):
    """Keep the sleeve root inside the body silhouette (肩部不要出身体, 位置固定).

    The fixed shoulder anchor S sits inside the torso, but the sleeve's finite
    half width makes its root cap spill past the neck / shoulder contour into the
    background. Here, for centreline travel ``proj`` (px from S along S->sleeve
    end) up to where the centreline first leaves the body silhouette (capped at
    ``root_len_src``), sleeve pixels that lie OUTSIDE the silhouette are hidden
    (soft, released over ``fade_px`` before the exit), so the root disappears
    behind the body contour instead of poking out. Shoulder S itself never moves.

    ``sil`` is a float32 0..1 silhouette (body alpha) in source-canvas coords;
    ``dx, dy, kx`` map ``rect`` space to source coords; ``out`` is premultiplied
    RGBA uint8.
    """
    if sil is None or center_pts is None:
        return out
    cp = np.asarray(center_pts, dtype=np.float64)
    if cp.ndim != 2 or cp.shape[0] < 3:
        return out
    sx, sy = float(shoulder[0]), float(shoulder[1])
    v = cp[-1] - cp[0]
    vl = float(np.hypot(v[0], v[1]))
    if vl < 1e-3:
        return out
    ux, uy = float(v[0] / vl), float(v[1] / vl)
    mh, mw = sil.shape[:2]
    inv_kx = 1.0 / max(1e-5, float(kx))
    # Arc length where the centreline first leaves the body silhouette.
    seg = np.hypot(np.diff(cp[:, 0]), np.diff(cp[:, 1]))
    arc = np.concatenate([[0.0], np.cumsum(seg)])
    cxs = np.clip(np.rint((cp[:, 0] - dx) * inv_kx).astype(np.int32), 0, mw - 1)
    cys = np.clip(np.rint((cp[:, 1] - dy) * inv_kx).astype(np.int32), 0, mh - 1)
    outside = sil[cys, cxs] < 0.5
    if bool(outside.any()):
        i = int(np.argmax(outside))
        t_exit = float(arc[i])
    else:
        t_exit = 1e9
    clip_end = min(t_exit, float(root_len_src))
    if clip_end <= 1.0:
        return out
    rx, ry, rw, rh = [float(q) for q in rect]
    oh, ow = out.shape[:2]
    qx = max(1e-5, float(ow) / max(1e-5, rw))
    qy = max(1e-5, float(oh) / max(1e-5, rh))
    xs = (np.arange(ow, dtype=np.float32) + np.float32(0.5)) / np.float32(qx)
    ys = (np.arange(oh, dtype=np.float32) + np.float32(0.5)) / np.float32(qy)
    wx1 = (np.float32(rx) + xs).astype(np.float32)
    wy1 = (np.float32(ry) + ys).astype(np.float32)
    # Only rows whose projection range can still fall inside the clip zone.
    px_min = float(np.min((wx1 - np.float32(sx)) * np.float32(ux)))
    row_proj = (wy1 - np.float32(sy)) * np.float32(uy) + np.float32(px_min)
    active = np.nonzero(row_proj < clip_end + 0.5)[0]
    if active.size == 0:
        return out
    y0, y1 = int(active[0]), int(active[-1]) + 1
    res = out.copy()
    wx = wx1[None, :]
    wy = wy1[y0:y1][:, None]
    proj = (wx - np.float32(sx)) * np.float32(ux) + (wy - np.float32(sy)) * np.float32(uy)
    t = np.clip((np.float32(clip_end) - proj) / np.float32(max(1e-3, float(fade_px))), 0.0, 1.0)
    w = (t * t * (np.float32(3.0) - np.float32(2.0) * t)).astype(np.float32)
    # Bilinear sample of the silhouette mask at pixel source coords.
    fx = (wx - np.float32(dx)) * np.float32(inv_kx)
    fy = (wy - np.float32(dy)) * np.float32(inv_kx)
    fx = np.broadcast_to(fx, (y1 - y0, ow)).astype(np.float32)
    fy = np.broadcast_to(fy, (y1 - y0, ow)).astype(np.float32)
    x0i = np.floor(fx).astype(np.int32); y0i = np.floor(fy).astype(np.int32)
    ax = (fx - x0i).astype(np.float32); ay = (fy - y0i).astype(np.float32)
    x0c = np.clip(x0i, 0, mw - 1); x1c = np.clip(x0i + 1, 0, mw - 1)
    y0c = np.clip(y0i, 0, mh - 1); y1c = np.clip(y0i + 1, 0, mh - 1)
    s00 = sil[y0c, x0c]; s01 = sil[y0c, x1c]; s10 = sil[y1c, x0c]; s11 = sil[y1c, x1c]
    silv = (s00 * (1 - ax) + s01 * ax) * (1 - ay) + (s10 * (1 - ax) + s11 * ax) * ay
    keep = (1.0 - w * (1.0 - silv)).astype(np.float32)
    sub = out[y0:y1].astype(np.float32) * keep[:, :, None]
    res[y0:y1] = np.clip(np.rint(sub), 0, 255).astype(np.uint8)
    return np.ascontiguousarray(res)


def reveal_straight_arm_root(out, rect, shoulder, center_pts, pad_px=10.0, fade_px=30.0):
    """Top-layer straight arm with a feathered shoulder root (round 10).

    Hands/arms are ALWAYS the topmost layer: drawn after the body, face and
    keyboard/mouse props, and never masked by the torso silhouette, chest
    colours or the white belly. (Rounds 8-9 masked the arm against the body so
    it hid "behind" the yellow chest or popped out past the contour; mid-reach
    that made the sleeve vanish behind the torso and reappear as a cut edge —
    破面 / 掉到下一层.)

    The only processing here is the squared sleeve cap at the fixed shoulder S:
    alpha ramps 0 -> 1 along the straight centerline over ``pad_px + fade_px``
    source px, so the sleeve grows out of the chest colour like the original
    rest artwork (no flat cut, no black stub). Everything beyond the feather
    keeps its full premultiplied RGBA, whatever is underneath.

    ``rect`` is the ROI ``(x0, y0, w, h)`` of ``out`` in 1:1 source pixels;
    ``shoulder`` and ``center_pts`` are source-canvas coordinates (fixed S and
    the sleeve centreline). ``out`` is premultiplied RGBA uint8.
    """
    if out is None or center_pts is None:
        return out
    cp = np.asarray(center_pts, dtype=np.float64)
    if cp.ndim != 2 or cp.shape[0] < 2:
        return out
    if shoulder is None:
        shoulder = (float(cp[0, 0]), float(cp[0, 1]))
    sx, sy = float(shoulder[0]), float(shoulder[1])
    v = cp[-1] - cp[0]
    vl = float(np.hypot(v[0], v[1]))
    if vl < 1e-3:
        return out
    ux, uy = float(v[0] / vl), float(v[1] / vl)
    rx, ry = float(rect[0]), float(rect[1])
    oh, ow = out.shape[:2]
    lim = float(pad_px) + float(fade_px)
    # proj = distance along the centreline from S; only rows that can still be
    # inside the root feather need work — everything beyond stays fully opaque.
    xs = np.arange(ow, dtype=np.float32) + np.float32(0.5) + np.float32(rx)
    ys = np.arange(oh, dtype=np.float32) + np.float32(0.5) + np.float32(ry)
    px_min = float(min((xs[0] - np.float32(sx)) * np.float32(ux),
                       (xs[-1] - np.float32(sx)) * np.float32(ux)))
    row_min = (ys - np.float32(sy)) * np.float32(uy) + px_min
    active = np.nonzero(row_min < lim + 0.5)[0]
    if active.size == 0:
        return out
    y0, y1 = int(active[0]), int(active[-1]) + 1
    res = out.copy()
    proj = (((xs - np.float32(sx)) * np.float32(ux))[None, :]
            + ((ys[y0:y1] - np.float32(sy)) * np.float32(uy))[:, None])
    u = np.clip((proj - np.float32(pad_px)) / np.float32(max(1e-3, float(fade_px))),
                0.0, 1.0).astype(np.float32)
    keep = (u * u * (np.float32(3.0) - np.float32(2.0) * u)).astype(np.float32)
    sub = out[y0:y1].astype(np.float32) * keep[:, :, None]
    res[y0:y1] = np.clip(np.rint(sub), 0, 255).astype(np.uint8)
    return np.ascontiguousarray(res)


def hide_hug_inner_root(out, rect, sil, shoulder, target, side, zone_src, soft_px=1.5):
    """Round 14: melt the hold-head sleeve's INNER half into the chest near the root.

    胳肢窩線條收一些 — with the lowered fixed hug anchor the sleeve root sits a
    little deeper on the chest, so the sleeve's inner (chest-facing) ink edge
    would draw a second dark line across the chest and cross the torso/outer
    outline. Inside the radial fade zone ``zone_src = (d0, d1)`` measured from
    the fixed anchor S, pixels on the inner side of the chord S->K that lie
    inside the body silhouette are hidden (premultiplied RGBA scaled): the inner
    ink edge dissolves into the chest colour, while the outer ink edge stays
    fully opaque and keeps flowing into the torso contour. Past ``d1`` the
    sleeve is untouched (topmost, fully opaque — the hug arm itself never
    hides behind the torso).

    ``rect`` = (x0, y0, w, h) 1:1 source px of ``out``; ``sil`` = 0..1 body
    silhouette in source-canvas coords; ``side`` = 'left' / 'right'.
    """
    if out is None or sil is None:
        return out
    d0, d1 = float(zone_src[0]), float(zone_src[1])
    sx, sy = float(shoulder[0]), float(shoulder[1])
    kx, ky = float(target[0]) - sx, float(target[1]) - sy
    klen = math.hypot(kx, ky)
    if klen < 1e-3 or d1 <= d0:
        return out
    rx, ry = float(rect[0]), float(rect[1])
    oh, ow = out.shape[:2]
    mh, mw = sil.shape[:2]
    xs = rx + (np.arange(ow, dtype=np.float32) + 0.5)
    ys = ry + (np.arange(oh, dtype=np.float32) + 0.5)
    px = xs[None, :] - np.float32(sx)
    py = ys[:, None] - np.float32(sy)
    d = np.sqrt(px * px + py * py).astype(np.float32)
    signed = (np.float32(kx) * py - np.float32(ky) * px) * np.float32(1.0 / klen)
    if side == 'right':
        signed = -signed
    inner = np.clip(signed / np.float32(max(1e-3, soft_px)) + 0.5, 0.0, 1.0).astype(np.float32)
    t = np.clip((d - np.float32(d0)) / np.float32(max(1e-3, d1 - d0)), 0.0, 1.0).astype(np.float32)
    zone = 1.0 - (t * t * (np.float32(3.0) - np.float32(2.0) * t))
    # Bilinear sample of the body silhouette at the pixel centres.
    fx = np.broadcast_to((xs - 0.5)[None, :], (oh, ow)).astype(np.float32)
    fy = np.broadcast_to((ys - 0.5)[:, None], (oh, ow)).astype(np.float32)
    x0i = np.floor(fx).astype(np.int32); y0i = np.floor(fy).astype(np.int32)
    ax = (fx - x0i).astype(np.float32); ay = (fy - y0i).astype(np.float32)
    x0c = np.clip(x0i, 0, mw - 1); x1c = np.clip(x0i + 1, 0, mw - 1)
    y0c = np.clip(y0i, 0, mh - 1); y1c = np.clip(y0i + 1, 0, mh - 1)
    s00 = sil[y0c, x0c]; s01 = sil[y0c, x1c]; s10 = sil[y1c, x0c]; s11 = sil[y1c, x1c]
    silv = (s00 * (1 - ax) + s01 * ax) * (1 - ay) + (s10 * (1 - ax) + s11 * ax) * ay
    keep = (1.0 - zone * inner * silv).astype(np.float32)
    sub = out.astype(np.float32) * keep[:, :, None]
    return np.ascontiguousarray(np.clip(np.rint(sub), 0, 255).astype(np.uint8))


def thicken_ink_stroke(arr, k, source_rows=None):
    """Thicken the dark outline stroke of original art by ``k`` source px.

    Grows the dark ink mask symmetrically (inward over the fill, outward over the
    background) with an antialiased outer rim, so the black outline weight can be
    tuned independently of the fill / sleeve width. Returns a new uint8 RGBA array.
    ``source_rows`` (bool HxW mask, optional) restricts which ink pixels act as
    the growth source, while never repainting existing ink (used to boost only
    the sleeve and leave the user-drawn paw outline at its native thickness).
    """
    arr = np.asarray(arr, dtype=np.uint8)
    k = float(k)
    if k <= 0.01:
        return arr
    a = arr[..., 3].astype(np.float32) / 255.0
    rgb = arr[..., :3].astype(np.float32)
    lum = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
    ink = (lum < 105.0) & (a > 0.5)
    src_ink = ink if source_rows is None else (ink & source_rows)
    if not src_ink.any():
        return arr
    dist = cv2.distanceTransform((~src_ink).astype(np.uint8), cv2.DIST_L2, 5)
    grow = (dist <= k) & (~ink)
    if not grow.any():
        return arr
    ink_col = np.median(rgb[ink], axis=0)
    out = arr.copy()
    out[grow, 0] = int(round(float(ink_col[0])))
    out[grow, 1] = int(round(float(ink_col[1])))
    out[grow, 2] = int(round(float(ink_col[2])))
    core = grow & (dist <= k - 0.5)
    edge = grow & (~core)
    out[core, 3] = 255
    if edge.any():
        al = np.clip(k + 0.5 - dist, 0.0, 1.0) * 255.0
        out[edge, 3] = np.maximum(arr[edge, 3], al[edge].astype(np.uint8))
    return out


def _thicken_ink_stroke_rows(arr, k_rows):
    """Per-row ink thickening (round 11): ``k_rows[r]`` source px on row ``r``.

    Used for the paw-only extra stroke so it ramps in smoothly BELOW the wrist
    band instead of jumping a full pixel on the wrist row (which showed up as a
    one-pixel collar step right where the cuff meets the sleeve).
    """
    arr = np.asarray(arr, dtype=np.uint8)
    k_rows = np.asarray(k_rows, dtype=np.float32).reshape(-1, 1)
    if float(k_rows.max()) <= 0.01:
        return arr
    a = arr[..., 3].astype(np.float32) / 255.0
    rgb = arr[..., :3].astype(np.float32)
    lum = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
    ink = (lum < 105.0) & (a > 0.5)
    if not ink.any():
        return arr
    dist = cv2.distanceTransform((~ink).astype(np.uint8), cv2.DIST_L2, 5)
    grow = (dist <= k_rows) & (~ink)
    if not grow.any():
        return arr
    ink_col = np.median(rgb[ink], axis=0)
    out = arr.copy()
    out[grow, 0] = int(round(float(ink_col[0])))
    out[grow, 1] = int(round(float(ink_col[1])))
    out[grow, 2] = int(round(float(ink_col[2])))
    core = grow & (dist <= k_rows - 0.5)
    edge = grow & (~core)
    out[core, 3] = 255
    if edge.any():
        al = np.clip(k_rows + 0.5 - dist, 0.0, 1.0) * 255.0
        out[edge, 3] = np.maximum(arr[edge, 3], al[edge].astype(np.uint8))
    return out


def thicken_outline_premult(arr_u8, k):
    """Round 45 (手的線要跟外面的黑框線一樣粗): thicken the outline of an already
    rendered arm (source-space PREMULTIPLIED RGBA) by ``k`` src px symmetrically.

    Unlike ``thicken_ink_stroke`` (applied on the straight-RGBA template BEFORE
    hand_scale), this runs on the hand-scaled result, so ``k`` maps 1:1 to the
    visible outline weight regardless of hand_scale: the r44 slimming
    (hand_scale 0.75) had shrunk the 12-13 src px template ink to ~9.5
    effective px, visibly thinner than the body's 12-14 src px contour.
    Applied AFTER the wrist miter composition so sleeve and paw ink bands grow
    together and the wrist joint stays continuous.
    """
    arr = np.asarray(arr_u8, dtype=np.uint8)
    k = float(k)
    if k <= 0.01:
        return arr
    a = arr[..., 3].astype(np.float32) / 255.0
    if float(a.max()) <= 0.01:
        return arr
    safe = np.maximum(a, 1e-3)
    rgb = arr[..., :3].astype(np.float32) / safe[..., None]
    lum = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
    ink = (lum < 105.0) & (a > 0.5)
    if not ink.any():
        return arr
    dist = cv2.distanceTransform((~ink).astype(np.uint8), cv2.DIST_L2, 5)
    grow = (dist <= k) & (~ink)
    if not grow.any():
        return arr
    ink_col = np.median(rgb[ink], axis=0)
    out = arr.copy()
    core = grow & (dist <= k - 0.5)
    edge = grow & (~core)
    if core.any():
        out[core, 0] = int(round(float(ink_col[0])))
        out[core, 1] = int(round(float(ink_col[1])))
        out[core, 2] = int(round(float(ink_col[2])))
        out[core, 3] = 255
    if edge.any():
        al = np.clip(k + 0.5 - dist, 0.0, 1.0)
        an = np.maximum(a[edge], al[edge])
        out[edge, 0] = np.clip(np.rint(ink_col[0] * an), 0, 255).astype(np.uint8)
        out[edge, 1] = np.clip(np.rint(ink_col[1] * an), 0, 255).astype(np.uint8)
        out[edge, 2] = np.clip(np.rint(ink_col[2] * an), 0, 255).astype(np.uint8)
        out[edge, 3] = np.clip(np.rint(an * 255.0), 0, 255).astype(np.uint8)
    return out


def _bilinear_premult(arr, xs, ys, border_mode=cv2.BORDER_CONSTANT):
    """SIMD bilinear sample of premultiplied (..., 4) via cv2.remap (chunked < SHRT_MAX)."""
    shape = np.shape(xs)
    mx = np.ascontiguousarray(np.asarray(xs, dtype=np.float32).reshape(1, -1))
    my = np.ascontiguousarray(np.asarray(ys, dtype=np.float32).reshape(1, -1))
    src = arr if (arr.flags['C_CONTIGUOUS'] and arr.dtype == np.float32) else np.ascontiguousarray(arr, dtype=np.float32)
    n = mx.shape[1]
    step = 16384
    if n <= step:
        return cv2.remap(src, mx, my, cv2.INTER_LINEAR,
                         borderMode=border_mode, borderValue=(0.0, 0.0, 0.0, 0.0)).reshape(shape + (4,))
    parts = [cv2.remap(src, mx[:, i:i + step], my[:, i:i + step], cv2.INTER_LINEAR,
                       borderMode=border_mode, borderValue=(0.0, 0.0, 0.0, 0.0))
             for i in range(0, n, step)]
    return np.concatenate(parts, axis=1).reshape(shape + (4,))


class BoneArmTemplate:
    """Original-art arm template for the shared two-bone rig.

    Splits ONE clean source arm texture (shoulder sleeve + original paw) at the
    measured wrist row into:
      * a rectified constant-thickness sleeve strip (length-only extension along
        any smooth centreline, ink side lines never stretch or widen); and
      * a rigid original paw sprite rotated/translated at fixed hand_scale only.
    """

    def __init__(self, rgba, wrist_row, wrist_center, style=None, tip_xy=None):
        st = _bstyle(style)
        arr = np.asarray(rgba, dtype=np.uint8)
        # Optional outline-stroke thickening (黑描线适中加粗) before any measurement:
        # band widths, strip rectification and paw tip are all derived from the
        # thickened art so cuff width matching stays exact automatically.
        _boost = float(st.get('ink_boost_src', 0.0) or 0.0)
        _paw_from = st.get('paw_ink_from_row')
        if _boost > 0.01 and _paw_from is not None:
            _yy = np.arange(arr.shape[0], dtype=np.int32)[:, None]
            _src_rows = np.broadcast_to(_yy < int(_paw_from), arr.shape[:2])
            arr = thicken_ink_stroke(arr, _boost, source_rows=_src_rows)
        else:
            arr = thicken_ink_stroke(arr, _boost)
        _extra_paw = float(st.get('hand_ink_extra_src', 0.0) or 0.0)
        if _extra_paw > 0.01:
            # Round 9 手的描边粗一些: extra ink growth on the paw rows only
            # (rows >= wrist_row), so the wrist-band width measurement and the
            # sleeve strip stay untouched; the thicker paw stroke + thicker
            # main boost keeps hand vs sleeve outline weight even.
            _wr_i = int(wrist_row)
            # Round 11: ramp the extra stroke in smoothly BELOW the wrist band
            # (rows wrist_row .. wrist_row+12) instead of switching it on at
            # wrist_row — a hard switch grew the paw silhouette by ~1 px on the
            # wrist row itself and showed a collar step where sleeve meets cuff.
            _rr = np.arange(arr.shape[0], dtype=np.float32)
            _tt = np.clip((_rr - float(_wr_i)) / 12.0, 0.0, 1.0)
            _k_rows = _extra_paw * (_tt * _tt * (3.0 - 2.0 * _tt))
            arr = _thicken_ink_stroke_rows(arr, _k_rows)
        self.h, self.w = int(arr.shape[0]), int(arr.shape[1])
        self.wr = int(wrist_row)
        self.wc = float(wrist_center)
        self.hand_scale = float(st['hand_scale'])
        self.sleeve_scale = float(st['sleeve_scale'])

        # Premultiply float32 (0..1) for fringe-free resampling
        a = arr[..., 3:4].astype(np.float32) / 255.0
        self.pm = np.concatenate(
            [arr[..., :3].astype(np.float32) / 255.0 * a, a], axis=2)
        self.fill_rgb = np.array([253.0 / 255.0, 204.0 / 255.0, 70.0 / 255.0], dtype=np.float32)

        # Row alpha-extents on clean sleeve band
        mask = arr[..., 3] > 128
        r0, r1 = 36, self.wr - 14
        self.r_top, self.r_bot = r0, r1
        rows = np.arange(r0, r1, dtype=np.float64)
        cents, hws = [], []
        for r in range(r0, r1):
            xs = np.where(mask[r])[0]
            if len(xs) == 0:
                cents.append(float(self.wc))
                hws.append(50.0)
            else:
                cents.append((float(xs.min()) + float(xs.max())) * 0.5)
                hws.append(max(10.0, (float(xs.max()) - float(xs.min())) * 0.5))
        cents = np.asarray(cents)
        hws = np.asarray(hws)
        # Smooth row center/width slightly so per-pixel noise never wobbles ink
        kernel = np.ones(9, dtype=np.float64) / 9.0
        cents_s = np.convolve(np.pad(cents, 4, mode='edge'), kernel, mode='valid')
        hws_s = np.convolve(np.pad(hws, 4, mode='edge'), kernel, mode='valid')
        self.strip_hw = 50.0                      # constant ink outer half-width in strip
        self.strip_w = 144
        self.strip_c = self.strip_w * 0.5
        strip_h = len(rows)
        self.strip_h = strip_h
        # Build rectified strip at exact original row heights (1:1 vertical texels)
        yy = np.arange(strip_h, dtype=np.float32)[:, None]
        xx = np.arange(self.strip_w, dtype=np.float32)[None, :]
        # Map strip x to original row x so hw_orig maps to strip_hw
        scale_x = hws_s.astype(np.float32)[:, None] / self.strip_hw
        xs_src = cents_s.astype(np.float32)[:, None] + (xx - self.strip_c) * scale_x
        ys_src = np.broadcast_to((yy + float(r0)).astype(np.float32), xs_src.shape)
        self.strip = np.ascontiguousarray(
            _bilinear_premult(self.pm, xs_src, ys_src), dtype=np.float32)
        self._measure_root_cap_palette()

        # Paw crop: pure ORIGINAL pixels. Top 14 rows above wrist overlap the sleeve
        # (sleeve end cap stays hidden under the opaque paw). Round 11: NO alpha fade
        # over these top rows — the old 10-row fade left the rotated paw's cuff corners
        # semi-transparent and let the sleeve ink lines ghost through diagonally, which
        # read as a broken / cracked wrist (交界处破面). The paw now sits fully opaque
        # on top of the sleeve: with the paw cuff axis == straight sleeve chord (zero
        # wrist kink) the two cuff ink lines run straight into the sleeve outlines.
        self.hy0 = self.wr - 14
        paw_h = self.h - self.hy0
        paw = self.pm[self.hy0:self.h, :, :].copy()
        # Contact fingertip: lowest front fingertip (global bottom max)
        alpha_orig = arr[self.hy0:self.h, :, 3]
        col_bot = []
        for x in range(self.w):
            ys = np.where(alpha_orig[:, x] > 128)[0]
            col_bot.append(int(ys.max()) if len(ys) else -1)
        col_bot = np.asarray(col_bot)
        nz = np.where(col_bot > 0)[0]
        x_lo, x_hi = int(nz.min()), int(nz.max())
        span = max(1, x_hi - x_lo)
        central = np.arange(x_lo + int(span * 0.10), x_hi - int(span * 0.08) + 1)
        central = central[(central >= 0) & (central < self.w)]
        best_x = int(central[np.argmax(col_bot[central])])
        best_y = float(col_bot[best_x])
        # Bottom-most fingertip pixel centre in original crop coords (exact contact anchor).
        # Round 16: a drawn paw variant may declare its main fingertip explicitly
        # (``tip_xy`` in raw bbox coords) and skip the alpha-extent guess.
        self.paw_tip = (float(best_x), float(best_y))
        if tip_xy is not None:
            self.paw_tip = (float(tip_xy[0]), float(tip_xy[1]) - float(self.hy0))
        self.paw_pivot = (self.wc, float(self.wr - self.hy0))

        self.paw_pm = np.ascontiguousarray(paw, dtype=np.float32)
        self.paw_h, self.paw_w = paw_h, self.w
        self.wrist_to_tip_src = np.array(
            [self.paw_tip[0] - self.paw_pivot[0], self.paw_tip[1] - self.paw_pivot[1]],
            dtype=np.float64)
        # Wrist cuff axis (angle from straight down) measured from the original
        # band rows hy0..wr: the sleeve end tangent follows THIS axis (not the raw
        # finger direction) so sleeve ink lines continue the paw cuff lines
        # without a kink/step at the wrist.
        band_rows = np.arange(self.hy0, self.wr, dtype=np.float64)
        band_c = []
        band_w = []
        for r in range(self.hy0, self.wr):
            xs_b = np.where(mask[r])[0]
            band_c.append((float(xs_b.min()) + float(xs_b.max())) * 0.5 if len(xs_b) else self.wc)
            band_w.append((float(xs_b.max()) - float(xs_b.min())) * 0.5 if len(xs_b) else 49.5)
        band_slope = float(np.polyfit(band_rows, np.asarray(band_c, dtype=np.float64), 1)[0])
        self.wrist_band_deg = math.degrees(math.atan(band_slope))
        self.wrist_axis_off_deg = self.wrist_band_deg - angle_from_down_deg(self.wrist_to_tip_src)
        # Cuff width match: the drawn sleeve ink half width MUST equal the paw's
        # own wrist-band half width at hand_scale (original band rows hy0..wr),
        # otherwise the cuff outline is 0.5-1px wider than the paw band and the
        # junction shows a dark step / blip on the outer ink line.
        self.wrist_band_half_src = float(np.mean(band_w)) if band_w else 49.5
        if st.get('sleeve_match_band', True):
            self.sleeve_scale = float(self.hand_scale) * self.wrist_band_half_src / float(self.strip_hw)
        # Round 43 (手掌與手臂變連接處要對準，不可斷開): wrist-band OUTER / INNER ink
        # edge lines in paw-local coords: ``x = a * y_local + b`` with y_local =
        # art_row - hy0 (0 at the paw crop top cut, 14 at the wrist row).  The
        # bent-wrist miter in ``render`` / the sleeve overlap in ``solve`` cut
        # sleeve and paw band exactly where their ink edges cross, so the tilted
        # sleeve hands its outline over to the vertical paw band with no hook, no
        # flap and no gap.  sign = +1 when the outer edge is the +x side.
        self.band_out_line = None
        self.band_in_line = None
        side = st.get('arm_side')
        if side not in ('left', 'right'):
            # templates are built once from the shared TYPE style (no arm_side
            # key): derive the outer side from the art's wrist-band lean.
            side = ('right' if self.wrist_band_deg < 0.0 else 'left') \
                if abs(self.wrist_band_deg) > 1.0 else None
        if side in ('left', 'right') and not bool(st.get('wrist_ball_joint', False)):
            ys_l, xo, xi = [], [], []
            for r in range(self.hy0, min(self.h, self.wr + 1)):
                xs_b = np.where(mask[r])[0]
                if len(xs_b) < 2:
                    continue
                ys_l.append(float(r - self.hy0))
                if side == 'right':
                    xo.append(float(xs_b.max()))
                    xi.append(float(xs_b.min()))
                else:
                    xo.append(float(xs_b.min()))
                    xi.append(float(xs_b.max()))
            if len(ys_l) >= 5:
                yo = np.asarray(ys_l, dtype=np.float64)
                ao, bo = np.polyfit(yo, np.asarray(xo, dtype=np.float64), 1)
                ai, bi = np.polyfit(yo, np.asarray(xi, dtype=np.float64), 1)
                self.band_out_line = (float(ao), float(bo),
                                      1.0 if side == 'right' else -1.0)
                self.band_in_line = (float(ai), float(bi),
                                     -1.0 if side == 'right' else 1.0)
        if bool(st.get('wrist_ball_joint', False)):
            self._apply_wrist_ball(arr, st)

    def _measure_root_cap_palette(self):
        """Round 38: ink width / ink colour / fill colour sampled from the strip.

        The rounded shoulder cap rim is painted with the SAME ink thickness and
        colours as the sleeve's own side ink lines so the closed capsule root
        is indistinguishable from the rest of the sleeve.
        """
        strip = self.strip
        a = strip[..., 3]
        rgb = strip[..., :3] / np.maximum(a[..., None], 1e-4)
        lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
        runs_l, runs_r = [], []
        lo, hi = 6, max(7, strip.shape[0] - 6)
        for r in range(lo, hi, 3):
            row = (lum[r] < 110.0 / 255.0) & (a[r] > 0.6)
            xs = np.where(row)[0]
            if xs.size == 0:
                continue
            i = int(xs[0]); k = i
            while k < len(row) and row[k]:
                k += 1
            runs_l.append(k - i)
            j = int(xs[-1]); k2 = j
            while k2 >= 0 and row[k2]:
                k2 -= 1
            runs_r.append(j - k2)
        runs = [v for v in runs_l + runs_r if v > 0]
        self.root_cap_ink_w = float(np.median(runs)) if runs else 12.0
        inkp = rgb[(lum < 100.0 / 255.0) & (a > 0.7)]
        if inkp.size:
            self.root_cap_ink_rgb = np.median(inkp, axis=0).astype(np.float32)
        else:
            self.root_cap_ink_rgb = np.array([38.0, 32.0, 25.0], np.float32) / 255.0
        yelp = rgb[(lum > 170.0 / 255.0) & (a > 0.9)]
        if yelp.size:
            self.root_cap_fill_rgb = np.median(yelp, axis=0).astype(np.float32)
        else:
            self.root_cap_fill_rgb = self.fill_rgb.astype(np.float32)

    def _paint_root_cap(self, comp, x0, y0, b, half_out, st):
        """Round 38: composite the capsule shoulder root UNDER the sleeve.

        Behind S the strip stops (s == 0); without a cap the sleeve is cut
        square. Here the two ink side lines are extended straight back
        ``ext`` src px and closed by a semicircle of radius ``half_out`` (the
        sleeve's outer ink boundary), ink rim == sleeve ink width. Painted with
        source-over UNDER existing comp pixels (cap * (1 - comp.a)) so the
        sleeve, cuff and paw stay untouched.
        """
        S = np.asarray(b['S'], dtype=np.float64)
        pts = np.asarray(b['pts'], dtype=np.float64)
        d0 = _unit(pts[1] - pts[0])
        # Round 41: ext is SIGNED — C = S - d0*ext (ext < 0 → centre below S,
        # apex = S - d0*(R + ext) sits lower on the shoulder, clear of the chin).
        ext = float(st.get('root_cap_ext_src', 0.0) or 0.0)
        R = float(half_out)
        ink_w = float(st.get('root_cap_ink_src', 0.0) or 0.0) or float(self.root_cap_ink_w)
        ink_w = max(2.0, min(ink_w, R - 4.0))
        C = S - d0 * ext
        rh, rw = comp.shape[:2]
        bx0 = int(max(0, math.floor(min(C[0], S[0]) - R - 2.0 - float(x0))))
        bx1 = int(min(rw, math.ceil(max(C[0], S[0]) + R + 2.0 - float(x0))))
        by0 = int(max(0, math.floor(min(C[1], S[1]) - R - 2.0 - float(y0))))
        by1 = int(min(rh, math.ceil(max(C[1], S[1]) + R + 2.0 - float(y0))))
        if bx1 <= bx0 or by1 <= by0:
            return comp
        xs = np.arange(bx0, bx1, dtype=np.float32) + np.float32(x0 + 0.5)
        ys = np.arange(by0, by1, dtype=np.float32) + np.float32(y0 + 0.5)
        X = xs[None, :]
        Y = ys[:, None]
        if ext > 1e-3:
            t = ((X - np.float32(C[0])) * np.float32(d0[0])
                 + (Y - np.float32(C[1])) * np.float32(d0[1])) / np.float32(ext)
            t = np.clip(t, 0.0, 1.0).astype(np.float32)
        else:
            t = np.zeros(np.broadcast_shapes(X.shape, Y.shape), dtype=np.float32)
        qx = np.float32(C[0]) + t * np.float32(ext * d0[0])
        qy = np.float32(C[1]) + t * np.float32(ext * d0[1])
        dist = np.sqrt((X - qx) ** 2 + (Y - qy) ** 2).astype(np.float32)
        a_out = np.clip(np.float32(R + 0.5) - dist, 0.0, 1.0).astype(np.float32)
        a_in = np.clip(np.float32(R - ink_w + 0.5) - dist, 0.0, 1.0).astype(np.float32)
        ink = self.root_cap_ink_rgb[None, None, :]
        fill = self.root_cap_fill_rgb[None, None, :]
        col = ink * (1.0 - a_in[..., None]) + fill * a_in[..., None]
        cap = np.concatenate([col * a_out[..., None], a_out[..., None]], axis=2).astype(np.float32)
        sub = comp[by0:by1, bx0:bx1]
        comp[by0:by1, bx0:bx1] = sub + cap * (1.0 - sub[..., 3:4])
        return comp

    def _apply_wrist_ball(self, arr, st):
        """Round 40: ONE closed-dome paw sprite (手掌封閉線條) — replaces the r39
        half-disk cap.

        r39 prepended a HALF disk above the wrist row: its ink rim drew an arc
        straight across the wrist (reads like a cuff line cutting the palm), the
        cap circle was narrower than the paw's own wrist rows (a step at the
        junction) and with the paw kept vertical the diagonal sleeve's cut
        corners poked out beside the cap (notch/stub) — the palm was not one
        closed line.  Round 40 rebuilds the sprite as ONE closed silhouette:

          * a FULL round dome (yellow fill + ink rim of the paw stroke width)
            centred on the wrist pivot, radius == the paw's own wrist-row
            silhouette half width (+0.4 src AA margin), so the dome's ink ring
            continues the paw's side ink lines seamlessly into its flanks;
          * the untouched original paw pixels from wrist_row down composited ON
            TOP of the dome (the dome's lower half hides behind them; no chord
            line, no interior ink across the palm).
        The dome is a full disk, so the sleeve end (any angle, tapered cone) is
        hidden completely under the opaque paw at ANY reach — sleeve corners
        lie inside the dome radius and under its ink ring.  Band slope/centre
        (rows hy0..wr) are untouched, wrist_to_tip/wrist_axis_off_deg are
        re-derived from the shifted fingertip.
        """
        h, w = self.h, self.w
        wr, wc = self.wr, self.wc
        a = arr[..., 3].astype(np.float32) / 255.0
        rgb = arr[..., :3].astype(np.float32)
        lum = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
        ink = (lum < 105.0) & (a > 0.5)
        runs = []
        for r in range(max(0, wr - 10), min(h, wr + 16)):
            row = ink[r]
            xs = np.where(row)[0]
            if xs.size == 0:
                continue
            i0 = int(xs[0])
            k0 = i0
            while k0 < w and row[k0]:
                k0 += 1
            i1 = int(xs[-1])
            k1 = i1
            while k1 >= 0 and row[k1]:
                k1 -= 1
            runs.extend([k0 - i0, i1 - k1])
        ink_w = float(np.median(runs)) if runs else 12.0
        paw_ink = ink.copy()
        paw_ink[:max(0, wr - 12), :] = False
        ink_col = np.median(rgb[paw_ink], axis=0) if paw_ink.any() else np.array([42.0, 36.0, 34.0], dtype=np.float32)
        c0 = int(max(0, wc - 0.35 * float(self.wrist_band_half_src)))
        c1 = int(min(w, wc + 0.35 * float(self.wrist_band_half_src)))
        r0 = min(h - 1, wr + 8)
        r1 = min(h, wr + 34)
        sub = arr[r0:r1, c0:c1]
        sa = sub[..., 3] > 200
        yel = np.median(sub[..., :3][sa].reshape(-1, 3), axis=0).astype(np.float32) if sa.any() \
            else np.array([253.0, 204.0, 70.0], dtype=np.float32)
        # Dome radius / centre == the paw's own silhouette at the wrist rows, so
        # the dome equator flows tangentially into the paw's side ink lines.
        mask = arr[..., 3] > 128
        half_rows, cent_rows = [], []
        for r in range(wr, min(h, wr + 2)):
            xs_m = np.where(mask[r])[0]
            if xs_m.size:
                half_rows.append((float(xs_m.max()) - float(xs_m.min())) * 0.5)
                cent_rows.append((float(xs_m.min()) + float(xs_m.max())) * 0.5)
        R = (float(np.mean(half_rows)) if half_rows else float(self.wrist_band_half_src)) + 0.4
        ink_w = max(4.0, min(ink_w, 0.45 * R))
        cx = float(np.mean(cent_rows)) if cent_rows else float(wc)
        pivot_row = int(math.ceil(R)) + 1
        ss = 3
        new_h = pivot_row + (h - wr)
        H2, W2 = new_h * ss, w * ss
        yy, xx = np.mgrid[0:H2, 0:W2].astype(np.float32)
        rr = np.hypot(xx + 0.5 - cx * ss, yy + 0.5 - pivot_row * ss) / ss
        a_out = np.clip((R - rr) * ss + 0.5, 0.0, 1.0)
        a_in = np.clip((R - ink_w - rr) * ss + 0.5, 0.0, 1.0)
        ik = ink_col.astype(np.float32) / 255.0
        yl = yel.astype(np.float32) / 255.0
        disk = np.zeros((H2, W2, 4), dtype=np.float32)
        disk[..., :3] = (ik[None, None, :] * (1.0 - a_in[..., None])
                         + yl[None, None, :] * a_in[..., None]) * a_out[..., None]
        disk[..., 3] = a_out
        src = self.pm[wr:h]
        hi = np.zeros((H2, W2, 4), dtype=np.float32)
        up = np.repeat(np.repeat(src, ss, axis=0), ss, axis=1)
        hi[pivot_row * ss:pivot_row * ss + (h - wr) * ss] = up
        comp = hi + disk * (1.0 - hi[..., 3:4])
        paw = comp.reshape(new_h, ss, w, ss, 4).mean(axis=(1, 3)).astype(np.float32)
        self.paw_pm = np.ascontiguousarray(paw, dtype=np.float32)
        self.paw_h, self.paw_w = int(new_h), int(w)
        self.paw_pivot = (cx, float(pivot_row))
        # paw_tip was in the old r39 sprite frame (art row wr == row 14)
        self.paw_tip = (float(self.paw_tip[0]), float(self.paw_tip[1]) - 14.0 + float(pivot_row))
        self.wrist_to_tip_src = np.array(
            [self.paw_tip[0] - self.paw_pivot[0], self.paw_tip[1] - self.paw_pivot[1]],
            dtype=np.float64)
        self.wrist_axis_off_deg = self.wrist_band_deg - angle_from_down_deg(self.wrist_to_tip_src)
        self.ball_radius_src = R
        self.ball_ink_src = ink_w
        self.wrist_closed_cap = True

    def _wrist_miter(self, W, sprite_deg, hw, d):
        """Round 43: axial stations where the sleeve's outer / inner ink edge
        lines cross the paw band's outer / inner ink edge lines along the chord
        direction ``d`` from the wrist pivot ``W`` (see ``band_out_line``).

        Returns ``(t_out, t_in)`` in src px along ``d`` (positive = past W), or
        ``None`` when the template carries no band lines (mouse / hug / old
        styles: the r42 overlap formula is used instead).
        """
        if self.band_out_line is None or self.band_in_line is None:
            return None
        hs = float(self.hand_scale)
        W = np.asarray(W, dtype=np.float64)
        d = np.asarray(d, dtype=np.float64)
        dl = float(np.hypot(d[0], d[1]))
        if dl < 1e-6:
            return None
        d = d / dl
        n_s = np.array([d[1], -d[0]], dtype=np.float64)
        side = 1.0 if self.band_out_line[2] > 0 else -1.0
        Rm = rot_from_down(float(sprite_deg))
        pv = np.asarray(self.paw_pivot, dtype=np.float64)

        def _f(line, P):
            a, bb, sg = line
            vx = (P[0] - W[0]) / hs
            vy = (P[1] - W[1]) / hs
            qx = pv[0] + Rm[0, 0] * vx + Rm[1, 0] * vy
            qy = pv[1] + Rm[0, 1] * vx + Rm[1, 1] * vy
            return sg * (qx - (a * qy + bb)) / math.sqrt(1.0 + a * a)

        def _cross(line, P0):
            f0 = _f(line, P0)
            f1 = _f(line, P0 + d) - f0
            if abs(f1) < 1e-7:
                return None
            return float(-f0 / f1)

        t_out = _cross(self.band_out_line, W + side * hw * n_s)
        t_in = _cross(self.band_in_line, W - side * hw * n_s)
        if t_out is None or t_in is None:
            return None
        return (t_out, t_in)

    def solve(self, shoulder, target_src, side, press=0.0, style=None,
              finger_deg=None, elbow_offset=None):
        st = _bstyle(style)
        hs = self.hand_scale
        off = self.wrist_to_tip_src * hs
        # Press adds tiny rigid vertical dip of wrist+target (hand never flexes/deforms).
        K = np.asarray(target_src, dtype=np.float64)
        if press and press > 0.0:
            dip = float(st.get('press_dip_src', 8.0)) * min(1.0, max(0.0, float(press)))
            K = K + np.array([0.0, dip], dtype=np.float64)
        if bool(st.get('arc_straight', False)):
            # Straight sleeve (手不要弯曲): the paw rotation is solved so its cuff
            # axis is EXACTLY the straight chord S->W_sleeve (zero wrist kink).
            # Round 11: the round-8 post-alignment finger_out_deg splay was removed
            # here — rotating the rigid paw outward AFTER alignment bent the cuff
            # 10-18 deg off the sleeve, opening a V notch / step at the wrist on
            # outer keys and the mouse (交界处破面). With the paw aligned to the
            # chord the fingers already point along the arm toward the outer key
            # (left paw 12.75 deg / right paw 1.25 deg outward of the cuff axis),
            # so fingers stay slightly outward with a seamless straight wrist.
            # Round 15: with force_finger_deg (mouse preset + ball-joint wrist) the
            # caller's palm-down finger_deg is kept instead of chord alignment.
            if not (bool(st.get('force_finger_deg', False)) and finger_deg is not None):
                finger_deg = aligned_finger_deg(
                    shoulder, K, side, off, self.wrist_axis_off_deg, st)
        b = solve_bone_chain(shoulder, K, side, off, st,
                             finger_deg=finger_deg, elbow_offset=elbow_offset)
        # Sleeve end tangent follows the paw cuff axis (wrist band direction in
        # canvas space) instead of the raw finger angle: zero wrist kink/step.
        wrist_deg = b['finger_deg'] + self.wrist_axis_off_deg
        wd = np.array([math.sin(math.radians(wrist_deg)),
                       math.cos(math.radians(wrist_deg))], dtype=np.float64)
        W_sleeve = b['W'] + wd * float(st['cuff_overlap_src'])
        if bool(st.get('wrist_join_open', False)) and bool(st.get('arc_straight', False)):
            # Round 42 (手與手臂連起來、不是封閉線條): the paw keeps the original
            # open-top wrist band (no dome / no half-disk cap).  The straight
            # sleeve chord goes EXACTLY through the wrist pivot W and then runs
            # PAST it along the same chord by a pose-adaptive overlap ov: the
            # sleeve's own yellow + outer ink line cover the outer-bend wedge
            # between the tilted chord and the vertical paw band and hand over
            # to the paw's ink lines (drawn on top), so the outline reads as
            # ONE continuous limb at any wrist bend — no V gap, no closed ring.
            #   wedge depth (paw band's outer top corner, axial from W):
            #       need = b_half*sin|θ| − h0*cos θ   (θ = chord vs paw axis)
            #   ov = clamp(need + pad, min_ov, max_ov)
            d = b['W'] - b['S']
            dl = float(np.hypot(d[0], d[1]))
            if dl > 1e-6:
                d = d / dl
                ov0 = float(st.get('cuff_overlap_src', 0.0) or 0.0)
                ov_max = float(st.get('wrist_join_max_src', 26.0))
                pad = float(st.get('wrist_join_pad_src', 1.0))
                # Round 43: exact overlap to the sleeve/paw ink-edge crossings
                # (see _wrist_miter) so the sleeve always reaches the paw band
                # top corners (no white nick at the inner corner, as happened on
                # the left arm when the r42 corner formula went negative -> ov 0).
                hw_w = float(self.strip_hw) * float(self.sleeve_scale)
                mt = self._wrist_miter(b['W'], b['sprite_deg'], hw_w, d)
                if mt is not None:
                    # Round 43b: the sleeve must also reach past the paw band's
                    # TOP CUT corners (local row 0, both band edge lines): when
                    # the chord is steep (left arm KeyU/KeyM …) the edge-line
                    # crossing lies ABOVE the top cut, and an overlap stopping
                    # at the crossing left an uncovered wedge between the sleeve
                    # end-cut and the band top-cut (white nick at the wrist).
                    Rm_s = rot_from_down(b['sprite_deg'])
                    pv_s = np.asarray(self.paw_pivot, dtype=np.float64)
                    tt_c = []
                    for ln in (self.band_out_line, self.band_in_line):
                        v_c = np.array([float(ln[1]) - pv_s[0], -pv_s[1]], dtype=np.float64)
                        pc = Rm_s @ v_c * float(self.hand_scale)
                        tt_c.append(float(pc[0] * d[0] + pc[1] * d[1]))
                    # Round 43d: a crossing that would land beyond the allowed
                    # overlap (|chord| nearly parallel to the vertical band ->
                    # t_in ≈ 33 for straight-down Digit6) is irrelevant: the
                    # sleeve already covers the top-cut corners there and the
                    # render-side trim clips any sliver along the band line.
                    cs = [float(v) for v in (mt[0], mt[1]) if float(v) <= ov_max]
                    need = max(cs + [tt_c[0], tt_c[1], 0.0]) + pad
                    b['wrist_miter_t'] = (float(mt[0]), float(mt[1]))
                else:
                    cosang = abs(float(d[0] * wd[0] + d[1] * wd[1]))
                    cosang = min(1.0, max(0.0, cosang))
                    sinang = math.sqrt(max(0.0, 1.0 - cosang * cosang))
                    b_half = float(self.wrist_band_half_src) * float(self.hand_scale)
                    h0 = float(self.paw_pivot[1]) * float(self.hand_scale)
                    need = b_half * sinang - h0 * cosang + pad
                ov = max(ov0, min(need, ov_max))
                b['wrist_join_ov'] = float(ov)
                W_sleeve = b['W'] + d * ov
        b['W_sleeve'] = W_sleeve
        b['wrist_axis_deg'] = wrist_deg
        # Centreline S -> W_sleeve: either ONE joint-free smooth arc (hug / legacy
        # style) or — with arc_straight (round 7, 手都不要弯曲) — ONE dead-straight
        # line whose direction equals the paw cuff axis solved above.
        # Tip accuracy, shoulder anchor, wrist W and rigid paw rotation are all
        # unchanged because they come from solve_bone_chain above.
        if bool(st.get('arc_straight', False)):
            pts, tang, normals, s_arc, kappa = solve_straight_centerline(
                b['S'], W_sleeve, st)
        else:
            pts, tang, normals, s_arc, kappa = solve_single_arc_centerline(
                b['S'], W_sleeve, wrist_deg, side, st)
        b.update({'pts': pts, 'tangents': tang, 'normals': normals,
                  's_arc': s_arc, 'kappa': kappa, 'target_effective': K})
        return b

    def _sample_strip(self, u_norm, s_arc):
        """Sample rectified interior strip in ONE cv2.remap BORDER_WRAP pass (flat yellow = seamless)."""
        cy0 = 14
        inner = self.strip[cy0:self.strip_h - 16]
        ih = inner.shape[0]
        xs = (self.strip_c + u_norm * self.strip_hw).astype(np.float32)
        ys = np.mod(s_arc + np.float32(23.0), np.float32(ih)).astype(np.float32)
        return _bilinear_premult(inner, xs, ys, border_mode=cv2.BORDER_WRAP)

    def render(self, shoulder, target_src, side, press=0.0, style=None, canvas_wh=(1536, 1536),
               finger_deg=None, elbow_offset=None):
        """Render complete arm (sleeve + rigid original paw) at source resolution.

        Returns (premult_rgba_uint8, origin_xy_in_source_coords, bones_dict).
        Sleeve follows the centreline from S to W_sleeve (one joint-free smooth
        cubic arc, or one straight line when arc_straight is set); its
        cross-section is constant on curved styles and gently tapered (round 40:
        half width sleeve_taper × wider at the shoulder than at the wrist) when
        ``sleeve_taper`` > 1.
        """
        st = _bstyle(style)
        b = self.solve(shoulder, target_src, side, press=press, style=st,
                       finger_deg=finger_deg, elbow_offset=elbow_offset)
        pts = b['pts']
        nrm = b['normals']
        s_arc = b['s_arc']
        n = len(pts)
        # Wrist-end cross-section half-width (== paw band at hand_scale).
        # Interior strip ink half-width = strip_hw * sleeve_scale + margin_src.
        half_wrist = self.strip_hw * float(self.sleeve_scale)
        # Round 40: gentle cone — shoulder end half width = half_wrist * taper
        # (1.0 == the old constant-width cylinder).
        taper = max(0.5, float(st.get('sleeve_taper', 1.0) or 1.0))
        half_root = half_wrist * taper
        s_tot = max(1e-6, float(s_arc[-1]))
        cap_on = bool(st.get('root_cap', False))
        cap_ext = float(st.get('root_cap_ext_src', 0.0) or 0.0) if cap_on else 0.0
        # Round 41: when the shoulder cap centre is pushed BELOW S (cap_ext < 0)
        # the sleeve must reproduce the ball's own cross-section over [0, s_eq]
        # (hw = sqrt(R^2 - (s_eq - s)^2)) before it starts to taper, otherwise
        # the sleeve's square start shows a ledge next to the round cap.
        s_eq = max(0.0, -cap_ext) if cap_on else 0.0

        def _hw_at(sv, _R=float(half_root), _hw=float(half_wrist),
                   _st=float(s_tot), _seq=float(s_eq)):
            sv = np.asarray(sv, dtype=np.float64)
            if _seq > 1e-6:
                d = _seq - sv
                ball = np.sqrt(np.maximum(0.0, _R * _R - d * d))
                t = np.clip((sv - _seq) / max(1e-6, _st - _seq), 0.0, 1.0)
                cone = _R + (_hw - _R) * t
                return np.where(sv < _seq, ball, cone)
            t = np.clip(sv / _st, 0.0, 1.0)
            return _R + (_hw - _R) * t

        hw_arr = _hw_at(s_arc)
        L = pts - nrm * hw_arr[:, None]
        R = pts + nrm * hw_arr[:, None]

        # Paw quad extent in source coords (for ROI bounds): exact scaled rigid transform
        hs = float(self.hand_scale)
        Rm = rot_from_down(b['sprite_deg'])
        pv = np.asarray(self.paw_pivot, dtype=np.float64)
        corners = []
        for cx, cy in ((0.0, 0.0), (float(self.paw_w), 0.0),
                       (0.0, float(self.paw_h)), (float(self.paw_w), float(self.paw_h))):
            corners.append(b['W'] + hs * (Rm @ (np.array([cx, cy]) - pv)))
        corners = np.asarray(corners)
        all_x = np.concatenate([L[:, 0], R[:, 0], corners[:, 0]])
        all_y = np.concatenate([L[:, 1], R[:, 1], corners[:, 1]])
        cap_on = bool(st.get('root_cap', False))
        cap_ext = float(st.get('root_cap_ext_src', 0.0) or 0.0) if cap_on else 0.0
        if cap_on:
            # Round 38/41: ROI must also cover the capsule shoulder root around S
            # (C = S - dir*ext, signed: ext<0 puts C below S).
            S0 = np.asarray(b['S'], dtype=np.float64)
            d0r = _unit(pts[1] - pts[0])
            Cc = S0 - d0r * cap_ext
            padc = float(half_root) + 4.0
            all_x = np.concatenate([all_x, [Cc[0] - padc, S0[0] + padc, Cc[0] + padc, S0[0] - padc]])
            all_y = np.concatenate([all_y, [Cc[1] - padc, S0[1] + padc, Cc[1] + padc, S0[1] - padc]])
        cw, ch = int(canvas_wh[0]), int(canvas_wh[1])
        x0 = int(max(0, math.floor(float(all_x.min())) - 6))
        y0 = int(max(0, math.floor(float(all_y.min())) - 6))
        x1 = int(min(cw, math.ceil(float(all_x.max())) + 6))
        y1 = int(min(ch, math.ceil(float(all_y.max())) + 6))
        rw, rh = max(1, x1 - x0), max(1, y1 - y0)
        comp = np.zeros((rh, rw, 4), dtype=np.float32)

        # Exact quad-topology rasterization via painter-ordered segment-ID buffer + barycentric UV.
        # Every segment quad is filled in C++ (cv2.fillConvexPoly) in curve order S -> wrist, so
        # overlapping inner-bend quads never leave holes, never fold branch crossings, and never
        # mix arc-lengths from unrelated curve parts. UV comes from exact quad bilinear split.
        pad_q = 4.0  # extra quad half-width beyond ink so strip's own AA ramp renders smoothly
        hw_q = hw_arr + pad_q
        Lq = pts - nrm * hw_q[:, None]
        Rq = pts + nrm * hw_q[:, None]
        sx0 = int(max(x0, math.floor(float(min(Lq[:, 0].min(), Rq[:, 0].min()))) - 2))
        sx1 = int(min(x1, math.ceil(float(max(Lq[:, 0].max(), Rq[:, 0].max()))) + 2))
        sy0 = int(max(y0, math.floor(float(min(Lq[:, 1].min(), Rq[:, 1].min()))) - 2))
        sy1 = int(min(y1, math.ceil(float(max(Lq[:, 1].max(), Rq[:, 1].max()))) + 2))
        sw_, sh_ = max(1, sx1 - sx0), max(1, sy1 - sy0)
        seg_buf = np.full((sh_, sw_), -1, dtype=np.int32)
        lq32 = np.round(Lq - np.array([sx0, sy0], dtype=np.float64)).astype(np.int32)
        rq32 = np.round(Rq - np.array([sx0, sy0], dtype=np.float64)).astype(np.int32)
        quads = np.stack([lq32[:-1], rq32[:-1], rq32[1:], lq32[1:]], axis=1)
        for i in range(n - 1):
            cv2.fillConvexPoly(seg_buf, quads[i], i, lineType=cv2.LINE_8)
        iy_s, ix_s = np.where(seg_buf >= 0)
        if len(iy_s):
            sg = seg_buf[iy_s, ix_s]
            px_f = (ix_s + sx0).astype(np.float32) + 0.5
            py_f = (iy_s + sy0).astype(np.float32) + 0.5
            # Vertices in global source coords: L[i](s0), R[i](s0), R[i+1](s1), L[i+1](s1)
            Lq32 = Lq.astype(np.float32)
            Rq32 = Rq.astype(np.float32)
            l0x, l0y = Lq32[sg, 0], Lq32[sg, 1]
            r0x, r0y = Rq32[sg, 0], Rq32[sg, 1]
            r1x, r1y = Rq32[sg + 1, 0], Rq32[sg + 1, 1]
            l1x, l1y = Lq32[sg + 1, 0], Lq32[sg + 1, 1]
            s0 = s_arc[sg].astype(np.float32)
            s1 = s_arc[sg + 1].astype(np.float32)
            ds = s1 - s0
            # Tri A = (L0, R0, R1): u weights (-1, +1, +1), s weights (s0, s0, s1)
            v0x, v0y = r0x - l0x, r0y - l0y
            v1x, v1y = r1x - l0x, r1y - l0y
            den = v0x * v1y - v1x * v0y
            den_s = np.where(np.abs(den) > 1e-6, den, 1.0).astype(np.float32)
            wx, wy = px_f - l0x, py_f - l0y
            wa1 = (wx * v1y - v1x * wy) / den_s
            wa2 = (v0x * wy - wx * v0y) / den_s
            wa0 = 1.0 - wa1 - wa2
            in_a = (np.abs(den) > 1e-6) & (wa0 >= -0.02) & (wa1 >= -0.02) & (wa2 >= -0.02)
            uu = 1.0 - 2.0 * wa0
            ss = s0 + wa2 * ds
            nb = ~in_a
            if np.any(nb):
                b0x, b0y = l0x[nb], l0y[nb]
                w0x, w0y = r1x[nb] - b0x, r1y[nb] - b0y
                w1x, w1y = l1x[nb] - b0x, l1y[nb] - b0y
                den_b = w0x * w1y - w1x * w0y
                den_b_s = np.where(np.abs(den_b) > 1e-6, den_b, 1.0).astype(np.float32)
                bwx, bwy = px_f[nb] - b0x, py_f[nb] - b0y
                wb1 = (bwx * w1y - w1x * bwy) / den_b_s
                wb2 = (w0x * bwy - bwx * w0y) / den_b_s
                wb0 = 1.0 - wb1 - wb2
                uu[nb] = 2.0 * wb1 - 1.0
                ss[nb] = s0[nb] + (1.0 - wb0) * ds[nb]
            # Round 40/41: per-pixel strip u scale uses the LOCAL sleeve half width so
            # the tapered cone (and the ball-matched root zone) keeps the strip's ink
            # boundary at the real edge.
            hw_s = _hw_at(np.clip(ss, 0.0, s_tot)).astype(np.float32)
            u_ink = uu * ((hw_s + np.float32(pad_q)) / hw_s)
            s_ink = ss.astype(np.float32)
            rgba = self._sample_strip(u_ink, s_ink)
            if float(st.get('root_fade_src', 0.0)) > 0.01:
                t_f = np.clip(s_ink * np.float32(1.0 / max(1.0, float(st['root_fade_src']))), 0.0, 1.0)
                rgba *= (t_f * t_f * (3.0 - 2.0 * t_f)).astype(np.float32)[:, None]
            comp[(iy_s + sy0 - y0), (ix_s + sx0 - x0)] = rgba

        # Round 43 (手掌與手臂變連接處要對準，不可斷開): bent-wrist MITER clip.
        # Both the sleeve and the paw band are straight strips of the SAME ink
        # width meeting at the wrist pivot W at an angle.  Their union has a
        # hook (paw band corner poking past the tilted sleeve edge, above the
        # crossing) and a flap (sleeve corner poking past the vertical paw band
        # edge, below the crossing).  Here the sleeve layer is cut where it lies
        # outside the paw band's ink-edge line past the axial crossing, and —
        # after the paw is composited — the paw's hook above the crossing is cut
        # the same way: the two ink outlines meet exactly at the crossing point
        # (sharp pipe-bend miter, no closed cap, no gap, no step).
        miter = None
        if (self.band_out_line is not None and self.band_in_line is not None
                and bool(st.get('wrist_join_open', False)) and b.get('wrist_miter_t') is not None):
            mt = b['wrist_miter_t']
            Wm = np.asarray(b['W'], dtype=np.float64)
            pd = np.asarray(pts[-1] - pts[0], dtype=np.float64)
            pd = pd / max(1e-9, float(np.hypot(pd[0], pd[1])))
            Rmi = Rm.T
            pv_ = np.asarray(self.paw_pivot, dtype=np.float64)
            yy, xx = np.mgrid[0:rh, 0:rw].astype(np.float32)
            gx = (xx + np.float32(x0) + 0.5 - np.float32(Wm[0])) / np.float32(hs)
            gy = (yy + np.float32(y0) + 0.5 - np.float32(Wm[1])) / np.float32(hs)
            qx_ = np.float32(pv_[0]) + np.float32(Rmi[0, 0]) * gx + np.float32(Rmi[1, 0]) * gy
            qy_ = np.float32(pv_[1]) + np.float32(Rmi[0, 1]) * gx + np.float32(Rmi[1, 1]) * gy
            tt = ((xx + np.float32(x0 + 0.5) - np.float32(Wm[0])) * np.float32(pd[0])
                  + (yy + np.float32(y0 + 0.5) - np.float32(Wm[1])) * np.float32(pd[1]))
            lat = ((xx + np.float32(x0 + 0.5) - np.float32(Wm[0])) * np.float32(pd[1])
                   - (yy + np.float32(y0 + 0.5) - np.float32(Wm[1])) * np.float32(pd[0]))
            lat = lat * np.float32(1.0 if self.band_out_line[2] > 0 else -1.0)

            def _dist_line(line):
                a, bb, sg = line
                return (np.float32(sg / math.sqrt(1.0 + a * a))
                        * (qx_ - (np.float32(a) * qy_ + np.float32(bb))))

            f_out = _dist_line(self.band_out_line)
            f_in = _dist_line(self.band_in_line)
            t_out, t_in = float(mt[0]), float(mt[1])
            # Round 44b: with a near-vertical chord the edge lines are almost
            # parallel and a "crossing" can land 43 px (KeyB) or −148 px away;
            # trimming against such a phantom station severed the whole sleeve
            # along the band's inner line.  Only real wrist-zone crossings
            # (|t| ≤ 32 src px) take part in the miter.
            out_ok = -32.0 <= t_out <= 32.0
            in_ok = -32.0 <= t_in <= 32.0
            miter = (f_out, f_in, tt, lat, float(half_wrist), t_out, t_in, out_ok, in_ok)
            kill_s = np.zeros((rh, rw), dtype=bool)
            if out_ok:
                kill_s |= (f_out > 0.0) & (tt > np.float32(t_out))
            if in_ok:
                kill_s |= (f_in > 0.0) & (tt > np.float32(t_in))
            if kill_s.any():
                comp[kill_s] = 0.0

        # Rigid paw: pure rotation + uniform hand_scale + translation (NEVER flexes/skews/scales with reach).
        # Forward map src(paw_pm local) -> dst(comp local): p_dst = W + hs*Rm@(p_src - pv).
        # Explicit WARP_INVERSE_MAP + inverse matrix M_inv is identical across OpenCV 4 and 5
        # (OpenCV 5 changed the DEFAULT flag meaning to forward-map, so never rely on defaults).
        A_lin = hs * Rm
        p_cx0 = float(corners[:, 0].min()) - x0 - 2.0
        p_cy0 = float(corners[:, 1].min()) - y0 - 2.0
        p_cx1 = float(corners[:, 0].max()) - x0 + 2.0
        p_cy1 = float(corners[:, 1].max()) - y0 + 2.0
        qx0, qy0 = max(0, int(math.floor(p_cx0))), max(0, int(math.floor(p_cy0)))
        qx1, qy1 = min(rw, int(math.ceil(p_cx1))), min(rh, int(math.ceil(p_cy1)))
        if qx1 > qx0 and qy1 > qy0:
            tx = (float(b['W'][0]) - float(x0) - float(qx0)
                  - (A_lin[0, 0] * pv[0] + A_lin[0, 1] * pv[1]))
            ty = (float(b['W'][1]) - float(y0) - float(qy0)
                  - (A_lin[1, 0] * pv[0] + A_lin[1, 1] * pv[1]))
            M_fwd = np.array([[A_lin[0, 0], A_lin[0, 1], tx],
                              [A_lin[1, 0], A_lin[1, 1], ty]], dtype=np.float64)
            M_inv = cv2.invertAffineTransform(M_fwd).astype(np.float32)
            warped = cv2.warpAffine(
                self.paw_pm, M_inv, (qx1 - qx0, qy1 - qy0),
                flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                borderMode=cv2.BORDER_CONSTANT, borderValue=(0.0, 0.0, 0.0, 0.0))
            sub = comp[qy0:qy1, qx0:qx1]
            wa = warped[..., 3:4]
            comp[qy0:qy1, qx0:qx1] = warped + sub * (1.0 - wa)
        if miter is not None:
            # Round 43: cut ONLY the paw band's hook — pixels OUTSIDE the sleeve
            # tube (|lat| > hw) beyond the band ink-edge line and ABOVE the axial
            # crossing with the sleeve edge (the protrusion that read as a
            # "hook/knob" beside the tilted sleeve).  The inner half of the sleeve
            # itself lies on the f_in>0 side, hence the lateral (tube) guard.
            f_out, f_in, tt, lat, hw_m, t_out, t_in, out_ok, in_ok = miter
            # Above the crossings the union's outline must be the SLEEVE edge
            # line itself: cut every paw pixel outside the sleeve tube that sits
            # above the crossing (the paw's 12px ink band otherwise pokes out as
            # a dark vertical hook beside the diagonal sleeve ink line).
            # Inner side: only ABOVE the wrist row (tt < 0) — below it the thumb
            # lobe legitimately flares outside the sleeve (Digit6 etc).
            # Round 43c: restrict to the paw's wrist-BAND rows (local qy < 18 =
            # band rows 0..14 + margin).  For strongly outward keys (chord
            # leaning out >20°, e.g. left (-160,520)) t_out sits well below the
            # wrist and the palm's outer bulge (local qy > 25) satisfied the
            # lat/tt test — a real bite out of the pinky side (centroid 6 px).
            in_band = qy_ < np.float32(18.0)
            kill_p = np.zeros_like(in_band, dtype=bool)
            if out_ok:
                kill_p |= in_band & (lat > np.float32(hw_m + 0.5)) & (tt < np.float32(t_out))
            if in_ok:
                kill_p |= in_band & (lat < np.float32(-hw_m - 0.5)) & \
                    (tt < np.float32(min(t_in, 0.0)))
            if kill_p.any():
                comp[kill_p] = 0.0
        if cap_on:
            # Round 38/40: closed rounded shoulder root UNDER sleeve+paw; radius
            # == half_root so the capsule is tangent to the tapered cone at S.
            comp = self._paint_root_cap(comp, x0, y0, b, half_root, st)
        comp = np.clip(comp, 0.0, 1.0, out=comp)
        u8 = cv2.convertScaleAbs(comp, alpha=255.0)
        outline_add = float(st.get('outline_add_src', 0.0) or 0.0)
        if outline_add > 0.01:
            # Round 45: uniform post-render outline thickening (hand-scale
            # independent; applied after the wrist miter so sleeve + paw inks
            # grow together as one continuous contour).
            u8 = thicken_outline_premult(u8, outline_add)
        b['outline_add_src'] = float(outline_add)
        b['hand_scale_effective'] = self.hand_scale
        b['hand_height_src_px'] = float(self.paw_h) * self.hand_scale
        b['tip_error'] = float(np.hypot(*(b['tip_actual'] - np.asarray(target_src, dtype=np.float64)))) if not press else None
        b['kappa_max'] = float(np.max(np.abs(b['kappa'])))
        b['sleeve_half_width_src'] = float(half_wrist)
        b['sleeve_half_root_src'] = float(half_root)
        b['sleeve_taper'] = float(taper)
        b['curve_radius_min_src'] = float(1.0 / max(1e-9, b['kappa_max']))
        b['inner_clear_radius_src'] = float(b['curve_radius_min_src'] - half_root)
        return u8, (x0, y0), b
