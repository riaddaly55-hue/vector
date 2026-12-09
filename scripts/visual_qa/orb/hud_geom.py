"""Place the official Orb art in the idle-HUD reference and measure it.

    python -I hud_geom.py <orb art> <hud reference> <out dir>

ECC affine registration (scale, rotation, translation) of the art into the HUD on the R-B
"orangeness" map; writes orb_placement.json (affine, uniform scale, rotation, NCC, art centre and
Orb bounding box in HUD pixels) and overlay images.
"""
import cv2, numpy as np, json, sys
art=cv2.imread(sys.argv[1]); hud=cv2.imread(sys.argv[2]); out=sys.argv[3]
H,W=hud.shape[:2]; print("hud size",W,H, "art size", art.shape[1], art.shape[0])
def orange(b): b=b.astype(np.float32); return np.clip(b[...,2]-b[...,0],0,255)
A=orange(art); F=orange(hud)
def extent(M,th=60):
    ys,xs=np.nonzero(M>th); x0,x1=np.quantile(xs,[0.002,0.998]); y0,y1=np.quantile(ys,[0.002,0.998]); return x0,y0,x1,y1
# restrict HUD orb search to the central region (exclude top-left accent line)
Fc=F.copy(); Fc[:120,:400]=0
ax0,ay0,ax1,ay1=extent(A); fx0,fy0,fx1,fy1=extent(Fc)
print("art orb bbox", [round(v,1) for v in (ax0,ay0,ax1,ay1)], "hud orb bbox", [round(v,1) for v in (fx0,fy0,fx1,fy1)])
s=((fx1-fx0)/(ax1-ax0)+(fy1-fy0)/(ay1-ay0))/2
acx,acy=(ax0+ax1)/2,(ay0+ay1)/2; fcx,fcy=(fx0+fx1)/2,(fy0+fy1)/2
W0=np.array([[s,0,fcx-s*acx],[0,s,fcy-s*acy]],np.float32)
crit=(cv2.TERM_CRITERIA_EPS|cv2.TERM_CRITERIA_COUNT,500,1e-7)
Ab=cv2.GaussianBlur(A,(0,0),2); Fb=cv2.GaussianBlur(Fc,(0,0),2)
for mode,name in [(cv2.MOTION_AFFINE,"affine")]:
    cc,Wi=cv2.findTransformECC(Fb,Ab,cv2.invertAffineTransform(W0).astype(np.float32),mode,crit,None,5)
    Wf=cv2.invertAffineTransform(Wi)
    wa=cv2.warpAffine(A,Wf,(W,H)); m=cv2.dilate(((Fc>40)|(wa>40)).astype(np.uint8),np.ones((5,5)))>0
    ncc=float(np.corrcoef(wa[m],Fc[m])[0,1])
    sx=np.hypot(Wf[0,0],Wf[1,0]); sy=np.hypot(Wf[0,1],Wf[1,1]); rot=np.degrees(np.arctan2(Wf[1,0],Wf[0,0]))
    # where does the art centre (the bright core) land
    core_art=np.array([acx,acy,1.0]); core_hud=Wf@core_art
    print(f"ECC {name}: cc={cc:.4f} ncc={ncc:.3f} scale_x={sx:.4f} scale_y={sy:.4f} rot={rot:.3f}deg art-centre->hud ({core_hud[0]:.1f},{core_hud[1]:.1f})")
    full=cv2.warpAffine(art,Wf,(W,H))
    cv2.imwrite(out+"/art_in_hud.png",full)
    cv2.imwrite(out+"/overlay.png",np.dstack([np.zeros_like(F),Fc,wa]).astype(np.uint8))
    # colour comparison inside the orb (mean BGR of orb pixels)
    om=(Fc>60)
    print("hud orb mean BGR", hud[om].mean(axis=0).round(1), "art(warped) mean BGR", full[om].mean(axis=0).round(1))
    json.dump({"W":W,"H":H,"affine_art_to_hud":Wf.tolist(),"scale":float((sx+sy)/2),"rot_deg":float(rot),"ncc":ncc,
               "art_center_in_hud":[float(core_hud[0]),float(core_hud[1])],"hud_orb_bbox":[float(fx0),float(fy0),float(fx1),float(fy1)]},open(out+"/orb_placement.json","w"),indent=1)
# background
bg=hud.copy(); bgmask=(F<5)&(cv2.cvtColor(hud,cv2.COLOR_BGR2GRAY)<20)
vals=hud[bgmask]; print("background pixels", vals.shape[0], "max", vals.max(axis=0), "mean", vals.mean(axis=0).round(2), "share exactly 0:", float((vals.sum(axis=1)==0).mean()).__round__(3))
# text (white-ish, low saturation) in top-left
tl=hud[:120,:420]; hsv=cv2.cvtColor(tl,cv2.COLOR_BGR2HSV); white=(hsv[...,1]<60)&(hsv[...,2]>110)
ys,xs=np.nonzero(white)
rows=np.where(white.any(axis=1))[0]; print("white rows", rows.min(), rows.max())
# split into lines by gaps
lines=[]; start=rows[0]; prev=rows[0]
for r in rows[1:]:
    if r>prev+2: lines.append((start,prev)); start=r
    prev=r
lines.append((start,prev))
for (a,b) in lines:
    cols=np.where(white[a:b+1].any(axis=0))[0]
    sel=white[a:b+1]
    col=tl[a:b+1][sel].mean(axis=0)
    print(f"text line y={a}-{b} h={b-a+1} x={cols.min()}-{cols.max()} w={cols.max()-cols.min()+1} meanBGR={col.round(1)}")
# orange accent line in top-left
oh=(cv2.cvtColor(tl,cv2.COLOR_BGR2HSV)); orangemask=(oh[...,0]>=5)&(oh[...,0]<=30)&(oh[...,1]>100)&(oh[...,2]>60)
ys,xs=np.nonzero(orangemask); print("orange accent px", len(xs), "x", xs.min(), xs.max(), "y", ys.min(), ys.max())
for x in [10,30,50,70,90,100,150,200,250,300,330]:
    c=np.where(orangemask[:,x])[0] if x<orangemask.shape[1] else []
    if len(c): print(f"  x={x}: y={c.min()}-{c.max()} peakBGR={tl[c,x].max(axis=0)}")
