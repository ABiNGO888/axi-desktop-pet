"""Pure timing/geometry for deletion vignette and future IP shift changes."""
import math

def clamp(x):return max(0.,min(1.,x))
def smooth(x):
    x=clamp(x);return x*x*(3-2*x)
def mix(a,b,t):return tuple(x+(y-x)*t for x,y in zip(a,b))

class DeleteAction:
    duration=1.35
    def __init__(self):self.start=None;self.pending=False;self.last=-1e9
    def request(self,now):
        # Repeated deletion keys coalesce rather than building a long animation backlog.
        if self.start is None and now-self.last>=.45:self.pending=True
    def step(self,now,eligible):
        if self.start is not None and (now-self.start>=self.duration or not eligible):
            self.start=None;self.last=now
        if self.pending and eligible and self.start is None and now-self.last>=.45:
            self.start=now;self.pending=False
        return self.sample(now)
    def sample(self,now):
        if self.start is None:return None
        t=now-self.start
        if not 0<=t<self.duration:return None
        return deletion_pose(t)

def deletion_pose(t):
    # Normalized canvas coordinates. Wrist and paper move together until release.
    grip=(.65,.65);release=(.82,.49);rest=(.72,.73);target=(.94,.78)
    if t<.24:wrist=mix(rest,grip,smooth(t/.24))
    elif t<.55:wrist=mix(grip,release,smooth((t-.24)/.31))
    else:wrist=mix(release,rest,smooth((t-.55)/.45))
    # Paper is just beyond wrist; falls into the open mesh bin.
    paper=(wrist[0]+.025,wrist[1]+.045)
    if t>=.55:
        u=clamp((t-.55)/.48);paper=mix((release[0]+.025,release[1]+.045),target,u)
        paper=(paper[0],paper[1]-.19*math.sin(math.pi*u))
    return {'wrist':wrist,'paper':paper,'paper_visible':t<1.03,'rotation':max(0.,t-.55)*620,
            'bin_alpha':smooth(t/.16)*(1-smooth((t-1.12)/.23)), 'focus':True}

class CharacterRegistry:
    """Trusted code registers a renderer; no arbitrary downloaded Python is executed.
    Renderer signature (pet, painter), full scene except shared key bubbles.
    """
    def __init__(self):self.entries={'axi':('阿蜥',None)}
    def register(self,key,name,renderer):
        if not isinstance(key,str) or not key or key in self.entries or not callable(renderer):raise ValueError('invalid or duplicate character')
        self.entries[key]=(str(name),renderer)

class ShiftChange:
    """1.1s IP handover. Exit/entry side is per character lane:
    Axi is on the right (exits right, enters from right); Loonbao is on the left
    (exits left, enters from left). During the transition the keyboard and mouse
    props are drawn once, fixed in place, by the window.
    KEYFRAME TODO (user-approved design, not drawn yet): Axi exits right while
    Loonbao enters from the left; at handover the two meet in the centre and
    HIGH-FIVE before taking over the desk. Replace these slide offsets with the
    keyframe animation later, keeping props stationary.
    """
    duration=1.1
    SIDES={'axi':1.0,'loonbao':-1.0,'shitailong':1.0}
    def __init__(self,initial='axi'):
        self.current=initial;self.target=None;self.start=None;self.origin=None
    def request(self,key,registry):
        if key not in registry.entries or key==self.current or self.start is not None:return False
        self.origin=self.current;self.target=key;return True
    def step(self,now,eligible):
        if self.target is not None and self.start is None and eligible:self.start=now
        if self.start is None:return
        t=now-self.start
        if t>=self.duration/2:self.current=self.target
        if t>=self.duration:self.start=None;self.target=None;self.origin=None
    def offsets(self,now,width):
        """(old_offset, new_offset): old slides out toward its lane side over the
        first half; new slides in from its own lane side over the second half."""
        if self.start is None:return 0.,0.
        old=self.origin or self.current;new=self.target or self.current
        u=clamp((now-self.start)/self.duration)
        old_side=self.SIDES.get(old,1.0);new_side=self.SIDES.get(new,-1.0)
        dx_old=width*old_side*smooth(u*2) if u<.5 else width*old_side
        dx_new=width*new_side*(1-smooth((u-.5)*2)) if u>=.5 else width*new_side
        return dx_old,dx_new
    def offset(self,now,width):
        """Backward-compatible single-scene offset (not used for staged shifts)."""
        if self.start is None:return 0.
        u=clamp((now-self.start)/self.duration)
        old=self.origin or self.current;new=self.target or self.current
        if u<.5:return width*self.SIDES.get(old,1.0)*smooth(u*2)
        return width*self.SIDES.get(new,-1.0)*(1-smooth((u-.5)*2))
