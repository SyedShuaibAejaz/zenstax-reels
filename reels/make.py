"""
Makes a finished ZenStax Reel (1080x1920, 30fps, voiceover + music) from a script JSON.

  python3 scripts/reels/make.py scripts/reels/scripts/<slug>.json

Script format:
  { "slug": "...", "voice": "am_michael", "scenes": [ { "type": "hook|point|stat|list|cta",
    "say": "what the voice reads", "title": "...", "kicker": "...", "body": "...", "number": "...",
    "items": [...], "button": "..." } ] }

Writes public/reels/<slug>.mp4 and public/reels/<slug>.jpg (cover).
Voice: Kokoro (Apache-2.0), run locally. Set KOKORO_DIR to the folder holding
kokoro-v1.0.onnx and voices-v1.0.bin (from github.com/thewh1teagle/kokoro-onnx releases).
Music: generated here by music.py, so there is nothing to license.
"""
import json
import os, re, subprocess, sys, tempfile
import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "../.."))
SR = 24000
GAP = 0.45  # seconds of breathing room after each scene's line

# How brand words and abbreviations should be read. Kokoro's own pronouncer (misaki) handles normal English
# far better than espeak; anything it doesn't know is listed here, and make.py stops if it meets an unknown word.
SAY_AS = {
    "ZenStax": "Zen Stacks", "ZENSTAX": "Zen Stacks", "zenstax": "Zen Stacks",
    "AED": "dirhams", "WEB": "web", "HELLO": "hello", "QUOTE": "quote", "WIFI": "Wi-Fi",
    "SIRA": "Sira", "NVR": "N V R", "ELV": "E L V", "MEP": "M E P", "ERP": "E R P",
}
_G2P = {}


def phonemes(text, british):
    """Text to Kokoro phonemes with misaki (Kokoro's own pronouncer), after the SAY_AS fixes."""
    # pip install misaki num2words spacy (misaki downloads its small English model on first use)
    import espeakng_loader
    from phonemizer.backend.espeak.wrapper import EspeakWrapper
    from misaki import en, espeak
    if british not in _G2P:
        # Words misaki doesn't know fall back to espeak (bundled with kokoro-onnx), one word at a time.
        EspeakWrapper.set_library(espeakng_loader.get_library_path())
        EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
        _G2P[british] = en.G2P(trf=False, british=british, fallback=espeak.EspeakFallback(british=british))
    text = re.sub(r"\bAED\s*([\d,]+)", r"\1 dirhams", text)  # "AED 120" is said "120 dirhams"
    for word, said in SAY_AS.items():
        text = re.sub(rf"(?<![\w-]){re.escape(word)}(?![\w-])", said, text)
    ps, tokens = _G2P[british](text)
    guessed = [t.text for t in tokens if getattr(t, "rating", None) is not None and t.rating < 3]
    if guessed:
        print(f"  pronunciation guessed for {guessed}: listen, and add to SAY_AS if wrong", file=sys.stderr)
    return ps


def trim(a, floor=0.01):
    """Cuts the silence Kokoro leaves before and after a line, so word timings line up."""
    loud = np.where(np.abs(a) > floor)[0]
    return a[max(0, loud[0] - 600): loud[-1] + 1200] if len(loud) else a


def word_times(text, lead, length):
    """
    Estimates when each word is spoken: time is shared out by word length, with extra room
    for the pauses Kokoro makes at commas and full stops. Close enough for captions.
    """
    ws = text.split()
    weight = [len(w.strip(".,!?;:")) + 1.5 + (5 if w[-1] in ".!?" else 3 if w[-1] in ",;:" else 0) for w in ws]
    unit, t, out = length / sum(weight), lead, []
    for w, wt in zip(ws, weight):
        speak = (len(w.strip(".,!?;:")) + 1.5) * unit
        out.append({"w": w, "s": round(t * 1000), "e": round((t + speak) * 1000)})
        t += wt * unit
    return out


_WHISPER = None


def _whisper():
    """faster-whisper (MIT) base.en on CPU, loaded once. None if it isn't installed or the model can't be fetched."""
    global _WHISPER
    if _WHISPER is None:
        try:
            from faster_whisper import WhisperModel  # pip install faster-whisper
            _WHISPER = WhisperModel(os.environ.get("REEL_WHISPER_MODEL", "base.en"), device="cpu", compute_type="int8")
        except Exception as e:  # not installed, or huggingface.co not reachable: captions fall back to estimates
            print(f"  word timing: faster-whisper not used ({type(e).__name__})", file=sys.stderr)
            _WHISPER = False
    return _WHISPER or None


def _norm(w):
    return re.sub(r"[^a-z0-9]", "", w.lower())


def snap_words(script_words, heard, lead):
    """
    Puts the script's own words (exact spelling, prices, brand names) on the times they were heard.
    heard = [(word, start_s, end_s)]. Matching is letter by letter, so split or joined words still line up
    ("ZEN STACK CR M" ~ "ZenStax CRM", "PIPE LINE" ~ "pipeline", "inquiry" ~ "enquiry"). Words with no matched
    letters are spread evenly between their neighbours. Returns None if under 60% of the letters matched.
    """
    import difflib
    H, ht = [], []  # heard letters and the time each one is said (spread across its word)
    for w, s0, s1 in heard:
        n = _norm(w)
        for k, ch in enumerate(n):
            H.append(ch)
            ht.append(s0 + (s1 - s0) * (k + 0.5) / len(n))
    S, owner = [], []  # script letters and which word each belongs to
    for i, w in enumerate(script_words):
        for ch in _norm(w):
            S.append(ch)
            owner.append(i)
    if not S or not H:
        return None
    hits = [[] for _ in script_words]
    matched = 0
    for blk in difflib.SequenceMatcher(None, S, H, autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            hits[owner[blk.a + k]].append(ht[blk.b + k])
        matched += blk.size
    if matched / len(S) < 0.6:
        return None
    times = [(min(h), max(h)) if h else None for h in hits]
    # Keep times in order (a stray letter match can't pull a word backwards).
    last = -1.0
    for i, t in enumerate(times):
        if t is not None:
            if t[0] < last:
                times[i] = None
            else:
                last = t[1]
    line_start, line_end = heard[0][1], heard[-1][2]
    i = 0
    while i < len(times):
        if times[i] is not None:
            i += 1
            continue
        j = i
        while j < len(times) and times[j] is None:
            j += 1
        t0 = times[i - 1][1] if i > 0 else line_start
        t1 = times[j][0] if j < len(times) else line_end
        step = max(t1 - t0, 0.0) / (j - i)
        for k in range(i, j):
            times[k] = (t0 + (k - i) * step, t0 + (k - i + 1) * step)
        i = j
    # A word's highlight ends 0.15 s before the next word lights up: ad.html fades it out over 120 ms and lights the next
    # 30 ms early, and two words scaled up at once close the space between them ("isserious").
    out = []
    for k, (w, (s0, s1)) in enumerate(zip(script_words, times)):
        nxt = times[k + 1][0] - 0.15 if k + 1 < len(times) else s1 + 0.25
        out.append({"w": w, "s": round((lead + s0) * 1000), "e": round((lead + max(min(nxt, s1 + 0.25), s0 + 0.08)) * 1000)})
    return out


ASR_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-zipformer-en-2023-06-26.tar.bz2"
ASR_DIR = os.environ.get("REEL_ASR_DIR", os.path.expanduser("~/.cache/zenstax/sherpa-onnx-zipformer-en-2023-06-26"))
_SHERPA = None


def _sherpa():
    """
    sherpa-onnx (Apache-2.0) English zipformer on CPU, loaded once. The model comes from a GitHub release (reachable
    where huggingface.co isn't) and is cached in ~/.cache/zenstax. None if sherpa-onnx isn't installed or it can't load.
    """
    global _SHERPA
    if _SHERPA is None:
        try:
            import sherpa_onnx  # pip install sherpa-onnx
            if not os.path.exists(os.path.join(ASR_DIR, "tokens.txt")):
                os.makedirs(os.path.dirname(ASR_DIR), exist_ok=True)
                tar = ASR_DIR + ".tar.bz2"
                subprocess.run(["curl", "-sSLf", "--max-time", "600", "-o", tar, ASR_URL], check=True)
                subprocess.run(["tar", "xjf", tar, "-C", os.path.dirname(ASR_DIR)], check=True)
                os.remove(tar)
            f = lambda n: os.path.join(ASR_DIR, n)
            _SHERPA = sherpa_onnx.OfflineRecognizer.from_transducer(
                encoder=f("encoder-epoch-99-avg-1.int8.onnx"), decoder=f("decoder-epoch-99-avg-1.onnx"),
                joiner=f("joiner-epoch-99-avg-1.int8.onnx"), tokens=f("tokens.txt"), num_threads=2)
        except Exception as e:
            print(f"  word timing: sherpa-onnx unavailable ({type(e).__name__}: {str(e)[:80]})", file=sys.stderr)
            _SHERPA = False
    return _SHERPA or None


def _to16k(a, sr):
    idx = np.round(np.arange(0, len(a), sr / 16000)).astype(int)
    return a[idx[idx < len(a)]].astype(np.float32)


def _heard_sherpa(a16):
    """[(word, start, end)] from sherpa-onnx tokens: a token starting with a space begins a new word."""
    r = _sherpa()
    if r is None or len(a16) < 0.3 * 16000:  # too short to recognise (the model errors on near-empty input)
        return None
    st = r.create_stream()
    st.accept_waveform(16000, a16)
    r.decode_stream(st)
    words = []
    for tok, t in zip(st.result.tokens, st.result.timestamps):
        if tok.startswith(" ") or not words:
            if tok.strip():
                words.append([tok.strip(), float(t), float(t) + 0.3])
        else:
            words[-1][0] += tok
    for i in range(len(words) - 1):
        words[i][2] = min(words[i][2], words[i + 1][1])  # a word ends where the next begins (or 0.3 s on)
    if words:
        words[-1][2] = min(words[-1][2], len(a16) / 16000)
    return [tuple(w) for w in words]


def _heard_whisper(a16, text):
    model = _whisper()
    if model is None:
        return None
    segs, _ = model.transcribe(a16, language="en", word_timestamps=True, beam_size=1, vad_filter=False, initial_prompt=text)
    return [(w.word.strip(), w.start, w.end) for sg in segs for w in (sg.words or [])]


def heard_times(text, a, lead, sr):
    """
    Real word times for one voice line (a = its audio at sr Hz), so the orange caption word moves with the voice:
    sherpa-onnx first, then faster-whisper if installed, then the old estimate (word_times).
    """
    a16 = _to16k(a, sr)
    for name, hear in (("sherpa-onnx", lambda: _heard_sherpa(a16)), ("faster-whisper", lambda: _heard_whisper(a16, text))):
        try:
            heard = hear()
        except Exception as e:
            print(f"  word timing: {name} failed on a line ({type(e).__name__})", file=sys.stderr)
            continue
        if heard:
            out = snap_words(text.split(), heard, lead)
            if out:
                return out
    print(f"  word timing: estimated for \"{text[:40]}...\"", file=sys.stderr)
    return word_times(text, lead, len(a) / sr)


FOOTAGE = os.environ.get("REEL_FOOTAGE", os.path.join(HERE, "footage"))


def cut_clips(scenes, out_dir):
    """
    Headless Chromium can't play MP4, so each scene's footage is cut into one JPEG per frame
    (30fps, cropped to the frame it sits in) and the page steps through them.
    Scene: "clip": { "src": "zx-cctv-rain.mp4", "from": 0, "frame": "full"|"card"|"phone"|"tablet", "tag": "..." }
    """
    for i, sc in enumerate(scenes):
        clip = sc.get("clip")
        if not clip:
            continue
        src = os.path.join(FOOTAGE, clip["src"])
        if not os.path.exists(src):
            print(f"warning: missing footage {src}, scene {i} renders without it", file=sys.stderr)
            sc.pop("clip")
            continue
        # Crop to the box the footage sits in: full screen, a card, or inside a phone/tablet frame.
        w, h = {"full": (1080, 1920), "phone": (604, 924), "tablet": (960, 600)}.get(clip.get("frame", "full"), (900, 1260))
        d = os.path.join(out_dir, str(i))
        os.makedirs(d, exist_ok=True)
        # Slow the clip down if it's shorter than the scene, so it never freezes.
        length = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", src], capture_output=True, text=True).stdout or 0)
        need = sc["dur"] / 1000
        start = clip.get("from", 0)
        stretch = max(1.0, need / max(length - start, 0.5))
        vf = f"setpts={stretch:.3f}*PTS,fps=30,scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(start), "-i", src, "-t", f"{need + 0.2:.2f}", "-vf", vf,
                        "-frames:v", str(int(need * 30) + 2), "-q:v", "3", os.path.join(d, "%05d.jpg")], check=True)
        clip["frames"] = len(os.listdir(d))


# The content formula every ZenStax Reel follows, one scene per beat, in this order:
# Hook -> Promise -> Value -> Open loop 1 -> Value -> Open loop 2 -> Value -> CTA.
FORMULA = ["hook", "promise", "value", "open_loop", "value", "open_loop", "value", "cta"]


# Ads (from 22 Nov 2026 the weekly Reels are ads, docs/instagram/reels-ads.md): one buyer, one product, one offer.
# hook -> (problem | solution | show) x3-5 -> offer -> cta, with at least one "show" beat (the product working on screen).
AD_MIDDLE = {"problem", "solution", "show"}


def check_ad_formula(spec):
    beats = [sc.get("beat") for sc in spec["scenes"]]
    mid = beats[1:-2]
    ok = (6 <= len(beats) <= 8 and beats[0] == "hook" and beats[-2:] == ["offer", "cta"]
          and all(b in AD_MIDDLE for b in mid) and "show" in mid)
    if not ok:
        raise SystemExit("An ad is: hook -> 3 to 5 of (problem, solution, show), with at least one show -> offer -> cta.\nGot:\n  "
                         + " -> ".join(str(b) for b in beats))
    if not spec["scenes"][-1].get("end"):
        raise SystemExit("The CTA beat must be the end card (\"end\": {...}).")


# Director Reels (Dec 2026, docs/instagram/director.md): hook -> 1-3 of (solution | show) -> proof -> cta, drawn by
# director.html (obsidian, glass card, springs, 3D heroes). Each middle scene shows one "ui" kind.
DIRECTOR_UI = {"alerts", "workflow", "bento", "chat", "checklist", "dashboard", "zoom", "paths", "screen", "core", "rack", "shield"}


# "film" style (film.html, Dec 2026): the same beats, drawn by a direction engine; each scene shows a statement or one
# subject drawn as real interface. autopilot.py gives every Reel its own concept, world, type, camera and joins.
FILM_UI = {"statement", "notices", "chat", "pipeline", "site", "coverage", "lens", "controls", "cabinet", "flow", "number",
           "checklist", "day", "compare", "offer"}


def check_director_formula(spec):
    beats = [sc.get("beat") for sc in spec["scenes"]]
    mid = beats[1:-2]
    if not (4 <= len(beats) <= 6 and beats[0] == "hook" and beats[-2:] == ["proof", "cta"] and all(b in ("solution", "show") for b in mid)):
        raise SystemExit("A director Reel is: hook -> 1 to 3 of (solution, show) -> proof -> cta.\nGot:\n  " + " -> ".join(str(b) for b in beats))
    kinds = FILM_UI if spec.get("style") == "film" else DIRECTOR_UI
    for sc in spec["scenes"][1:-2]:
        k = (sc.get("ui") or {}).get("kind")
        if k not in kinds:
            raise SystemExit(f"Scene \"{sc.get('title')}\" needs \"ui\": {{\"kind\": one of {', '.join(sorted(kinds))}, ...}}.")
    if not (spec["scenes"][-2].get("ui") or {}).get("pills"):
        raise SystemExit("The proof scene needs \"ui\": {\"kind\": \"proof\", \"offer\": \"AED 199/month\" or a free offer, \"pills\": [2-4 short facts]}.")
    if not spec["scenes"][-1].get("end"):
        raise SystemExit("The cta scene must have \"end\": {line, cta, url}.")


def check_formula(spec):
    if spec.get("formula") == "director":
        return check_director_formula(spec)
    if spec.get("formula") == "ad":
        return check_ad_formula(spec)
    beats = [sc.get("beat") for sc in spec["scenes"]]
    if beats != FORMULA:
        raise SystemExit(
            "This reel doesn't follow the formula. Scenes must be tagged, in order:\n  " + " -> ".join(FORMULA)
            + "\nGot:\n  " + " -> ".join(str(b) for b in beats))
    if not spec["scenes"][-1].get("end"):
        raise SystemExit("The CTA beat must be the end card (\"end\": {...}).")


ROTATION = os.path.join(HERE, "rotation.json")
MUSIC = os.path.join(HERE, "music")


def tracks():
    """The music library: scripts/reels/music/*.mp3 (royalty-free, see music/README.md), sorted for a stable order."""
    return sorted(f for f in os.listdir(MUSIC) if f.endswith(".mp3")) if os.path.isdir(MUSIC) else []


# Creative formats (docs/instagram/reels-creative.md). A new script must name one, not one of the last 2 used.
FORMATS = {"myth-vs-fact", "pov", "before-after", "spot-the-mistake", "countdown", "day-in-the-life", "what-happens-when",
           "this-or-that", "behind-the-screen", "objection-flip", "screenshot-this"}


# Look packs in ad.html (LOOKS). A new Reel never reuses a look from the last few Reels.
LOOKS = ["studio", "blueprint", "bold", "paper", "kinetic", "signal", "flip", "swiss", "scatter"]


def is_ai_clip(src):
    """AI hook shots made in Google Flow live in footage/ai/ and are listed in index.json with "ai": true."""
    return src.startswith("ai/")


def check_clips(spec, rot):
    """
    Stock footage is a seasoning, not the meal: at most 1 stock clip per Reel, and none used in the last 4 Reels.
    On top of that, one AI hook shot (footage/ai/, made in Google Flow) may open the Reel, in the hook scene only.
    """
    ai = [(i, sc["clip"]["src"]) for i, sc in enumerate(spec["scenes"]) if sc.get("clip") and is_ai_clip(sc["clip"]["src"])]
    if len(ai) > 1 or any(i != 0 for i, _ in ai):
        raise SystemExit("An AI hook shot (footage/ai/) may only be used once, in the hook scene.")
    clips = [sc["clip"]["src"] for sc in spec["scenes"] if sc.get("clip") and not is_ai_clip(sc["clip"]["src"])]
    # "real" style Reels are built from real footage and real CRM screens, full-bleed: up to 4 different clips.
    if spec.get("style") == "real":
        clips = sorted(set(clips))
        if len(clips) > 4:
            raise SystemExit(f"A real-style Reel uses at most 4 different clips (this one has {len(clips)}).")
    elif len(clips) > 1:
        raise SystemExit(f"Use at most 1 stock clip per Reel (this one has {len(clips)}: {', '.join(clips)}). Draw the rest (docs/instagram/reels.md).")
    recent = {c for r in rot.get("recent_clips", [])[-4:] for c in r}
    clips += [src for _, src in ai]
    used = [c for c in clips if c in recent]
    if used:
        raise SystemExit(f"{', '.join(used)} was used in one of the last 4 Reels. Pick another clip or draw the scene.")
    return clips


def pick_look(rot):
    looks = rot.get("looks", LOOKS)
    avoid = set(rot.get("recent_looks", [])[-min(4, len(looks) - 1):])
    start = rot.get("next_look", 0)
    for k in range(len(looks)):
        cand = looks[(start + k) % len(looks)]
        if cand not in avoid:
            rot["next_look"] = (start + k + 1) % len(looks)
            return cand
    return looks[start % len(looks)]


# Content pillars (docs/instagram/reels-creative.md). "service" is the only one that sells; the others teach or show.
PILLARS = {"business-tips", "industry-spotlight", "behind-the-scenes", "myths-comparisons", "smart-home-life", "service"}


def check_pillar(spec, rot):
    p = spec.get("pillar")
    if p not in PILLARS:
        raise SystemExit(f"Set \"pillar\" to one of: {', '.join(sorted(PILLARS))} (see docs/instagram/reels-creative.md).")
    recent = rot.get("recent_pillars", [])[-2:]
    if p in recent:
        raise SystemExit(f"Pillar \"{p}\" was used in the last 2 Reels ({', '.join(recent)}). Pick another pillar.")


SLOP = os.path.join(ROOT, ".claude/skills/ig-human/slop.json")


def check_slop(spec):
    """Every word on screen and in the voice must sound like a person, not AI (ig-human's lexicon)."""
    if not os.path.exists(SLOP):
        return
    lex = json.load(open(SLOP))
    texts = []
    for sc in spec["scenes"]:
        texts += [sc.get("title", ""), sc.get("say", ""), sc.get("sub", "")]
        texts += [str(v) for v in (sc.get("end") or {}).values()]
    text = re.sub(r"[\[\]*|]", " ", "\n".join(t for t in texts if t))
    found = [w["find"] for w in lex.get("words", []) + lex.get("phrases", []) if re.search(rf"(?i)\b{re.escape(w['find'])}\b", text)]
    found += [s["name"] for s in lex.get("structures", []) if re.search(s["regex"], text)]
    found += [c["name"] for c in lex.get("typographic", []) if c["from"] in text and c["name"] in ("EM DASH", "EN DASH", "HORIZONTAL ELLIPSIS")]
    # Film-craft copy rules (Cinetic, MIT: taste-and-slop B2, B5): stock launch words, exclamation marks, long titles.
    found += [w for w in ("unleash", "reimagine", "supercharge", "next-gen", "AI-powered", "the future of", "magic", "introducing",
                          "game-changer", "revolutionary", "cutting-edge", "elevate", "unlock", "seamless")
              if re.search(rf"(?i)\b{re.escape(w)}\b", text) and w not in found]
    if "!" in text:
        found.append("exclamation marks")
    for sc in spec["scenes"]:
        words = re.sub(r"^\s*\d+\.\s*", "", re.sub(r"[\[\]*|]", " ", sc.get("title", ""))).split()
        if len(words) > 7:
            found.append(f"title over 7 words ({sc.get('title')})")
    if found:
        raise SystemExit("Reads like AI, rewrite these: " + "; ".join(found) + " (docs/instagram/reels-creative.md, Script craft).")


MAX_WORDS = 50   # about 25-27 seconds once pauses and beat-sync are added (44 words rendered at 26s; 90 words came out at 37-38s)
HOOK_WORDS = 8
MAX_AD_WORDS = 110  # story ads read by a Gemini voice at ~165 wpm: about 35-40 seconds (the reference reel ran 60s)


def check_length(spec):
    """Short wins: average watch was 3.7-6.2s, so new Reels aim for about 25 seconds (learnings.md)."""
    words = sum(len(sc.get("say", "").split()) for sc in spec["scenes"])
    hook = len(spec["scenes"][0].get("say", "").split())
    ad = spec.get("formula") in ("ad", "director")
    cap = MAX_AD_WORDS if ad else MAX_WORDS
    hook_cap = 16 if ad else HOOK_WORDS
    line_cap = 24 if ad else 10
    problems = []
    if words > cap:
        problems.append(f"the voice has {words} words; keep it to {cap} or fewer (about 25 seconds at a pace people can follow)")
    long_lines = [sc.get("say", "") for sc in spec["scenes"] if len(sc.get("say", "").split()) > line_cap]
    if long_lines:
        problems.append(f"scene lines over {line_cap} words are hard to follow: " + " | ".join(long_lines))
    if hook > hook_cap:
        problems.append(f"the hook's line has {hook} words; keep it to {hook_cap} or fewer so it lands fast")
    if problems:
        raise SystemExit("Too long: " + "; ".join(problems) + ". Cut words, not scenes (docs/instagram/reels.md).")


# What an ad can sell, and the real prices it may show (docs/company/playbook.md, section 2).
PRODUCTS = {"crm", "crm-real-estate", "websites", "demo-website", "automation", "network", "cctv", "smart-home", "elv"}
AD_FORMATS = {"demo", "offer", "problem-solution", "pov", "before-after", "objection-flip", "day-in-the-life", "us-vs-them",
              "myth-vs-fact", "countdown", "spot-the-mistake", "this-or-that", "what-happens-when"}
REAL_PRICES = {"999", "199", "149", "399", "499", "49", "299", "99", "79", "129"}  # CCTV AED 120/point withdrawn (playbook)


def check_ad(spec, rot):
    """An ad sells one real product with a real offer; never the same product as the last 2 Reels."""
    prod = spec.get("product")
    if prod not in PRODUCTS:
        raise SystemExit(f"Set \"product\" to one of: {', '.join(sorted(PRODUCTS))} (docs/instagram/reels-ads.md).")
    recent = rot.get("recent_products", [])[-2:]
    if prod in recent:
        raise SystemExit(f"Product \"{prod}\" was advertised in one of the last 2 Reels ({', '.join(recent)}). Pick another.")
    if spec.get("format") not in AD_FORMATS:
        raise SystemExit(f"Set \"format\" to one of the ad formats: {', '.join(sorted(AD_FORMATS))}.")
    if spec["format"] in rot.get("recent_formats", [])[-2:]:
        raise SystemExit(f"Format \"{spec['format']}\" was used in the last 2 Reels. Pick another.")
    texts = [str(v) for sc in spec["scenes"] for k, v in sc.items() if k in ("title", "say", "sub")]
    texts += [str(v) for sc in spec["scenes"] for v in (sc.get("end") or {}).values()]
    if spec.get("formula") == "director":
        texts += [json.dumps(sc.get("ui", {}), ensure_ascii=False) for sc in spec["scenes"]]
    blob = " ".join(texts)
    wrong = sorted({n.replace(",", "") for n in re.findall(r"AED\s*([\d,]+)", blob)} - REAL_PRICES)
    if wrong:
        raise SystemExit(f"Price(s) AED {', '.join(wrong)} are not in the playbook. Use real prices only.")
    offer = " ".join(str(spec["scenes"][-2].get(k, "")) for k in ("title", "say")) + " " + json.dumps(spec["scenes"][-2].get("ui", {}))
    if not re.search(r"(?i)AED|dirhams|free|trial", offer):
        raise SystemExit("The offer beat must name a real price or a free offer (free site survey, free demo website, 14-day trial).")


def check_format(spec, rot):
    fmt = spec.get("format")
    if fmt not in FORMATS:
        raise SystemExit(f"Set \"format\" to one of: {', '.join(sorted(FORMATS))} (see docs/instagram/reels-creative.md).")
    recent = rot.get("recent_formats", [])[-2:]
    if fmt in recent:
        raise SystemExit(f"Format \"{fmt}\" was used in the last 2 Reels ({', '.join(recent)}). Pick another one.")


def pick(spec, path):
    """
    Voice and music rotate so no two reels in a row sound alike. A script that already names its
    "voice"/"music" keeps them (re-renders sound the same); otherwise the next ones in rotation are
    written into the script and the counters in rotation.json move on.
    """
    rot = json.load(open(ROTATION))
    changed = False
    if not spec.get("voice") and spec.get("formula", True):
        # First render of a new script: check its creative format and remember it.
        if spec.get("formula") in ("ad", "director"):
            check_ad(spec, rot)
            spec.setdefault("pillar", "service")
            rot["recent_products"] = (rot.get("recent_products", []) + [spec["product"]])[-6:]
        else:
            check_format(spec, rot)
            check_pillar(spec, rot)
        spec.setdefault("vo", "continuous")  # new Reels: one flowing voiceover (see main)
        check_slop(spec)
        check_length(spec)
        clips = check_clips(spec, rot)
        rot["recent_pillars"] = (rot.get("recent_pillars", []) + [spec["pillar"]])[-6:]
        rot["recent_formats"] = (rot.get("recent_formats", []) + [spec["format"]])[-6:]
        rot["recent_clips"] = (rot.get("recent_clips", []) + [clips])[-6:]
        if not spec.get("look"):
            spec["look"] = pick_look(rot)
        rot["recent_looks"] = (rot.get("recent_looks", []) + [spec["look"]])[-6:]
    if not spec.get("voice"):
        spec["voice"] = rot["voices"][rot["next_voice"] % len(rot["voices"])]
        rot["next_voice"] = (rot["next_voice"] + 1) % len(rot["voices"])
        changed = True
    lib = tracks()
    if not spec.get("music") and lib:
        spec["music"] = lib[rot["next_track"] % len(lib)]
        rot["next_track"] = (rot["next_track"] + 1) % len(lib)
        changed = True
    if changed:
        json.dump(rot, open(ROTATION, "w"), indent=2)
        json.dump(spec, open(path, "w"), indent=2, ensure_ascii=False)
    return spec


def music_start(track):
    """Skips a quiet intro: starts where the track first reaches most of its typical loudness."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-t", "40", "-i", track, "-ac", "1", "-ar", "8000", "-f", "f32le", "-"], capture_output=True).stdout
    a = np.frombuffer(raw, dtype=np.float32)
    if len(a) < 8000 * 4:
        return 0.0
    rms = np.sqrt(np.convolve(a ** 2, np.ones(4000) / 4000, mode="valid"))[::800]  # 0.1s steps
    loud = np.where(rms > 0.7 * np.median(rms[rms > 0.01]) if (rms > 0.01).any() else rms > 0)[0]
    return round(max(0.0, loud[0] / 10 - 0.2), 1) if len(loud) else 0.0


def beat_grid(track, start):
    """
    Tempo and beat positions of the music (Prompt Motion rule: cut on the beat). Returns (period, phase) in seconds,
    measured from the start of the Reel, or None if the track has no clear beat.
    """
    sr, hop = 11025, 256
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-t", "45", "-i", track, "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True).stdout
    a = np.frombuffer(raw, dtype=np.float32)
    if len(a) < sr * 8:
        return None
    n = len(a) // hop
    env = np.sqrt((a[: n * hop].reshape(n, hop) ** 2).mean(axis=1))
    onset = np.maximum(0, np.diff(env, prepend=env[0]))
    onset -= onset.mean()
    fps = sr / hop
    lags = np.arange(int(fps * 60 / 180), int(fps * 60 / 70) + 1)  # 70-180 BPM
    ac = np.array([np.dot(onset[:-l], onset[l:]) for l in lags])
    if ac.max() <= 0:
        return None
    lag = lags[int(ac.argmax())]
    phase = max(range(lag), key=lambda o: onset[o::lag].sum())
    return lag / fps, phase / fps


def sfx_track(cues, n):
    """
    Synthesised UI sound (no files to license): an airy whoosh that peaks on each cut, a soft pitch-drop pop as each
    UI row lands (starting 2-3 frames before the visual), and a low hit under the offer. Deterministic (seeded noise).
    """
    out = np.zeros(n, dtype=np.float32)
    rng = np.random.default_rng(11)
    def put(sig, at):
        i = int(at * SR)
        if 0 <= i < n:
            j = min(n, i + len(sig)); out[i:j] += sig[: j - i]
    k = np.arange(int(0.42 * SR)) / SR
    noise = rng.standard_normal(len(k)).astype(np.float32)
    # whoosh: noise through a moving one-pole low-pass, swelling to the cut and falling away
    cutoff = 0.02 + 0.25 * np.sin(np.pi * k / k[-1]) ** 2
    y, w = 0.0, np.zeros_like(noise)
    for idx, x in enumerate(noise):
        y += cutoff[idx] * (x - y); w[idx] = y
    whoosh = (w * np.sin(np.pi * k / k[-1]) ** 1.5 * 0.22).astype(np.float32)
    kp = np.arange(int(0.09 * SR)) / SR
    pop = (0.16 * np.sin(2 * np.pi * (900 * kp - 2200 * kp ** 2)) * np.exp(-kp / 0.022)).astype(np.float32)
    kh = np.arange(int(0.5 * SR)) / SR
    hit = (0.18 * np.sin(2 * np.pi * 55 * kh) * np.exp(-kh / 0.16)).astype(np.float32)
    def vary(sig, ratio, gain):  # never play one sample identically twice (saas-animation sound rules): pitch + level
        idx = np.arange(0, len(sig) - 1, ratio)
        return (np.interp(idx, np.arange(len(sig)), sig) * gain).astype(np.float32)
    # hook impact: a sub drop + short air burst as the first headline lands (the 2-second window that keeps viewers)
    ki = np.arange(int(0.7 * SR)) / SR
    impact = (0.22 * np.sin(2 * np.pi * (70 * ki - 22 * ki ** 2)) * np.exp(-ki / 0.2)
              + 0.05 * rng.standard_normal(len(ki)) * np.exp(-ki / 0.03)).astype(np.float32)
    first = min((c["t"] for c in cues), default=0.3)
    put(impact, max(0.0, min(first, 0.6) - 0.02))
    # riser into the end card: filtered noise + rising tone that peaks on the last cut
    whs = [c["t"] for c in cues if c["type"] == "whoosh"]
    if whs:
        kr = np.arange(int(1.6 * SR)) / SR; ramp = (kr / kr[-1]) ** 2.2
        rn = rng.standard_normal(len(kr)).astype(np.float32); y, rz = 0.0, np.zeros_like(rn)
        for idx, x in enumerate(rn):
            y += (0.01 + 0.3 * ramp[idx]) * (x - y); rz[idx] = y
        riser = ((rz * 0.5 + 0.06 * np.sin(2 * np.pi * (220 * kr + 260 * kr ** 2))) * ramp * 0.35).astype(np.float32)
        put(riser, whs[-1] - 1.6)
    npop = nwh = 0
    for c in cues:
        if c["type"] == "whoosh":
            put(vary(whoosh, (0.92, 1.0, 1.08)[nwh % 3], (0.85, 1.0, 0.9)[nwh % 3]), c["t"] - 0.28); nwh += 1
        elif c["type"] == "pop":  # rows in one card climb in pitch, like a ratchet
            put(vary(pop, 0.94 + 0.06 * (npop % 5), 0.8 + 0.05 * (npop % 3)), c["t"] - 0.045); npop += 1
        elif c["type"] == "hit":
            put(hit, c["t"] - 0.03)
    return out


def cut_hits(n, cuts, gain=1.0):
    """A soft low thump and air on every scene change, under the voice (Prompt Motion: a hit on each scene change)."""
    out = np.zeros(n, dtype=np.float32)
    k = np.arange(int(0.35 * SR)) / SR
    hit = (0.10 * np.sin(2 * np.pi * 62 * k) * np.exp(-k / 0.11)
           + 0.025 * np.random.default_rng(7).standard_normal(len(k)) * np.exp(-k / 0.04)).astype(np.float32) * gain
    for c in cuts:
        i = int(c * SR)
        j = min(n, i + len(hit))
        if i < n:
            out[i:j] += hit[: j - i]
    return out


def legacy_vo(spec, tts, voice, grid):
    """Reels made before 22 Nov 2026: each scene waits for its line, then stretches to the next beat (kept so re-renders match)."""
    cum = 0.0
    parts, scenes = [], []
    for i, sc in enumerate(spec["scenes"]):
        audio, sr = tts.create(phonemes(sc["say"], voice.startswith("b")), voice=voice, speed=spec.get("speed", 1.0), is_phonemes=True)
        audio = trim(audio.astype(np.float32))
        lead = 0.35 if i == 0 else 0.25
        # Scenes with something to look at (cards, footage, the end card) get time to read it; a text-only beat (an open
        # loop) just needs its line said, so it stays short and the Reel keeps moving.
        busy = sc.get("cards") or sc.get("clip") or sc.get("end") or sc.get("kind")
        n_items = len(sc.get("items", [])) + len((sc.get("cards") or {}).get("items", []))
        min_dur = min(3.4, 2.6 + 0.2 * n_items) if busy else 1.9
        dur = max(min_dur, lead + len(audio) / sr + GAP)
        if grid:
            period, phase = grid
            end = cum + dur
            k = int(np.ceil((end - phase) / period - 1e-6))
            dur = phase + k * period - cum
        cum += dur
        clip = np.zeros(int(dur * SR), dtype=np.float32)
        a = audio[: len(clip) - int(lead * SR)]
        clip[int(lead * SR): int(lead * SR) + len(a)] = a
        parts.append(clip)
        timed = word_times(sc["say"], lead, len(audio) / sr)
        scenes.append({k: v for k, v in sc.items() if k != "say"} | {"dur": round(dur * 1000), "words": timed})
    tail = 0.8  # hold the last scene after the voice ends
    parts.append(np.zeros(int(tail * SR), dtype=np.float32))
    scenes[-1]["dur"] += round(tail * 1000)
    voice_track = np.concatenate(parts)
    return voice_track, scenes


# Continuous voiceover (22 Nov 2026). The lines run back to back like one read, with short natural pauses, and the
# picture cuts on the music beat nearest each line change instead of every scene waiting for a beat. Dead air between
# lines used to add up to 1-1.4s per cut, which made Reels feel like slides.
PAUSE = 0.42          # between lines: a real breath, so each line is understood before the next
PAUSE_HOOK = 0.6      # after the hook, so it lands
PAUSE_OFFER = 0.55    # before the price/offer and before the CTA
TARGET_WPM = 150      # speaking rate (pauses not counted); natural, easy to follow
SNAP = 0.24           # how far (s) a cut may move to land on a beat
DRAWN = {"coverage", "rack", "failover", "cctv", "timeline", "flow", "email", "wall3d", "pipeline", "tunnel", "orbit"}


def continuous_vo(spec, tts, voice, grid):
    sc_list = spec["scenes"]
    n = len(sc_list)
    # Pace: every Kokoro voice speaks at its own rate (Heart ~187 wpm, Puck ~212, Fable ~136 at speed 1). Read the lines
    # once, measure the words per minute, then set the speed so the voice talks at TARGET_WPM: clear on a first listen.
    ps = [phonemes(sc["say"], voice.startswith("b")) for sc in sc_list]
    words = sum(len(sc["say"].split()) for sc in sc_list)

    def read(speed):
        return [trim(tts.create(p, voice=voice, speed=speed, is_phonemes=True)[0].astype(np.float32)) for p in ps]

    lines = read(1.0)
    if "speed" in spec:
        lines = read(spec["speed"])
    else:
        wpm = words / (sum(len(a) for a in lines) / SR) * 60
        speed = float(np.clip(spec.get("wpm", TARGET_WPM) / wpm, 0.78, 1.0))
        print(f"  voice pace {wpm:.0f} wpm at speed 1.0 -> speed {speed:.2f}", file=sys.stderr)
        lines = read(speed)
    return layout(spec, lines, None, grid)


def layout(spec, lines, gaps, grid):
    """
    Lays the voice lines out in time and picks the cuts. gaps[i] = the natural pause after line i (from a one-take
    reading, e.g. Gemini); None = use the PAUSE rules.
    """
    sc_list = spec["scenes"]
    n = len(sc_list)
    starts, t = [], 0.25  # the hook's voice starts almost at once; its title is already on screen
    for i, a in enumerate(lines):
        sc = sc_list[i]
        # A scene with a card, clip or screen needs time to be read: hold it a little if its line is very short.
        # Drawn scenes animate a little story (dead zones appear, a line fails over), so they get the longest.
        kind = (sc.get("cards") or {}).get("kind")
        need = 3.0 if kind in DRAWN else 2.3 if (sc.get("cards") or sc.get("clip") or sc.get("kind")) else 1.3
        if sc.get("ui"):  # director scenes: UI pieces and 3D heroes need time to assemble and be read
            k = sc["ui"].get("kind")
            need = 5.0 if k in ("core", "rack", "shield") else 4.2 if k in ("zoom", "paths", "screen") else 3.6 if k in ("workflow", "bento") else 3.0
            if spec.get("style") == "film":  # film subjects tell a small story (a drag, a cascade, coverage filling in)
                need = {"statement": 2.2, "number": 2.8, "offer": 3.4, "pipeline": 3.6, "site": 3.8, "coverage": 3.8, "lens": 3.8,
                        "cabinet": 3.8, "compare": 3.4, "chat": 3.6, "day": 3.6}.get(k, 3.2)
        hold = max(0.0, need - len(a) / SR)
        starts.append(t)
        beat_next = sc_list[i + 1].get("beat") if i + 1 < n else None
        pause = PAUSE_HOOK if i == 0 else PAUSE_OFFER if beat_next in ("offer", "cta") else PAUSE
        if gaps is not None and i < n - 1:
            pause = min(max(gaps[i], 0.25), 0.9)  # keep the reader's own breath, within sensible bounds
        t += len(a) / SR + hold + pause
    end_voice = starts[-1] + len(lines[-1]) / SR
    total = end_voice + (2.2 if spec.get("formula") == "director" else 1.1)  # hold the end card after the last word (director: 2s+ for the CTA)
    # Cut points: just before the next line starts, moved onto the nearest beat when one is close.
    cuts = []
    for i in range(n - 1):
        want = starts[i + 1] - 0.05
        cut = want
        if grid:
            period, phase = grid
            b = phase + round((want - phase) / period) * period
            line_end = starts[i] + len(lines[i]) / SR
            if abs(b - want) <= SNAP and b >= line_end - 0.05 and b <= starts[i + 1] + 0.18:
                cut = b
        cuts.append(max(cut, (cuts[-1] if cuts else 0) + 0.9))
    bounds = [0.0] + cuts + [total]
    voice_track = np.zeros(int(total * SR) + 1, dtype=np.float32)
    scenes = []
    for i, sc in enumerate(sc_list):
        a = lines[i]
        j = int(starts[i] * SR)
        voice_track[j: j + len(a)] += a[: len(voice_track) - j]
        lead = starts[i] - bounds[i]  # can be slightly negative: the line starts just before the picture cuts (J-cut)
        dur = bounds[i + 1] - bounds[i]
        # One-take voices (Gemini): real word times from the take, so the orange caption word matches the voice.
        timed = heard_times(sc["say"], a, lead, SR) if gaps is not None else word_times(sc["say"], lead, len(a) / SR)
        scenes.append({k: v for k, v in sc.items() if k != "say"} | {"dur": round(dur * 1000), "words": timed})
    return voice_track, scenes



# Gemini voices (22 Nov 2026): Google's Gemini TTS sounds human (pitch movement 6.1-6.4 semitones, like a real
# narrator; Kokoro was 3.2, which is why it sounded robotic). The whole script is read in ONE take, so the flow between
# lines is natural, then split at the take's own pauses so each scene gets its line. The take is saved next to the
# script (voiceovers/<slug>.m4a) so re-renders don't spend the free quota again.
GEMINI_MODEL = "gemini-3.1-flash-tts-preview"
GEMINI_DIRECTION = ("Read this as a short Instagram voiceover. Sound like a real, friendly person talking to one business "
                    "owner: relaxed, warm, confident, conversational, natural pace, with a short natural pause between "
                    "sentences. Not like an advert announcer.\n\n")
VOICEOVERS = os.path.join(HERE, "voiceovers")


def gemini_key():
    k = os.environ.get("GEMINI_API_KEY", "").strip()
    path = os.path.expanduser("~/.config/zenstax/gemini_key")
    if not k and os.path.exists(path):
        k = open(path).read().strip()
    if not k:
        raise SystemExit("No Gemini key: put it in ~/.config/zenstax/gemini_key (docs/instagram/voiceover.md).")
    return k


def gemini_tts(text, voice):
    import base64, urllib.request, urllib.error
    body = {"contents": [{"parts": [{"text": GEMINI_DIRECTION + text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
    req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "x-goog-api-key": gemini_key()})
    try:
        r = json.load(urllib.request.urlopen(req, timeout=180))
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Gemini voice failed: HTTP {e.code} {e.read().decode()[:300]}")
    except urllib.error.URLError as e:
        raise SystemExit(f"Gemini voice unreachable ({e.reason}). Allow generativelanguage.googleapis.com, or make the take in "
                         "Chrome and set \"voiceover_file\" (docs/instagram/voiceover.md). Don't fall back to Kokoro.")
    data = r["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
    return np.frombuffer(base64.b64decode(data), dtype="<i2").astype(np.float32) / 32768.0


def load_take(path):
    """Any audio file -> mono float32 at 24 kHz."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def split_take(a, texts):
    """
    Splits a one-take reading into one segment per scene line: the cut points are the take's own pauses (120 ms or
    longer), each chosen near where the line should end by its share of the characters, preferring longer pauses.
    Returns [(start_s, end_s)] per line.
    """
    fr = int(0.01 * SR)
    m = len(a) // fr
    e = 20 * np.log10(np.sqrt((a[: m * fr].reshape(m, fr) ** 2).mean(axis=1)) + 1e-7)
    loud = e > e.max() - 34
    first, last = int(np.argmax(loud)), int(m - np.argmax(loud[::-1]) - 1)
    runs, k = [], first
    while k <= last:
        if not loud[k]:
            j = k
            while j <= last and not loud[j]:
                j += 1
            if j - k >= 12:
                runs.append((k, j))
            k = j
        else:
            k += 1
    weights = np.cumsum([len(t) + 3 for t in texts])
    total = weights[-1]
    bounds, prev = [], first
    for i in range(len(texts) - 1):
        expect = first + (last - first) * weights[i] / total
        best, cost = None, 1e9
        for (r0, r1) in runs:
            mid = (r0 + r1) / 2
            if mid <= prev + 30:
                continue
            c = abs(mid - expect) - 0.6 * (r1 - r0)
            if c < cost:
                best, cost = (r0, r1), c
        if best is None:
            best = (int(expect), int(expect))
        bounds.append(best)
        prev = (best[0] + best[1]) / 2
    segs, s0 = [], first
    for (r0, r1) in bounds:
        segs.append((s0 * 0.01, r0 * 0.01))
        s0 = r1
    segs.append((s0 * 0.01, (last + 1) * 0.01))
    return segs


def split_take_heard(a, texts):
    """
    Splits a one-take reading by what was actually said: speech recognition (sherpa-onnx) on the whole take, the
    script's words matched to it, and each cut placed in the quietest 10 ms between one line's last word and the next
    line's first. split_take guessed cuts from pauses and character counts, which put words in the wrong scene when the
    reader paused mid-line (e.g. "Which one is serious?" landing on the next scene). None = fall back to split_take.
    """
    try:
        heard = _heard_sherpa(_to16k(a, SR))
    except Exception as e:
        print(f"  take split: speech recognition failed ({type(e).__name__})", file=sys.stderr)
        return None
    if not heard:
        return None
    words = [w for t in texts for w in t.split()]
    timed = snap_words(words, heard, 0.0)
    if not timed:
        return None
    ends, k = [], 0
    for t in texts:
        k += len(t.split())
        ends.append(k)
    fr = int(0.01 * SR)
    m = len(a) // fr
    e = np.sqrt((a[: m * fr].reshape(m, fr) ** 2).mean(axis=1))
    segs, start = [], max(0.0, timed[0]["s"] / 1000 - 0.03)
    for i in range(len(texts) - 1):
        last, nxt = timed[ends[i] - 1], timed[ends[i]]
        lo, hi = int(last["e"] / 10), int(nxt["s"] / 10)
        if hi <= lo:  # recognition overlap: cut at the next line's first word
            cut = nxt["s"] / 1000
            segs.append((start, cut))
            start = cut
            continue
        q = lo + int(np.argmin(e[lo:hi + 1]))  # quietest frame between the two lines
        # Keep the reader's pause as a gap: the line ends a little after its last word, the next starts just before its first.
        segs.append((start, min(q * 0.01, last["e"] / 1000 + 0.12)))
        start = max(q * 0.01, nxt["s"] / 1000 - 0.08)
    segs.append((start, min(len(a) / SR, timed[-1]["e"] / 1000 + 0.15)))
    return segs


def gemini_vo(spec, voice, grid):
    texts = [sc["say"] for sc in spec["scenes"]]
    path = spec.get("voiceover_file")
    if path and os.path.exists(os.path.join(HERE, path)):
        take = load_take(os.path.join(HERE, path))
    else:
        take = gemini_tts("\n".join(texts), voice.split(":", 1)[1])
        os.makedirs(VOICEOVERS, exist_ok=True)
        wav = os.path.join(tempfile.gettempdir(), f"{spec['slug']}-take.wav")
        sf.write(wav, take, SR)
        rel = f"voiceovers/{spec['slug']}.m4a"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-c:a", "aac", "-b:a", "128k", os.path.join(HERE, rel)], check=True)
        spec["voiceover_file"] = rel
    segs = split_take_heard(take, texts)
    if segs is None:
        print("  take split: by pauses (speech recognition unavailable)", file=sys.stderr)
        segs = split_take(take, texts)
    pad0, pad1 = 0.05, 0.08  # keep the soft start and tail of each line
    lines = [take[max(0, int((a0 - pad0) * SR)): int((a1 + pad1) * SR)] for a0, a1 in segs]
    segs = [(a0 - pad0, a1 + pad1) for a0, a1 in segs]
    gaps = [segs[i + 1][0] - segs[i][1] for i in range(len(segs) - 1)]
    print("  take split: " + " | ".join(f"{a0:.1f}-{a1:.1f}s" for a0, a1 in segs), file=sys.stderr)
    return layout(spec, lines, gaps, grid)


def main(path):
    spec = json.load(open(path))
    if spec.get("formula", True):
        check_formula(spec)
    spec = pick(spec, path)
    if spec.get("formula") in ("ad", "director"):
        spec.setdefault("vo", "continuous")  # ads always use the flowing voiceover, even when the voice was set by hand
    slug, voice = spec["slug"], spec["voice"]
    kdir = os.environ.get("KOKORO_DIR", HERE)
    tts = None if voice.startswith("gemini:") else Kokoro(os.path.join(kdir, "kokoro-v1.0.onnx"), os.path.join(kdir, "voices-v1.0.bin"))
    lang = "en-gb" if voice.startswith("b") else "en-us"

    # Cuts land on the music's beat: each scene is stretched (never shortened) to end on the next beat.
    track0 = os.path.join(MUSIC, spec["music"]) if spec.get("music") else None
    grid = None
    if track0 and os.path.exists(track0) and spec.get("beat_sync", True):
        spec.setdefault("music_start", music_start(track0))
        grid = beat_grid(track0, spec["music_start"])
    if voice.startswith("gemini:"):
        voice_track, scenes = gemini_vo(spec, voice, grid)
        if spec.get("voiceover_file"):
            json.dump(spec, open(path, "w"), indent=2, ensure_ascii=False)  # remember the saved take
    elif spec.get("vo") == "continuous":
        voice_track, scenes = continuous_vo(spec, tts, voice, grid)
    else:
        voice_track, scenes = legacy_vo(spec, tts, voice, grid)
    cuts = np.cumsum([s["dur"] / 1000 for s in scenes])[:-1]
    voice_track = voice_track + cut_hits(len(voice_track), cuts, gain=0.6 if spec.get("vo") == "continuous" else 1.0)
    total = len(voice_track) / SR

    out_dir = os.path.join(ROOT, "public/reels")
    os.makedirs(out_dir, exist_ok=True)
    mp4 = os.path.join(out_dir, f"{slug}.mp4")
    with tempfile.TemporaryDirectory() as tmp:
        reel_json = os.path.join(tmp, "reel.json")
        clips = os.path.join(tmp, "clips")
        cut_clips(scenes, clips)
        json.dump({"style": spec.get("style", "ad"), "look": spec.get("look", "studio"), "vo": spec.get("vo"), "fps": spec.get("fps"), "slug": slug,
                   "film": spec.get("film"), "scenes": scenes}, open(reel_json, "w"))
        vwav, mwav, silent = (os.path.join(tmp, n) for n in ("voice.wav", "music.wav", "silent.mp4"))
        sf.write(vwav, voice_track, SR)
        keep = os.environ.get("REEL_KEEP_AUDIO")  # folder to keep voice.wav and music.wav in, to check the mix
        track = os.path.join(MUSIC, spec["music"]) if spec.get("music") else None
        if track and os.path.exists(track):
            # A real track from the library: from its first strong beat, faded in and out, levelled.
            start = spec.get("music_start", music_start(track))
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(start), "-i", track, "-t", f"{total:.2f}", "-af",
                            f"afade=t=in:d=0.3,afade=t=out:st={max(0, total - 1.8):.2f}:d=1.8,loudnorm=I=-16:TP=-2",
                            "-ar", "44100", "-ac", "2", mwav], check=True)
            music_gain = spec.get("music_gain", 0.3)
        else:
            subprocess.run([sys.executable, os.path.join(HERE, "music.py"), mwav, f"{total:.2f}", str(spec.get("seed", sum(map(ord, slug)) % 1000))], check=True)
            music_gain = 0.25
        if keep:
            os.makedirs(keep, exist_ok=True)
            subprocess.run(["cp", vwav, mwav, keep], check=True)
        if spec.get("style") == "space":
            # 3D "space" style: pass 1 draws every scene flat (ad.html, panels mode); pass 2 (space.html) floats the
            # scenes as panels in 3D and flies one continuous camera between them, with its own motion blur.
            panels = os.path.join(tmp, "panels")
            json.dump({"style": "ad", "look": spec.get("look", "studio"), "vo": spec.get("vo"), "layer": "panels", "scenes": scenes}, open(reel_json, "w"))
            subprocess.run(["node", os.path.join(HERE, "render.mjs"), reel_json, silent, clips], check=True, env=dict(os.environ, REEL_FRAMES_OUT=panels))
            space_json = os.path.join(tmp, "space.json")
            json.dump({"style": "space3d", "scenes": [{"dur": sc["dur"]} for sc in scenes], "sub": int(os.environ.get("REEL_SPACE_SUB", 8))}, open(space_json, "w"))
            subprocess.run(["node", os.path.join(HERE, "render.mjs"), space_json, silent, clips, panels], check=True)
        else:
            cues_file = os.path.join(tmp, "cues.json")
            subprocess.run(["node", os.path.join(HERE, "render.mjs"), reel_json, silent, clips], check=True, env=dict(os.environ, REEL_CUES_OUT=cues_file))
            if os.path.exists(cues_file):
                cues = json.load(open(cues_file))
                if cues:
                    sf.write(os.path.join(tmp, "sfx.wav"), sfx_track(cues, len(voice_track)), SR)
        if keep:
            subprocess.run(["cp", silent, reel_json, keep], check=True)
        # Voice up front: levelled to -16 LUFS and given a little presence. Music sits about 11 dB under it, with
        # the voice's frequencies (2-4 kHz) carved out of it, and ducks a further ~8 dB while someone is speaking.
        sfx = os.path.join(tmp, "sfx.wav")
        has_sfx = os.path.exists(sfx)
        fc = ("[1:a]highpass=f=80,deesser=i=0.35:m=0.5:f=0.5,loudnorm=I=-16:TP=-2:LRA=7,acompressor=threshold=-20dB:ratio=2.5:attack=5:release=100,"
              "equalizer=f=170:t=q:w=1:g=1.5,equalizer=f=3000:t=q:w=1.2:g=2,aresample=44100,asplit=2[v][sc];"  # voice is 24 kHz: match the music or amix ends early and cuts the CTA
              f"[2:a]equalizer=f=2800:t=q:w=1.4:g=-5,equalizer=f=250:t=q:w=1:g=-3,volume={music_gain}[m];"
              "[m][sc]sidechaincompress=threshold=0.015:ratio=8:attack=10:release=350[md];"
              + ("[3:a]aresample=44100,volume=0.9[sx];[v][md][sx]amix=inputs=3:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5[a]" if has_sfx
                 else "[v][md]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5[a]"))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", silent, "-i", vwav, "-i", mwav, *(["-i", sfx] if has_sfx else []), "-filter_complex", fc,
            "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-t", f"{total:.2f}", "-movflags", "+faststart", mp4], check=True)
    # Dead-frame check (motion-physics.md, section 5): no stretch of 0.4 s or more where nothing on screen moves.
    fd = subprocess.run(["ffmpeg", "-i", mp4, "-vf", "freezedetect=n=-60dB:d=0.4", "-map", "0:v", "-f", "null", "-"], capture_output=True, text=True).stderr
    frozen = re.findall(r"freeze_duration: ([\d.]+)", fd)
    starts = re.findall(r"freeze_start: ([\d.]+)", fd)
    if frozen:
        print("  dead frames: " + ", ".join(f"{float(a):.1f}s for {float(d):.1f}s" for a, d in zip(starts, frozen)) + " (fix: something must always move)", file=sys.stderr)
    else:
        print("  dead frames: none", file=sys.stderr)
    # Film Reels: keep the Reel's own timeline (scene times, kinds, joins, on-screen motion) in its script, so learn.py
    # can match Instagram's watch time to the scene people were on when they left.
    if spec.get("style") == "film":
        try:
            import learn
            spec["timeline"] = learn.timeline(spec, scenes, mp4)
            json.dump(spec, open(path, "w"), indent=2, ensure_ascii=False)
            print("  timeline: " + ", ".join(f"{s['kind']} {s['start']}-{s['end']}s motion {s['motion']}" for s in spec["timeline"]["scenes"]), file=sys.stderr)
        except Exception as e:
            print(f"  timeline: not saved ({e})", file=sys.stderr)
    # Cover: the hook scene once its title has landed.
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{min(2.2, scenes[0]['dur'] / 1000 - 0.4):.2f}", "-i", mp4, "-frames:v", "1", "-q:v", "3",
                    os.path.join(out_dir, f"{slug}.jpg")], check=True)
    print(json.dumps({"mp4": f"/reels/{slug}.mp4", "cover": f"/reels/{slug}.jpg", "seconds": round(total, 1)}))


if __name__ == "__main__":
    main(sys.argv[1])
