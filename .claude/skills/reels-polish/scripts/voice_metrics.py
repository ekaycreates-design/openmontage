"""Voice artefact metrics (you cannot listen - measure). On a full-length voice file with known speech/pause spans:
 speech-vs-floor: median speech level minus the steady floor in pauses (25th pct of 50 ms frames), dB - "studio" >= 28
 pause-kurtosis: kurtosis of STFT magnitudes in pauses - natural noise ~3-12; bubbly/whistly musical noise >> 20
 speech holes: share of time-frequency cells inside speech > 40 dB below that band's 90th pct - "robot/metallic" > 3 %
 LTAS deviation from a studio speech curve per 1/3-octave band (dB, relative to 1 kHz): boxy = +5..8 at 160-630 Hz
usage: voice_metrics.py a.wav [b.wav ...] --speech 0.3-4.4 5.6-7.1 ... --pauses 4.6-5.5 7.3-8.6 ..."""
import sys, wave, numpy as np, scipy.signal as sg, scipy.stats as st
args=sys.argv[1:]; files=[x for x in args[:args.index('--speech')] ]
span=lambda lst: [tuple(map(float,x.split('-'))) for x in lst]
segs=span(args[args.index('--speech')+1:args.index('--pauses')]); pz=span(args[args.index('--pauses')+1:])
bands=[100,160,250,400,630,1000,1600,2500,4000,6300,8000,10000,12500]; target=[-2,3,6,7,5,0,-3,-6,-9,-12,-13,-15,-18]
for p in files:
    w=wave.open(p); sr=w.getframerate(); y=np.frombuffer(w.readframes(w.getnframes()),np.int16).astype(np.float32).reshape(-1,w.getnchannels()).mean(1)/32768
    f,t,Z=sg.stft(y,sr,nperseg=1024,noverlap=768); M=np.abs(Z)
    band=(f>300)&(f<6000)
    pc=np.zeros(len(t),bool); sc=np.zeros(len(t),bool)
    for a,b in pz: pc|=(t>=a)&(t<=b)
    for a,b in segs: sc|=(t>=a)&(t<=b)
    kurt=np.median(st.kurtosis(M[band][:,pc],axis=1,fisher=False))
    Ms=M[band][:,sc]; ref=np.percentile(Ms,90,axis=1,keepdims=True)
    holes=(Ms<ref*10**(-40/20)).mean()
    x=np.concatenate([y[int(a*sr):int(b*sr)] for a,b in segs]); ff,P=sg.welch(x,sr,nperseg=8192)
    bb=lambda c: 10*np.log10(P[(ff>=c/2**(1/6))&(ff<c*2**(1/6))].mean()+1e-20); r=bb(1000)
    dev=[round(float(bb(c)-r-t_),1) for c,t_ in zip(bands,target)]
    rms=lambda s: 20*np.log10(np.sqrt(np.mean(np.concatenate([y[int(a*sr):int(b*sr)] for a,b in s])**2))+1e-9)
    fr=lambda s_: np.concatenate([y[int(a*sr):int(b*sr)] for a,b in s_]); lv=lambda x: 20*np.log10(np.sqrt((x[:len(x)//2400*2400].reshape(-1,2400)**2).mean(1))+1e-9)
    floor=np.median(lv(fr(segs)))-np.percentile(lv(fr(pz)),25)
    print(f"{p.split('/')[-1]:<22} speech-vs-floor {floor:4.1f} dB | pause-kurtosis {kurt:5.1f} | speech holes {holes*100:4.1f}% | SNR {rms(segs)-rms(pz):4.1f} | rms|dev| {np.sqrt(np.mean(np.square(dev))):.1f} | dev {dev}")
