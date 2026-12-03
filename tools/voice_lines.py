"""One Gemini voice take per line: python tools/voice_lines.py <voice> <lines.json> <out_dir>  (needs GEMINI_API_KEY).
Same model and direction as reels/make.py's gemini_tts."""
import base64, json, os, sys, time, urllib.error, urllib.request, wave
SKIP = {int(x) for x in os.environ.get("SKIP", "").split(",") if x}  # lines already made
MODEL = "gemini-3.1-flash-tts-preview"
DIRECTION = ("Read this as a short Instagram voiceover. Sound like a real, friendly person talking to one business "
             "owner: relaxed, warm, confident, conversational, natural pace, with a short natural pause between "
             "sentences. Not like an advert announcer.\n\n")
def tts(text, voice):
    body = {"contents": [{"parts": [{"text": DIRECTION + text}]}], "generationConfig": {"responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
    req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"]})
    r = json.load(urllib.request.urlopen(req, timeout=180))
    return base64.b64decode(r["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
voice, lines, out = sys.argv[1], json.load(open(sys.argv[2])), sys.argv[3]
os.makedirs(out, exist_ok=True)
for i, text in enumerate(lines):
    if i in SKIP: continue
    if i: time.sleep(22)  # free tier allows only a few requests a minute
    for k in range(5):
        try:
            pcm = tts(text, voice); break
        except (urllib.error.HTTPError, urllib.error.URLError, KeyError) as e:
            print(f"line {i}: {e}"); time.sleep(30 * (k + 1))
    else:
        raise SystemExit(f"line {i} failed")
    with wave.open(os.path.join(out, f"{i:02d}.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(pcm)
    print(f"line {i}: {len(pcm) / 48000:.2f}s  {text}")
