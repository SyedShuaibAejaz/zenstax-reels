"""Reel files in Supabase Storage (bucket "reels"), so videos no longer go into the CRM repo and every Vercel build.

  python3 store.py put <file>...        upload each file, print its public URL (one per line); exit 1 if any fails
  python3 store.py migrate <crm_dir>     move unposted Reels that still point at /reels/... into Storage
  python3 store.py prune [--days 14]     delete files whose Reel was posted more than N days ago (or that no post uses)

Env: SUPABASE_URL (or NEXT_PUBLIC_SUPABASE_URL), SUPABASE_SERVICE_ROLE_KEY.
Files are named by their file name (<slug>.mp4, <slug>.jpg) and overwritten if uploaded again.
"""
import datetime as dt
import json
import os
import sys
import urllib.parse
import urllib.request

BUCKET = "reels"
TYPES = {".mp4": "video/mp4", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def _env():
    url = (os.environ.get("SUPABASE_URL") or os.environ.get("NEXT_PUBLIC_SUPABASE_URL", "")).rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
    if not url or not key:
        raise SystemExit("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are needed (GitHub repo secrets).")
    return url, key


def _call(method, path, body=None, data=None, headers=None):
    url, key = _env()
    h = {"apikey": key, "Authorization": f"Bearer {key}"}
    if body is not None:
        h["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    h.update(headers or {})
    req = urllib.request.Request(f"{url}{path}", method=method, headers=h, data=data)
    with urllib.request.urlopen(req, timeout=300) as r:
        txt = r.read().decode()
        return json.loads(txt) if txt else None


def public_url(name):
    url, _ = _env()
    return f"{url}/storage/v1/object/public/{BUCKET}/{urllib.parse.quote(name)}"


def put(path):
    """Upload one file; returns its public URL. Raises on failure."""
    name = os.path.basename(path)
    ctype = TYPES.get(os.path.splitext(name)[1].lower())
    if not ctype:
        raise ValueError(f"{name}: only .mp4 and .jpg go in the reels bucket")
    with open(path, "rb") as f:
        _call("POST", f"/storage/v1/object/{BUCKET}/{urllib.parse.quote(name)}", data=f.read(),
              headers={"Content-Type": ctype, "x-upsert": "true", "cache-control": "3600"})
    return public_url(name)


def _rest(path, method="GET", body=None):
    return _call(method, f"/rest/v1/{path}", body=body,
                 headers={"Prefer": "return=minimal"} if method == "PATCH" else None)


def migrate(crm_dir):
    """Unposted Reels whose video_url is still /reels/<file>: upload the files from the CRM checkout, repoint the post."""
    q = urllib.parse.urlencode([("select", "id,video_url,cover_url,status"), ("format", "eq.reel"),
                                ("status", "neq.published"), ("video_url", "like./reels/*")])
    moved = 0
    for p in _rest(f"social_posts?{q}") or []:
        patch = {}
        for col in ("video_url", "cover_url"):
            v = p.get(col) or ""
            if v.startswith("/reels/"):
                local = os.path.join(crm_dir, "public", v.lstrip("/"))
                if not os.path.exists(local):
                    print(f"missing {local}: post {p['id']} left as it is", file=sys.stderr)
                    patch = {}
                    break
                patch[col] = put(local)
        if patch:
            _rest(f"social_posts?id=eq.{p['id']}", "PATCH", patch)
            moved += 1
            print(json.dumps({"moved": p["id"], **patch}))
    print(json.dumps({"migrated_posts": moved}))


def prune(days=14):
    """Delete Storage files no unposted Reel needs: posted more than `days` ago, or used by no post at all."""
    objs = _call("POST", f"/storage/v1/object/list/{BUCKET}", body={"prefix": "", "limit": 1000, "offset": 0}) or []
    prefix = public_url("")
    q = urllib.parse.urlencode([("select", "video_url,cover_url,status,scheduled_at"), ("format", "eq.reel"),
                                ("video_url", f"like.{prefix}*")])
    keep_until = {}
    for p in _rest(f"social_posts?{q}") or []:
        when = dt.datetime.fromisoformat(p["scheduled_at"].replace("Z", "+00:00"))
        until = when + dt.timedelta(days=days) if p["status"] == "published" else dt.datetime.max.replace(tzinfo=dt.timezone.utc)
        for col in ("video_url", "cover_url"):
            v = p.get(col) or ""
            if v.startswith(prefix):
                name = urllib.parse.unquote(v[len(prefix):])
                keep_until[name] = max(keep_until.get(name, until), until)
    now = dt.datetime.now(dt.timezone.utc)
    gone = []
    for o in objs:
        name = o.get("name")
        if not name or name.startswith("."):
            continue
        created = dt.datetime.fromisoformat((o.get("created_at") or now.isoformat()).replace("Z", "+00:00"))
        # A file no post uses yet may be a Reel uploaded minutes ago and scheduled next: give it 2 days.
        until = keep_until.get(name, created + dt.timedelta(days=2))
        if until < now:
            gone.append(name)
    if gone:
        _call("DELETE", f"/storage/v1/object/{BUCKET}", body={"prefixes": gone})
    print(json.dumps({"pruned": gone}))


def main(argv):
    if not argv or argv[0] not in ("put", "migrate", "prune"):
        raise SystemExit(__doc__)
    if argv[0] == "put":
        ok = True
        for f in argv[1:]:
            try:
                print(put(f))
            except Exception as e:  # noqa: BLE001 - report and let the caller fall back
                print(f"upload failed for {f}: {e}", file=sys.stderr)
                ok = False
        sys.exit(0 if ok else 1)
    if argv[0] == "migrate":
        migrate(argv[1] if len(argv) > 1 else ".")
    else:
        prune(int(argv[argv.index("--days") + 1]) if "--days" in argv else 14)


if __name__ == "__main__":
    main(sys.argv[1:])
