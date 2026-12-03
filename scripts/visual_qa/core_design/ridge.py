import numpy as np, sys
from PIL import Image
def gk(s):
    r=int(3*s+1); x=np.arange(-r,r+1); g=np.exp(-x*x/(2*s*s)); return g/g.sum()
def blur(a,s):
    g=gk(s); a=np.apply_along_axis(lambda m: np.convolve(m,g,'same'),0,a); return np.apply_along_axis(lambda m: np.convolve(m,g,'same'),1,a)
def ridge(L,s):
    b=blur(L,s)
    gy,gx=np.gradient(b); gyy,gyx=np.gradient(gy); gxy,gxx=np.gradient(gx)
    # eigenvalues of hessian
    tr=gxx+gyy; det=gxx*gyy-gxy*gxy; disc=np.sqrt(np.maximum(tr*tr/4-det,0))
    l1=tr/2-disc  # most negative -> bright ridge
    return np.maximum(-l1,0)*s*s
if __name__=='__main__':
    src,out=sys.argv[1],sys.argv[2]
    cx,cy,R=816,378,210
    im=np.asarray(Image.open(src).convert('L'),float)[cy-R:cy+R,cx-R:cx+R]
    r=ridge(im,1.5)+0.6*ridge(im,3.0)
    r=r/np.percentile(r,99.5); r=np.clip(r,0,1)**0.7
    Image.fromarray((r*255).astype(np.uint8)).resize((840,840),Image.LANCZOS).save(out)
