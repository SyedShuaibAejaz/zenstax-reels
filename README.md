# zenstax-reels

The motion-design Reel renderer behind [ZenStax](https://zenstaxit.net)'s Instagram: each Reel is an HTML page
(`reels/director.html`: springs, GSAP, a morphing glass card, a cinematic camera rig, baked three.js 3D) that is seeked
frame by frame in headless Chromium and encoded with ffmpeg (`reels/render.mjs`). `reels/make.py` adds the Gemini voiceover,
music and synthesised UI sound; `reels/autopilot.py` writes each day's script with Gemini and checks it.

- `.github/workflows/reels-autopilot.yml`: one Reel a day.
- `.github/workflows/bake-3d.yml`: bakes the 3D hero fly-throughs once (`reels/footage/3d`).

Company data (scripts, prices playbook, voice, music, footage, fonts) is private and read at run time.
Third-party code in `reels/vendor`: three.js (MIT), GSAP (standard no-charge licence, gsap.com/standard-license).
Copyright © ZenStax. All rights reserved.
