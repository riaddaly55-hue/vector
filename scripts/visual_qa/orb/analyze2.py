"""Second-pass motion analysis of the Orb reference frames (analysis tool, not product code).

    python -I analyze2.py <frames dir> <motion.json from analyze.py> <motion2.json>

Per frame: NCC tracking of a core template (position and decorrelation), mean absolute frame
difference, p90/p99 optical-flow speed, horizontal-flow strips (yaw signature), vertical strips, and
outer-annulus tangential velocity per quadrant E/S/W/N (negative = counter-clockwise on screen).
"""
import glob, json, math, sys
import cv2, numpy as np
FPS=50/3
fr=[cv2.imread(p) for p in sorted(glob.glob(sys.argv[1]+"/f*.png"))]
g=[cv2.cvtColor(f,cv2.COLOR_BGR2GRAY).astype(np.float32) for f in fr]
H,W=g[0].shape; yy,xx=np.mgrid[0:H,0:W].astype(np.float32)
M=json.load(open(sys.argv[2]))["frames"]
dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
# core tracking: template of the bright core in frame 1 (40x40 around centroid), tracked by NCC
c0=(int(M[0]["cx"]),int(M[0]["cy"]))
# find brightest blob near centroid
blur=cv2.GaussianBlur(g[0],(0,0),4)
win=blur[c0[1]-40:c0[1]+40,c0[0]-40:c0[0]+40]
_,_,_,mx=cv2.minMaxLoc(win); core=(c0[0]-40+mx[0],c0[1]-40+mx[1])
T=g[0][core[1]-20:core[1]+20,core[0]-20:core[0]+20]
rows=[]
for i in range(len(fr)):
    res=cv2.matchTemplate(g[i][core[1]-45:core[1]+45,core[0]-45:core[0]+45],T,cv2.TM_CCOEFF_NORMED)
    _,mv,_,ml=cv2.minMaxLoc(res)
    # subpixel via parabola
    def sub(a,b,c): d=a-2*b+c; return 0.0 if abs(d)<1e-9 else 0.5*(a-c)/d
    x,y=ml
    sx=sub(res[y,x-1],res[y,x],res[y,x+1]) if 0<x<res.shape[1]-1 else 0
    sy=sub(res[y-1,x],res[y,x],res[y+1,x]) if 0<y<res.shape[0]-1 else 0
    cx=core[0]-45+x+sx+20; cy=core[1]-45+y+sy+20
    row={"frame":i+1,"core_x":round(cx,2),"core_y":round(cy,2),"core_ncc":round(mv,3)}
    if i>0:
        d=np.abs(g[i]-g[i-1]); row["mad"]=round(float(d.mean()),3)
        fl=dis.calc(g[i-1].astype(np.uint8),g[i].astype(np.uint8),None); u,v=fl[...,0],fl[...,1]
        m=np.zeros((H,W),bool); p=M[i-1]; R=p["r95"]; r=np.hypot(xx-p["cx"],yy-p["cy"])
        hsv=cv2.cvtColor(fr[i-1],cv2.COLOR_BGR2HSV); m=(hsv[...,0]>=5)&(hsv[...,0]<=32)&(hsv[...,1]>=70)&(hsv[...,2]>=80)
        mag=np.hypot(u,v)
        row["p90_px_s"]=round(float(np.quantile(mag[m],0.9))*FPS,1)
        row["p99_px_s"]=round(float(np.quantile(mag[m],0.99))*FPS,1)
        # horizontal flow in vertical strips (yaw signature): strips at -0.8..0.8 R
        strips=[]
        for a in np.linspace(-0.9,0.9,7):
            s=m&(np.abs((xx-p["cx"])/R-a)<0.13)&(r<R)
            strips.append(round(float(np.median(u[s]))*FPS,2) if s.sum()>20 else None)
        row["u_strips_px_s"]=strips
        # vertical flow in horizontal strips (pitch signature)
        vs=[]
        for a in np.linspace(-0.9,0.9,7):
            s=m&(np.abs((yy-p["cy"])/R-a)<0.13)&(r<R)
            vs.append(round(float(np.median(v[s]))*FPS,2) if s.sum()>20 else None)
        row["v_strips_px_s"]=vs
        # tangential flow in outer annulus by quadrant (to see sweeping segments)
        dx,dy=xx-p["cx"],yy-p["cy"]; vt=(-dy*u+dx*v)/(r+1e-6)
        q=[]
        for k,(lo,hi) in enumerate([(-45,45),(45,135),(135,225),(225,315)]):
            ang=(np.degrees(np.arctan2(dy,dx))+360)%360
            if lo<0: sel=(ang>=360+lo)|(ang<hi)
            else: sel=(ang>=lo)&(ang<hi)
            s=m&sel&(r>0.8*R)&(r<1.2*R)
            q.append(round(float(np.mean(vt[s]))*FPS,1) if s.sum()>20 else None)
        row["outer_vt_quadrants_E_S_W_N_px_s"]=q
    rows.append(row)

json.dump(rows,open(sys.argv[3],"w"),indent=1,default=float)
