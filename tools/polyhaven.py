"""Poly Haven (CC0) helper, run on a GitHub runner.
  python tools/polyhaven.py catalog <out.json>                 compact list of every model, HDRI and texture
  python tools/polyhaven.py fetch <out_dir> <res> id [id...]   download assets (models as glTF with textures,
                                                               HDRIs as .hdr, textures as jpg maps)"""
import json, os, sys, time, urllib.request
UA = {"User-Agent": "zenstax-reels/1.0 (+https://zenstaxit.net)"}
def get(url): return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120))
def dl(url, path, tries=5):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300) as r: data = r.read()
            break
        except OSError as e:
            if k == tries - 1: raise
            print("retry", url, e, flush=True); time.sleep(5 * (k + 1))
    open(path, "wb").write(data)
cmd = sys.argv[1]
if cmd == "catalog":
    out = {}
    for t in ("models", "hdris", "textures"):
        a = get(f"https://api.polyhaven.com/assets?t={t}")
        out[t] = {k: {"name": v.get("name"), "cat": v.get("categories"), "tags": v.get("tags", [])[:8]} for k, v in a.items()}
    json.dump(out, open(sys.argv[2], "w"), indent=0)
elif cmd == "fetch":
    out, res = sys.argv[2], sys.argv[3]
    for aid in sys.argv[4:]:
        f = get(f"https://api.polyhaven.com/files/{aid}")
        if "hdri" in f:
            r = f["hdri"].get(res) or f["hdri"]["4k"]; dl(r["hdr"]["url"], f"{out}/hdri/{aid}.hdr"); print("hdri", aid)
        elif "gltf" in f:
            g = f["gltf"].get(res) or f["gltf"]["2k"]; g = g["gltf"]; dl(g["url"], f"{out}/models/{aid}/{aid}.gltf")
            for rel, inc in g.get("include", {}).items(): dl(inc["url"], f"{out}/models/{aid}/{rel}")
            print("model", aid)
        else:
            for m in ("Diffuse", "nor_gl", "Rough", "Displacement", "AO", "arm"):
                if m in f:
                    r = f[m].get(res) or f[m]["2k"]; dl(r["jpg"]["url"], f"{out}/textures/{aid}/{m}.jpg")
            print("texture", aid)
