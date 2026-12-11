"""
Learning loop for film Reels: after every Reel, look at how people watched it, find where they lost interest, and
steer the next one. Plain code, no AI, run by autopilot.py before each day's Reel.

1. Each posted Reel is matched to its script (social_posts.video_url ends in <slug>.mp4) and its timeline: when each
   scene starts and ends, what it showed, which join led into it and how much moved on screen (make.py writes these).
2. Instagram's numbers (social_metrics, 72 h reading first) say where the average viewer left: the average watch time
   lands inside one scene, and the skip rate says how many left in the first 3 seconds.
3. Every choice the Reel made (concept, world, typeface, type treatment, camera, joins, subjects, hook type) gets a score
   from those Reels; the next direction leans toward what held people, without repeating what recent Reels used.
4. Rules follow from where people leave: hooks that lose people get shorter and faster, middles that lose people get
   shorter Reels, a subject or join that keeps being where people leave is rested.

Writes learning.json (read by direction.py and autopilot.py) and docs/instagram/reel-analysis.md (for Shuaib).
"""
import datetime as dt
import json
import math
import os
import re
import urllib.parse

AXES = ["concept", "world", "face", "type", "camera", "offer", "ending", "hook_type", "subject", "join"]


def _ratio(x):
    """Skip rate comes as a percentage (45.2); keep it as 0-1."""
    if x is None:
        return None
    x = float(x)
    return x / 100 if x > 1 else x


def gather(sb, scripts_dir, days=60):
    """Posted Reels with their script, timeline and best reading of the numbers."""
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).isoformat()
    posts = sb("social_posts?" + urllib.parse.urlencode([("select", "id,video_url,scheduled_at"), ("format", "eq.reel"),
                                                         ("scheduled_at", f"gte.{since}"), ("order", "scheduled_at.desc"), ("limit", "60")])) or []
    if not posts:
        return []
    ids = ",".join(p["id"] for p in posts)
    cols = "post_id,age_bucket,reach,views,likes,comments,saves,shares,avg_watch_ms,skip_rate,total_watch_ms"
    try:
        rows = sb("social_metrics?" + urllib.parse.urlencode([("select", cols), ("platform", "eq.instagram"), ("post_id", f"in.({ids})")])) or []
    except Exception:  # before the retention columns exist
        rows = sb("social_metrics?" + urllib.parse.urlencode([("select", cols.replace(",skip_rate,total_watch_ms", "")), ("platform", "eq.instagram"), ("post_id", f"in.({ids})")])) or []
    best = {}
    for r in rows:   # 72 h is the fair comparison; use 168 or 24 only when 72 isn't in yet
        rank = {72: 3, 168: 2, 24: 1}.get(r.get("age_bucket"), 0)
        if rank > best.get(r["post_id"], ({}, 0))[1]:
            best[r["post_id"]] = (r, rank)
    out = []
    for p in posts:
        m = best.get(p["id"], (None, 0))[0]
        slug = re.sub(r"\.mp4.*$", "", os.path.basename(str(p.get("video_url") or "")))
        path = os.path.join(scripts_dir, f"{slug}.json")
        if not m or not slug:
            continue
        # older Reels have no timeline: they still say whether the hook held (average watch), not which scene lost people
        spec = json.load(open(path)) if os.path.exists(path) else {}
        out.append({"slug": slug, "date": str(p.get("scheduled_at", ""))[:10], "spec": spec, "m": m})
    return out


def analyse(item):
    """Where the average viewer left this Reel, and why we think so."""
    spec, m = item["spec"], item["m"]
    if not spec.get("timeline"):
        W, skip = (m.get("avg_watch_ms") or 0) / 1000, _ratio(m.get("skip_rate"))
        hook = (skip is not None and skip >= .5) or W < 3
        return {"slug": item["slug"], "date": item["date"], "seconds": None, "watch": round(W, 1), "held": None, "skip": None if skip is None else round(skip, 2),
                "reach": m.get("reach") or 0, "eng": 0, "where": "hook" if hook else "unknown", "drop_scene": 0, "drop_kind": None, "drop_join": None,
                "drop_title": "", "reasons": ["lost in the first 3 s (older Reel, no scene timeline)" if hook else "older Reel, no scene timeline"],
                "score": None, "choices": {}}
    tl = spec["timeline"]
    D = tl["seconds"]
    W = (m.get("avg_watch_ms") or 0) / 1000
    skip = _ratio(m.get("skip_rate"))
    reach = m.get("reach") or m.get("views") or 0
    eng = 1000 * ((m.get("shares") or 0) * 3 + (m.get("saves") or 0) * 3 + (m.get("comments") or 0) * 2 + (m.get("likes") or 0)) / reach if reach else 0
    scenes = tl["scenes"]
    drop = next((i for i, s in enumerate(scenes) if s["start"] <= W < s["end"]), len(scenes) - 1)
    held = W / D if D else 0
    if (skip is not None and skip >= .5) or W < 3:
        where = "hook"
    elif held >= .8:
        where = "end"
    else:
        where = "middle"
    sc = scenes[drop]
    slow = sc.get("motion") is not None and sc["motion"] < .6 * (sum(s.get("motion", 0) for s in scenes) / max(1, len(scenes)))
    reasons = []
    if where == "hook":
        reasons.append(f"lost in the first 3 s ({'skip rate ' + format(skip, '.0%') if skip is not None else 'average watch ' + format(W, '.1f') + ' s'}): the opening didn't stop the scroll")
        words = len(str(scenes[0].get("say", "")).split())
        if words > 12:
            reasons.append(f"the hook line ran {words} words")
    elif where == "middle":
        reasons.append(f"average viewer left in scene {drop + 1} ({sc.get('kind')}, \"{sc.get('title', '')}\") at {W:.1f} s of {D:.0f} s")
        if slow:
            reasons.append("that scene moved less than the rest of the Reel")
        if sc["end"] - sc["start"] > 5:
            reasons.append(f"that scene held {sc['end'] - sc['start']:.1f} s")
    else:
        reasons.append("watched to the end")
    score = .5 * min(1, held / .6) + .3 * (1 - skip if skip is not None else min(1, W / 4)) + .2 * min(1, eng / 50)
    return {"slug": item["slug"], "date": item["date"], "seconds": round(D, 1), "watch": round(W, 1), "held": round(held, 2),
            "skip": None if skip is None else round(skip, 2), "reach": reach, "eng": round(eng, 1), "where": where, "drop_scene": drop,
            "drop_kind": sc.get("kind"), "drop_join": sc.get("join_in"), "drop_title": sc.get("title", ""), "reasons": reasons,
            "score": round(score, 3), "choices": choices(spec)}


def choices(spec):
    f = spec.get("film") or {}
    tl = spec.get("timeline") or {}
    kinds = [s.get("kind") for s in tl.get("scenes", [])[1:-2]]
    return {"concept": [f.get("concept")], "world": [(f.get("worlds") or [None])[-1]], "face": [f.get("face")], "type": [f.get("type")],
            "camera": [f.get("camera")], "offer": [f.get("offer")], "ending": [f.get("ending")], "hook_type": [spec.get("hook_type")],
            "subject": [k for k in kinds if k], "join": [s.get("join_in") for s in tl.get("scenes", [])[1:] if s.get("join_in")]}


def learn(analyses):
    """Scores per choice (shrunk toward the average so one Reel can't decide anything), and the rules in force."""
    if not analyses:
        return {"weights": {}, "rules": {}, "notes": "", "reels": []}
    scored = [a for a in analyses if a["score"] is not None]
    mean = sum(a["score"] for a in scored) / len(scored) if scored else 0
    k = 2.0
    weights = {}
    for axis in AXES:
        acc = {}
        for a in scored:
            for v in set(a["choices"].get(axis) or []):
                if v:
                    acc.setdefault(v, []).append(a["score"])
        weights[axis] = {v: round((sum(s) + mean * k) / (len(s) + k) - mean, 3) for v, s in acc.items()}
    # where people leave, as a pattern over the last 5 Reels
    last = analyses[:5]
    hook_lost = sum(a["where"] == "hook" for a in last)
    mid_lost = sum(a["where"] == "middle" for a in last)
    rules = {}
    if hook_lost >= max(2, math.ceil(len(last) / 2)):
        rules["hook_words"] = 10            # shorter first line
        rules["hook_type"] = "cuton"        # the hook's words land at once, no slow build
        rules["hook_first"] = True          # the cost is on screen from frame one
    held = [a["held"] for a in last if a["held"] is not None]
    if mid_lost >= 2 or (len(held) >= 2 and sum(held) / len(held) < .35 and mid_lost >= 1):
        rules["max_words"] = 65             # shorter Reels: fewer middle scenes, tighter lines
        rules["max_middle"] = 2
    drops = {}
    for a in analyses[:8]:
        if a["where"] == "middle" and a["drop_kind"]:
            drops[a["drop_kind"]] = drops.get(a["drop_kind"], 0) + 1
    seen = {}
    for a in analyses[:8]:
        for kd in a["choices"].get("subject", []):
            seen[kd] = seen.get(kd, 0) + 1
    rules["rest_subjects"] = sorted(kd for kd, n in drops.items() if n >= 2 and n / seen.get(kd, n) >= .5)
    notes = []
    for a in analyses[:3]:
        notes.append(f"- {a['date']} {a['slug']}: average watch {a['watch']}s" + (f" of {a['seconds']}s" if a["seconds"] else "")
                     + (f", {a['skip']:.0%} skipped in the first 3 s" if a["skip"] is not None else "") + f". " + "; ".join(a["reasons"]) + ".")
    if rules.get("hook_first"):
        notes.append("- Most recent Reels lose people in the hook. The first line must name a cost the viewer recognises in under 10 words, "
                     "and the hook scene's picture must show that cost from the first frame.")
    if rules.get("max_words"):
        notes.append(f"- People leave in the middle. Keep the voice to {rules['max_words']} words or fewer and at most {rules['max_middle']} middle scenes; every scene earns its place.")
    if rules.get("rest_subjects"):
        notes.append(f"- People kept leaving on these scenes, so they are rested: {', '.join(rules['rest_subjects'])}.")
    return {"weights": weights, "rules": rules, "notes": "WHAT VIEWERS DID WITH RECENT REELS (learn from it):\n" + "\n".join(notes) if notes else "",
            "reels": analyses, "updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes")}


def report(L, path):
    """docs/instagram/reel-analysis.md: every film Reel, where people left and why, and what changed because of it."""
    lines = ["# Reel analysis (written by the Reels autopilot before each Reel)", "",
             "Each posted film Reel matched to its scenes: where the average viewer left and what the next Reel changes.",
             f"Updated {L.get('updated', '')}. Numbers are the 72-hour reading where there is one.", "",
             "| Date | Reel | Length | Avg watch | Skipped in 3 s | Reach | Left at | Why |", "|---|---|---|---|---|---|---|---|"]
    for a in L.get("reels", []):
        at = {"hook": "hook", "end": "end", "unknown": "?"}.get(a["where"]) or f"scene {a['drop_scene'] + 1} ({a['drop_kind']})"
        lines.append(f"| {a['date']} | {a['slug']} | {str(a['seconds']) + 's' if a['seconds'] else ''} | {a['watch']}s | {'' if a['skip'] is None else format(a['skip'], '.0%')} | {a['reach']} | {at} | {'; '.join(a['reasons'])} |")
    lines += ["", "## Rules in force", ""]
    r = L.get("rules", {})
    if r.get("hook_first"):
        lines.append("- Hooks lose people: first line 10 words or fewer, the hook's words land at once, the cost on screen from frame one.")
    if r.get("max_words"):
        lines.append(f"- People leave in the middle: Reels capped at {r['max_words']} words and {r['max_middle']} middle scenes.")
    if r.get("rest_subjects"):
        lines.append(f"- Rested (people kept leaving on them): {', '.join(r['rest_subjects'])}.")
    if not any(r.get(k) for k in ("hook_first", "max_words", "rest_subjects")):
        lines.append("- None yet: not enough film Reels measured.")
    lines += ["", "## What held people best and worst so far", ""]
    for axis, ws in L.get("weights", {}).items():
        if len(ws) >= 2:
            top, bot = max(ws, key=ws.get), min(ws, key=ws.get)
            lines.append(f"- {axis}: best {top} ({ws[top]:+.2f}), worst {bot} ({ws[bot]:+.2f})")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write("\n".join(lines) + "\n")


def run(sb, scripts_dir, out_json, report_path):
    try:
        items = gather(sb, scripts_dir)
    except Exception as e:   # numbers are a bonus, never a blocker
        print(f"  learn: no numbers ({type(e).__name__}: {e})", file=__import__("sys").stderr)
        items = []
    L = learn([analyse(i) for i in items])
    json.dump(L, open(out_json, "w"), indent=2, ensure_ascii=False)
    report(L, report_path)
    return L


# ---------------------------------------------------------------- after the render: the timeline of the Reel itself
def timeline(spec, scenes, mp4):
    """Scene starts, kinds, joins and on-screen motion (mean frame change per scene), saved into the script."""
    import subprocess
    import numpy as np
    W, H, fps = 54, 96, 10
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", mp4, "-vf", f"fps={fps},scale={W}:{H},format=gray", "-f", "rawvideo", "-"],
                         capture_output=True).stdout
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, H, W).astype(np.int16) if raw else np.zeros((0, H, W))
    diff = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2)) if len(frames) > 1 else np.zeros(0)
    joins = (spec.get("film") or {}).get("joins") or []
    out, t = [], 0.0
    for i, sc in enumerate(scenes):
        d = sc["dur"] / 1000
        a, b = int(t * fps), max(int(t * fps) + 1, int((t + d) * fps))
        seg = diff[a:b]
        out.append({"beat": sc.get("beat"), "kind": (sc.get("ui") or {}).get("kind") or ("end" if sc.get("beat") == "cta" else "statement"),
                    "title": re.sub(r"\s+", " ", re.sub(r"[*_|]", " ", str(sc.get("title", "")))).strip(), "start": round(t, 2), "end": round(t + d, 2),
                    "join_in": joins[i - 1] if i and i - 1 < len(joins) else None, "motion": round(float(seg.mean()), 2) if len(seg) else None,
                    "say": next((s.get("say") for s in spec["scenes"] if s.get("title") == sc.get("title") and s.get("beat") == sc.get("beat")), None)})
        t += d
    return {"seconds": round(t, 2), "scenes": out}
