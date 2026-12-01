#!/bin/bash
# Best path when allowed: DeepFilterNet3 (neural denoiser) -> linear studio EQ -> light de-ess -> one soft compressor -> -16 LUFS
# usage: DEEP_FILTER=/path/deep-filter voice_dfn.sh raw_mono48k.wav out.wav [atten_lim_db=30]
# input: FULL source, mono 48 kHz WAV (ffmpeg -ac 1 -ar 48000). -D keeps sync (0 ms). -a 30 = natural floor, 100 = dead silent.
# check with voice_metrics.py; "holes" there are just the quiet floor here, judge by spectrogram + A/B
set -e
DF=${DEEP_FILTER:-deep-filter}   # official DeepFilterNet CLI (model embedded): github.com/Rikorose/DeepFilterNet/releases, deep-filter-<ver>-x86_64-unknown-linux-musl
IN=$1; OUT=$2; A=${3:-30}; T=$(mktemp -d)
"$DF" -D -a "$A" -o "$T" "$IN" >/dev/null 2>&1
ffmpeg -v error -y -i "$T/$(basename "$IN")" -af "highpass=f=75:p=2,\
equalizer=f=100:t=o:w=0.6:g=1.5,equalizer=f=165:t=o:w=0.7:g=-4,equalizer=f=250:t=o:w=0.7:g=-3,\
equalizer=f=400:t=o:w=1.0:g=-3.5,equalizer=f=1600:t=o:w=0.9:g=-1.5,equalizer=f=3200:t=o:w=1.2:g=1.5,\
equalizer=f=5000:t=o:w=1.0:g=1.5,highshelf=f=8500:g=2,deesser=i=0.3:m=0.5:f=0.5,\
acompressor=threshold=-24dB:ratio=2.5:attack=12:release=160:knee=6:makeup=3,\
alimiter=limit=0.92:level=disabled,loudnorm=I=-16:LRA=7:TP=-1.5" -ar 48000 -ac 1 "$OUT"
rm -rf "$T"; echo "-> $OUT"
