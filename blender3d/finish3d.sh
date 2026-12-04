#!/bin/bash
# Final mix of a daily 3D Reel in <dir>: film polish on the 3D (bloom, faint fringing, vignette, grain), hold the last
# frame under the 2D end card, overlay text, voice lines at their beat times, synthesised sound ducked under the voice.
set -e; D="$1"; OUT="$2"; cd "$D"
LEN=$(python3 -c "import json;print(json.load(open('plan.json'))['length'])")
ffmpeg -loglevel error -y -i silent.mp4 -filter_complex "\
[0:v]format=gbrp,split[base][glow];[glow]lutrgb=r='if(gt(val,205),val,0)':g='if(gt(val,205),val,0)':b='if(gt(val,205),val,0)',gblur=sigma=28[g];\
[base][g]blend=all_mode=screen:all_opacity=0.32,rgbashift=rh=1:bh=-1,vignette=angle=PI/5.5,noise=alls=5:allf=t,format=yuv420p,\
tpad=stop_mode=clone:stop_duration=6" -t $LEN -r 24 -c:v libx264 -preset fast -crf 12 held.mp4
python3 - <<'PY'
import json, subprocess
p = json.load(open("plan.json")); ins, fl = [], []
for i, b in enumerate(p["beats"]):
    ins += ["-i", f"vt/{i:02d}.wav"]; ms = int(b["vo_at"] * 1000); fl.append(f"[{i}]adelay={ms}|{ms}[a{i}]")
n = len(p["beats"]); mix = "".join(f"[a{i}]" for i in range(n))
fl.append(f"{mix}amix=inputs={n}:normalize=0,apad=whole_dur={p['length']},atrim=0:{p['length']},loudnorm=I=-16:TP=-2:LRA=7,aresample=48000[v]")
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *ins, "-filter_complex", ";".join(fl), "-map", "[v]", "-ac", "1", "voice.wav"], check=True)
PY
ffmpeg -loglevel error -y -i voice.wav -i sfx.wav -filter_complex "[0:a]aformat=channel_layouts=stereo,asplit[vo][vk];[1:a]volume=1.6[fx];[fx][vk]sidechaincompress=threshold=0.05:ratio=4:attack=20:release=300[duck];[duck][vo]amix=inputs=2:normalize=0,alimiter=limit=0.89[a]" -map "[a]" mix.wav
ffmpeg -loglevel error -y -i held.mp4 -framerate 24 -i ov/%05d.png -i mix.wav -filter_complex "[0:v][1:v]overlay=0:0:format=auto,format=yuv420p[vid]" -map "[vid]" -map 2:a -t $LEN -c:v libx264 -preset slow -crf 20 -maxrate 13M -bufsize 26M -c:a aac -b:a 256k -movflags +faststart "$OUT"
echo "done $OUT"
