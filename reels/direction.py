"""
Directions for "film" Reels (film.html). No templates: every Reel gets its own direction, picked by plain code (no AI),
and no part of it repeats what the last few Reels did.

A direction is: a concept (the form the story takes), a world (ground, ink, accent), a typeface, a type treatment (how
words arrive), an idle camera, a different join for each cut, where the words sit against the picture, how the price
lands, how the film ends, and a shortlist of subjects (interface drawn on screen) that suit the product.
Gemini then writes the words and fills the subjects; check() refuses a script that leaves the direction.

Method from cinetic (github.com/Leonxlnx/cinetic, MIT): a story with a cost and a turn, one world, joins that carry the
subject, type as an event, real interface, no template tells (eyebrows, mono labels, glass, glowing orbs, vignettes).
"""
import json

CONCEPTS = {
    "before-after": "Two worlds. The hook scene shows the problem in a cold, muted world; from the second scene the fixed world "
                    "takes over (the code switches the colours on the cut). The same thing appears in both: the problem, then that thing fixed.",
    "one-task": "One real job from start to finish. Every middle scene moves the SAME thing one step on (the same enquiry, the same "
                "office, the same villa): first the cost, then each step of the fix acting on it, then the price.",
    "the-case": "An argument in short lines that overturns what the viewer assumes. Type leads: one middle scene is a bare "
                "statement (\"kind\": \"statement\", 2-5 punchy words), the other shows the one piece of proof as interface.",
    "a-day": "One working day is the spine: one middle scene uses \"kind\": \"day\" (3-4 moments with real-looking times), the other "
             "shows the moment that matters most up close.",
    "conversation": "A conversation is the spine: a message thread (\"kind\": \"chat\") between a customer and the business, where "
                    "the reply that comes fast is the turn. The hook is the cost of a slow reply.",
    "the-number": "One real number is the spine (a real price or the 14-day trial): one middle scene is \"kind\": \"number\" with that figure, "
                  "and the others say what the number buys. Only real prices from the playbook.",
    "one-sentence": "The titles of all scenes read in order make ONE sentence, a few words per scene (each title continues the last; "
                    "the last word of the sentence lands on the price scene). The voice can say more than the titles.",
}
# concepts that need a real number on screen only work for products with one
NUMBER = {"crm": ("199", "AED a month"), "crm-real-estate": ("399", "AED a month"), "websites": ("999", "AED")}

# what each product can show on screen (film.html SUBJ), best first
SUBJECTS = {
    "crm": ["pipeline", "notices", "chat", "flow", "checklist", "compare", "day"],
    "crm-real-estate": ["chat", "pipeline", "notices", "day", "compare", "flow"],
    "websites": ["site", "notices", "compare", "checklist", "chat"],
    "demo-website": ["site", "chat", "checklist", "compare"],
    "automation": ["flow", "notices", "chat", "day", "compare", "pipeline"],
    "network": ["coverage", "cabinet", "checklist", "compare", "day", "notices"],
    "cctv": ["lens", "notices", "checklist", "compare", "day"],
    "smart-home": ["controls", "day", "notices", "compare", "checklist"],
    "elv": ["cabinet", "checklist", "coverage", "compare", "day"],
}
SHAPES = {   # the data each subject takes (said to Gemini word for word)
    "statement": '{"kind": "statement"} (no picture: the title is performed large; 2-5 words)',
    "notices": '{"kind": "notices", "items": [3-4 x {"title": 1-3 words (who or which app), "body": 2-5 words, "when": "now"|"2m"|"1h"|"yesterday"}]}',
    "chat": '{"kind": "chat", "name": 1-3 word generic contact like "Marina buyer", "items": [2-4 x {"from": "them"|"us", "text": under 7 words}]}',
    "pipeline": '{"kind": "pipeline", "columns": [3 stage names, 1-2 words], "card": {"name": 1-3 words, "note": 1-3 words}, "done": the last column\'s word}',
    "site": '{"kind": "site", "name": the sample business, 1-2 words, "headline": 3-6 words, "button": 1-3 words, "result": 2-3 words like "New enquiry"}',
    "coverage": '{"kind": "coverage", "items": [4 room names, 1-2 words], "problem": 1-2 words like "Dead zones", "fix": 1-2 words like "Full coverage"}',
    "lens": '{"kind": "lens", "items": [4 camera names, 1-2 words], "event": 1-3 words like "Motion at gate"}',
    "controls": '{"kind": "controls", "room": 1-2 words, "scene": 1-2 words like "Good night", "items": [3-5 x {"label": 1-2 words, "on": true|false}]}',
    "cabinet": '{"kind": "cabinet", "items": [3 cable labels, 1-2 words each]}',
    "flow": '{"kind": "flow", "items": [3-4 steps, 2-3 words each, the first is the trigger, the last is the result]}',
    "number": '{"kind": "number", "value": "199"|"399"|"999"|"14", "unit": 1-3 words like "AED a month"} (the title says what the number buys)',
    "checklist": '{"kind": "checklist", "title": 1-3 words, "items": [3-4 x 2-3 words]}',
    "day": '{"kind": "day", "items": [3-4 x {"time": "9:00", "label": 2-4 words}]}',
    "compare": '{"kind": "compare", "before": [3 x 2-4 words], "after": [3 x 2-4 words], "beforeLabel": 1-2 words, "afterLabel": 1-3 words}',
}
WORLDS = ["obsidian", "paper", "forest", "navy", "chalk", "tide"]   # obsidian is the house look; the others rotate in
FACES = ["grotesk", "jakarta", "inter"]
TYPES = ["rise", "cuton", "tint", "sweep", "decode", "stack", "type", "scale"]
CAMERAS = ["push", "drift", "rise", "tilt", "pull"]
JOINS = ["dive", "iris", "whip", "shove", "blocks", "stack", "line", "morph", "cut"]
OFFERS = ["tag", "receipt", "stamp"]
ENDINGS = ["rise", "draw", "drop"]


import math

W = {}   # learned weights per axis (learn.py), set by pick()


def _fresh(options, recent, keep, rng, axis=None):
    """An option not used in the last `keep` Reels, leaning toward what held viewers (learn.py) but still exploring."""
    pool = [o for o in options if o not in recent[-keep:]] or [o for o in options if o != (recent[-1] if recent else None)] or list(options)
    ws = W.get(axis) or {}
    if not ws or rng.random() < .25:   # a quarter of the time, try anything fresh: new ideas need a chance to prove themselves
        return rng.choice(pool)
    p = [math.exp(4 * ws.get(o, 0)) for o in pool]
    r, acc = rng.random() * sum(p), 0
    for o, w in zip(pool, p):
        acc += w
        if r <= acc:
            return o
    return pool[-1]


def pick(product, rot, rng, learned=None):
    """The direction for today's Reel. rot["recent_films"] holds the last directions (see remember()); learned is learn.py's output."""
    global W
    learned = learned or {}
    W = learned.get("weights") or {}
    rules = learned.get("rules") or {}
    past = rot.get("recent_films", [])
    col = lambda k: [p.get(k) for p in past]
    concepts = [c for c in CONCEPTS if (c != "the-number" or product in NUMBER) and (c != "conversation" or "chat" in SUBJECTS[product])
                and (c != "a-day" or "day" in SUBJECTS[product])]
    concept = _fresh(concepts, col("concept"), 4, rng, "concept")
    world = _fresh(WORLDS, [p.get("worlds", [None])[-1] for p in past], 2, rng, "world")
    used_joins = [j for p in past[-2:] for j in p.get("joins", [])[:3]]
    order = [j for j in JOINS if j not in used_joins and j != "cut"] + [j for j in JOINS if j in used_joins and j != "cut"]
    head, tail = order[:5], order[5:]
    jw = W.get("join") or {}
    head.sort(key=lambda j: -(jw.get(j, 0) + rng.random() * .15))   # joins that held people first, shuffled a little
    joins = head + tail
    joins.insert(rng.randrange(1, 4), "cut")   # one hard cut, never first
    rest = set(rules.get("rest_subjects") or [])
    subjects = [k for k in SUBJECTS[product] if k not in rest] or SUBJECTS[product][:]
    last = {k for p in past[-2:] for k in p.get("subjects", [])}
    sw = W.get("subject") or {}
    subjects = sorted(subjects, key=lambda k: (k in last, -sw.get(k, 0)))
    short = subjects[:3]
    if concept == "a-day" and "day" not in short:
        short = ["day"] + short[:2]
    if concept == "conversation" and "chat" not in short:
        short = ["chat"] + short[:2]
    if concept == "the-number":
        short = ["number"] + short[:2]
    if concept == "the-case":
        short = ["statement"] + short[:2]
    comps = [rng.choice(["top", "low"]) for _ in range(6)]
    return {
        "seed": f"{product}-{rng.random():.6f}",
        "concept": concept,
        "worlds": ["mess", world] if concept == "before-after" else [world],
        "turn": 1 if concept == "before-after" else None,
        "face": _fresh(FACES, col("face"), 1, rng, "face"),
        "type": _fresh(TYPES, col("type"), 3, rng, "type"),
        "camera": _fresh(CAMERAS, col("camera"), 2, rng, "camera"),
        "joins": joins,
        "comps": comps,
        "offer": _fresh(OFFERS, col("offer"), 1, rng, "offer"),
        "ending": _fresh(ENDINGS, col("ending"), 1, rng, "ending"),
        "opening": rng.choice(["scale", None]),
        "align": rng.choice(["left", "center"]),
        "subjects": short,
        "hookTreat": rules.get("hook_type"),            # when hooks lose people, the hook's words land at once
        "rules": {k: rules[k] for k in ("hook_words", "max_words", "max_middle", "hook_first") if k in rules},
    }


def remember(rot, direction):
    rot["recent_films"] = (rot.get("recent_films", []) + [{k: v for k, v in direction.items() if k != "rules"}])[-8:]


def prompt_block(direction, product):
    """The part of the Gemini prompt that describes this Reel's direction and the subjects it may use."""
    kinds = direction["subjects"]
    num = NUMBER.get(product)
    return f"""THIS REEL'S DIRECTION (decided by code so no two Reels look alike; follow it exactly):
- concept: {direction['concept']}: {CONCEPTS[direction['concept']]}
{f'- the real number for this product: {num[0]} ({num[1]})' if direction['concept'] == 'the-number' and num else ''}
- the middle scenes ("solution"/"show") use only these kinds, each at most once: {', '.join(kinds)}
- the hook scene shows the cost: either a bare statement (no "ui") or one of: {', '.join(k for k in kinds if k not in ('number', 'statement'))},
  and then a DIFFERENT kind from every middle scene (each kind appears once in the whole Reel)
{f"- the hook line (the first scene's say) is {direction['rules']['hook_words']} words or fewer: recent Reels lost viewers in the first 3 seconds" if (direction.get('rules') or {}).get('hook_words') else ''}
- the proof scene: "ui": {{"kind": "offer", "offer": a real price like "AED 199/month" or "Free site survey", "pills": [3-4 short true facts]}}
- the cta scene: {{"beat": "cta", "end": {{"line": "Software. Data. Network. Security.", "cta": a share ask under 6 words, "url": "zenstaxit.net", "locations": "Ajman • Dubai • Sharjah"}}, "say": "..."}}

THE KINDS (use exactly these shapes):
{chr(10).join(f'- {k}: {SHAPES[k]}' for k in kinds if k in SHAPES)}

WORDS ON SCREEN:
- "title": 2-5 words, sentence case, no full stop, "|" breaks the line, *word* marks the ONE accent word (at most one per title).
- No eyebrows, no labels above titles, no ALL CAPS, no emoji. Every label in the interface is short and real-sounding
  (generic UAE examples like "Marina buyer", "Al Nahda office"); never lorem, never invented figures or results."""


def check(spec, direction):
    """Refuse a script that leaves its direction or would draw badly."""
    scenes = spec.get("scenes", [])
    mids = scenes[1:-2]
    rules = direction.get("rules") or {}
    if rules.get("hook_words") and len(str(scenes[0].get("say", "")).split()) > rules["hook_words"]:
        raise SystemExit(f"The hook line has {len(str(scenes[0].get('say', '')).split())} words; recent Reels lost people in the hook, so keep it to {rules['hook_words']} or fewer.")
    if rules.get("max_words") and sum(len(str(sc.get("say", "")).split()) for sc in scenes) > rules["max_words"]:
        raise SystemExit(f"The voice is too long; people have been leaving mid-Reel, so keep it to {rules['max_words']} words or fewer.")
    if rules.get("max_middle") and len(mids) > rules["max_middle"]:
        raise SystemExit(f"Use at most {rules['max_middle']} middle scenes; people have been leaving mid-Reel.")
    if rules.get("hook_first") and not (scenes[0].get("ui") or {}).get("kind") and not scenes[0].get("title"):
        raise SystemExit("The hook needs a title on screen from the first frame.")
    allowed = set(direction["subjects"])
    seen = []
    for sc in mids:
        ui = sc.get("ui") or {}
        k = ui.get("kind")
        if k not in allowed:
            raise SystemExit(f"Scene \"{sc.get('title')}\" uses kind \"{k}\"; this Reel's middle scenes may only use: {', '.join(sorted(allowed))}.")
        if k in seen:
            raise SystemExit(f"Kind \"{k}\" is used twice; use each kind at most once so every scene looks different.")
        seen.append(k)
        _shape(sc, ui)
    hook = scenes[0].get("ui") or {}
    if hook.get("kind") in seen or (hook.get("kind") and hook["kind"] not in allowed and hook["kind"] != "statement"):
        scenes[0].pop("ui", None); hook = {}   # repaired: the hook becomes a bare statement rather than repeat a scene
    if hook.get("kind") and hook["kind"] != "statement":
        if hook["kind"] not in allowed or hook["kind"] in seen:
            raise SystemExit(f"The hook's kind \"{hook['kind']}\" must be one of {', '.join(sorted(allowed))} and not repeat a middle scene's kind.")
        _shape(scenes[0], hook)
    for sc in scenes[:-1]:
        t = str(sc.get("title", ""))
        words = len(t.replace("|", " ").replace("*", "").split())
        if sc.get("beat") != "proof" and not 1 <= words <= 6:
            raise SystemExit(f"Title \"{t}\" has {words} words; titles are 2-5 words.")
        if t.count("*") > 2:
            raise SystemExit(f"Title \"{t}\" has more than one accent word.")
        if t.rstrip().endswith("."):
            raise SystemExit(f"Title \"{t}\" ends with a full stop; drop it.")
        if t.isupper() and len(t) > 3:
            raise SystemExit(f"Title \"{t}\" is in capitals; use sentence case.")
    proof = scenes[-2].get("ui") or {}
    if proof.get("kind") != "offer":
        scenes[-2]["ui"] = {"kind": "offer", **proof}
    for key in ("voice", "music", "look", "voiceover_file"):
        spec.pop(key, None)


def _need(cond, msg):
    if not cond:
        raise SystemExit(msg)


def _shape(sc, ui):
    k, it = ui.get("kind"), ui.get("items") or []
    name = f"The \"{k}\" in scene \"{sc.get('title')}\""
    short = lambda s, n: len(str(s).split()) <= n
    if k == "notices":
        _need(3 <= len(it) <= 4 and all(isinstance(x, dict) and x.get("title") and x.get("body") for x in it), f"{name} needs 3-4 items {{title, body, when}}.")
        _need(all(short(x["body"], 6) for x in it), f"{name}: each body is 2-5 words.")
    elif k == "chat":
        _need(2 <= len(it) <= 4 and all(isinstance(x, dict) and x.get("text") for x in it), f"{name} needs 2-4 messages {{from, text}}.")
        _need(all(short(x["text"], 8) for x in it), f"{name}: each message is under 8 words.")
    elif k == "pipeline":
        _need(len(ui.get("columns") or []) == 3 and (ui.get("card") or {}).get("name"), f"{name} needs \"columns\": [3] and \"card\": {{name, note}}.")
    elif k == "site":
        _need(ui.get("headline") and ui.get("button") and short(ui["headline"], 7), f"{name} needs name, headline (3-6 words), button.")
    elif k in ("coverage", "lens"):
        _need(3 <= len(it) <= 4, f"{name} needs 3-4 short names in items.")
    elif k == "controls":
        _need(3 <= len(it) <= 5, f"{name} needs 3-5 items {{label, on}}.")
    elif k == "cabinet":
        _need(len(it) == 3, f"{name} needs exactly 3 cable labels.")
    elif k == "flow":
        _need(3 <= len(it) <= 4 and all(short(x if isinstance(x, str) else x.get("label", ""), 4) for x in it), f"{name} needs 3-4 steps of 2-3 words.")
    elif k == "number":
        _need(str(ui.get("value")) in ("199", "399", "999", "149", "14"), f"{name}: the value must be a real figure (199, 399, 999, 149 or 14).")
    elif k == "checklist":
        _need(3 <= len(it) <= 4, f"{name} needs 3-4 items.")
    elif k == "day":
        _need(3 <= len(it) <= 4 and all(isinstance(x, dict) and x.get("time") and x.get("label") for x in it), f"{name} needs 3-4 items {{time, label}}.")
    elif k == "compare":
        _need(len(ui.get("before") or []) == 3 and len(ui.get("after") or []) == 3, f"{name} needs 3 \"before\" and 3 \"after\" lines.")


def example():
    return json.dumps({"script": {"slug": "office-wifi-dead-zones", "formula": "director", "style": "film", "format": "before-after", "product": "network",
        "concept": "The meeting room Wi-Fi drops every call; a survey finds the dead zones and fixes them.", "pillar": "service", "scenes": [
        {"beat": "hook", "title": "Your calls drop|in *one room*", "say": "If your calls keep dropping in the same room, the problem isn't your internet.",
         "ui": {"kind": "coverage", "items": ["Reception", "Meeting", "Office", "Pantry"], "problem": "Dead zones", "fix": "Full coverage"}},
        {"beat": "solution", "title": "Every cable|*has a name*", "say": "We map the signal, then rebuild the cabinet so every cable is labelled.",
         "ui": {"kind": "cabinet", "items": ["Meeting room", "Reception", "CCTV"]}},
        {"beat": "show", "title": "Tested before|*we leave*", "say": "And we test every room before we leave.",
         "ui": {"kind": "checklist", "title": "Site survey", "items": ["Signal mapped", "Cables labelled", "Speed tested"]}},
        {"beat": "proof", "title": "Start with a survey", "say": "The site survey is free.",
         "ui": {"kind": "offer", "offer": "Free site survey", "pills": ["Fixed price", "Same week", "Ajman, Dubai, Sharjah"]}},
        {"beat": "cta", "say": "Send this to whoever runs your office.", "end": {"line": "Software. Data. Network. Security.", "cta": "Send this to your office manager",
         "url": "zenstaxit.net", "locations": "Ajman • Dubai • Sharjah"}}]}}, ensure_ascii=False)
