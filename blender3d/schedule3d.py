"""Supabase helpers for the daily 3D Reel. python schedule3d.py exists <YYYY-MM-DD> | draft <dir>
exists: exit 0 if that Dubai day already has a 3D Reel (so a retry does nothing). draft: insert the 20:00 draft for approval."""
import datetime as dt, json, os, sys, urllib.parse, urllib.request
from zoneinfo import ZoneInfo
DUBAI = ZoneInfo("Asia/Dubai"); URL = os.environ["SUPABASE_URL"].rstrip("/"); KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
def sb(path, body=None, method=None):
    req = urllib.request.Request(f"{URL}/rest/v1/{path}", data=json.dumps(body).encode() if body is not None else None, method=method or ("POST" if body is not None else "GET"),
                                 headers={"apikey": KEY, "Authorization": f"Bearer {KEY}", "Content-Type": "application/json", "Prefer": "return=representation"})
    return json.load(urllib.request.urlopen(req, timeout=60))
def day_3d(day):
    d = dt.date.fromisoformat(day); a = dt.datetime.combine(d, dt.time(0), DUBAI).isoformat(); b = dt.datetime.combine(d + dt.timedelta(days=1), dt.time(0), DUBAI).isoformat()
    q = urllib.parse.urlencode([("select", "id,topic,status"), ("scheduled_at", f"gte.{a}"), ("scheduled_at", f"lt.{b}"), ("topic", "like.3D Reel*"), ("status", "neq.rejected")])
    return sb(f"social_posts?{q}")
cmd = sys.argv[1]
if cmd == "exists":
    sys.exit(0 if day_3d(sys.argv[2]) else 1)
if cmd == "draft":
    p = json.load(open(os.path.join(sys.argv[2], "plan.json")))
    if day_3d(p["day"]): print("already scheduled"); sys.exit(0)
    when = dt.datetime.combine(dt.date.fromisoformat(p["day"]), dt.time(20, 0), DUBAI)
    row = {"week_of": (when.date() - dt.timedelta(days=when.weekday())).isoformat(), "scheduled_at": when.isoformat(), "format": "reel",
           "topic": f"3D Reel: {p['product'].replace('_', ' ')} ({p['room']['time'].replace('_', ' ')}, {p['hook_style']})", "pillar": "service", "slides": [],
           "caption": p["caption"], "status": "draft", "video_url": os.environ.get("REEL_VIDEO_URL") or f"/reels/{p['slug']}.mp4", "cover_url": os.environ.get("REEL_COVER_URL") or f"/reels/{p['slug']}.jpg",
           "instagram": True, "facebook": True, "fb_status": "pending", "tiktok_status": "pending",
           "tiktok": {"privacy_level": "SELF_ONLY", "allow_comment": False, "brand_organic": False, "brand_content": False, "consented_at": None}}
    print(json.dumps(sb("social_posts", row)[0]["id"]))
