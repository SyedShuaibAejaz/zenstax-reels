"""
Reels autopilot: makes and schedules a Reel with no Claude session (docs/instagram/autopilot.md).

  python3 scripts/reels/autopilot.py make [--date YYYY-MM-DD] [--dry-run]   # pick, write (Gemini), check, render
  python3 scripts/reels/autopilot.py schedule <slug> [--date YYYY-MM-DD]    # add it to social_posts (after the push)

Runs in GitHub Actions (.github/workflows/reels-autopilot.yml). Free pieces only:
  - Gemini API (free tier) writes the script and caption, and Gemini TTS reads it (make.py).
  - Plain code picks the combination (product, ad format, hook type, look, card kinds, clip) and blocks repeats.
  - make.py renders it (Playwright + ffmpeg); GSAP looks in ad.html.
  - Pexels API (free) adds a fresh stock clip now and then, if PEXELS_API_KEY is set.
Env: GEMINI_API_KEY, SUPABASE_URL (or NEXT_PUBLIC_SUPABASE_URL), SUPABASE_SERVICE_ROLE_KEY, optional PEXELS_API_KEY.
"""
import datetime as dt
import json
import os
import random
import re
import subprocess
import sys
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "../.."))
CONFIG = json.load(open(os.path.join(HERE, "autopilot.json")))
ROTATION = os.path.join(HERE, "rotation.json")
SCRIPTS = os.path.join(HERE, "scripts")
DUBAI = dt.timezone(dt.timedelta(hours=4))

sys.path.insert(0, HERE)
import make  # noqa: E402  (its checks are the single source of the rules)
import direction  # noqa: E402  (film Reels: a new direction for every Reel)
import learn  # noqa: E402  (film Reels: how people watched the last ones, and what changes because of it)
FILM = CONFIG.get("engine", "film") == "film"

# How the first line grabs attention. Rotated so no two Reels in a row open the same way.
HOOK_TYPES = {
    # Warning hooks: our best Reels (CCTV "probably recording" 175 reach, "Don't pay yet", "10:02 am internet down")
    # all opened on a risk the viewer recognises. Ad-style openers (product, price, "stop wasting...") lost viewers in 2-4 s.
    "never": "\"Never [risky thing they do]. Here's why.\" (\"Never pay a new supplier bank account before this check.\")",
    "one-mistake": "\"You're one [mistake] away from losing [result].\" (\"You're one full hard drive away from no CCTV footage.\")",
    "dont-until": "\"Don't [decision] until you can answer this.\" (\"Don't sign an office lease until you've checked the network cupboard.\")",
    "every-time": "\"Every [time] you [delay], [consequence].\" (\"Every hour a lead waits for a reply, someone else answers it.\")",
    "costing-you": "\"The [thing] you never changed is costing you [result].\" (\"The router your ISP gave you is slowing the whole office.\")",
    "skip-it": "\"Skip [step] and [consequence].\" (\"Skip the cable labels and your next IT visit takes three hours.\")",
    "ignore-sign": "\"Ignore [warning sign] and you'll pay for it in [cost].\" (\"Ignore that blinking light on your recorder and you'll find out after a break-in.\")",
    "cant-get-wrong": "\"[Thing] is the one thing you can't get wrong in [business type].\" (\"Follow-up is the one thing you can't get wrong in real estate.\")",
    "how-to-ruin": "\"Here's how to ruin your [thing]\" said straight, then the fix (\"Here's how to ruin your office Wi-Fi in one afternoon.\")",
    "changing": "\"[Thing] is changing. The [audience] who adapt win.\" (only for a real, general change; no invented laws or stats)",
}
HOOK_RULES = """HOOK (the first line of voice and the first title; it decides whether anyone keeps watching):
- The example in brackets only shows the shape: never reuse its words or its topic. Fill the hook template with something specific to the product and a UAE small business. Think of 10 versions, keep the most
  specific and surprising one. A stranger must get it in under 2 seconds: 6-12 words, plain words, one idea.
- Name a risk or a cost the viewer recognises from their own shop, office, villa or sales. Never open with ZenStax, the product name,
  a price, "Stop wasting...", "Overwhelmed by...", "Tired of...", "Meet..." or a question with an obvious yes.
- Every scene's "say" talks about exactly what that scene shows (its title and UI); the title repeats the key word being said.
  One idea per scene, short spoken sentences, so cuts, sound and words land together.
- The pitch (ZenStax, the service, the offer) comes only in the last two scenes. The middle shows why the warning is true and the fix.
- No invented stories or results ("we found 30 cables", "a client lost..."): warn in general terms."""
ON_SITE = {"network", "cctv", "smart-home", "elv"}
SOFTWARE = {"crm", "crm-real-estate", "websites", "demo-website", "automation"}
# Footage tags that fit each product (footage/index.json).
PRODUCT_TAGS = {
    "network": {"wifi", "network", "internet", "office"}, "cctv": {"cctv", "security", "warehouse"},
    "smart-home": {"smart home", "villa", "home"}, "elv": {"elv", "contractors", "construction", "mep"},
    "crm": {"crm", "leads", "follow-up", "office"}, "crm-real-estate": {"crm", "leads", "uae", "city"},
    "websites": {"websites", "smb", "retail"}, "demo-website": {"websites", "smb", "small business"},
    "automation": {"automation", "notifications", "messages", "leads"},
}
PEXELS_QUERY = {
    "network": "office wifi router", "cctv": "security camera building", "smart-home": "modern villa living room",
    "elv": "construction site cables", "crm": "office laptop sales", "crm-real-estate": "real estate agent phone",
    "websites": "small business shop owner laptop", "demo-website": "website on phone", "automation": "phone notifications business",
}


def card_kinds():
    html = open(os.path.join(HERE, "ad.html")).read()
    return sorted(set(re.findall(r"^  ([a-z0-9]+)\(host, t0", html, re.M)))


def read(rel, limit=None):
    p = os.path.join(ROOT, rel)
    if not os.path.exists(p):
        return ""
    s = open(p, encoding="utf-8").read()
    return s[:limit] if limit else s


# ---------------------------------------------------------------- Supabase (REST, service role)
def sb(path, method="GET", body=None, prefer=None):
    url = (os.environ.get("SUPABASE_URL") or os.environ.get("NEXT_PUBLIC_SUPABASE_URL", "")).rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
    if not url or not key:
        raise SystemExit("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are needed (GitHub repo secrets).")
    headers = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if prefer:
        headers["Prefer"] = prefer
    req = urllib.request.Request(f"{url}/rest/v1/{path}", method=method, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=60) as r:
        txt = r.read().decode()
        return json.loads(txt) if txt else None


def day_posts(day):
    start = dt.datetime.combine(day, dt.time(0), DUBAI).isoformat()
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(0), DUBAI).isoformat()
    q = urllib.parse.urlencode([("select", "id,format,topic,scheduled_at,status"), ("scheduled_at", f"gte.{start}"),
                                ("scheduled_at", f"lt.{end}"), ("status", "neq.rejected")])
    return sb(f"social_posts?{q}")


def is_normal_reel(p):
    """The daily 3D Reel (topic "3D Reel: ...") shares the day; only a normal Reel counts as this day's Reel."""
    return p["format"] == "reel" and not (p.get("topic") or "").startswith("3D Reel")


def performance():
    """Last 60 days of Reel numbers at 72 hours, best and worst first: the loop that the weekly Claude review used to do."""
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=60)).isoformat()
    q = urllib.parse.urlencode([("select", "post_id,kind,age_bucket,reach,views,likes,comments,saves,shares,avg_watch_ms,caption"),
                                ("posted_at", f"gte.{since}"), ("platform", "eq.instagram")])
    try:
        rows = sb(f"social_metrics?{q}") or []
        topics = {p["id"]: p.get("topic") for p in (sb("social_posts?select=id,topic&format=eq.reel&order=scheduled_at.desc&limit=60") or [])}
    except Exception as e:  # numbers are a bonus, never a blocker
        print(f"  performance: unavailable ({type(e).__name__})", file=sys.stderr)
        return ""
    best = {}
    for r in rows:
        if "reel" not in str(r.get("kind", "")).lower() and r.get("post_id") not in topics:
            continue
        reach = r.get("reach") or r.get("views") or 0
        if not reach:
            continue
        score = 1000 * ((r.get("likes") or 0) + 2 * (r.get("comments") or 0) + 3 * (r.get("saves") or 0) + 3 * (r.get("shares") or 0)) / reach
        key = r.get("post_id") or r.get("caption", "")[:40]
        if key not in best or str(r.get("age_bucket")) >= str(best[key]["bucket"]):
            best[key] = {"topic": topics.get(r.get("post_id")) or (r.get("caption") or "")[:70], "reach": reach,
                         "score": round(score, 1), "watch": round((r.get("avg_watch_ms") or 0) / 1000, 1), "bucket": r.get("age_bucket")}
    ranked = sorted(best.values(), key=lambda x: (x["score"], x["reach"]), reverse=True)
    if not ranked:
        return ""
    line = lambda x: f"- {x['topic']}: reach {x['reach']}, score {x['score']}/1k, avg watch {x['watch']}s"
    return ("Best Reels lately (learn from what they share):\n" + "\n".join(line(x) for x in ranked[:4])
            + "\nWeakest Reels (avoid what they share):\n" + "\n".join(line(x) for x in ranked[-3:]))


# ---------------------------------------------------------------- picking the combination (plain code, no AI)
def recent_scripts(n=14):
    files = sorted((os.path.join(SCRIPTS, f) for f in os.listdir(SCRIPTS) if f.endswith(".json")), key=os.path.getmtime)[-n:]
    out = []
    for f in files:
        try:
            s = json.load(open(f))
            out.append(s)
        except Exception:
            pass
    return out


def _words(t):
    return {w for w in re.findall(r"[a-z']+", str(t).lower()) if len(w) > 3}


def too_close(a, b):
    """Two lines share most of their words (an echo of an old hook or title)."""
    A, B = _words(a), _words(b)
    return bool(A and B) and len(A & B) / len(A | B) >= .45


def choose(day, rot, rng, learned=None):
    recent_products = rot.get("recent_products", [])
    last = recent_products[-1] if recent_products else None
    # Alternate on-site and software, never repeat the last 2 products.
    side = SOFTWARE if last in ON_SITE else ON_SITE if last in SOFTWARE else (SOFTWARE if day.toordinal() % 2 else ON_SITE)
    allowed = [p for p in sorted(side) if p in CONFIG.get("products", sorted(make.PRODUCTS)) and p not in recent_products[-2:]]
    product = rng.choice(allowed or sorted(set(make.PRODUCTS) - set(recent_products[-2:])))
    fmt = rng.choice(sorted(set(make.AD_FORMATS) - set(rot.get("recent_formats", [])[-3:])))
    hooks = sorted(set(HOOK_TYPES) - set(rot.get("recent_hooks", [])[-3:]))
    hw = ((learned or {}).get("weights") or {}).get("hook_type") or {}
    hook = rng.choice(hooks) if not hw or rng.random() < .25 else max(hooks, key=lambda h: hw.get(h, 0) + rng.random() * .1)
    used_kinds = [(sc.get("ui") or {}).get("kind") for s in recent_scripts(3) for sc in s.get("scenes", [])]
    SIG = ["zoom", "paths", "screen"]  # signature transformations: one per Reel, rotated
    sig = [k for k in SIG if k not in used_kinds] or SIG
    rest = [k for k in sorted(make.DIRECTOR_UI - {"core", "rack", "shield", "alerts", *SIG}) if k not in used_kinds] or ["workflow", "checklist"]
    rng.shuffle(sig); rng.shuffle(rest)
    kinds = [sig[0]] + rest[:2]
    rot_copy = json.loads(json.dumps(rot))
    look = make.pick_look(rot_copy)
    hero = "core" if product in SOFTWARE else "shield" if product in ("cctv", "smart-home") else "rack"
    out = {"product": product, "format": fmt, "hook_type": hook, "look": look, "kinds": kinds[:3], "hero": hero}
    if FILM:
        out["film"] = direction.pick(product, rot, rng, learned)
    return out


def clip_options(product, rot):
    idx = json.load(open(os.path.join(HERE, "footage/index.json")))["clips"]
    recent = {c for r in rot.get("recent_clips", [])[-4:] for c in r}
    want = PRODUCT_TAGS.get(product, set())
    return [{"src": k, "shows": v.get("shows", "")} for k, v in idx.items()
            if not make.is_ai_clip(k) and k not in recent and want & set(v.get("tags", []))]


def fetch_pexels(product, rng):
    """One fresh portrait stock clip from Pexels (free, commercial use OK), saved to footage/ and listed in index.json."""
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        return None
    q = urllib.parse.urlencode({"query": PEXELS_QUERY.get(product, "office business"), "orientation": "portrait", "size": "medium", "per_page": 15})
    try:
        req = urllib.request.Request(f"https://api.pexels.com/videos/search?{q}", headers={"Authorization": key})
        vids = json.load(urllib.request.urlopen(req, timeout=30)).get("videos", [])
        idx_path = os.path.join(HERE, "footage/index.json")
        idx = json.load(open(idx_path))
        have = {v.get("pexels_id") for v in idx["clips"].values()}
        vids = [v for v in vids if v["id"] not in have and 5 <= v.get("duration", 0) <= 40]
        if not vids:
            return None
        v = rng.choice(vids)
        files = sorted([f for f in v["video_files"] if f.get("height", 0) >= 1280 and f.get("width", 0) < f.get("height", 0)], key=lambda f: f["height"])
        if not files:
            return None
        name = f"px-{product}-{v['id']}.mp4"
        raw = os.path.join("/tmp", name)
        urllib.request.urlretrieve(files[0]["link"], raw)
        # Same shape as the rest of the library: 720x1280, max 15s, no audio.
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-t", "15", "-an", "-vf", "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", os.path.join(HERE, "footage", name)], check=True)
        alt = re.sub(r"https?://\S+", "", v.get("url", "")).strip("/").split("/")[-1].replace("-", " ")
        idx["clips"][name] = {"shows": alt[:80] or PEXELS_QUERY.get(product), "tags": sorted(PRODUCT_TAGS.get(product, [])), "mood": "clean",
                              "pexels_id": v["id"], "source": v.get("url")}
        json.dump(idx, open(idx_path, "w"), indent=2, ensure_ascii=False)
        print(f"  pexels: added {name}", file=sys.stderr)
        return name
    except Exception as e:
        print(f"  pexels: skipped ({type(e).__name__}: {str(e)[:80]})", file=sys.stderr)
        return None


# ---------------------------------------------------------------- Gemini (free tier) writes the words
def gemini(prompt):
    models = [m for m in [os.environ.get("GEMINI_TEXT_MODEL"), *CONFIG.get("gemini_models", [])] if m]
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 1.0}}
    last = None
    for m in [m for m in models for _ in range(2)]:  # each model twice: Gemini returns 503 when busy
        try:
            req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                                         data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "x-goog-api-key": make.gemini_key()})
            out = json.load(urllib.request.urlopen(req, timeout=180))
            text = "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"])
            return json.loads(re.sub(r"^```(json)?|```$", "", text.strip()))
        except Exception as e:
            last = e
            print(f"  gemini {m}: {type(e).__name__}: {str(e)[:120]}", file=sys.stderr)
            if "503" in str(e) or "429" in str(e):
                import time
                time.sleep(8)
    raise SystemExit(f"Gemini failed on every model ({last}).")


def film_prompt(pick, perf, avoid_hooks, feedback):
    d = pick["film"]
    return f"""You write one Instagram Reel ad for ZenStax (UAE: IT, network/CCTV/smart home installs, websites, CRM, automation).
A motion engine draws it: every scene is either a big statement or ONE piece of real interface (a notification pile, a chat,
a pipeline, a floor plan...) built step by step. You write the words and fill the interface. It must feel fresh: a different
story and angle from recent Reels.

THIS REEL (decided by code, follow exactly):
- product: {pick['product']}
- ad format: {pick['format']}
- hook type: {pick['hook_type']}: {HOOK_TYPES[pick['hook_type']]}

{HOOK_RULES.replace("6-12 words", f"6-{(d.get('rules') or {}).get('hook_words', 12)} words")}

{direction.prompt_block(d, pick['product'])}

{pick.get('notes', '')}

RECENT HOOK LINES (never reuse these openings or their angle):
{chr(10).join('- ' + h for h in avoid_hooks) or '- none'}

{perf}

SHAPE: 4-6 scenes: hook, 1-3 middle scenes ("solution" or "show"), proof, cta.

RULES (break one and the Reel is refused):
- Voice ("say"): 55-{(d.get('rules') or {}).get('max_words', 80)} words in total, the HOOK LINE {(d.get('rules') or {}).get('hook_words', 16)} WORDS MAX (count them), each scene 24 words max.
- Every scene's "say" talks about what that scene shows; its title repeats the key word being said.
- Real prices only (AED): websites from 999, CRM from 199/month (14-day free trial; 149 for the first 10 clients), real estate CRM 399/month,
  free site survey, free demo website. No other AED numbers. Numbers in "say" are words ("one ninety nine dirhams").
- Never invent clients, results, statistics, reviews or laws. Never say SIRA/police approved: CCTV is "installed under our licensed partner's approval".
  No access control. WhatsApp add-on and ERP are coming soon (don't sell them).
- Sound like a real person: no em dashes, no exclamation marks, no hype words (unlock, seamless, elevate, game-changer, revolutionary, cutting-edge...).

COMPANY PLAYBOOK (facts and what may never be claimed):
{read('docs/company/playbook.md', 7000)}

VOICE:
{read('docs/instagram/voice.md', 3000)}

EXAMPLE (only the JSON shape; this Reel has its own concept, kinds, angle and words):
{direction.example()}

{('YOUR LAST ATTEMPT WAS REFUSED. Fix exactly this and return the whole thing again:' + chr(10) + feedback) if feedback else ''}

Return JSON only: {{"script": {{"slug": "lowercase-with-dashes", "formula": "director", "style": "film", "format": "{pick['format']}",
"product": "{pick['product']}", "concept": "one sentence", "pillar": "service", "scenes": [...]}},
"caption": "Instagram caption with line breaks: first line under 125 characters that hooks with something concrete, a blank line, 2-4 short lines of body (use digits for prices, e.g. AED 399), a blank line, one ask to share it (e.g. \"Send this to whoever handles your office IT.\" or \"Tag a broker who needs this.\"), a blank line, then exactly 3 hashtags on the last line. No em dashes."}}"""


def prompt_for(pick, clips, perf, avoid_hooks, feedback):
    if FILM:
        return film_prompt(pick, perf, avoid_hooks, feedback)
    ex = json.load(open(os.path.join(HERE, "examples/director-crm.json")))
    return f"""You write one Instagram Reel ad for ZenStax (UAE: IT, network/CCTV/smart home installs, websites, CRM, automation).
It is rendered by a motion-design engine: obsidian background, one glass card that morphs between scenes, springy UI, and a
3D hero object. You write the words and choose the UI for each scene. It must feel fresh: different from recent Reels.

THIS REEL (decided by code, follow exactly):
- product: {pick['product']}
- ad format: {pick['format']}
- hook type: {pick['hook_type']}: {HOOK_TYPES[pick['hook_type']]}

{HOOK_RULES}
- one middle scene uses the 3D hero: "ui": {{"kind": "{pick['hero']}", "title": "short caption", "items": [2-3 short words]}}
- the other middle scene uses the signature move "{pick['kinds'][0]}" (an optional third middle scene may use {pick['kinds'][1]} or {pick['kinds'][2]})

RECENT HOOK LINES (never reuse these openings or their angle):
{chr(10).join('- ' + h for h in avoid_hooks) or '- none'}

{perf}

SHAPE: 5 scenes: hook, solution, show, proof, cta (4 or 6 is OK: 1-3 middle scenes of "solution"/"show").
- hook: "ui": {{"kind": "alerts", "items": [3 problem notifications {{"title", "body", "when"}}]}} that show the pain.
- UI kinds: workflow (items {{label, status}} 3-4 steps), bento (items {{label (UPPERCASE short), value (2-5 words)}} exactly 4),
  chat (items {{from: "them"|"us", text}} 2-4 short messages), checklist (items: 3-5 short strings, optional title),
  dashboard (title, items: 4-6 day or stage labels; bars are decorative, never claim numbers), core | rack | shield (3D hero).
- Signature moves: zoom (title, items: exactly 3 tiles {{label (UPPERCASE 1-2 words), value (1-3 words, no invented figures)}}, the first tile
  lifts out and fills the card; optional "note": 4-8 words), paths ("items": {{"from": 1-2 words, "channels": [3 x 1-2 words], "to": 1-2 words}},
  e.g. from "Website form" through "Email", "WhatsApp", "Calls" to "One pipeline"), screen (title, items: 3-4 rows {{name: a generic sample
  like "Marina buyer", status: 1-2 words}}, "open": {{"title": the first row's name, "lines": [2-3 short facts, 3-6 words]}}).
- 3D hero items are the 2-3 points shown on the glass panels the camera flies through: 1-3 words each.
- proof: "ui": {{"kind": "proof", "offer": real price like "AED 199/month" or "Free site survey", "pills": [2-4 short true facts]}}.
- cta: {{"beat": "cta", "end": {{"line": "Software. Data. Network. Security.", "cta": "Send this to your team", "url": "zenstaxit.net", "locations": "Ajman • Dubai • Sharjah"}}, "say": "..."}}.
- "title": 2-5 words, "|" breaks the line, *word* is the cyan highlight (one per title). Optional "eyebrow": 2-4 word tag above it.
- Every on-screen text is short: UI labels 2-4 words, pills 1-4 words, bubbles under 8 words. Text that doesn't fit is refused.

RULES (break one and the Reel is refused):
- Voice ("say"): 60-80 words in total (hard limit 85), hook line 16 words max, each scene 24 words max. About 25-30 seconds.
- Real prices only (AED): websites from 999, CRM from 199/month (14-day free trial; 149 for the first 10 clients), real estate CRM 399/month,
  free site survey, free demo website. No other AED numbers. Numbers in "say" are words ("one ninety nine dirhams").
- Never invent clients, results, statistics, reviews or laws. Never say SIRA/police approved: CCTV is "installed under our licensed partner's approval".
  No access control. WhatsApp add-on and ERP are coming soon (don't sell them).
- Sound like a real person: no em dashes, no exclamation marks, no hype words (unlock, seamless, elevate, game-changer, revolutionary, cutting-edge...).

COMPANY PLAYBOOK (facts and what may never be claimed):
{read('docs/company/playbook.md', 7000)}

VOICE:
{read('docs/instagram/voice.md', 3000)}

EXAMPLE (same JSON shape; write a different Reel with a different angle and different words):
{json.dumps(ex, ensure_ascii=False)}

{('YOUR LAST ATTEMPT WAS REFUSED. Fix exactly this and return the whole thing again:' + chr(10) + feedback) if feedback else ''}

Return JSON only: {{"script": {{"slug": "lowercase-with-dashes", "formula": "director", "style": "director", "format": "{pick['format']}",
"product": "{pick['product']}", "concept": "one sentence", "pillar": "service", "scenes": [...]}},
"caption": "Instagram caption with line breaks: first line under 125 characters that hooks with something concrete, a blank line, 2-4 short lines of body (use digits for prices, e.g. AED 399), a blank line, one ask to share it (e.g. \"Send this to whoever handles your office IT.\" or \"Tag a broker who needs this.\"), a blank line, then exactly 3 hashtags on the last line. No em dashes."}}"""


def lint_caption(text):
    problems = []
    for cmd in ([sys.executable, os.path.join(ROOT, ".claude/skills/ig-caption/caption.py"), "-"],
                [sys.executable, os.path.join(ROOT, ".claude/skills/ig-human/detect.py"), "-"]):
        if not os.path.exists(cmd[1]):
            continue
        r = subprocess.run(cmd, input=text, capture_output=True, text=True)
        if r.returncode != 0:
            problems.append((r.stdout + r.stderr)[-1500:])
    return "\n".join(problems)


def check(spec, rot, clips_ok, pick=None):
    """make.py's own rules, run without writing anything, plus card kinds and clip names."""
    if FILM and pick and pick.get("film"):
        direction.check(spec, pick["film"])
        hook = str(spec["scenes"][0].get("say", ""))
        old = next((h for h in pick.get("avoid", []) if too_close(hook, h)), None)
        if old:
            raise SystemExit(f"The hook \"{hook}\" repeats a recent hook (\"{old}\"). Open on a different risk with different words.")
        for sc in spec["scenes"][:-1]:
            t = re.sub(r"[*_|]", " ", str(sc.get("title", "")))
            old = next((x for x in pick.get("old_titles", []) if len(_words(t)) >= 2 and too_close(t, x)), None)
            if old:
                raise SystemExit(f"Title \"{t.strip()}\" repeats a recent title (\"{old}\"). Write a new one.")
    make.check_formula(spec)
    make.check_ad(spec, rot)
    make.check_slop(spec)
    make.check_length(spec)
    make.check_clips(spec, rot)
    if FILM:
        words = sum(len(str(sc.get("say", "")).split()) for sc in spec["scenes"])
        if words > CONFIG.get("max_words", 85):
            raise SystemExit(f"Too long: the voice has {words} words; keep it to {CONFIG.get('max_words', 85)} or fewer. Cut words, not scenes.")
        pills = (spec["scenes"][-2].get("ui") or {}).get("pills") or []
        if len(pills) < 3:
            raise SystemExit("The proof scene needs 3 or 4 pills (short true facts like \"14-day free trial\", \"Fixed price\", \"Same week\").")
        if re.search(r"(?i)\b(real|proven|guaranteed) results\b", json.dumps(spec)):
            raise SystemExit("Don't promise \"real/proven results\": ZenStax has no results to show yet. Say what it does instead.")
        return
    words = sum(len(str(sc.get("say", "")).split()) for sc in spec["scenes"])
    if words > CONFIG.get("max_words", 85):
        raise SystemExit(f"Too long: the voice has {words} words; keep it to {CONFIG.get('max_words', 85)} or fewer. Cut words, not scenes.")
    for sc in spec["scenes"][:-1]:
        ui = sc.get("ui") or {}
        if ui.get("kind") in ("alerts", "workflow", "bento", "chat", "checklist", "dashboard") and not ui.get("items"):
            raise SystemExit(f"The \"{ui.get('kind')}\" UI in scene \"{sc.get('title')}\" has no items, so it would show empty.")
    pills = (spec["scenes"][-2].get("ui") or {}).get("pills") or []
    if len(pills) < 3:
        raise SystemExit("The proof scene needs 3 or 4 pills (short true facts like \"14-day free trial\", \"Fixed price\", \"All seven emirates\"), so the card isn't half empty.")
    for sc in spec["scenes"][:-2]:
        ui = sc.get("ui") or {}
        if ui.get("kind") in ("alerts", "workflow", "checklist") and len(ui.get("items") or []) < 3:
            raise SystemExit(f"The \"{ui['kind']}\" UI in scene \"{sc.get('title')}\" needs 3 or 4 items so the card is filled.")
    if re.search(r"(?i)\b(real|proven|guaranteed) results\b", json.dumps(spec)):
        raise SystemExit("Don't promise \"real/proven results\": ZenStax has no results to show yet. Say what it does instead.")
    for sc in spec["scenes"]:
        ui = sc.get("ui") or {}
        if ui.get("kind") == "zoom" and len(ui.get("items") or []) != 3:
            raise SystemExit("The zoom UI needs exactly 3 tiles {label, value}.")
        if ui.get("kind") == "paths":
            it = ui.get("items") if isinstance(ui.get("items"), dict) else ui
            if not (it.get("from") and it.get("to") and len(it.get("channels") or []) == 3):
                raise SystemExit("The paths UI needs \"items\": {\"from\", \"channels\": [3], \"to\"}.")
        if ui.get("kind") == "screen" and not (3 <= len(ui.get("items") or []) <= 4 and (ui.get("open") or {}).get("lines")):
            raise SystemExit("The screen UI needs 3-4 rows {name, status} and \"open\": {title, lines: [2-3]}.")
    if not any((sc.get("ui") or {}).get("kind") in ("core", "rack", "shield") for sc in spec["scenes"]):
        raise SystemExit("One middle scene must use the 3D hero (ui kind core, rack or shield).")
    for key in ("voice", "music", "look", "voiceover_file"):
        spec.pop(key, None)


# ---------------------------------------------------------------- commands
def cmd_make(day, dry):
    if not dry:
        taken = day_posts(day)
        if any(is_normal_reel(p) for p in taken):
            print(json.dumps({"skip": f"{day} already has a Reel"}))
            return
    rot = json.load(open(ROTATION))
    rng = random.Random(f"zenstax-{day.isoformat()}")
    learned = None
    if FILM:   # how people watched the last Reels (Instagram numbers matched to each Reel's scenes) steers this one
        try:
            learned = learn.run(sb, SCRIPTS, os.path.join(HERE, "learning.json"), os.path.join(ROOT, "docs/instagram/reel-analysis.md"))
            print(f"  learn: {len(learned.get('reels', []))} Reels measured ({sum(1 for a in learned.get('reels', []) if a.get('seconds'))} with scene timelines), rules {json.dumps(learned.get('rules', {}))}", file=sys.stderr)
        except Exception as e:
            print(f"  learn: skipped ({type(e).__name__}: {e})", file=sys.stderr)
    pick = choose(day, rot, rng, learned)
    if learned:
        pick["notes"] = learned.get("notes", "")
    clips = clip_options(pick["product"], rot)
    clips = []  # director Reels are fully drawn (UI + 3D), no stock footage
    if False:
        new = fetch_pexels(pick["product"], rng)
        if new:
            clips.insert(0, {"src": new, "shows": json.load(open(os.path.join(HERE, "footage/index.json")))["clips"][new]["shows"]})
    clips_ok = [c["src"] for c in clips]
    perf = "" if dry else performance()
    avoid = [str(s["scenes"][0].get("say", "")) for s in recent_scripts(12) if s.get("scenes")]
    pick["avoid"] = avoid
    pick["old_titles"] = [re.sub(r"[*_|]", " ", str(sc.get("title", ""))).strip() for s in recent_scripts(8) for sc in s.get("scenes", []) if sc.get("title")]
    print(f"  pick: {json.dumps({k: v for k, v in pick.items() if k not in ('avoid', 'old_titles', 'notes')})}", file=sys.stderr)
    feedback, spec, caption = "", None, ""
    rot_backup = open(ROTATION).read()
    for render_try in range(3):  # a render whose text doesn't fit (stills-first QA) goes back to Gemini to shorten
        for attempt in range(CONFIG.get("attempts", 4) + (3 if FILM else 0)):
            out = gemini(prompt_for(pick, clips, perf, avoid, feedback))
            spec, caption = out.get("script") or {}, out.get("caption", "")
            spec.update({"formula": "director", "style": "film" if FILM else "director", "fps": 60, "product": pick["product"], "format": pick["format"], "pillar": "service"})
            if FILM:
                spec["film"] = pick["film"]
            try:
                check(spec, rot, clips_ok, pick)
            except SystemExit as e:
                feedback = str(e)
                print(f"  attempt {attempt + 1}: refused: {feedback[:200]}", file=sys.stderr)
                continue
            cap_problems = lint_caption(caption)
            if cap_problems and attempt == 0:  # one caption retry; the linters are strict, and every Reel is approved by hand
                feedback = "The script was fine; the caption failed these checks:\n" + cap_problems
                print(f"  attempt {attempt + 1}: caption needs work", file=sys.stderr)
                continue
            break
        else:
            raise SystemExit(f"No usable script after {CONFIG.get('attempts', 4) + (3 if FILM else 0)} attempts. Last problem: {feedback}")
        slug = re.sub(r"[^a-z0-9-]+", "-", str(spec.get("slug") or pick["product"]).lower()).strip("-")[:48] or pick["product"]
        if os.path.exists(os.path.join(SCRIPTS, f"{slug}.json")):
            slug = f"{slug}-{day.strftime('%m%d')}"
        spec["slug"], spec["hook_type"], spec["look"], spec["autopilot"] = slug, pick["hook_type"], pick["look"], day.isoformat()
        path = os.path.join(SCRIPTS, f"{slug}.json")
        if dry:
            print(json.dumps({"script": spec, "caption": caption}, indent=2, ensure_ascii=False))
            return
        json.dump(spec, open(path, "w"), indent=2, ensure_ascii=False)
        open(os.path.join(SCRIPTS, f"{slug}.caption.txt"), "w").write(caption.strip() + "\n")
        qa_file = "/tmp/reel-qa.txt"
        if os.path.exists(qa_file):
            os.remove(qa_file)
        r = subprocess.run([sys.executable, os.path.join(HERE, "make.py"), path], cwd=HERE,
                           env=dict(os.environ, REEL_QA_STRICT="1", REEL_QA_OUT=qa_file))
        if r.returncode == 0:
            break
        if not os.path.exists(qa_file) or render_try == 2:
            raise SystemExit(f"make.py failed (exit {r.returncode}).")
        feedback = "The Reel rendered, but text didn't fit on screen. Shorten exactly these:\n" + open(qa_file).read()
        print(f"  render {render_try + 1}: QA refused: {feedback[:300]}", file=sys.stderr)
        # Undo this attempt: rotation counters, the script, its caption and its voiceover take.
        open(ROTATION, "w").write(rot_backup)
        for f in (path, os.path.join(SCRIPTS, f"{slug}.caption.txt"), os.path.join(HERE, "voiceovers", f"{slug}.m4a")):
            if os.path.exists(f):
                os.remove(f)
    rot = json.load(open(ROTATION))  # make.py moved voice/music/look/product/format on
    rot["recent_hooks"] = (rot.get("recent_hooks", []) + [pick["hook_type"]])[-6:]
    if FILM:
        direction.remember(rot, pick["film"])
    json.dump(rot, open(ROTATION, "w"), indent=2)
    mp4 = os.path.join(ROOT, "public/reels", f"{slug}.mp4")
    secs = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", mp4], capture_output=True, text=True).stdout or 0)
    if not 12 <= secs <= 45:
        raise SystemExit(f"Rendered Reel is {secs:.1f}s; expected 12-45s. Not scheduling it.")
    print(json.dumps({"slug": slug, "seconds": round(secs, 1), "look": pick["look"], "product": pick["product"],
                      **({"concept": pick["film"]["concept"], "world": pick["film"]["worlds"][-1], "type": pick["film"]["type"]} if FILM else {})}))
    if os.environ.get("GITHUB_OUTPUT"):
        open(os.environ["GITHUB_OUTPUT"], "a").write(f"slug={slug}\n")


def cmd_schedule(slug, day):
    taken = day_posts(day)
    if any(is_normal_reel(p) for p in taken):
        print(json.dumps({"skip": f"{day} already has a Reel"}))
        return
    busy = {dt.datetime.fromisoformat(p["scheduled_at"].replace("Z", "+00:00")).astimezone(DUBAI).strftime("%H:%M") for p in taken}
    at = next((t for t in CONFIG.get("times", ["19:00"]) if t not in busy), CONFIG.get("times", ["19:00"])[-1])
    when = dt.datetime.combine(day, dt.time.fromisoformat(at), DUBAI)
    spec = json.load(open(os.path.join(SCRIPTS, f"{slug}.json")))
    caption = open(os.path.join(SCRIPTS, f"{slug}.caption.txt")).read().strip()
    approve = bool(CONFIG.get("approve", False))
    row = {"week_of": (day - dt.timedelta(days=day.weekday())).isoformat(), "scheduled_at": when.isoformat(), "format": "reel",
           "topic": f"Reel: {spec.get('concept', slug)[:120]}", "pillar": "service", "slides": [], "caption": caption,
           "status": "approved" if approve else "draft", "approved_at": dt.datetime.now(dt.timezone.utc).isoformat() if approve else None,
           "video_url": os.environ.get("REEL_VIDEO_URL") or f"/reels/{slug}.mp4",
           "cover_url": os.environ.get("REEL_COVER_URL") or f"/reels/{slug}.jpg", "instagram": True, "facebook": True, "fb_status": "pending",
           "tiktok": {"privacy_level": "SELF_ONLY", "allow_comment": False, "brand_organic": False, "brand_content": False, "consented_at": None},
           "tiktok_status": "pending"}
    out = sb("social_posts", "POST", row, prefer="return=representation")
    print(json.dumps({"scheduled": slug, "at": when.isoformat(), "status": row["status"], "id": out[0]["id"] if out else None}))


def main():
    args = sys.argv[1:]
    if not args or args[0] not in ("make", "schedule"):
        raise SystemExit(__doc__)
    day = dt.datetime.now(DUBAI).date()
    if "--date" in args:
        day = dt.date.fromisoformat(args[args.index("--date") + 1])
    if args[0] == "make":
        cmd_make(day, "--dry-run" in args)
    else:
        cmd_schedule(args[1], day)


if __name__ == "__main__":
    main()
