"""
Daily 3D Reel planner (free: Gemini writes, code decides). Commands, all on one working folder <dir>:
  plan  <dir> <YYYY-MM-DD>   pick kit + every variation from the date's seed, Gemini writes the script and caption
  voice <dir>                one Gemini voice take for all lines, split at its pauses into tex/../vt/NN.wav
  time  <dir>                set every beat's start and end from the voice lengths (shots never cut a line)
  recam <dir>                pick other camera variants (after a blocked-shot check)
  ui    <dir>                write ui.html params for the phone and wall panel textures (rendered by ui3d.mjs)
Needs GEMINI_API_KEY. CRM_DIR points at the zenstax-crm checkout (history, caption lint).
"""
import base64, datetime as dt, json, os, random, re, subprocess, sys, time, urllib.error, urllib.request, wave
HERE = os.path.dirname(os.path.abspath(__file__)); CRM = os.environ.get("CRM_DIR", "")
HISTORY = os.path.join(CRM, "scripts/reels/3d/history.json") if CRM else os.path.join(HERE, "history.json")
MODELS = ["gemini-flash-lite-latest", "gemini-3.1-flash-lite", "gemini-3.7-flash", "gemini-flash-latest"]
TTS_MODEL = "gemini-3.1-flash-tts-preview"; SR = 24000

POOLS = {  # Poly Haven (CC0) assets checked for scale and orientation
    "sofa": ["sofa_03", "sofa_02", "Sofa_01"],
    "chair": ["mid_century_lounge_chair", "modern_arm_chair_01", "ArmChair_01"],
    "coffee_table": ["modern_coffee_table_01", "modern_coffee_table_02", "coffee_table_round_01", "industrial_coffee_table"],
    "side_table": ["side_table_01", "side_table_tall_01", "small_wooden_table_01"],
    "plants": ["potted_plant_01", "potted_plant_02", "potted_plant_04", "pachira_aquatica_01", "calathea_orbifolia_01", "anthurium_botany_01"],
    "decor": ["ceramic_vase_01", "ceramic_vase_02", "ceramic_vase_03", "ceramic_vase_04", "brass_vase_01", "brass_vase_03", "brass_candleholders"],
    "floor": ["laminate_floor_02", "marble_tiles", "terrazzo_tiles", "floor_tiles_06"],
    "wall": ["beige_wall_001", "beige_wall_002"],
    "curtain": ["crepe_georgette", "rough_linen"],
    "rug": ["curly_teddy_natural", "wool_boucle", "poly_wool_herringbone"],
}
FLOOR_SCALE = {"laminate_floor_02": 0.45, "marble_tiles": 0.35, "terrazzo_tiles": 0.5, "floor_tiles_06": 0.35}
# Warning-style hooks (5 Dec 2026 review: our best Reels opened on a risk the viewer recognises; soft openers lost them in 2-4 s).
HOOKS = ["never: \"Never [habit] again / Never [risky habit]. Here's why.\" (\"Never leave the AC running all day just to come home cool.\")",
         "one-mistake: \"You're one [small thing] away from [bad result].\" (\"You're one open curtain away from a 40 degree living room.\")",
         "dont-until: \"Don't [decision] until you see this.\" (\"Don't finish your villa fit-out until you've seen this.\")",
         "every-time: \"Every time you [habit], [cost].\" (\"Every evening you walk into a hot, dark flat, the day ends a little worse.\")",
         "costing-you: \"The [thing] you never changed is costing you [result].\" (\"The light switches you never changed are why the flat feels old.\")",
         "skip-it: \"Skip [step] and [consequence].\" (\"Skip smart wiring during your fit-out and you'll be breaking walls later.\")"]
MAXW = {"hook": 11, "tap": 4, "lights": 10, "curtains": 7, "climate": 8, "offer": 16, "end": 7}
BANNED = re.compile(r"\b(guarantee\w*|best in|#1|number one|cheapest|sira|police|licen[cs]ed|certified|award|aed|dirham\w*|price[sd]?|\d+\s*%|proven|real results)\b", re.I)

def gemini_text(prompt):
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 1.0}}
    last = None
    for m in [m for m in MODELS for _ in range(2)]:
        try:
            req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"]})
            out = json.load(urllib.request.urlopen(req, timeout=180))
            text = "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"])
            return json.loads(re.sub(r"^```(json)?|```$", "", text.strip()))
        except Exception as e:
            last = e; print(f"  gemini {m}: {type(e).__name__}: {str(e)[:120]}", file=sys.stderr)
            if "503" in str(e) or "429" in str(e): time.sleep(8)
    raise SystemExit(f"Gemini failed on every model ({last}).")

def load(d): return json.load(open(os.path.join(d, "plan.json")))
def save(d, plan): json.dump(plan, open(os.path.join(d, "plan.json"), "w"), indent=1, ensure_ascii=False)
def history():
    try: return json.load(open(HISTORY))
    except Exception: return []

def lint_caption(text):
    problems = []
    for rel in (".claude/skills/ig-caption/caption.py", ".claude/skills/ig-human/detect.py"):
        path = os.path.join(CRM, rel)
        if CRM and os.path.exists(path):
            r = subprocess.run([sys.executable, path, "-"], input=text, capture_output=True, text=True)
            if r.returncode != 0: problems.append((r.stdout + r.stderr)[-1200:])
    return "\n".join(problems)

# ---------------------------------------------------------------- plan
def cmd_plan(d, day):
    os.makedirs(d, exist_ok=True); hist = history(); rng = random.Random(f"zenstax-3d-{day}")
    recent = hist[-6:]
    def pick(pool, avoid_key=None, k=1):
        opts = POOLS[pool][:]; rng.shuffle(opts)
        used = {x for h in recent for x in ([h.get("assets", {}).get(avoid_key or pool)] if not isinstance(h.get("assets", {}).get(avoid_key or pool), list) else h["assets"][avoid_key or pool])}
        opts.sort(key=lambda o: o in used)
        return opts[0] if k == 1 else opts[:k]
    tod = rng.choice(["morning", "noon", "golden", "golden", "blue_hour", "night", "night"])
    is_day = tod in ("morning", "noon", "golden")
    middle = ["curtains", "climate"]; rng.shuffle(middle)
    kinds = ["hook", "tap", *middle, "offer", "end"] if is_day else ["hook", "tap", "lights", *middle, "offer", "end"]
    room = {
        "w": round(rng.uniform(6.0, 7.0), 2), "d": round(rng.uniform(5.4, 6.4), 2), "h": round(rng.uniform(2.85, 3.1), 2),
        "mirror": rng.random() < 0.5, "time": tod, "sun_az": rng.choice([195, 205, 160, 150]), "floor_height": rng.choice([110, 130, 160, 190]),
        "city_seed": rng.randint(1, 10 ** 6), "city_towers": rng.randint(220, 320), "city_lit": round(rng.uniform(0.9, 0.95), 3),
        "city_accent": rng.choice([[0.4, 0.85, 1.0], [1.0, 0.7, 0.35], [0.85, 0.85, 1.0]]),
        "light_color": rng.choice([[1.0, 0.72, 0.45], [1.0, 0.78, 0.55], [1.0, 0.82, 0.62]]),
        "wall_tint": rng.choice([[0.86, 0.84, 0.8], [0.9, 0.88, 0.84], [0.82, 0.8, 0.77]]),
        "curtain_tint": rng.choice([[0.93, 0.9, 0.84], [0.96, 0.94, 0.9], [0.88, 0.84, 0.76]]),
        "rug_tint": rng.choice([[0.95, 0.92, 0.86], [0.75, 0.72, 0.68], [0.6, 0.55, 0.5]]),
        "phone_color": rng.choice([[0.12, 0.12, 0.13], [0.75, 0.74, 0.72], [0.22, 0.26, 0.3]]),
        "assets": {"sofa": pick("sofa"), "chair": pick("chair"), "coffee_table": pick("coffee_table"), "side_table": pick("side_table"),
                   "plants": pick("plants", k=3), "decor": pick("decor", k=2), "floor": pick("floor"), "wall": pick("wall"),
                   "curtain": pick("curtain"), "rug": pick("rug")},
    }
    room["floor_scale"] = FLOOR_SCALE.get(room["assets"]["floor"], 0.45)
    used_hooks = [h.get("hook_style") for h in recent]
    hook_style = next((h for h in rng.sample(HOOKS, len(HOOKS)) if h not in used_hooks), rng.choice(HOOKS))
    shows = {"hook": ("walking into the apartment in the hot afternoon sun; light pouring through the big window" if is_day else
                      "walking into the dark apartment after work; only the city lights through the window"),
             "tap": "a phone on the coffee table; one tap on a scene button in the home app",
             "lights": "the hidden LED cove, downlights, wall lights and a floor lamp fade up one after another",
             "curtains": ("sheer curtains glide closed and soften the hot sun on a motorised track" if is_day else "sheer curtains glide closed across the window on a motorised track"),
             "climate": "the wall AC opens its flap and the wall panel shows 22 degrees",
             "offer": "the whole room warm and ready; the offer is a free site visit and a fixed written quote, no obligation",
             "end": "end card with the logo and the call to action"}
    beats_desc = "\n".join(f'- "{k}": {shows[k]} (max {MAXW[k]} words)' for k in kinds)
    past = "\n".join(f"- {h.get('lines', {}).get('hook', '')}" for h in recent if h.get("lines"))
    base = f"""You write the voiceover for a 27-second photoreal Instagram Reel for ZenStax, a UAE company that installs complete smart homes
(lighting, curtains, climate, music, cameras, locks) in apartments and villas. It is spoken by one friendly, relaxed person to one homeowner.
The film is already decided; write one short spoken line for each beat, in this order:
{beats_desc}

Hook template for today: {hook_style}. Fill it with something specific to a UAE apartment or villa; think of 10 versions and keep the
most specific one. A stranger must get it in under 2 seconds. Never open with ZenStax, "smart home", a price or a question with an obvious yes. Do not reuse these recent hooks:
{past or "- (none yet)"}

Rules (never break): no prices or numbers except "22" for the AC; never promise results, never say guaranteed, best, #1, licensed,
certified or award; never invent clients or reviews. The offer line must say the visit is free and the quote is fixed and written.
The "end" line asks the viewer to share it with someone it fits (for example "Send this to someone building a villa."). Plain spoken English,
contractions welcome, no em dashes, no exclamation marks, no emoji.

Also write on-screen headlines (2 short lines each, max 3 words per line, the second line is the punchline) for every beat except
"tap" (one line, max 3 words) and "end" (none), a home-app scene name for the button (2 words, e.g. "Arrive home"),
and the Instagram caption: first line under 125 characters that repeats the hook's warning in other words, a blank line,
2-3 short lines of body that mention smart home, the free site visit and the UAE naturally, a blank line, one ask to share it
(e.g. "Send this to someone moving into a new villa."), a blank line, then exactly 3 hashtags on the last line. No links.
The caption must sound like a person and be concrete: name real things (the AC at 22 degrees, curtains, the lights by the sofa, a place such as
Dubai, Sharjah or Ajman), mix one very short sentence with longer ones, use contractions, and avoid stock marketing words.

Return JSON: {{"lines": {{beat: text}}, "headlines": {{beat: [line1, line2]}}, "scene_name": "...", "caption": "..."}}"""
    feedback = ""
    for attempt in range(6):
        out = gemini_text(base + feedback)
        probs = []
        lines, heads = out.get("lines", {}), out.get("headlines", {})
        for k in kinds:
            t = (lines.get(k) or "").strip()
            if not t: probs.append(f'missing line for "{k}"'); continue
            if len(t.split()) > MAXW[k]: probs.append(f'"{k}" line has {len(t.split())} words, max {MAXW[k]}')
            if BANNED.search(re.sub(r"\b22\b", "", t)): probs.append(f'"{k}" line breaks a rule: {t}')
            if "—" in t or "!" in t: probs.append(f'"{k}" uses an em dash or exclamation mark')
        if not re.search(r"\b(send|share|tag)\b", lines.get("end", ""), re.I): probs.append('the "end" line must ask people to send or share it')
        if not re.search(r"free", lines.get("offer", ""), re.I) or not re.search(r"quote", lines.get("offer", ""), re.I):
            probs.append('the "offer" line must say the visit is free and mention the fixed written quote')
        for k in kinds:
            if k == "end": continue
            h = heads.get(k) or []
            if isinstance(h, str): h = [h]
            if not h or any(len(x.split()) > 3 for x in h): probs.append(f'headline for "{k}" missing or over 3 words a line')
            if BANNED.search(" ".join(h)): probs.append(f'headline for "{k}" breaks a rule')
        cap = out.get("caption", "")
        if BANNED.search(re.sub(r"#\w+", "", cap)): probs.append("caption breaks a rule (prices, claims or banned words)")
        hard = list(probs)
        lint = lint_caption(cap) if cap else "no caption"
        if lint: probs.append("caption failed the caption checks:\n" + lint[-800:])
        if not probs: break
        # the caption's style score is advisory after two tries (as in the normal autopilot); script rules never are
        if not hard and cap and attempt >= 1: print("caption style score not met; accepted on attempt", attempt + 1, file=sys.stderr); break
        print("plan attempt", attempt + 1, "problems:", probs, file=sys.stderr)
        feedback = "\n\nYour previous answer had these problems, fix all of them:\n- " + "\n- ".join(probs)
    else:
        raise SystemExit("Gemini could not write a script that passes the rules")
    beats = []
    for k in kinds:
        b = {"kind": k, "line": lines[k].strip(), "head": ([heads.get(k)] if isinstance(heads.get(k), str) else heads.get(k)) if k != "end" else [],
             "cam": rng.randint(0, 5)}
        if k == "tap": b["press"] = 1.3
        beats.append(b)
    plan = {"kit": "room", "product": "smart_home", "day": day, "seed": rng.randint(1, 10 ** 9), "fps": 24, "hook_style": hook_style,
            "room": room, "beats": beats, "scene_name": out.get("scene_name", "Arrive home")[:18], "caption": out["caption"].strip(),
            "slug": f"3d-smart-home-{day}"}
    save(d, plan); print(json.dumps({"slug": plan["slug"], "hook": lines["hook"], "time": room["time"], "assets": room["assets"]}, ensure_ascii=False))

# ---------------------------------------------------------------- voice: one take, split at its pauses
def tts(text, voice):
    direction = ("Read these lines as one short Instagram voiceover. Sound like a real, friendly person talking to one homeowner: relaxed, warm, "
                 "conversational, natural pace. Leave a clear pause of about one second between the lines.\n\n")
    body = {"contents": [{"parts": [{"text": direction + text}]}], "generationConfig": {"responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
    for k in range(4):
        try:
            req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{TTS_MODEL}:generateContent", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"]})
            r = json.load(urllib.request.urlopen(req, timeout=240))
            import numpy as np
            return np.frombuffer(base64.b64decode(r["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]), dtype="<i2").astype("float32") / 32768
        except urllib.error.HTTPError as e:
            print("tts", e.code, e.read().decode()[:200], file=sys.stderr); time.sleep(30 * (k + 1))
    raise SystemExit("Gemini voice failed (free-tier quota?)")

def split(a, texts):
    """Cut a one-take reading into one piece per line at its own pauses (>=150 ms), each near where its share of characters ends."""
    import numpy as np
    hop = int(SR * 0.01); env = np.sqrt(np.convolve(a ** 2, np.ones(hop) / hop, mode="same"))[::hop]
    thr = max(env.max() * 0.04, 1e-4); quiet = env < thr
    pauses, i = [], 0
    while i < len(quiet):
        if quiet[i]:
            j = i
            while j < len(quiet) and quiet[j]: j += 1
            if j - i >= 15 and i > 0 and j < len(quiet): pauses.append(((i + j) / 2 * hop / SR, (j - i) * hop / SR))
            i = j
        else: i += 1
    voiced = np.where(~quiet)[0]; s0, s1 = voiced[0] * hop / SR, voiced[-1] * hop / SR
    chars = [len(t) for t in texts]; total = sum(chars); cuts = []; acc = 0
    for c in chars[:-1]:
        acc += c; want = s0 + (s1 - s0) * acc / total
        best = max([p for p in pauses if not cuts or p[0] > cuts[-1] + 0.3], key=lambda p: p[1] * 2 - abs(p[0] - want), default=None)
        if not best: raise SystemExit("could not find the pauses between lines")
        cuts.append(best[0])
    edges = [s0 - 0.05] + cuts + [s1 + 0.12]; pieces = []
    for k in range(len(texts)):
        seg = a[int(max(0, edges[k]) * SR):int(edges[k + 1] * SR)]
        vi = np.where(np.abs(seg) > thr)[0]
        seg = seg[max(0, vi[0] - int(0.03 * SR)):vi[-1] + int(0.08 * SR)] if len(vi) else seg
        pieces.append(seg)
    return pieces

def cmd_voice(d, voice="Achird"):
    import numpy as np
    plan = load(d); texts = [b["line"] for b in plan["beats"]]
    a = tts("\n\n".join(texts), voice); pieces = split(a, texts); os.makedirs(os.path.join(d, "vt"), exist_ok=True)
    for i, p in enumerate(pieces):
        with wave.open(os.path.join(d, "vt", f"{i:02d}.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((np.clip(p, -1, 1) * 32767).astype("<i2").tobytes())
        plan["beats"][i]["vo"] = round(len(p) / SR, 2)
    plan["voice"] = voice; save(d, plan); print(json.dumps([b["vo"] for b in plan["beats"]]))

# ---------------------------------------------------------------- timing from the voice
MIN = {"hook": 3.2, "tap": 3.0, "lights": 4.6, "curtains": 3.8, "climate": 4.4, "offer": 4.6, "end": 3.4}
def cmd_time(d):
    plan = load(d); t = 0.0
    for b in plan["beats"]:
        dur = max(MIN[b["kind"]], b.get("vo", 2.0) + 0.75)
        b["t0"], b["t1"], b["vo_at"] = round(t, 3), round(t + dur, 3), round(t + 0.3, 3); t += dur
    plan["length"] = round(t, 2); save(d, plan); print(json.dumps({"length": plan["length"], "beats": [(b["kind"], b["t0"], b["t1"]) for b in plan["beats"]]}))
    if t > 34: raise SystemExit(f"too long: {t:.1f}s")

def cmd_recam(d, attempt):
    plan = load(d); rng = random.Random(f"{plan['seed']}-{attempt}")
    for b in plan["beats"]: b["cam"] = rng.randint(0, 5)
    if attempt >= 2: plan["room"]["mirror"] = not plan["room"]["mirror"]
    save(d, plan)

def cmd_record(d):
    """Append today's choices to the CRM history so tomorrow avoids them."""
    plan = load(d); hist = history()
    hist.append({"day": plan["day"], "slug": plan["slug"], "hook_style": plan["hook_style"], "assets": plan["room"]["assets"],
                 "lines": {b["kind"]: b["line"] for b in plan["beats"]}})
    os.makedirs(os.path.dirname(HISTORY), exist_ok=True); json.dump(hist[-60:], open(HISTORY, "w"), indent=1, ensure_ascii=False)

def cmd_assets(d):
    """The Poly Haven ids this plan needs, for: python tools/polyhaven.py fetch <dir> 2k $(python plan3d.py assets <dir>)"""
    a = load(d)["room"]["assets"]; ids = []
    for v in a.values(): ids += v if isinstance(v, list) else [v]
    ids += ["aerial_asphalt_01", "checkered_pavement_tiles", "aerial_grass_rock", "island_tree_01", "street_lamp_02", "outdoor_table_chair_set_01"]  # the street level
    print(" ".join(dict.fromkeys(ids)))

if __name__ == "__main__":
    cmd, d = sys.argv[1], sys.argv[2]
    if cmd == "plan": cmd_plan(d, sys.argv[3])
    elif cmd == "voice": cmd_voice(d, *(sys.argv[3:4]))
    elif cmd == "time": cmd_time(d)
    elif cmd == "recam": cmd_recam(d, int(sys.argv[3]))
    elif cmd == "record": cmd_record(d)
    elif cmd == "assets": cmd_assets(d)
