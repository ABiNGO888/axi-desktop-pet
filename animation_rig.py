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
    qx = max(1e-5, float(out.shape[1]) / max(1e-5, float(rw)))
    qy = max(1e-5, float(out.shape[0]) / max(1e-5, float(rh)))
    sx, sy = float(shoulder[0]), float(shoulder[1])
    bvx, bvy = float(wrist[0]) - sx, float(wrist[1]) - sy
    bl = max(1e-3, math.hypot(bvx, bvy))
    yy, xx = np.mgrid[0:int(out.shape[0]), 0:int(out.shape[1])].astype(np.float32)
    wx = rx + (xx + 0.5) / qx
    wy = ry + (yy + 0.5) / qy
    proj = ((wx - sx) * bvx + (wy - sy) * bvy) / bl
    u = np.clip(1.0 - proj / float(fade_px), 0.0, 1.0)
    zone = u * u * (3.0 - 2.0 * u)
    mh, mw = cover_mask.shape[:2]
    bx = np.clip(np.rint((wx - dx) / max(1e-5, float(kx))).astype(int), 0, mw - 1)
    by = np.clip(np.rint((wy - dy) / max(1e-5, float(kx))).astype(int), 0, mh - 1)
    keep = 1.0 - zone * cover_mask[by, bx].astype(np.float32)
    return np.ascontiguousarray(
        (out.astype(np.float32) * keep[..., None]).astype(np.uint8))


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
