"""Offline regression: original texture, two contact coordinates and continuous shaft."""
from pathlib import Path
import numpy as np
from PIL import Image
from scipy.ndimage import label
import animation_rig as r
s=r.premultiply(np.array(Image.open(Path(__file__).parent/'assets/props/tongue_flat.png')))
for root in [(85,234),(100,232),(75,230)]:
    for pos in [(16,310),(25,317),(39,332)]:
        for tt in [.08,.2,.5,1]:
            target=np.array(r.mouse_contacts(pos,(31,28),0,((.23,.69),(.63,.66))))
            m=np.array(root); target=m+(target-m)*tt; d=target.mean(axis=0)-m
            rr=m-d/np.linalg.norm(d)*2
            out,rect=r.tongue_contact_texture(s,rr,target,9.5,2,tt)
            assert np.all(out[:,:,:3]<=out[:,:,3:4])
            for p in target:
                x,y=np.round((p-np.array(rect[:2]))*2).astype(int)
                assert out[max(0,y-2):y+3,max(0,x-2):x+3,3].max()>100
            if tt==1:
                labels,n=label(out[:,:,3]>128); counts=np.bincount(labels.ravel())[1:]
                assert max(counts)/sum(counts)>.97
print('PASS: 36 synthetic tongue poses, both contact targets, connected full extension')
