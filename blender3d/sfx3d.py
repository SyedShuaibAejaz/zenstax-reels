"""Synthesised sound for a 3D smart-home Reel, timed from plan.json (no samples to license). python sfx3d.py <dir>"""
import json, os, sys
import numpy as np, wave
D = sys.argv[1]; PLAN = json.load(open(os.path.join(D, "plan.json"))); B = {b["kind"]: b for b in PLAN["beats"]}
SR, DUR = 48000, PLAN["length"]
T = lambda k, off=0.0: B[k]["t0"] + off
CUR = (T("curtains", 0.2), T("curtains", 3.5)); CLI = T("climate"); LIG = T("lights") if "lights" in B else None; TAP = T("tap") + B["tap"].get("press", 1.3)
OFF = T("offer"); END = T("end")
n = int(SR * DUR); L = np.zeros(n); R = np.zeros(n); rng = np.random.default_rng(5)
db = lambda d: 10 ** (d / 20)
def put(sig, at, gain=1.0, pan=0.0):
    i = int(at * SR); j = min(n, i + len(sig))
    if i >= n or j <= 0: return
    s = sig[: j - i] * gain; L[i:j] += s * (1 - max(pan, 0)); R[i:j] += s * (1 + min(pan, 0))
def env(k, a, d): return np.minimum(1, k / max(a, 1e-4)) * np.exp(-np.maximum(0, k - a) / d)
def lp(x, c):
    y = np.zeros_like(x); v = 0.0; c = np.broadcast_to(c, x.shape)
    for i in range(len(x)): v += c[i] * (x[i] - v); y[i] = v
    return y
t = np.arange(n) / SR
# room tone: the city's low hum through glass, quieter once the curtains close; faint AC air once the climate beat starts
city = lp(rng.standard_normal(n), 0.004) * 6
city *= np.interp(t, [0, CUR[0], CUR[1], DUR], [1.0, 1.0, 0.55, 0.45])
L += city * db(-30); R += np.roll(city, 1500) * db(-30)
air = lp(rng.standard_normal(n), 0.03) * np.clip((t - CLI - 0.2) / 1.2, 0, 1) * np.interp(t, [0, OFF, END, DUR], [1, 1, 0.5, 0.3])
L += air * db(-36); R += np.roll(air, 400) * db(-36)
# footsteps-free walk in: a soft door latch at the start
k = np.arange(int(0.3 * SR)) / SR
put(lp(rng.standard_normal(len(k)), 0.2) * env(k, 0.002, 0.03) + np.sin(2 * np.pi * 180 * k) * env(k, 0.002, 0.06) * 0.5, 0.05, db(-20), 0.4)
# phone: wake tick, then the tap (soft glassy click + a gentle confirm tone, no bell)
def tick(f, d=0.05): k = np.arange(int(0.2 * SR)) / SR; return np.sin(2 * np.pi * f * k) * env(k, 0.001, d)
put(tick(2400, 0.02), T('tap') - 0.9, db(-24))
put(tick(1800, 0.03) + lp(rng.standard_normal(int(0.2 * SR)), 0.4) * env(np.arange(int(0.2 * SR)) / SR, 0.0005, 0.006) * 0.5, TAP, db(-14))
k = np.arange(int(0.9 * SR)) / SR
put((np.sin(2 * np.pi * 660 * k) + 0.6 * np.sin(2 * np.pi * 990 * k)) * env(k, 0.01, 0.25), TAP + 0.08, db(-26))
# lights: each light fades up with a warm low swell (no clicks: dimmers, not switches)
def swell(f, d):
    k = np.arange(int(d * SR)) / SR; e = np.sin(np.pi * np.clip(k / d, 0, 1)) ** 2
    return (np.sin(2 * np.pi * f * k) + 0.4 * np.sin(2 * np.pi * f * 1.5 * k) + 0.25 * np.sin(2 * np.pi * f * 2 * k)) * e
if LIG is not None: put(swell(110, 3.0), LIG + 0.1, db(-22)); put(swell(165, 2.6), LIG + 1.3, db(-25), -0.3); put(swell(220, 2.4), LIG + 2.3, db(-27), 0.3)
LIG = LIG if LIG is not None else T("curtains")  # by day the music opens up at the curtains instead
# camera lift and the long pull back: the only whooshes (real camera moves)
def whoosh(d, bright=0.12):
    k = np.arange(int(d * SR)) / SR; sh = np.sin(np.pi * k / d) ** 2
    return lp(rng.standard_normal(len(k)), 0.008 + bright * sh) * sh
put(whoosh(1.5), LIG - 0.7, db(-27), 0.2); put(whoosh(3.5, 0.08), OFF + 0.2, db(-29), -0.2)
# curtain motor: a soft rising whirr and the fabric's swish
k = np.arange(int(3.6 * SR)) / SR; e = np.clip(k / 0.4, 0, 1) * np.clip((3.6 - k) / 0.5, 0, 1)
motor = (np.sin(2 * np.pi * (95 + 6 * k) * k) * 0.6 + np.sin(2 * np.pi * (190 + 12 * k) * k) * 0.3) * e
put(motor, CUR[0] - 0.05, db(-27))
put(lp(rng.standard_normal(len(k)), 0.05) * e, CUR[0] - 0.05, db(-31), 0.2)
# AC: one soft beep as it confirms, then its flap
put(tick(1500, 0.08), CLI, db(-22), 0.5); put(tick(1500, 0.08), CLI + 0.15, db(-25), 0.5)
# offer: two soft pops as the lines resolve
def pop(f):
    k = np.arange(int(0.12 * SR)) / SR; return np.sin(2 * np.pi * (f * k - f * 1.4 * k ** 2)) * env(k, 0.002, 0.025)
put(pop(900), OFF + 0.35, db(-21)); put(pop(1050), OFF + 0.65, db(-23))
# riser into the end card, landing on the logo
k = np.arange(int(2.0 * SR)) / SR
put(lp(rng.standard_normal(len(k)), 0.02 + 0.3 * (k / 2.0) ** 2) * (k / 2.0) ** 2, END - 2.0, db(-23))
k = np.arange(int(2.2 * SR)) / SR
put(np.sin(2 * np.pi * 48 * k) * env(k, 0.004, 0.45), END + 0.05, db(-9)); put(lp(rng.standard_normal(len(k)), 0.05) * env(k, 0.01, 0.6), END + 0.05, db(-26))
for i in range(4): put(pop(1200 + 60 * i), END + 0.6 + 0.07 * i, db(-30))
# music bed: a real track from the CRM's licensed library when it's there (5 Dec 2026: the synth pad sounded thin),
# starting quiet and opening up at the lights; else the old warm pad in D.
MUS = os.path.join(os.environ.get("CRM_DIR", "crm"), "scripts/reels/music")
PREF = ["minimal-emotion", "deep-techno-ambience", "hazy-after-hours", "better-times-are-coming", "digital-clouds", "close-up", "infinity"]
tracks = [f"{p}.mp3" for p in PREF if os.path.exists(os.path.join(MUS, f"{p}.mp3"))]
OPEN = LIG if LIG is not None else CUR[0]
if tracks:
    import subprocess
    pick = tracks[sum(map(ord, PLAN.get("day", ""))) % len(tracks)]
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", os.path.join(MUS, pick), "-t", f"{DUR:.2f}", "-af",
                          "loudnorm=I=-16:TP=-2", "-ar", str(SR), "-ac", "2", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    m = np.frombuffer(raw, "<i2").astype(np.float64).reshape(-1, 2) / 32768
    m = np.pad(m, ((0, max(0, n - len(m))), (0, 0)))[:n]
    lvl = np.interp(t, [0, 0.4, OPEN - 1.5, OPEN + 0.6, END, DUR - 1.2, DUR], [0, 0.5, 0.55, 1.0, 1.0, 0.8, 0])
    L += m[:, 0] * lvl * db(-17); R += m[:, 1] * lvl * db(-17)
    print("music", pick)
else:
    pad = sum(np.sin(2 * np.pi * f * t + ph) * g for f, ph, g in ((146.8, 0, 1), (185, 1, .6), (220, 2, .55), (329.6, .5, .3)))
    pad *= np.interp(t, [0, OPEN - 2, OPEN, OPEN + 3.4, OFF, END, DUR], [0.35, 0.4, 0.5, 1.0, 1.0, 0.7, 0.35]) * (0.75 + 0.25 * np.sin(2 * np.pi * t / 6.1))
    padl = lp(pad, np.interp(t, [0, OPEN, OPEN + 3.4, DUR], [0.01, 0.01, 0.06, 0.06]))
    L += padl * db(-31); R += np.roll(padl, 300) * db(-31)
pk = max(np.abs(L).max(), np.abs(R).max()); g = db(-2) / pk if pk > db(-2) else 1
with wave.open(os.path.join(D, "sfx.wav"), "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes((np.stack([L, R], 1) * g * 32767).astype("<i2").tobytes())
print("ok", round(pk, 3))
