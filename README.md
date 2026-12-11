# zenstax-reels

The motion-design Reel renderer behind [ZenStax](https://zenstaxit.net)'s Instagram: each Reel is an HTML page
(`reels/director.html`: springs, GSAP, a morphing glass card, a cinematic camera rig, baked three.js 3D) that is seeked
frame by frame in headless Chromium and encoded with ffmpeg (`reels/render.mjs`). `reels/make.py` adds the Gemini voiceover,
music and synthesised UI sound; `reels/autopilot.py` writes each day's script with Gemini and checks it.

- `reels/film.html` + `reels/direction.py` (default engine, `"engine": "film"` in `autopilot.json`): no templates. Every Reel
  gets its own direction picked by code (concept, colour world, typeface, type treatment, idle camera, a different join
  for each cut, price and ending forms, subjects drawn as real interface), and nothing repeats what the last Reels used.
  Method after cinetic (github.com/Leonxlnx/cinetic, MIT). Look at moments without a full render:
  `REEL_STILLS=0.5,2,4 REEL_STILLS_DIR=out node reels/render.mjs reel.json x.mp4`.
- `.github/workflows/reels-autopilot.yml`: one Reel a day.
- `.github/workflows/bake-3d.yml`: bakes the 3D hero fly-throughs once (`reels/footage/3d`).

Company data (scripts, prices playbook, voice, music, footage, fonts) is private and read at run time.
Third-party code in `reels/vendor`: three.js (MIT), GSAP (standard no-charge licence, gsap.com/standard-license).
Copyright © ZenStax. All rights reserved.
