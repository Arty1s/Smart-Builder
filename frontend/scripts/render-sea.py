"""Renders the frames of public/media/sea-loop-mono.mp4 (night sea behind the app).

FFT ocean waves whose frequencies are rounded to whole cycles per loop, so the
last frame runs into the first. Needs numpy and Pillow; not part of the build.

  python3 scripts/render-sea.py OUT_DIR 1600 900 360 1
  ffmpeg -framerate 24 -i OUT_DIR/%04d.jpg -vf hue=s=0,eq=contrast=1.05 -c:v libx264 -crf 32 -pix_fmt yuv420p \\
    -x264-params aq-mode=3:keyint=360 -movflags +faststart sea-loop-mono.mp4
"""
import numpy as np, sys, os
from numpy.fft import ifft2, fftfreq
from PIL import Image
T=12.0; N=512; L=44.0; g=9.81
rng=np.random.default_rng(11)
k1=2*np.pi*fftfreq(N,L/N); KX,KY=np.meshgrid(k1,k1); K=np.hypot(KX,KY); K[0,0]=1e-6
V=3.9; Lw=V*V/g; wind=np.array([.28,-.96])
P=np.exp(-1/(K*Lw)**2)/K**4*(0.12+0.88*((KX*wind[0]+KY*wind[1])/K)**2)*np.exp(-(K*0.04)**2)
P[0,0]=0
xi=(rng.normal(size=(N,N))+1j*rng.normal(size=(N,N)))/2**.5
h0=xi*np.sqrt(P/2)
h0m=np.conj(np.roll(h0[::-1,::-1],1,(0,1)))
w0=2*np.pi/T; W=np.round(np.sqrt(g*K)/w0)*w0
rms=np.sqrt((np.abs(ifft2(h0+h0m)*N*N)**2).mean()); A=0.11/rms
f32=np.float32
def field(t):
    e=np.exp(1j*W*t); H=(h0*e+h0m*np.conj(e))*A*N*N
    out=[]
    for s in (0,0.16,0.42):
        F=H*np.exp(-(K*s)**2/2)
        out.append(((ifft2(1j*KX*F-KY*F))))   # real = dh/dx, imag = dh/dy
    return ifft2(H).real.astype(f32),[ (o.real.astype(f32),o.imag.astype(f32)) for o in out]
def samp(F,x,y):
    u=x*(N/L); v=y*(N/L); i=np.floor(u); j=np.floor(v); fu=(u-i).astype(f32); fv=(v-j).astype(f32)
    i=i.astype(np.int32)&(N-1); j=j.astype(np.int32)&(N-1); i1=(i+1)&(N-1); j1=(j+1)&(N-1)
    a=j*N; b=j1*N; r=[]
    w00=(1-fu)*(1-fv); w10=fu*(1-fv); w01=(1-fu)*fv; w11=fu*fv
    for f in F:
        f=f.ravel(); r.append(f[a+i]*w00+f[a+i1]*w10+f[b+i]*w01+f[b+i1]*w11)
    return r
def cam(Wd,Hd):
    px=((np.arange(Wd)+.5)/Wd*2-1)*(Wd/Hd); py=1-(np.arange(Hd)+.5)/Hd*2
    X,Y=np.meshgrid(px,py); f=1/np.tan(np.radians(30)/2); p=np.radians(-23)
    dx=X; dy=f*np.cos(p)-Y*np.sin(p); dz=f*np.sin(p)+Y*np.cos(p)
    n=np.sqrt(dx*dx+dy*dy+dz*dz); return [(a/n).astype(f32) for a in (dx,dy,dz)]
def env(rx,ry,rz):
    z=np.clip(rz,0,1); az=np.arctan2(rx,ry)
    base=np.exp(-z*4.6)[...,None]*np.array([.034,.072,.165],f32)+np.array([.004,.007,.016],f32)
    def lamp(a,e,sa,se,c,p): return (p*np.exp(-((az-a)/sa)**2-((z-e)/se)**2))[...,None]*np.array(c,f32)
    c=base+lamp(.02,.34,.42,.20,(.07,.22,.80),.34)      # broad blue moon haze
    c=c+lamp(.05,.30,.16,.075,(.26,.52,1.0),1.5)+lamp(.04,.60,.10,.05,(.20,.42,1.0),1.5)       # the bright strip that makes glints
    c=c+lamp(-.62,.40,.12,.06,(.40,.30,1.0),1.0)+lamp(.66,.38,.12,.06,(.12,.50,1.0),.9)
    return c
def frame(t,C):
    dx,dy,dz=C; ch=5.2; h,S=field(t)
    s=-ch/dz; 
    for _ in range(4):
        x=dx*s; y=dy*s; hh,=samp([h],x,y); s=s*.45+.55*(hh*np.clip(1.5-s/22,0,1)-ch)/dz
    x=dx*s; y=dy*s; dist=s
    q=np.clip((dist-9)/12,0,1.999); a=[samp(S[i],x,y) for i in range(3)]
    w0_=np.clip(1-q,0,1); w2=np.clip(q-1,0,1); w1=1-w0_-w2
    sx=a[0][0]*w0_+a[1][0]*w1+a[2][0]*w2; sy=a[0][1]*w0_+a[1][1]*w1+a[2][1]*w2
    n=1/np.sqrt(1+sx*sx+sy*sy); nx=-sx*n; ny=-sy*n
    dn=dx*nx+dy*ny+dz*n; cosi=np.clip(-dn,0.02,1)
    rx=dx-2*dn*nx; ry=dy-2*dn*ny; rz=np.abs(dz-2*dn*n)
    F=(.03+.97*(1-cosi)**5)[...,None]
    c=env(rx,ry,rz)*F*2.1+np.array([.0035,.0075,.017],f32)*(1+1.4*np.clip(n-.9,0,1)[...,None])
    c=np.maximum(c,0)*2.0; c=c/(1+c*.8); c=c*c*(3-2*c)*.6+c*.22
    return np.clip(c,0,1)**(1/2.2)
if __name__=="__main__":
    out,Wd,Hd,n,step=sys.argv[1],*map(int,sys.argv[2:6]); st=int(sys.argv[6]) if len(sys.argv)>6 else 0
    C=cam(Wd,Hd); d=np.random.default_rng(1).random((Hd,Wd,1),dtype=f32)-.5
    for i in range(st,n,step):
        Image.fromarray((np.clip(frame(i/n*T,C)*255+d+.5,0,255)).astype(np.uint8)).save(f"{out}/{i:04d}.jpg",quality=96,subsampling=0)
