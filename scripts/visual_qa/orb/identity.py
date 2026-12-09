"""Register the official Orb art against a frame of the motion reference (identity check).

    python -I identity.py <orb art> <frames dir>/f001.png <motion.json> <out dir>

ECC affine registration on the R-B "orangeness" map, then NCC and blurred SSIM; a mirrored copy of
the art is the control. Also tracks the identity NCC across later frames. Writes overlay images.
"""
import cv2, numpy as np, json, sys
from skimage.metrics import structural_similarity as ssim
art=cv2.imread(sys.argv[1]); fr=cv2.imread(sys.argv[2]); M=json.load(open(sys.argv[3]))["frames"][0]
def orangeness(b):
    b=b.astype(np.float32); return np.clip(b[...,2]-b[...,0],0,255)  # R-B
A=orangeness(art); F=orangeness(fr)
# official art orb extent
ys,xs=np.nonzero(A>60); ax0,ax1=np.quantile(xs,[0.005,0.995]); ay0,ay1=np.quantile(ys,[0.005,0.995])
acx,acy=(ax0+ax1)/2,(ay0+ay1)/2; ar=((ax1-ax0)+(ay1-ay0))/4
ys,xs=np.nonzero(F>60); fx0,fx1=np.quantile(xs,[0.005,0.995]); fy0,fy1=np.quantile(ys,[0.005,0.995])
fcx,fcy=(fx0+fx1)/2,(fy0+fy1)/2; frr=((fx1-fx0)+(fy1-fy0))/4
s=frr/ar
warp=np.array([[s,0,fcx-s*acx],[0,s,fcy-s*acy]],np.float32)
h,w=F.shape
Ab=cv2.GaussianBlur(A,(0,0),1.5); Fb=cv2.GaussianBlur(F,(0,0),1.5)
src=cv2.resize(Ab,None,fx=1,fy=1)
crit=(cv2.TERM_CRITERIA_EPS|cv2.TERM_CRITERIA_COUNT,300,1e-6)
init=warp.copy()
try:
    cc,warp=cv2.findTransformECC(Fb,cv2.warpAffine(Ab,np.eye(2,3,dtype=np.float32),(Ab.shape[1],Ab.shape[0])) if False else Fb,warp,cv2.MOTION_AFFINE,crit,None,5) if False else (None,warp)
except Exception as e: print("ecc",e)
# ECC: template=F (frame), input=A (art) warped into frame coords
def warped(W): return cv2.warpAffine(Ab,W,(w,h),flags=cv2.INTER_LINEAR+cv2.WARP_INVERSE_MAP*0)
best=None
W0=init.copy()
try:
    cc,W1=cv2.findTransformECC(Fb,Ab,cv2.invertAffineTransform(W0).astype(np.float32),cv2.MOTION_AFFINE,crit,None,5)
    W1=cv2.invertAffineTransform(W1)
except Exception as e:
    print("ecc failed",e); cc=None; W1=W0
for name,W in [("bbox_similarity",W0),("ecc_affine",W1)]:
    wa=cv2.warpAffine(A,W,(w,h)); mask=cv2.dilate(((F>40)|(wa>40)).astype(np.uint8),np.ones((5,5)))>0
    a=wa[mask]; b=F[mask]; ncc=float(np.corrcoef(a,b)[0,1])
    yx=np.nonzero(mask); y0,y1,x0,x1=yx[0].min(),yx[0].max(),yx[1].min(),yx[1].max()
    sv=ssim(cv2.GaussianBlur(wa,(0,0),2)[y0:y1,x0:x1],cv2.GaussianBlur(F,(0,0),2)[y0:y1,x0:x1],data_range=255)
    print(name, "scale=%.4f"%np.sqrt(abs(np.linalg.det(W[:,:2]))), "rot=%.2fdeg"%np.degrees(np.arctan2(W[1,0],W[0,0])), "ncc=%.3f"%ncc, "ssim_blur2=%.3f"%sv)
    cv2.imwrite(sys.argv[4]+f"/overlay_{name}.png", np.dstack([np.zeros_like(F),F,wa]).astype(np.uint8))
print("art orb center/radius", acx,acy,ar, "frame orb center/radius", fcx,fcy,frr, "ecc cc", cc)
# control: same metric between art and a horizontally flipped art warp (should be low)
wa=cv2.warpAffine(A,W1,(w,h)); waf=cv2.flip(wa,1); mask=cv2.dilate(((F>40)|(wa>40)).astype(np.uint8),np.ones((5,5)))>0
print("control (mirrored art) ncc=%.3f"%float(np.corrcoef(waf[mask],F[mask])[0,1]))
# frame 1 vs frame 30 and 39 for reference
for k in [10,20,30,39]:
    G=orangeness(cv2.imread(sys.argv[2].replace("f001",f"f{k:03d}")))
    print(f"art vs frame {k} ncc=%.3f"%float(np.corrcoef(wa[mask],G[mask])[0,1]))
