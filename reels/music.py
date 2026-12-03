"""
Generates a calm, modern background bed (pad chords + soft pulse + light hats), so Reels never
carry licensed music.  python3 music.py <out.wav> <seconds> [seed]
"""
import sys
import numpy as np
import soundfile as sf

SR = 44100
out, secs = sys.argv[1], float(sys.argv[2])
rng = np.random.default_rng(int(sys.argv[3]) if len(sys.argv) > 3 else 7)
BPM = 104
beat = 60 / BPM
n = int(secs * SR)
t = np.arange(n) / SR
mix = np.zeros(n)

# Chord progressions (semitones from A3 = 220 Hz), one chord per bar of 4 beats.
progs = [[[0, 3, 7, 10], [-4, 0, 3, 7], [-2, 2, 5, 9], [-7, -3, 0, 5]],   # Am7 F Gsus Em-ish
         [[0, 4, 7, 11], [-3, 0, 4, 7], [-5, -1, 2, 7], [-7, -3, 0, 4]]]
prog = progs[rng.integers(len(progs))]
bar = 4 * beat
f = lambda s: 220 * 2 ** (s / 12)

def env(length, a, r):
    e = np.ones(length)
    ai, ri = min(int(a * SR), length // 2), min(int(r * SR), length // 2)
    e[:ai] = np.linspace(0, 1, ai) if ai else 1
    if ri: e[-ri:] *= np.linspace(1, 0, ri)
    return e

# Pad: detuned saws softened by averaging, each chord crossfaded.
i = 0
while i * bar < secs:
    s, e_ = int(i * bar * SR), min(n, int((i + 1) * bar * SR) + int(0.4 * SR))
    tt = t[s:e_] - t[s]
    chord = prog[i % len(prog)]
    sig = np.zeros(e_ - s)
    for semi in chord:
        for det in (-0.12, 0.12):
            fr = f(semi) * 2 ** (det / 12)
            sig += np.sin(2 * np.pi * fr * tt) + 0.3 * np.sin(2 * np.pi * 2 * fr * tt) + 0.12 * np.sin(2 * np.pi * 3 * fr * tt)
    sig *= env(len(sig), 0.5, 0.6) * 0.035
    mix[s:e_] += sig
    # Bass: root an octave down, on beats 1 and 3.
    for b in (0, 2):
        bs = s + int(b * beat * SR)
        bl = min(int(beat * 1.6 * SR), n - bs)
        if bl <= 0: continue
        bt = np.arange(bl) / SR
        mix[bs:bs + bl] += np.sin(2 * np.pi * f(chord[0]) / 2 * bt) * np.exp(-bt * 2.5) * 0.18
    i += 1

# Soft kick on every beat, hats on off-beats.
k = 0
while k * beat < secs:
    ks = int(k * beat * SR)
    kl = min(int(0.25 * SR), n - ks)
    kt = np.arange(kl) / SR
    mix[ks:ks + kl] += np.sin(2 * np.pi * (50 + 90 * np.exp(-kt * 30)) * kt) * np.exp(-kt * 14) * 0.32
    hs = ks + int(beat / 2 * SR)
    hl = min(int(0.05 * SR), n - hs)
    if hl > 0:
        noise = rng.standard_normal(hl)
        noise = np.diff(noise, prepend=0)  # brighter
        mix[hs:hs + hl] += noise * np.exp(-np.arange(hl) / SR * 90) * 0.03
    k += 1

# Simple stereo-ish reverb tail via a few delays, then fade in/out.
for d, g in ((0.031, 0.25), (0.067, 0.18), (0.113, 0.12)):
    di = int(d * SR)
    mix[di:] += mix[:-di] * g
mix *= env(n, 1.0, 1.5)
mix /= np.max(np.abs(mix)) + 1e-9
sf.write(out, (mix * 0.8).astype(np.float32), SR)
