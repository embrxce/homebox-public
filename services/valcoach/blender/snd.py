import numpy as np,subprocess,sys
from scipy.signal import butter,sosfilt,fftconvolve
SR=48000; rng=np.random.default_rng(4)
class S:
    def __init__(s,T): s.x=np.zeros((int(T*SR),2)); s.T=T
    def add(s,t,y,g=1.,pan=0.):
        i=int(t*SR); y=y[:max(0,len(s.x)-i)]; s.x[i:i+len(y),0]+=y*g*min(1,1-pan); s.x[i:i+len(y),1]+=y*g*min(1,1+pan)
    def save(s,name,rev=.25,dec=.7,peak=.89):
        n=int(dec*2*SR); ir=rng.normal(0,1,(n,2))*np.exp(-np.arange(n)/SR/dec*4)[:,None]; ir=sosfilt(butter(2,[250,6500],'band',fs=SR,output='sos'),ir,axis=0); ir/=np.sqrt((ir**2).sum(0)); w=np.stack([fftconvolve(s.x[:,k],ir[:,k])[:len(s.x)] for k in(0,1)],1); y=s.x+rev*w; f=int(.12*SR); y[-f:]*=np.linspace(1,0,f)[:,None]; y=np.tanh(y/np.abs(y).max()*1.5)/np.tanh(1.5)*peak
        subprocess.run(['ffmpeg','-y','-loglevel','error','-f','f32le','-ar',str(SR),'-ac','2','-i','-','-b:a','192k',name],input=y.astype('<f4').tobytes(),check=True)
t_=lambda d:np.arange(int(d*SR))/SR
def noise(d,lo,hi): return sosfilt(butter(2,[lo,hi],'band',fs=SR,output='sos'),rng.normal(0,1,int(d*SR)))
def sweepn(d,f0,f1,q=.5):   # шум с ползущей полосой
    n=int(d*SR); out=np.zeros(n); st=1200; x=rng.normal(0,1,n+st*2); w=np.hanning(st*2)
    for i in range(0,n-st*2,st): k=i/n; f=f0*(f1/f0)**k; out[i:i+st*2]+=sosfilt(butter(2,[f*(1-q*.6),min(f*(1+q),SR*.45)],'band',fs=SR,output='sos'),x[i:i+st*2])*w
    return out/(np.abs(out).max()+1e-9)
def tone(f,d,a=.004,dec=.3,fm=0,r=1.4): t=t_(d); return np.sin(2*np.pi*f*t+fm*np.exp(-t/dec*2)*np.sin(2*np.pi*f*r*t))*np.minimum(1,t/a)*np.exp(-t/dec)
def gliss(f0,f1,d): t=t_(d); f=f0*(f1/f0)**(t/d); return np.sin(2*np.pi*np.cumsum(f)/SR)
def bell(f,d=1.2): return sum(g*tone(f*k,d,.002,d*e) for k,g,e in((1,1,.32),(2.76,.45,.2),(5.4,.22,.11),(8.9,.10,.06)))
if __name__=='__main__':
    O=sys.argv[1]
    # Клов: касание, тёплый подъём, шелест крыльев, полный аккорд, разлёт
    s=S(4.1); s.add(0,(w:=sweepn(.5,300,1500,.5))*np.linspace(0,1,len(w))**2,.12)
    s.add(.55,gliss(140,52,.5)*np.exp(-t_(.5)/.14),.9)
    for f,g in((1174.7,.5),(1760,.32),(2349.3,.22)): s.add(.55,bell(f,1.6),g)
    for k,f in enumerate((293.7,440,587.3,740,880,1108.7,1174.7,1480,1760,2217.5,2349.3,2960)): s.add(.72+k*.105,bell(f,1.1),.20+.012*k,(-.5,.5)[k%2]*k/12)
    t=t_(2.9); e=np.interp(t,[0,1.45,1.75,2.9],[0,1,.85,0])**1.3
    s.add(.65,sum(np.sin(2*np.pi*f*d*t+k)*(.7+.3*np.sin(2*np.pi*(.7+.2*k)*t)) for k,f in enumerate((146.8,220,293.7,370,440,587.3)) for d in(1,1.004))*e,.11)
    for i in range(420):   # каждый взмах это короткий мягкий шорох
        at=.62+3.1*rng.beta(2.6,2.2); q=noise(.05,900,rng.uniform(3000,8000))*np.hanning(int(.05*SR)); s.add(at,q/np.abs(q).max(),.10*(1-.6*abs(at-2.1)/2)*rng.random(),rng.uniform(-.9,.9))
    s.add(.7,(w:=sweepn(1.45,300,4200,.6))*np.linspace(0,1,len(w))**2.2,.42); s.add(2.10,gliss(110,48,.9)*np.exp(-t_(.9)/.3),.8)
    for f,g in((587.3,.3),(880,.26),(1174.7,.26),(1480,.2),(2349.3,.14)): s.add(2.10,bell(f,1.8),g,rng.uniform(-.4,.4))
    s.add(2.3,(w:=sweepn(1.3,4200,700,.6))*np.linspace(1,0,len(w))**1.4,.34)
    for i in range(60): s.add(2.3+1.4*rng.random(),tone(rng.choice([2349.3,2960,3520,4698.6]),.15,.001,.04),.07*rng.random(),rng.uniform(-.9,.9))
    s.save(O+'/clove.mp3',.4,1.3)
    # Рейна: сгусток вылетает, лопается, глубокий гул, глаз открывается
    s=S(1.9); s.add(0,(w:=sweepn(.6,240,1500,.5))*np.linspace(0,1,len(w))**1.5,.35); s.add(0,gliss(180,420,.62)*np.linspace(0,1,int(.62*SR))**2,.16)
    s.add(.66,gliss(130,36,.9)*np.exp(-t_(.9)/.30),1.4); n=noise(.5,150,3200); s.add(.66,n/np.abs(n).max()*np.exp(-t_(.5)/.09),.8)
    t=t_(1.1); s.add(.70,sum(np.sin(2*np.pi*f*t+2*np.sin(2*np.pi*3.1*t+k)) for k,f in enumerate((55,82.4,110,155.6)))*np.minimum(1,t/.1)*np.exp(-t/.6),.22)
    for at,f in((1.02,233),(1.12,220)): s.add(at,tone(f,.7,.01,.16,2.2,1.41),.32)
    s.save(O+'/reyna.mp3',.45,1.2)
    # Джетт: хлопок и порыв ветра, дым рвётся
    s=S(1.7); s.add(0,(w:=sweepn(.35,500,2600,.6))*np.linspace(0,1,len(w))**1.2,.7); s.add(.12,gliss(120,55,.4)*np.exp(-t_(.4)/.1),.7); n=noise(1.4,200,2400); e=np.interp(t_(1.4),[0,.08,.5,1.4],[0,1,.45,0]); s.add(.18,n/np.abs(n).max()*e*(.8+.2*np.sin(2*np.pi*5*t_(1.4))),1.1); s.add(.55,(w:=sweepn(.9,2600,600,.6))*np.sin(np.pi*np.linspace(0,1,len(w))),.6); s.save(O+'/jett.mp3',.3,.9)
    # Вайпер: хлопок клапана, шипение газа растёт, бульканье, стена оседает
    s=S(2.); n=noise(.2,300,5000); s.add(0,n/np.abs(n).max()*np.exp(-t_(.2)/.03),.7); s.add(0,gliss(150,48,.5)*np.exp(-t_(.5)/.14),1.); n=noise(1.9,1800,9500); e=np.interp(t_(1.9),[0,.06,.35,1.1,1.9],[0,.8,1,.5,0])*(.85+.15*np.sin(2*np.pi*11*t_(1.9))); s.add(.02,n/np.abs(n).max()*e,.75)
    s.add(.02,(w:=sweepn(.6,160,900,.6))*np.linspace(.3,1,len(w)),.7); t=t_(1.8); s.add(.1,sum(np.sin(2*np.pi*f*t+1.6*np.sin(2*np.pi*2.3*t+k)) for k,f in enumerate((61,92,123)))*np.minimum(1,t/.25)*np.exp(-t/.8),.20)
    for i in range(34): f=rng.uniform(180,520); s.add(.15+1.4*rng.random(),gliss(f,f*1.9,.07)*np.hanning(int(.07*SR)),.22*rng.random(),rng.uniform(-.8,.8))
    s.add(1.15,(w:=sweepn(.8,1500,260,.6))*np.linspace(1,0,len(w)),.5); s.save(O+'/viper.mp3',.3,.9)
    # запасная вспышка
    s=S(2.); w=sweepn(.26,600,5000,.6); s.add(0,w*np.linspace(0,1,len(w))**2,.45); s.add(.25,gliss(170,40,.6)*np.exp(-t_(.6)/.18),1.3); n=noise(.9,200,9000); s.add(.25,n/np.abs(n).max()*np.exp(-t_(.9)/.16),1.1); t=t_(1.5); s.add(.3,np.sin(2*np.pi*4200*t)*np.minimum(1,t/.1)*np.exp(-t/.45),.14); s.save(O+'/flash.mp3',.25,.7)
    # Сова: свист стрелы, удар, лепестки, пинг, волна ревила
    s=S(3.3); w=sweepn(.32,900,4200,.35); s.add(0,w*np.linspace(0,1,len(w))**3,.8,.35); s.add(.05,gliss(520,1350,.25)*np.linspace(0,1,int(.25*SR))**3,.12,.3)
    n=noise(.25,300,9000); s.add(.30,n/np.abs(n).max()*np.exp(-t_(.25)/.022),1.2); s.add(.30,gliss(210,58,.35)*np.exp(-t_(.35)/.09),1.3); s.add(.30,tone(1870,.5,.001,.07,2.5,2.31),.35); t=t_(.45); s.add(.305,np.sin(2*np.pi*88*t+3*np.sin(2*np.pi*27*t))*np.exp(-t/.13),.6)
    for i in range(14): s.add(.31+.16*rng.random(),tone(rng.uniform(4000,9500),.09,.0005,.018),.13*rng.random(),rng.uniform(-.7,.7))
    for k,x in enumerate((.42,.47,.52,.57)): s.add(x,tone(900+k*170,.06,.0005,.010,3,2.7),.4,(-.3,.3)[k%2]); q=noise(.03,2000,9000); s.add(x,q/np.abs(q).max()*np.exp(-t_(.03)/.005),.3)
    def ping(at,g,f=1180):
        for d,gg in((0,1),(.19,.35),(.38,.15)): s.add(at+d,tone(f,.9,.003,.20,.6,2.),g*gg,(-.0,.4,-.4)[int(d/.19)]); s.add(at+d,tone(f*1.5,.6,.003,.12),g*gg*.35)
    ping(.62,.5); ping(1.0,.8,885); w=sweepn(1.75,260,5200,.45); e=np.linspace(0,1,len(w)); s.add(.98,w*np.sin(np.pi*e**1.4)**1.1,.62); s.add(1.0,gliss(92,46,1.3)*np.exp(-t_(1.3)/.5),.85); t=t_(1.7); s.add(1.0,sum(np.sin(2*np.pi*f*t+k)*(.5+.5*np.sin(2*np.pi*(7+k)*t)) for k,f in enumerate((885,1327,1770)))*np.sin(np.pi*np.clip(t/1.7,0,1))**1.5,.07)
    for i in range(70): s.add(1.15+1.6*rng.random(),tone(rng.choice([1770,2655,3540,5310]),.12,.001,.03),.10*rng.random(),rng.uniform(-.9,.9))
    s.save(O+'/sova.mp3',.38,1.1)
