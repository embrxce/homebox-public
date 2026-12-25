# Синтезированные звуки Хаш, Уэйлей, Микса и Вето: python3 snd_more.py <папка fx>
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from snd import *
O = sys.argv[1].rstrip('/') + '/'
q=np.random.default_rng(8)
def crackle(s,t0,t1,n,g,lo=2500,hi=9000):
    for _ in range(n): d=.05; z=noise(d,lo,hi); s.add(q.uniform(t0,t1),z/np.abs(z).max()*np.exp(-t_(d)/q.uniform(.004,.014)),g*q.random(),q.uniform(-.8,.8))
mk_=lambda t,d,f0,f1,g,pw=2,rev=0:s.add(t,(w:=sweepn(d,f0,f1,.5))*(np.linspace(1,0,len(w)) if rev else np.linspace(0,1,len(w)))**pw,g)
# Хаш: тихий набор и мягкая вспышка
s=S(2.3); s.add(0,(w:=sweepn(.35,500,4200,.5))*np.linspace(0,1,len(w))**2.5,.4); s.add(.34,gliss(170,42,.7)*np.exp(-t_(.7)/.2),1.2); z=noise(1.2,300,8000); s.add(.34,z/np.abs(z).max()*np.exp(-t_(1.2)/.18),.9)
for f,g in((1396.9,.3),(2093,.22),(2793.8,.14)): s.add(.35,bell(f,1.6),g)
t=t_(1.7); s.add(.36,np.sin(2*np.pi*3400*t+1.5*np.sin(2*np.pi*4*t))*np.minimum(1,t/.05)*np.exp(-t/.55),.12); s.save(O+'hush.mp3',.35,1.2)
# Уэйлей: рывок светом, кристалл
s=S(1.8); mk_(0,.24,1200,7000,.5); s.add(0,gliss(400,1700,.24)*np.linspace(0,1,int(.24*SR))**1.5,.12); s.add(.23,gliss(210,50,.5)*np.exp(-t_(.5)/.13),1.); mk_(.23,.5,7000,900,.7,1.6,1)
for k in range(26): s.add(.24+.45*q.random()**1.3,bell(q.choice([1318.5,1568,1975.5,2349,2637,3136]),.9),.07*q.random()+.02,q.uniform(-.9,.9))
crackle(s,.25,.62,50,.35); mk_(.95,.35,900,6000,.4); s.add(1.03,gliss(160,60,.4)*np.exp(-t_(.4)/.1),.5); crackle(s,1.03,1.5,60,.4); s.save(O+'waylay.mp3',.25,.9)
# Микс: бит и волна
s=S(2.1)
for k,f in enumerate((220,277.2,329.6)): s.add(.0+k*.06,tone(f*2,.3,.004,.09),.14)
mk_(0,.27,300,3000,.3)
for k in range(6):
    t0=.267+k*.25; s.add(t0,gliss(150,46,.24)*np.exp(-t_(.24)/.09),1.1); z=noise(.05,6000,12000); s.add(t0+.125,z/np.abs(z).max()*np.exp(-t_(.05)/.012),.16,.3)
t=t_(1.6); saw=lambda f:sum(np.sin(2*np.pi*f*h*t)/h for h in range(1,9)); gate=.25+.75*np.clip(((t%.25)/.25)*1.6,0,1)
s.add(.267,sum(saw(f) for f in(110,164.8,220,277.2))*gate*np.minimum(1,t/.05)*np.minimum(1,(1.6-t)/.5),.055); s.add(.267,sum(np.sin(2*np.pi*f*t+2*np.sin(2*np.pi*5*t)) for f in(880,1108.7))*gate*np.exp(-t/.9),.04)
mk_(1.23,.5,400,5000,.3,1,1); s.save(O+'miks.mp3',.22,.8)
# Вето: капля, рука мутирует, лопнула, поток
s=S(2.4); s.add(0,gliss(420,980,.10)*np.sin(np.pi*np.linspace(0,1,int(.10*SR))),.3)
for k in range(22): d=q.uniform(.03,.09); f=q.uniform(180,700); s.add(.2+.5*q.random(),gliss(f,f*q.uniform(1.5,2.6),d)*np.sin(np.pi*np.linspace(0,1,int(d*SR))),.16*q.random()+.04,q.uniform(-.5,.5))
s.add(.22,gliss(55,120,.48)*np.linspace(0,1,int(.48*SR))**1.4,.5); crackle(s,.3,.7,40,.18,900,4000); mk_(.35,.35,200,1800,.35); s.add(.70,gliss(170,36,.8)*np.exp(-t_(.8)/.22),1.5); z=noise(1.4,150,2600); t=t_(1.4); s.add(.70,z/np.abs(z).max()*(np.exp(-t/.16)+.35*np.sin(np.pi*t/1.4)*(.7+.3*np.sin(2*np.pi*2.3*t))),1.)
for k in range(34): d=q.uniform(.03,.08); f=q.uniform(250,1100); s.add(.75+1.2*q.random(),gliss(f,f*1.8,d)*np.sin(np.pi*np.linspace(0,1,int(d*SR))),.10*q.random()+.02,q.uniform(-.8,.8))
s.save(O+'veto.mp3',.2,.8)
