"""
Room kit for the daily 3D autopilot: a photoreal smart-home apartment, different every day.
    python kit_room.py <plan.json> <out_dir> <width> <samples> <first_frame> <last_frame>
    python kit_room.py <plan.json> --check            (camera clearance check; exit 2 if a shot is blocked)
The plan (written by plan3d.py) fixes everything random: room size, mirror, assets, materials, time of day, city,
light colour, beat order and timing, camera variants and the phone UI. Same plan = same film, frame for frame.
Assets are Poly Haven (CC0), downloaded on the runner into $PH_DIR.
"""
import glob, json, math, os, random, sys
import bpy
from mathutils import Vector

PLAN = json.load(open(sys.argv[1])); P = PLAN["room"]
PH = os.environ.get("PH_DIR", "polyhaven"); TEX = os.environ.get("TEX_DIR", os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "tex"))
FPS = PLAN.get("fps", 24); BEATS = PLAN["beats"]
END = next((b["t0"] + 0.4 for b in BEATS if b["kind"] == "end"), BEATS[-1]["t1"])  # the end card is 2D: render only until it covers the frame
rnd = random.Random(PLAN["seed"])
MX = -1.0 if P["mirror"] else 1.0           # mirrored layout: every x is flipped

def clamp(x, a=0.0, b=1.0): return max(a, min(b, x))
def prog(t, a, b): return clamp((t - a) / (b - a)) if b > a else float(t >= b)
def smooth(x): x = clamp(x); return x * x * x * (x * (6 * x - 15) + 10)
def ease_out(x): x = clamp(x); return 1 - (1 - x) ** 3
def lerp(a, b, k): return a + (b - a) * k
def X(x): return MX * x
def beat(kind): return next((b for b in BEATS if b["kind"] == kind), None)

# ------------------------------------------------------------------ render setup
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene; C = sc.cycles
sc.render.engine = "CYCLES"; C.device = "CPU"; sc.render.fps = FPS; sc.frame_start = 0; sc.frame_end = int(END * FPS)
sc.render.use_motion_blur = True; sc.render.motion_blur_shutter = 0.5
sc.view_settings.view_transform = "AgX"
try: sc.view_settings.look = "AgX - Medium High Contrast"
except Exception: pass
C.use_denoising = True; C.use_adaptive_sampling = True; C.adaptive_threshold = 0.015
C.max_bounces = 10; C.diffuse_bounces = 5; C.glossy_bounces = 5; C.transmission_bounces = 8; C.transparent_max_bounces = 16
C.sample_clamp_indirect = 6.0; C.blur_glossy = 0.5; C.caustics_reflective = False; C.caustics_refractive = False
try: C.use_light_tree = True
except Exception: pass

# ------------------------------------------------------------------ helpers
def link(o): sc.collection.objects.link(o); return o
def new_mat(name):
    m = bpy.data.materials.new(name); m.use_nodes = True; return m, m.node_tree.nodes, m.node_tree.links, m.node_tree.nodes["Principled BSDF"]
def pbr(name, folder, scale=1.0, tint=None, tint_mix=0.55, rough_mul=1.0):
    m, N, L, p = new_mat(name); tc = N.new("ShaderNodeTexCoord"); mp = N.new("ShaderNodeMapping"); mp.inputs["Scale"].default_value = (scale,) * 3
    L.new(tc.outputs["Object"], mp.inputs["Vector"])
    def tex(kind, color=True):
        f = glob.glob(os.path.join(PH, "models", folder, "textures", f"*_{kind}_*.jpg"))
        if not f: return None
        t = N.new("ShaderNodeTexImage"); t.image = bpy.data.images.load(f[0]); t.projection = "BOX"; t.projection_blend = 0.3
        if not color: t.image.colorspace_settings.name = "Non-Color"
        L.new(mp.outputs["Vector"], t.inputs["Vector"]); return t
    d = tex("diff")
    if d:
        if tint:
            mx = N.new("ShaderNodeMix"); mx.data_type = "RGBA"; mx.inputs[0].default_value = tint_mix
            L.new(d.outputs["Color"], mx.inputs[6]); mx.inputs[7].default_value = (*tint, 1); L.new(mx.outputs[2], p.inputs["Base Color"])
        else: L.new(d.outputs["Color"], p.inputs["Base Color"])
    r = tex("rough", False)
    if r:
        mm = N.new("ShaderNodeMath"); mm.operation = "MULTIPLY"; mm.inputs[1].default_value = rough_mul; L.new(r.outputs["Color"], mm.inputs[0]); L.new(mm.outputs[0], p.inputs["Roughness"])
    n = tex("nor_gl", False)
    if n:
        nm = N.new("ShaderNodeNormalMap"); L.new(n.outputs["Color"], nm.inputs["Color"]); L.new(nm.outputs["Normal"], p.inputs["Normal"])
    return m
def simple(name, color, rough=0.5, metal=0.0, **kw):
    m, N, L, p = new_mat(name); p.inputs["Base Color"].default_value = (*color, 1); p.inputs["Roughness"].default_value = rough; p.inputs["Metallic"].default_value = metal
    for k, v in kw.items(): p.inputs[k.replace("_", " ")].default_value = v
    return m
def emitter(name, color, strength=0.0):
    m, N, L, p = new_mat(name); N.remove(p); e = N.new("ShaderNodeEmission"); e.inputs["Color"].default_value = (*color, 1); e.inputs["Strength"].default_value = strength
    L.new(e.outputs[0], N["Material Output"].inputs["Surface"]); return m, e
def box(name, size, loc, mat, bevel=0.0, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc, rotation=rot); o = bpy.context.object; o.name = name; o.scale = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if bevel: md = o.modifiers.new("b", "BEVEL"); md.width = bevel; md.segments = 5; bpy.ops.object.shade_smooth()
    o.data.materials.append(mat); return o
def cyl(name, r, h, loc, mat, rot=(0, 0, 0), verts=64):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=r, depth=h, location=loc, rotation=rot); o = bpy.context.object; o.name = name
    o.data.materials.append(mat); bpy.ops.object.shade_smooth(); return o
def plane(name, w, h, loc, mat, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_plane_add(size=1, location=loc, rotation=rot); o = bpy.context.object; o.name = name; o.scale = (w, h, 1)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True); o.data.materials.append(mat); return o
def rounded_slab(name, w, h, d, r, edge, mat, loc=(0, 0, 0), seg=10):
    """A rounded rectangle (corner radius r) extruded to thickness d, with softened edges: phones, panels, appliance fronts."""
    import bmesh
    bm = bmesh.new(); pts = []
    for cx_, cy_, a0 in ((w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90), (-w / 2 + r, -h / 2 + r, 180), (w / 2 - r, -h / 2 + r, 270)):
        for k in range(seg + 1):
            a_ = math.radians(a0 + 90 * k / seg); pts.append(bm.verts.new((cx_ + r * math.cos(a_), cy_ + r * math.sin(a_), -d / 2)))
    face = bm.faces.new(pts); ext = bmesh.ops.extrude_face_region(bm, geom=[face])
    for v in [e for e in ext["geom"] if isinstance(e, bmesh.types.BMVert)]: v.co.z += d
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free(); o = link(bpy.data.objects.new(name, me)); o.location = loc; me.materials.append(mat)
    if edge > 0:
        md = o.modifiers.new("edge", "BEVEL"); md.width = edge; md.segments = 4; md.limit_method = "ANGLE"; md.angle_limit = math.radians(40)
    for f in me.polygons: f.use_smooth = True
    try: me.set_sharp_from_angle(angle=math.radians(35))
    except Exception: pass
    return o

def import_model(name, loc, rot_z=0.0, keep=None, fit=None):
    """Import a Poly Haven glTF under one empty, standing on z=loc.z. keep = which variant of a multi-variant file.
    fit = (max_x, max_y, max_z) metres: scale down (never up) to fit a slot."""
    path = os.path.join(PH, "models", name, name + ".gltf")
    if not os.path.exists(path): print("missing asset", name); return None
    before = set(bpy.data.objects); bpy.ops.import_scene.gltf(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]; roots = [o for o in new if o.parent is None]
    if keep is not None and len(roots) > 1:
        roots.sort(key=lambda o: o.matrix_world.translation.x)
        for i, r0 in enumerate(roots):
            if i != keep:
                for o in [r0] + list(r0.children_recursive): bpy.data.objects.remove(o, do_unlink=True)
        roots = [roots[keep]]
    g = link(bpy.data.objects.new(name + "_g", None))
    for r0 in roots:
        if keep is not None: r0.location.x = 0; r0.location.y = 0
        r0.parent = g
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in g.children_recursive if o.type == "MESH" for c in o.bound_box]
    if pts:
        mn = Vector([min(p[i] for p in pts) for i in range(3)]); mx = Vector([max(p[i] for p in pts) for i in range(3)]); size = mx - mn
        s = 1.0
        if fit: s = min([1.0] + [fit[i] / size[i] for i in range(3) if size[i] > 1e-6])
        for r0 in roots: r0.location -= Vector(((mn.x + mx.x) / 2, (mn.y + mx.y) / 2, mn.z))  # centre on the slot, stand on the floor
        g.scale = (s,) * 3
    g.location = loc; g.rotation_euler.z = rot_z
    return g

# ------------------------------------------------------------------ physically based sky, a real sun, and a 3D city far below
# Times of day: morning | noon | golden | blue_hour | night. The sun lamp matches the sky's sun, so sunlight really comes
# through the window: sharp sun patches and window-frame shadows on the floor, soft bounce light everywhere else.
TOD = P["time"]
SUN = {"morning": (14, 0.62), "noon": (62, 0.2), "golden": (9.0, 0.85), "blue_hour": (-4.0, 0.0), "night": (-14, 0.0)}[TOD]  # elevation deg, haze
SUN_AZ = math.radians(P.get("sun_az", 200))  # where the sun sits; ~180-220 puts it beyond the window
RX, RY0, RY1, RH = P["w"] / 2, -P["d"] / 2 - 0.3, P["d"] / 2 - 0.3 + 0.6, P["h"]
DAY = SUN[0] > 0
world = bpy.data.worlds.new("sky"); sc.world = world; world.use_nodes = True; W = world.node_tree.nodes; WL = world.node_tree.links
sky = W.new("ShaderNodeTexSky"); sky.sky_type = "MULTIPLE_SCATTERING"; sky.sun_disc = False
sky.sun_elevation = math.radians(max(SUN[0], -6.0)); sky.sun_rotation = SUN_AZ; sky.altitude = float(P["floor_height"]); sky.air_density = 1.0
sky.aerosol_density = 1.0 + 2.5 * SUN[1]; sky.ozone_density = 1.0
WL.new(sky.outputs["Color"], W["Background"].inputs["Color"])
SKY_STRENGTH = {"morning": 0.22, "noon": 0.2, "golden": 0.3, "blue_hour": 1.4, "night": 0.0}[TOD]
W["Background"].inputs["Strength"].default_value = SKY_STRENGTH
if TOD == "night":  # moonless city night: a deep blue-black sky lifted by the city's own glow near the horizon
    W.remove(sky); tc = W.new("ShaderNodeTexCoord"); sp = W.new("ShaderNodeSeparateXYZ"); WL.new(tc.outputs["Generated"], sp.inputs[0])
    rp = W.new("ShaderNodeValToRGB"); e0, e1 = rp.color_ramp.elements; e0.position, e0.color = 0.5, (0.035, 0.026, 0.03, 1); e1.position, e1.color = 0.7, (0.002, 0.003, 0.009, 1)
    WL.new(sp.outputs["Z"], rp.inputs["Fac"]); WL.new(rp.outputs["Color"], W["Background"].inputs["Color"]); W["Background"].inputs["Strength"].default_value = 1.0
if DAY:
    sun = bpy.data.lights.new("sun", "SUN"); sun.angle = math.radians(0.53); sun.energy = {"morning": 3.2, "noon": 4.2, "golden": 2.4}[TOD]
    sun.color = {"morning": (1.0, 0.92, 0.82), "noon": (1.0, 0.97, 0.93), "golden": (1.0, 0.72, 0.45)}[TOD]
    so = link(bpy.data.objects.new("sun", sun)); el = math.radians(SUN[0])
    d = Vector((math.sin(SUN_AZ) * math.cos(el), math.cos(SUN_AZ) * math.cos(el), math.sin(el)))  # towards the sun
    d = Vector((-d.x, abs(d.y), d.z)) if P.get("sun_through_window", True) else d
    so.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
sc.view_settings.exposure = {"morning": 0.1, "noon": -0.2, "golden": 0.3, "blue_hour": 0.0, "night": 0.0}[TOD]

crnd = random.Random(P["city_seed"]); CITY_Z = -P["floor_height"]
# towers: glass curtain walls with mullions; reflections by day, a random share of lit windows by night
tow_m, N, L, p = new_mat("tower")
oc = N.new("ShaderNodeTexCoord"); oi = N.new("ShaderNodeObjectInfo"); sx_ = N.new("ShaderNodeSeparateXYZ"); L.new(oc.outputs["Object"], sx_.inputs[0])
ad = N.new("ShaderNodeMath"); ad.operation = "ADD"; L.new(sx_.outputs["X"], ad.inputs[0]); L.new(sx_.outputs["Y"], ad.inputs[1])
cx = N.new("ShaderNodeCombineXYZ"); L.new(ad.outputs[0], cx.inputs["X"]); L.new(sx_.outputs["Z"], cx.inputs["Y"])
br = N.new("ShaderNodeTexBrick"); br.inputs["Scale"].default_value = 1.0; br.inputs["Mortar Size"].default_value = 0.12; br.inputs["Brick Width"].default_value = 1.6; br.inputs["Row Height"].default_value = 3.6
br.offset = 0.0; br.squash = 1.0; br.inputs["Color1"].default_value = (0, 0, 0, 1); br.inputs["Color2"].default_value = (1, 1, 1, 1); br.inputs["Bias"].default_value = 0.0
L.new(cx.outputs[0], br.inputs["Vector"])
tint = N.new("ShaderNodeValToRGB"); te = tint.color_ramp.elements; te[0].color = (0.05, 0.08, 0.1, 1); te[1].color = (0.32, 0.3, 0.27, 1); mid = te.new(0.55); mid.color = (0.1, 0.14, 0.16, 1)
L.new(oi.outputs["Random"], tint.inputs["Fac"])
frame_c = N.new("ShaderNodeMix"); frame_c.data_type = "RGBA"; L.new(br.outputs["Fac"], frame_c.inputs[0]); L.new(tint.outputs["Color"], frame_c.inputs[6]); frame_c.inputs[7].default_value = (0.42, 0.42, 0.4, 1)
L.new(frame_c.outputs[2], p.inputs["Base Color"])
met = N.new("ShaderNodeMath"); met.operation = "SUBTRACT"; met.inputs[0].default_value = 0.9; L.new(br.outputs["Fac"], met.inputs[1]); L.new(met.outputs[0], p.inputs["Metallic"])
rough = N.new("ShaderNodeMapRange"); L.new(br.outputs["Fac"], rough.inputs["Value"]); rough.inputs["To Min"].default_value = 0.06; rough.inputs["To Max"].default_value = 0.55; L.new(rough.outputs["Result"], p.inputs["Roughness"])
bw = N.new("ShaderNodeRGBToBW"); L.new(br.outputs["Color"], bw.inputs[0])
lit = N.new("ShaderNodeMath"); lit.operation = "GREATER_THAN"; lit.inputs[1].default_value = P["city_lit"] - (0.0 if not DAY else 2.0); L.new(bw.outputs[0], lit.inputs[0])
inv = N.new("ShaderNodeMath"); inv.operation = "SUBTRACT"; inv.inputs[0].default_value = 1.0; L.new(br.outputs["Fac"], inv.inputs[1])
mask = N.new("ShaderNodeMath"); mask.operation = "MULTIPLY"; L.new(inv.outputs[0], mask.inputs[0]); L.new(lit.outputs[0], mask.inputs[1])
hue = N.new("ShaderNodeValToRGB"); he = hue.color_ramp.elements; he[0].color = (1.0, 0.74, 0.46, 1); he[1].color = (0.82, 0.9, 1.0, 1); L.new(oi.outputs["Random"], hue.inputs["Fac"]); L.new(hue.outputs["Color"], p.inputs["Emission Color"])
vary = N.new("ShaderNodeMath"); vary.operation = "MULTIPLY_ADD"; L.new(bw.outputs[0], vary.inputs[0]); vary.inputs[1].default_value = 2.0; vary.inputs[2].default_value = 0.3
es = N.new("ShaderNodeMath"); es.operation = "MULTIPLY"; L.new(mask.outputs[0], es.inputs[0]); L.new(vary.outputs[0], es.inputs[1])
es2 = N.new("ShaderNodeMath"); es2.operation = "MULTIPLY"; es2.inputs[1].default_value = {"blue_hour": 1.4, "night": 1.6}.get(TOD, 0.0); L.new(es.outputs[0], es2.inputs[0]); L.new(es2.outputs[0], p.inputs["Emission Strength"])
def add_haze(N, L, p, col, k, gain):
    cdn = N.new("ShaderNodeCameraData"); dv = N.new("ShaderNodeMath"); dv.operation = "DIVIDE"; dv.inputs[1].default_value = -k
    L.new(cdn.outputs["View Distance"], dv.inputs[0]); ex = N.new("ShaderNodeMath"); ex.operation = "EXPONENT"; L.new(dv.outputs[0], ex.inputs[0])
    om = N.new("ShaderNodeMath"); om.operation = "SUBTRACT"; om.inputs[0].default_value = 1.0; L.new(ex.outputs[0], om.inputs[1])
    he = N.new("ShaderNodeEmission"); he.inputs["Color"].default_value = (*col, 1); g = N.new("ShaderNodeMath"); g.operation = "MULTIPLY"; g.inputs[1].default_value = gain
    L.new(om.outputs[0], g.inputs[0]); L.new(g.outputs[0], he.inputs["Strength"])
    fade = N.new("ShaderNodeMixShader"); L.new(om.outputs[0], fade.inputs[0]); L.new(p.outputs[0], fade.inputs[1]); L.new(he.outputs[0], fade.inputs[2]); L.new(fade.outputs[0], N["Material Output"].inputs["Surface"])
HAZE = {"morning": ((0.75, 0.78, 0.82), 2600.0, 1.4), "noon": ((0.82, 0.84, 0.86), 2200.0, 1.7), "golden": ((0.95, 0.66, 0.42), 2000.0, 1.3),
        "blue_hour": ((0.16, 0.12, 0.16), 1500.0, 0.6), "night": ((0.07, 0.05, 0.06), 1300.0, 0.45)}[TOD]
# roofs are concrete, not curtain wall: any upward-facing face switches to a matte grey roof finish
geo = N.new("ShaderNodeNewGeometry"); gsep = N.new("ShaderNodeSeparateXYZ"); L.new(geo.outputs["Normal"], gsep.inputs[0])
up = N.new("ShaderNodeMath"); up.operation = "GREATER_THAN"; up.inputs[1].default_value = 0.6; L.new(gsep.outputs["Z"], up.inputs[0])
roof = N.new("ShaderNodeBsdfPrincipled"); roof.inputs["Base Color"].default_value = (0.42, 0.4, 0.37, 1); roof.inputs["Roughness"].default_value = 0.85
rmix = N.new("ShaderNodeMixShader"); L.new(up.outputs[0], rmix.inputs[0]); L.new(p.outputs[0], rmix.inputs[1]); L.new(roof.outputs[0], rmix.inputs[2])
L.new(rmix.outputs[0], N["Material Output"].inputs["Surface"]); p = rmix  # the haze wraps the mix
add_haze(N, L, p, *HAZE)
accent_m, _ = emitter("tower_accent", tuple(P["city_accent"]), 0.0 if DAY else 20.0)
def tower(i, x, y, w, d, h):
    """A tower with setbacks: two or three stacked volumes, sometimes a slim crown."""
    tiers = crnd.choice([1, 2, 2, 3]); z = CITY_Z; hh = h; grp = crnd.randint(0, 7)  # eight meshes, so towers keep different tints
    for k in range(tiers):
        th = hh * (0.55 if k < tiers - 1 else 1.0); BATCH.add(tow_m, (w, d, th), (x, y, z + th / 2), grp); z += th; hh -= th; w *= 0.78; d *= 0.78
        if hh <= 1: break
    if h > 220 and crnd.random() < 0.5: BATCH.add(tow_m, (w * 0.25, d * 0.25, h * 0.12), (x, y, z + h * 0.06), grp)
    if not DAY and crnd.random() < 0.12: BATCH.add(accent_m, (0.8, 0.8, h * 0.85), (x + w / 2, y - d / 2, CITY_Z + h * 0.43))
SUN_DIR = math.atan2(math.sin(SUN_AZ), abs(math.cos(SUN_AZ)))  # horizontal angle of the sun seen from the window

# ---- the street grid: blocks, roads with lane markings, raised pavements, traffic, palms, lamps, cafes, rooftops
BLOCK, ROAD = 120.0, 22.0; GZ = CITY_Z
class Batch:
    """Collects plain boxes per material and builds one mesh each: far faster than one object per box."""
    def __init__(self): self.d = {}
    def add(self, mat, size, loc, group=0):
        v, f = self.d.setdefault((mat.name, group), (mat, [], []))[1:]
        sx, sy, sz = size[0] / 2, size[1] / 2, size[2] / 2; x, y, z = loc; n = len(v)
        v += [(x - sx, y - sy, z - sz), (x + sx, y - sy, z - sz), (x + sx, y + sy, z - sz), (x - sx, y + sy, z - sz),
              (x - sx, y - sy, z + sz), (x + sx, y - sy, z + sz), (x + sx, y + sy, z + sz), (x - sx, y + sy, z + sz)]
        f += [(n, n + 3, n + 2, n + 1), (n + 4, n + 5, n + 6, n + 7), (n, n + 1, n + 5, n + 4), (n + 1, n + 2, n + 6, n + 5), (n + 2, n + 3, n + 7, n + 6), (n + 3, n, n + 4, n + 7)]
    def build(self):
        for (name, grp), (mat, v, f) in self.d.items():
            me = bpy.data.meshes.new(f"city_{name}_{grp}"); me.from_pydata(v, [], f); me.validate(); me.materials.append(mat)
            me.uv_layers.new(); link(bpy.data.objects.new(f"city_{name}_{grp}", me))
BATCH = Batch()
def inst(src, loc, rot_z=0.0, scale=1.0):
    """A linked duplicate of a template (shares its mesh: thousands cost almost nothing)."""
    o = src.copy(); link(o); o.location = loc; o.rotation_euler = (0, 0, rot_z); o.scale = (scale,) * 3; return o
def template(name, parts):
    """Join (size, loc, mat) boxes into one mesh object kept off-scene, to instance."""
    objs = [box(f"{name}_{i}", sz, lc, m, bevel=bv) for i, (sz, lc, m, bv) in enumerate(parts)]
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        for md in list(o.modifiers): bpy.context.view_layer.objects.active = o; bpy.ops.object.modifier_apply(modifier=md.name)
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]; bpy.ops.object.join(); t = bpy.context.object; t.name = name
    sc.collection.objects.unlink(t); return t
def ph_template(name, fit):
    g = import_model(name, (0, 0, -5000), fit=fit)
    if not g: return None
    bpy.context.view_layer.update(); meshes = [o for o in g.children_recursive if o.type == "MESH"]
    bpy.ops.object.select_all(action="DESELECT")
    for o in meshes: o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]; bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM"); bpy.ops.object.join(); t = bpy.context.object
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    vs = [v.co for v in t.data.vertices]; mn = min(v.z for v in vs); cx_ = (min(v.x for v in vs) + max(v.x for v in vs)) / 2; cy_ = (min(v.y for v in vs) + max(v.y for v in vs)) / 2
    t.data.transform(__import__("mathutils").Matrix.Translation((-cx_, -cy_, -mn))); t.location = (0, 0, 0); sc.collection.objects.unlink(t)
    bpy.data.objects.remove(g); return t
asphalt = pbr("asphalt", "aerial_asphalt_01", scale=0.05, tint=(0.2, 0.2, 0.2), tint_mix=0.35, rough_mul=1.8) if glob.glob(os.path.join(PH, "models", "aerial_asphalt_01", "textures", "*")) else simple("asphalt", (0.06, 0.06, 0.065), 0.85)
an = asphalt.node_tree.nodes; ap = an["Principled BSDF"]; al = asphalt.node_tree.links
# dashed centre lines and solid edge lines, drawn in the shader along the grid
atc = an.new("ShaderNodeTexCoord"); asx = an.new("ShaderNodeSeparateXYZ"); al.new(atc.outputs["Object"], asx.inputs[0])
def grid_line(coord, along, half_w, dash):
    m1 = an.new("ShaderNodeMath"); m1.operation = "WRAP"; m1.inputs[1].default_value = -BLOCK / 2; m1.inputs[2].default_value = BLOCK / 2; al.new(coord, m1.inputs[0])
    ab = an.new("ShaderNodeMath"); ab.operation = "ABSOLUTE"; al.new(m1.outputs[0], ab.inputs[0])
    lt = an.new("ShaderNodeMath"); lt.operation = "LESS_THAN"; lt.inputs[1].default_value = half_w; al.new(ab.outputs[0], lt.inputs[0])
    if not dash: return lt.outputs[0]
    pm = an.new("ShaderNodeMath"); pm.operation = "PINGPONG"; pm.inputs[1].default_value = 3.0; al.new(along, pm.inputs[0])
    dg = an.new("ShaderNodeMath"); dg.operation = "GREATER_THAN"; dg.inputs[1].default_value = 1.4; al.new(pm.outputs[0], dg.inputs[0])
    mu = an.new("ShaderNodeMath"); mu.operation = "MULTIPLY"; al.new(lt.outputs[0], mu.inputs[0]); al.new(dg.outputs[0], mu.inputs[1]); return mu.outputs[0]
lx = grid_line(asx.outputs["X"], asx.outputs["Y"], 0.12, True); ly = grid_line(asx.outputs["Y"], asx.outputs["X"], 0.12, True)
mk = an.new("ShaderNodeMath"); mk.operation = "MAXIMUM"; al.new(lx, mk.inputs[0]); al.new(ly, mk.inputs[1])
base_link = ap.inputs["Base Color"].links[0].from_socket if ap.inputs["Base Color"].links else None
lm = an.new("ShaderNodeMix"); lm.data_type = "RGBA"; al.new(mk.outputs[0], lm.inputs[0]); lm.inputs[7].default_value = (0.85, 0.85, 0.8, 1)
if base_link: al.new(base_link, lm.inputs[6])
else: lm.inputs[6].default_value = (0.06, 0.06, 0.065, 1)
al.new(lm.outputs[2], ap.inputs["Base Color"])
road_plane = plane("roads", 6000, 6000, (0, 2000, GZ), asphalt)
pave = pbr("pavement", "checkered_pavement_tiles", scale=0.25, tint=(0.78, 0.74, 0.68), tint_mix=0.3) if glob.glob(os.path.join(PH, "models", "checkered_pavement_tiles", "textures", "*")) else simple("pavement", (0.55, 0.52, 0.48), 0.8)
grass = pbr("grass", "aerial_grass_rock", scale=0.03) if glob.glob(os.path.join(PH, "models", "aerial_grass_rock", "textures", "*")) else simple("grass", (0.12, 0.2, 0.08), 0.9)
curb_m = simple("curb", (0.62, 0.6, 0.56), 0.7)
paint = lambda c: simple(f"car_{c}", c, 0.25, 0.6, Coat_Weight=1.0)
car_cols = [(0.85, 0.85, 0.84), (0.85, 0.85, 0.84), (0.72, 0.73, 0.74), (0.04, 0.04, 0.045), (0.04, 0.04, 0.045), (0.25, 0.26, 0.28), (0.45, 0.05, 0.05), (0.08, 0.12, 0.25), (0.9, 0.75, 0.2)]
glass_c = simple("car_glass", (0.01, 0.012, 0.015), 0.05, Coat_Weight=1.0)
head_m, _ = emitter("headlight", (1.0, 0.95, 0.85), 0.0 if DAY else 30.0); tail_m, _ = emitter("taillight", (1.0, 0.05, 0.03), 0.4 if DAY else 12.0)
cars = [template(f"car{k}", [((4.6, 1.85, 0.75), (0, 0, 0.55), paint(c), 0.12), ((2.4, 1.65, 0.6), (-0.2, 0, 1.15), glass_c, 0.15),
                             ((0.08, 1.4, 0.12), (2.31, 0, 0.75), head_m, 0.0), ((0.08, 1.5, 0.12), (-2.31, 0, 0.78), tail_m, 0.0)]) for k, c in enumerate(car_cols)]
trunk_m = simple("palm_trunk", (0.33, 0.27, 0.2), 0.9); frond_m = simple("palm_frond", (0.12, 0.2, 0.06), 0.6, Subsurface_Weight=0.1)
def palm():
    """A date palm: a slightly leaning ringed trunk and a crown of drooping fronds."""
    parts = [((0.45, 0.45, 9.0), (0, 0, 4.5), trunk_m, 0.08)]
    t = template("palm_trunk_t", parts); fr = []
    for k in range(12):
        a_ = k * math.tau / 12; bpy.ops.mesh.primitive_plane_add(size=1); o = bpy.context.object; o.scale = (3.6, 0.7, 1); bpy.ops.object.transform_apply(scale=True)
        o.data.materials.append(frond_m); bd = o.modifiers.new("bend", "SIMPLE_DEFORM"); bd.deform_method = "BEND"; bd.angle = math.radians(-70); bd.deform_axis = "Y"
        bpy.context.view_layer.objects.active = o; bpy.ops.object.modifier_apply(modifier="bend")
        o.location = (math.cos(a_) * 1.7, math.sin(a_) * 1.7, 9.0); o.rotation_euler = (0, math.radians(15), a_); fr.append(o)
    sc.collection.objects.link(t); bpy.ops.object.select_all(action="DESELECT")
    for o in fr + [t]: o.select_set(True)
    bpy.context.view_layer.objects.active = t; bpy.ops.object.join(); sc.collection.objects.unlink(t); return t
PALM = palm()
TREE = ph_template("island_tree_01", (9, 9, 9)) or PALM
LAMP_POST = ph_template("street_lamp_02", (2, 2, 9))
CAFE = ph_template("outdoor_table_chair_set_01", (2.2, 2.2, 1.2))
lamp_glow, _ = emitter("lamp_glow", (1.0, 0.75, 0.45), 0.0 if DAY else 40.0)
umb_cols = [simple(f"umb{k}", c, 0.8) for k, c in enumerate([(0.9, 0.86, 0.78), (0.7, 0.32, 0.2), (0.15, 0.28, 0.25), (0.88, 0.88, 0.88)])]
def umbrella(m):
    bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=1.6, radius2=0.05, depth=0.5, location=(0, 0, 2.4)); c = bpy.context.object; c.data.materials.append(m)
    bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=0.03, depth=2.4, location=(0, 0, 1.2)); pole = bpy.context.object; pole.data.materials.append(black_pole)
    bpy.ops.object.select_all(action="DESELECT"); c.select_set(True); pole.select_set(True); bpy.context.view_layer.objects.active = c; bpy.ops.object.join(); o = bpy.context.object
    sc.collection.objects.unlink(o); return o
black_pole = simple("pole", (0.03, 0.03, 0.03), 0.5, 0.8)
UMB = [umbrella(m) for m in umb_cols]
pool_m = simple("pool", (0.02, 0.35, 0.45), 0.02, Transmission_Weight=0.4, Coat_Weight=1.0)
ac_m = simple("roof_ac", (0.75, 0.75, 0.74), 0.5); tank_m = simple("tank", (0.85, 0.85, 0.85), 0.4)
AC_UNIT = template("roof_ac_t", [((1.6, 1.0, 1.0), (0, 0, 0.5), ac_m, 0.05)])
TANK = template("tank_t", [((1.4, 1.4, 1.8), (0, 0, 0.9), tank_m, 0.3)])

def block_kind(cx, cy):
    r = math.hypot(cx, cy - RY1); ang = math.atan2(cx, cy - RY1)
    if abs(ang) < math.radians(20) and r < 650: return "low" if crnd.random() < 0.75 else "park"
    return crnd.choices(["tower", "tower", "low", "low", "park"], k=1)[0]
n_blocks = 0
R = 1700.0
for i in range(-15, 16):
    for j in range(-1, 16):
        cx, cy = i * BLOCK, RY1 + 60 + j * BLOCK + BLOCK / 2
        r = math.hypot(cx, cy - RY1); ang = math.atan2(cx, cy - RY1)
        if r > R or r < 70 or abs(ang) > math.radians(88): continue
        inner = BLOCK - ROAD; kind = block_kind(cx, cy); n_blocks += 1
        BATCH.add(grass if kind == "park" else pave, (inner, inner, 0.2), (cx, cy, GZ + 0.1))
        for sx, sy, w_, d_ in ((0, inner / 2, inner, 0.3), (0, -inner / 2, inner, 0.3), (inner / 2, 0, 0.3, inner), (-inner / 2, 0, 0.3, inner)):
            BATCH.add(curb_m, (w_, d_, 0.25), (cx + sx, cy + sy, GZ + 0.12))
        near = r < 900
        # palms along the pavement edge, street lamps between them
        if near:
            for k in range(-4, 5):
                o = k * inner / 9
                for (px, py) in ((cx + o, cy - inner / 2 + 2.0), (cx - inner / 2 + 2.0, cy + o)):
                    if kind != "park" and crnd.random() < 0.8: inst(PALM, (px, py, GZ + 0.2), crnd.uniform(0, 6.28), crnd.uniform(0.8, 1.15))
                if LAMP_POST and k % 2 == 0:
                    inst(LAMP_POST, (cx + o + 4, cy - inner / 2 + 0.8, GZ + 0.2), 0.0)
                    if not DAY: BATCH.add(lamp_glow, (0.5, 0.5, 0.15), (cx + o + 4, cy - inner / 2 + 0.8, GZ + 8.4))
        if kind == "park":
            for _ in range(14 if near else 6): inst(TREE, (cx + crnd.uniform(-inner / 2.5, inner / 2.5), cy + crnd.uniform(-inner / 2.5, inner / 2.5), GZ + 0.2), crnd.uniform(0, 6.28), crnd.uniform(0.8, 1.3))
            BATCH.add(pave, (inner * 0.9, 3.0, 0.05), (cx, cy, GZ + 0.22)); BATCH.add(pave, (3.0, inner * 0.9, 0.05), (cx, cy, GZ + 0.22))
        elif kind == "tower":
            h = crnd.choice([crnd.uniform(60, 140)] * 5 + [crnd.uniform(140, 280)] * 3 + [crnd.uniform(280, 430)])
            if DAY and abs(ang - SUN_DIR) < math.radians(14):
                h = min(h, P["floor_height"] + r * math.tan(math.radians(SUN[0] - 2.0)) - 5)
            BATCH.add(tow_m, (inner * 0.85, inner * 0.85, 14), (cx, cy, GZ + 7.2))
            if h > 25: tower(f"{i}_{j}", cx + crnd.uniform(-8, 8), cy + crnd.uniform(-8, 8), crnd.uniform(26, 50), crnd.uniform(26, 50), h)
        else:  # low-rise: two to four buildings, cafes at street level, life on the roofs
            for b_ in range(crnd.randint(2, 4)):
                bw, bd, bh = crnd.uniform(25, 45), crnd.uniform(25, 45), crnd.uniform(10, 32)
                bx, by = cx + crnd.uniform(-inner / 2 + bw / 2 + 4, inner / 2 - bw / 2 - 4), cy + crnd.uniform(-inner / 2 + bd / 2 + 4, inner / 2 - bd / 2 - 4)
                BATCH.add(tow_m, (bw, bd, bh), (bx, by, GZ + bh / 2), crnd.randint(0, 7))
                top = GZ + bh
                for _ in range(crnd.randint(2, 5)): inst(AC_UNIT, (bx + crnd.uniform(-bw / 3, bw / 3), by + crnd.uniform(-bd / 3, bd / 3), top), crnd.choice([0, 1.57]))
                if crnd.random() < 0.5: inst(TANK, (bx + crnd.uniform(-bw / 3, bw / 3), by + crnd.uniform(-bd / 3, bd / 3), top))
                if crnd.random() < 0.25: BATCH.add(pool_m, (bw * 0.5, bd * 0.3, 0.1), (bx, by, top + 0.06))
            if near and crnd.random() < 0.7:  # a cafe terrace on the pavement
                side = crnd.choice([-1, 1])
                for k in range(crnd.randint(3, 6)):
                    ux, uy = cx + (k - 2.5) * 4.5, cy + side * (inner / 2 - 5)
                    inst(crnd.choice(UMB), (ux, uy, GZ + 0.2))
                    if CAFE: inst(CAFE, (ux, uy, GZ + 0.2), crnd.uniform(0, 6.28))
# traffic: cars in both lanes of every road segment near enough to read
for i in range(-15, 16):
    for j in range(-1, 16):
        for (x0, y0, horiz) in ((i * BLOCK + BLOCK / 2, RY1 + 60 + j * BLOCK + BLOCK / 2, False), (i * BLOCK, RY1 + 60 + j * BLOCK, True)):
            r = math.hypot(x0, y0 - RY1)
            if r > 1100 or r < 60 or abs(math.atan2(x0, y0 - RY1)) > math.radians(88): continue
            for k in range(crnd.randint(2, 7)):
                lane = crnd.choice([-1, 1]); off = crnd.uniform(-BLOCK / 2 + 14, BLOCK / 2 - 14); car = crnd.choice(cars)
                if horiz: inst(car, (x0 + off, y0 + lane * 3.2, GZ + 0.02), 0 if lane > 0 else math.pi)
                else: inst(car, (x0 + lane * 3.2, y0 + off, GZ + 0.02), math.pi / 2 if lane > 0 else -math.pi / 2)
BATCH.build(); print("city blocks", n_blocks, flush=True)

# ------------------------------------------------------------------ the room
A = P["assets"]
floor_m = pbr("floor", A["floor"], scale=P["floor_scale"], rough_mul=0.85)
wall_m = pbr("wall", A["wall"], scale=0.5, tint=tuple(P["wall_tint"]))
ceil_m = simple("ceiling", (0.82, 0.8, 0.77), 0.9)
plane("floor", 2 * RX, RY1 - RY0, (0, (RY0 + RY1) / 2, 0), floor_m)
plane("ceiling", 2 * RX, RY1 - RY0, (0, (RY0 + RY1) / 2, RH), ceil_m, rot=(math.pi, 0, 0))
plane("wall_l", RY1 - RY0, RH, (-RX, (RY0 + RY1) / 2, RH / 2), wall_m, rot=(math.pi / 2, 0, math.pi / 2))
plane("wall_r", RY1 - RY0, RH, (RX, (RY0 + RY1) / 2, RH / 2), wall_m, rot=(math.pi / 2, 0, -math.pi / 2))
plane("wall_back", 2 * RX, RH, (0, RY0, RH / 2), wall_m, rot=(math.pi / 2, 0, 0))
plane("wall_win_top", 2 * RX, 0.28, (0, RY1, RH - 0.14), wall_m, rot=(math.pi / 2, 0, math.pi))
for sx in (-1, 1): plane(f"wall_win_side{sx}", 0.55, RH, (sx * (RX - 0.275), RY1, RH / 2), wall_m, rot=(math.pi / 2, 0, math.pi))
mull_m = simple("mullion", (0.03, 0.03, 0.035), 0.35, 0.8)
GX0, GX1, GZ1 = -(RX - 0.55), RX - 0.55, RH - 0.28
for i in range(5): x = GX0 + i * (GX1 - GX0) / 4; box(f"mull{i}", (0.05, 0.08, GZ1), (x, RY1, GZ1 / 2), mull_m)
box("mull_top", (GX1 - GX0, 0.08, 0.05), (0, RY1, GZ1), mull_m); box("mull_bot", (GX1 - GX0, 0.08, 0.05), (0, RY1, 0.025), mull_m)
gm, N, L, p = new_mat("window_glass"); p.inputs["Roughness"].default_value = 0.0; p.inputs["Transmission Weight"].default_value = 1.0; p.inputs["IOR"].default_value = 1.45
lp = N.new("ShaderNodeLightPath"); trn = N.new("ShaderNodeBsdfTransparent"); mxs = N.new("ShaderNodeMixShader")
L.new(lp.outputs["Is Shadow Ray"], mxs.inputs[0]); L.new(p.outputs[0], mxs.inputs[1]); L.new(trn.outputs[0], mxs.inputs[2]); L.new(mxs.outputs[0], N["Material Output"].inputs["Surface"])
plane("glass", GX1 - GX0, GZ1, (0, RY1 + 0.01, GZ1 / 2), gm, rot=(math.pi / 2, 0, 0))
# bulkhead and hidden LED cove
WARM = tuple(P["light_color"]); bulk_m = simple("bulkhead", (0.84, 0.82, 0.79), 0.85); cove_m, cove_e = emitter("cove_led", WARM)
box("bulk_b", (2 * RX, 0.45, 0.22), (0, RY0 + 0.225, RH - 0.11), bulk_m)
s0 = box("cove_b", (2 * RX - 0.9, 0.02, 0.02), (0, RY0 + 0.47, RH - 0.215), cove_m); s0.visible_camera = False; s0.visible_glossy = False
for sx in (-1, 1):
    box(f"bulk_{sx}", (0.45, RY1 - RY0, 0.22), (sx * (RX - 0.225), (RY0 + RY1) / 2, RH - 0.11), bulk_m)
    s1 = box(f"cove_{sx}", (0.02, RY1 - RY0 - 0.6, 0.02), (sx * (RX - 0.47), (RY0 + RY1) / 2, RH - 0.215), cove_m); s1.visible_camera = False; s1.visible_glossy = False
dl_m, dl_e = emitter("downlight", WARM); downs = []
trim_m = simple("dl_trim", (0.9, 0.9, 0.88), 0.35); refl_m = simple("dl_reflector", (0.6, 0.58, 0.55), 0.25, 1.0)
for y in [RY0 + 0.9 + i * (RY1 - RY0 - 1.6) / 3 for i in range(4)]:
    for sx in (-1, 1):
        cyl(f"dlt{sx}{y:.2f}", 0.048, 0.006, (sx * (RX - 0.225), y, RH - 0.219), trim_m); cyl(f"dlr{sx}{y:.2f}", 0.038, 0.008, (sx * (RX - 0.225), y, RH - 0.216), refl_m)
        cyl(f"dl{sx}{y:.2f}", 0.026, 0.003, (sx * (RX - 0.225), y, RH - 0.212), dl_m)
        l = bpy.data.lights.new("dl", "SPOT"); l.spot_size = math.radians(70); l.spot_blend = 0.6; l.color = WARM; l.shadow_soft_size = 0.03
        o = link(bpy.data.objects.new("dlO", l)); o.location = (sx * (RX - 0.225), y, RH - 0.24); downs.append(l)
cove_fill = bpy.data.lights.new("cove_fill", "AREA"); cove_fill.shape = "RECTANGLE"; cove_fill.size = 2 * RX - 1.2; cove_fill.size_y = RY1 - RY0 - 1.2; cove_fill.color = WARM
cf = link(bpy.data.objects.new("cove_fillO", cove_fill)); cf.location = (0, (RY0 + RY1) / 2, RH - 0.02); cf.visible_camera = False

# ------------------------------------------------------------------ furniture (sofa wall = -x side before mirroring)
SOFA_X = -RX + 0.65; CY = (RY0 + RY1) / 2 + 0.3
rug_m = pbr("rug", A["rug"], scale=1.6, tint=tuple(P["rug_tint"]), tint_mix=0.45)
box("rug", (2.0, 2.8, 0.012), (X(-RX + 2.15), CY, 0.006), rug_m, bevel=0.004)
import_model(A["sofa"], (X(SOFA_X), CY, 0), rot_z=-MX * math.pi / 2, fit=(2.9, 1.1, 1.0))
TABLE = Vector((X(-RX + 2.2), CY, 0))
tbl = import_model(A["coffee_table"], TABLE, fit=(1.25, 0.8, 0.5))
import_model(A["chair"], (X(-RX + 3.6), CY + 1.0, 0), rot_z=MX * math.radians(115), fit=(0.95, 0.95, 1.1))
import_model(A["side_table"], (X(SOFA_X), CY + 1.75, 0), fit=(0.6, 0.6, 0.65))
if A.get("decor"): import_model(A["decor"][0], (X(SOFA_X), CY + 1.75, 0.6), fit=(0.3, 0.3, 0.45))
plants = A["plants"]
import_model(plants[0], (X(-RX + 0.45), RY0 + 1.0, 0), keep=0, fit=(0.9, 0.9, 1.5))
import_model(plants[1 % len(plants)], (X(RX - 0.55), RY1 - 0.65, 0), keep=0, rot_z=0.8, fit=(0.9, 0.9, 1.6))
if len(plants) > 2: import_model(plants[2], (X(RX - 1.7), RY1 - 0.55, 0), keep=0, rot_z=0.3, fit=(0.8, 0.8, 1.3))
bpy.context.view_layer.update()
TABLE_TOP = max([0.38] + [(o.matrix_world @ Vector(c)).z for o in (tbl.children_recursive if tbl else []) if o.type == "MESH" for c in o.bound_box])

# ------------------------------------------------------------------ the home's own lights
brass = simple("brass", (0.72, 0.52, 0.28), 0.3, 1.0); sc_m, sc_e = emitter("sconce_glow", WARM); sconces = []
for y in (CY - 1.3, CY + 1.3):
    cyl(f"sconce{y:.2f}", 0.045, 0.22, (X(-RX + 0.07), y, 1.85), brass)
    cyl(f"st{y:.2f}", 0.04, 0.004, (X(-RX + 0.07), y, 1.962), sc_m); cyl(f"sb{y:.2f}", 0.04, 0.004, (X(-RX + 0.07), y, 1.738), sc_m)
    for d in (1, -1):
        l = bpy.data.lights.new("sc", "SPOT"); l.spot_size = math.radians(55); l.spot_blend = 0.4; l.color = WARM; l.shadow_soft_size = 0.02
        o = link(bpy.data.objects.new("scO", l)); o.location = (X(-RX + 0.07), y, 1.85 + d * 0.13); o.rotation_euler = (0 if d > 0 else math.pi, 0, 0); sconces.append(l)
LAMP = Vector((X(-RX + 4.25), CY + 1.55, 0)); black_metal = simple("black_metal", (0.02, 0.02, 0.02), 0.4, 0.9)
cyl("lamp_base", 0.16, 0.02, (LAMP.x, LAMP.y, 0.01), black_metal); cyl("lamp_pole", 0.012, 1.45, (LAMP.x, LAMP.y, 0.735), black_metal)
shade_m, N, L, p = new_mat("shade"); p.inputs["Base Color"].default_value = (0.92, 0.88, 0.8, 1); p.inputs["Roughness"].default_value = 0.8
tl = N.new("ShaderNodeBsdfTranslucent"); tl.inputs["Color"].default_value = (1.0, 0.82, 0.6, 1); ms = N.new("ShaderNodeMixShader"); ms.inputs[0].default_value = 0.55
L.new(p.outputs[0], ms.inputs[1]); L.new(tl.outputs[0], ms.inputs[2]); L.new(ms.outputs[0], N["Material Output"].inputs["Surface"])
bpy.ops.mesh.primitive_cylinder_add(vertices=96, radius=0.23, depth=0.32, location=(LAMP.x, LAMP.y, 1.5), end_fill_type="NOTHING"); shade = bpy.context.object
shade.data.materials.append(shade_m); md = shade.modifiers.new("s", "SOLIDIFY"); md.thickness = 0.004; bpy.ops.object.shade_smooth()
bulb_m, bulb_e = emitter("bulb", WARM); cyl("bulb", 0.03, 0.06, (LAMP.x, LAMP.y, 1.48), bulb_m)
lampL = bpy.data.lights.new("lampL", "POINT"); lampL.color = WARM; lampL.shadow_soft_size = 0.06; link(bpy.data.objects.new("lampO", lampL)).location = (LAMP.x, LAMP.y, 1.48)

# ------------------------------------------------------------------ AC and wall panel (the wall opposite the sofa)
plastic = simple("ac_plastic", (0.92, 0.92, 0.91), 0.3, Coat_Weight=0.4, Coat_Roughness=0.15)
ACP = Vector((X(RX - 0.12), CY - 0.3, RH - 0.62))
acb = rounded_slab("ac_body", 0.23, 0.26, 1.0, 0.06, 0.006, plastic); acb.rotation_euler = (-math.pi / 2, 0, 0); acb.location = ACP  # depth along x, length along the wall, rounded front edges
seam_m = simple("ac_seam", (0.55, 0.55, 0.55), 0.5); vent_m = simple("ac_vent", (0.08, 0.08, 0.08), 0.6)
box("ac_seam", (0.002, 0.96, 0.003), ACP + Vector((-MX * 0.1155, 0, 0.05)), seam_m)
for k in range(22): box(f"ac_slot{k}", (0.12, 0.012, 0.003), ACP + Vector((0, -0.42 + k * 0.04, 0.1305)), vent_m)
import bmesh
lv = bmesh.new(); prof = [(-0.0, -0.0), (-0.03, -0.012), (-0.06, -0.01), (-0.085, 0.004)]
for i_, (px, pz) in enumerate(prof):
    lv.verts.new((px, -0.46, pz)); lv.verts.new((px, 0.46, pz))
lv.verts.ensure_lookup_table()
for i_ in range(len(prof) - 1): lv.faces.new((lv.verts[2 * i_], lv.verts[2 * i_ + 1], lv.verts[2 * i_ + 3], lv.verts[2 * i_ + 2]))
lme = bpy.data.meshes.new("ac_louvre"); lv.to_mesh(lme); lv.free(); flap = link(bpy.data.objects.new("ac_flap", lme)); lme.materials.append(plastic)
sol = flap.modifiers.new("t", "SOLIDIFY"); sol.thickness = 0.004
for f_ in lme.polygons: f_.use_smooth = True
flap_piv = link(bpy.data.objects.new("flap_pivot", None)); flap_piv.location = ACP + Vector((-MX * 0.09, 0, -0.128)); flap.parent = flap_piv; flap.scale.x = MX
disp_m, N, L, p = new_mat("ac_display"); p.inputs["Base Color"].default_value = (0, 0, 0, 1); p.inputs["Roughness"].default_value = 0.05; p.inputs["Coat Weight"].default_value = 1.0
dtx = N.new("ShaderNodeTexImage"); dtx.image = bpy.data.images.load(os.path.join(TEX, "thermo.png")); dmp = N.new("ShaderNodeMapping"); dtc = N.new("ShaderNodeTexCoord")
dmp.inputs["Scale"].default_value = (0.62, 0.32, 1); dmp.inputs["Location"].default_value = (0.08, 0.36, 0); L.new(dtc.outputs["UV"], dmp.inputs["Vector"]); L.new(dmp.outputs["Vector"], dtx.inputs["Vector"])
L.new(dtx.outputs["Color"], p.inputs["Emission Color"]); p.inputs["Emission Strength"].default_value = 0.0; led_e = p.inputs["Emission Strength"]
plane("ac_display", 0.07, 0.035, ACP + Vector((-MX * 0.1162, 0.33, 0.0)), disp_m, rot=(math.pi / 2, 0, -MX * math.pi / 2))
THP = Vector((X(RX - 0.006), RY0 + 1.35, 1.35)); panel_body = simple("panel_body", (0.06, 0.06, 0.065), 0.3, 0.2, Coat_Weight=1.0)
bp = rounded_slab("thermo_back", 0.1, 0.142, 0.006, 0.01, 0.0015, simple("backplate", (0.86, 0.85, 0.83), 0.4)); bp.rotation_euler = (math.pi / 2, 0, -MX * math.pi / 2); bp.location = THP + Vector((MX * 0.003, 0, 0))
pb = rounded_slab("thermo_body", 0.086, 0.128, 0.009, 0.008, 0.0012, panel_body); pb.rotation_euler = (math.pi / 2, 0, -MX * math.pi / 2); pb.location = THP + Vector((-MX * 0.002, 0, 0))
th_m, N, L, p = new_mat("thermo_screen"); p.inputs["Base Color"].default_value = (0, 0, 0, 1); p.inputs["Roughness"].default_value = 0.05; p.inputs["Coat Weight"].default_value = 1.0
tt = N.new("ShaderNodeTexImage"); tt.image = bpy.data.images.load(os.path.join(TEX, "thermo.png")); L.new(tt.outputs["Color"], p.inputs["Emission Color"]); p.inputs["Emission Strength"].default_value = 0.0
plane("thermo_screen", 0.078, 0.117, THP + Vector((-MX * 0.0065, 0, 0)), th_m, rot=(math.pi / 2, 0, -MX * math.pi / 2))

# ------------------------------------------------------------------ sheer curtains (shape keys: open -> closed)
crepe = pbr("curtain", A["curtain"], scale=3.0, tint=tuple(P["curtain_tint"]), tint_mix=0.92)
cn = crepe.node_tree.nodes; cp = cn["Principled BSDF"]; cp.inputs["Alpha"].default_value = 0.62
ctl = cn.new("ShaderNodeBsdfTranslucent"); ctl.inputs["Color"].default_value = (*P["curtain_tint"], 1); cmx = cn.new("ShaderNodeMixShader"); cmx.inputs[0].default_value = 0.45
crepe.node_tree.links.new(cp.outputs[0], cmx.inputs[1]); crepe.node_tree.links.new(ctl.outputs[0], cmx.inputs[2]); crepe.node_tree.links.new(cmx.outputs[0], cn["Material Output"].inputs["Surface"])
def curtain(name, x_fixed, x_far, start_frac):
    import bmesh
    me = bpy.data.meshes.new(name); bm = bmesh.new(); cols, rows, Hc = 160, 24, GZ1 - 0.02; yb = RY1 - 0.17
    vs = [[bm.verts.new((0, 0, 0)) for _ in range(cols + 1)] for _ in range(rows + 1)]
    for r in range(rows):
        for c in range(cols): bm.faces.new((vs[r][c], vs[r][c + 1], vs[r + 1][c + 1], vs[r + 1][c]))
    bm.to_mesh(me); bm.free(); o = link(bpy.data.objects.new(name, me)); me.materials.append(crepe)
    for f in me.polygons: f.use_smooth = True
    def state(frac):
        span = (x_far - x_fixed) * frac; amp = lerp(0.075, 0.03, frac); out = []
        for r in range(rows + 1):
            z = Hc - Hc * r / rows + 0.01; sway = 0.004 * (r / rows) ** 2
            for c in range(cols + 1):
                u = c / cols; out.append((x_fixed + span * u, yb + amp * math.sin(u * 26 * 2 * math.pi) + sway * math.sin(u * 7), z))
        return out
    o.shape_key_add(name="open"); k1 = o.shape_key_add(name="closed")
    for v, c in zip(o.data.shape_keys.key_blocks["open"].data, state(start_frac)): v.co = c
    for v, c in zip(k1.data, state(1.0)): v.co = c
    for v, c in zip(o.data.vertices, state(start_frac)): v.co = c
    return k1
kl = curtain("curtain_l", GX0 - 0.1, 0.02, 0.17); kr = curtain("curtain_r", GX1 + 0.1, -0.02, 0.17)
box("curtain_track", (GX1 - GX0 + 0.4, 0.04, 0.025), (0, RY1 - 0.17, GZ1 + 0.01), black_metal)
cyl("curtain_motor", 0.022, 0.32, (GX1 + 0.32, RY1 - 0.17, GZ1 - 0.01), simple("motor", (0.85, 0.85, 0.84), 0.35), rot=(0, math.pi / 2, 0))

# ------------------------------------------------------------------ the phone on the coffee table
PW, PHh, PD = 0.0745, 0.1605, 0.0082
PHONE = Vector((TABLE.x + MX * 0.12, TABLE.y - 0.25, TABLE_TOP + PD / 2 + 0.001))
phone = link(bpy.data.objects.new("phone", None)); phone.location = PHONE
alu = simple("frame_metal", tuple(P["phone_color"]), 0.18, 1.0, Anisotropic=0.6); blk = simple("black_glass", (0, 0, 0), 0.02, Coat_Weight=1.0, Coat_Roughness=0.02)
b_ = rounded_slab("p_body", PW, PHh, PD - 0.0012, 0.0105, 0.0011, alu); b_.parent = phone              # flat titanium band, rounded corners
f_ = rounded_slab("p_front", PW - 0.0006, PHh - 0.0006, 0.0007, 0.0102, 0.0005, blk); f_.location = (0, 0, PD / 2 - 0.0005); f_.parent = phone
k_ = rounded_slab("p_back", PW - 0.0006, PHh - 0.0006, 0.0007, 0.0102, 0.0005, simple("back_glass", tuple(P["phone_color"]), 0.35, 0.2, Coat_Weight=0.6)); k_.location = (0, 0, -PD / 2 + 0.0005); k_.parent = phone
for nm, yy, ln, sd in (("btn_power", 0.02, 0.018, 1), ("btn_up", 0.035, 0.012, -1), ("btn_dn", 0.018, 0.012, -1), ("btn_act", 0.055, 0.007, -1)):
    bt = rounded_slab(nm, 0.0012, ln, 0.0026, 0.0006, 0.0, alu); bt.location = (sd * (PW / 2 + 0.0004), yy, 0); bt.parent = phone
scr_m, N, L, p = new_mat("p_screen"); p.inputs["Base Color"].default_value = (0, 0, 0, 1); p.inputs["Roughness"].default_value = 0.03; p.inputs["Coat Weight"].default_value = 1.0
a0 = N.new("ShaderNodeTexImage"); a0.image = bpy.data.images.load(os.path.join(TEX, "app0.png")); a1 = N.new("ShaderNodeTexImage"); a1.image = bpy.data.images.load(os.path.join(TEX, "app1.png"))
mxp = N.new("ShaderNodeMix"); mxp.data_type = "RGBA"; mxp.name = "press"; L.new(a0.outputs["Color"], mxp.inputs[6]); L.new(a1.outputs["Color"], mxp.inputs[7]); L.new(mxp.outputs[2], p.inputs["Emission Color"])
mk = N.new("ShaderNodeTexImage"); mk.image = bpy.data.images.load(os.path.join(TEX, "mask.png")); L.new(mk.outputs["Color"], p.inputs["Alpha"]); p.inputs["Emission Strength"].default_value = 0.0
s_ = plane("p_screen", PW - 0.0045, PHh - 0.0045, (0, 0, PD / 2 + 0.00025), scr_m); s_.parent = phone

# ------------------------------------------------------------------ camera: per-beat shot templates (variant picked by the plan)
cam_d = bpy.data.cameras.new("cam"); cam_d.sensor_fit = "VERTICAL"; cam_d.sensor_height = 24; cam_d.dof.use_dof = True; cam_d.dof.aperture_blades = 9
cam = link(bpy.data.objects.new("cam", cam_d)); sc.camera = cam
WIN = Vector((0, RY1, 1.45)); DOOR = Vector((X(RX - 0.75), RY0 + 0.6, 1.62)); ROOM = Vector((X(-RX + 2.0), CY + 0.6, 0.95))
# phone yaw: its top points away from wherever the tap shot looks from
def v3(x, y, z): return Vector((x, y, z))
def shots(kind, var):
    """(start pose, end pose) for a beat. A pose = (position, target, f-stop, lens)."""
    ph = PHONE + Vector((0, 0, 0.005))
    if kind == "hook":
        # every hook looks toward the window: the city is the only light in the room
        HW = v3(X(-RX + 1.8), RY1 - 0.6, 1.15)
        return [((DOOR, HW, 2.8, 30), (DOOR.lerp(HW, 0.22), HW, 2.8, 32)),
                ((v3(X(RX - 1.6), RY0 + 0.9, 1.35), v3(X(0.4), RY1, 1.3), 2.8, 28), (v3(X(RX - 1.9), RY0 + 1.5, 1.3), v3(X(0.2), RY1, 1.25), 2.8, 30)),
                ((v3(X(-RX + 1.0), RY0 + 0.7, 1.1), WIN, 2.8, 28), (v3(X(-RX + 1.4), RY0 + 1.2, 1.15), WIN, 2.8, 30))][var % 3]
    if kind == "tap":
        off = [v3(MX * 0.2, -0.32, 0.36), v3(-MX * 0.22, -0.3, 0.33), v3(0.0, -0.36, 0.3)][var % 3]
        return ((ph + off * 1.15, ph, 2.4, 60), (ph + off * 0.78, ph, 2.2, 68))
    if kind == "lights":
        return [((v3(X(-RX + 3.3), RY0 + 1.3, 1.25), v3(X(-RX + 0.3), CY, 2.3), 4.0, 30), (v3(X(-RX + 3.8), RY0 + 1.6, 1.4), v3(X(-RX + 0.6), CY + 1.0, 1.6), 4.0, 30)),
                ((v3(X(RX - 1.0), CY - 1.6, 1.5), v3(X(-RX), CY + 0.4, 1.9), 4.0, 28), (v3(X(RX - 1.4), CY - 1.0, 1.55), v3(X(-RX), CY + 1.2, 1.5), 4.0, 28))][var % 2]
    if kind == "curtains":
        return [((v3(X(0.6), RY1 - 3.0, 1.42), v3(X(0.1), RY1, 1.45), 4.0, 32), (v3(X(0.75), RY1 - 2.7, 1.55), v3(X(0.25), RY1, 1.62), 4.0, 32)),
                ((v3(X(-1.0), RY1 - 2.4, 1.2), v3(X(0.8), RY1, 1.7), 4.0, 30), (v3(X(-0.8), RY1 - 2.2, 1.3), v3(X(1.0), RY1, 1.6), 4.0, 30))][var % 2]
    if kind == "climate":
        a_from = v3(X(RX - 2.65), ACP.y - 0.85, 1.62)
        return ((a_from, ACP + v3(0, 0, -0.3), 4.0, 30), (v3(X(RX - 1.35), THP.y + 0.55, 1.5), THP, 2.8, 58))
    if kind == "offer":
        return [((v3(X(RX - 1.3), RY0 + 1.4, 1.5), ROOM, 4.0, 30), (DOOR + v3(0, -0.1, 0.1), ROOM + v3(0, 0, -0.1), 4.0, 26)),
                ((v3(X(0.2), CY - 0.6, 1.25), WIN + v3(0, 0, -0.3), 4.0, 30), (v3(X(RX - 0.8), RY0 + 0.8, 1.7), ROOM, 4.0, 26))][var % 2]
    raise KeyError(kind)
KEYS = []
for b in BEATS:
    if b["kind"] == "end": continue
    a, z = shots(b["kind"], b.get("cam", 0)); KEYS.append((b["t0"], a)); KEYS.append((b["t1"] - 0.6 if b["kind"] != "offer" else b["t1"], z))
def cam_pose(t):
    for i in range(len(KEYS) - 1):
        t0, (p0, q0, f0, l0) = KEYS[i]; t1, (p1, q1, f1, l1) = KEYS[i + 1]
        if t <= t1 or i == len(KEYS) - 2:
            k = smooth((t - t0) / (t1 - t0)) if t1 > t0 else 1.0
            return p0.lerp(p1, k), q0.lerp(q1, k), lerp(f0, f1, k), lerp(l0, l1, k)
def handheld(t):
    n = lambda a, b, c: math.sin(t * a + b) * 0.6 + math.sin(t * a * 2.3 + c) * 0.4
    return Vector((0.006 * n(0.9, 0.3, 1.7), 0.005 * n(0.7, 2.1, 0.4), 0.004 * n(1.1, 1.0, 2.6))), (0.0012 * n(0.8, 0.5, 1.3), 0.0016 * n(0.6, 1.9, 0.2))
tap = beat("tap")
look_from = shots("tap", tap.get("cam", 0))[1][0] if tap else PHONE + Vector((0, -0.4, 0.3))
d_ = PHONE - look_from; phone.rotation_euler.z = math.atan2(-d_.x, d_.y)

# ------------------------------------------------------------------ per-frame state
def bt(kind, a=0.0, b=None):
    """Times inside a beat: (t0 + a, t0 + b) or (t0 + a, t1)."""
    x = beat(kind)
    if not x: return (1e9, 1e9 + 1)
    return (x["t0"] + a, x["t0"] + b if b is not None else x["t1"])
def key(o, path, fr): o.keyframe_insert(path, frame=fr)
def kv(sock, v, fr): sock.default_value = v; sock.keyframe_insert("default_value", frame=fr)
def apply(t):
    fr = t * FPS
    off = beat("offer"); dim = 1 - smooth(prog(t, off["t1"] - 0.6, off["t1"])) * 0.85
    pp = scr_m.node_tree.nodes["Principled BSDF"]; tb = beat("tap")
    kv(pp.inputs["Emission Strength"], 1.6 * smooth(prog(t, tb["t0"] - 0.9, tb["t0"] - 0.4)) * (1 - 0.6 * smooth(prog(t, tb["t1"] + 2.0, tb["t1"] + 3.5))), fr)
    kv(scr_m.node_tree.nodes["press"].inputs[0], smooth(prog(t, tb["t0"] + tb["press"], tb["t0"] + tb["press"] + 0.25)), fr)
    lb = beat("lights")
    if lb: lt, lvl = (lb["t0"] + 0.2, lb["t0"] + 1.9), 1.0
    else:  # by day the "Arrive home" tap brings the lights up softly, so the room never goes gloomy behind closed sheers
        lt, lvl = (tb["t0"] + tb["press"] + 0.5, tb["t0"] + tb["press"] + 2.4), 0.6
    dim = dim * lvl
    c = smooth(prog(t, *lt)) ** 1.6 * dim; kv(cove_e.inputs["Strength"], 60 * c, fr); cove_fill.energy = 220 * c; key(cove_fill, "energy", fr)
    d = smooth(prog(t, lt[0] + 0.6, lt[1] + 0.6)) ** 1.6 * dim; kv(dl_e.inputs["Strength"], 25 * d, fr)
    for l in downs: l.energy = 32 * d; key(l, "energy", fr)
    s = smooth(prog(t, lt[0] + 1.2, lt[1] + 1.2)) ** 1.6 * dim; kv(sc_e.inputs["Strength"], 30 * s, fr)
    for l in sconces: l.energy = 28 * s; key(l, "energy", fr)
    q = smooth(prog(t, lt[0] + 2.1, lt[1] + 2.1)) ** 1.6 * dim; kv(bulb_e.inputs["Strength"], 40 * q, fr); lampL.energy = 45 * q; key(lampL, "energy", fr)
    k = smooth(prog(t, *bt("curtains", 0.2, 3.3)))
    for kb in (kl, kr): kb.value = k; key(kb, "value", fr)
    ca, cb = bt("climate", 0.0, 0.5); tn = th_m.node_tree.nodes["Principled BSDF"]; kv(tn.inputs["Emission Strength"], 1.2 * smooth(prog(t, ca - 0.3, ca + 0.2)) * dim, fr)
    flap_piv.rotation_euler = (0, MX * -math.radians(55) * ease_out(prog(t, ca + 0.2, ca + 1.1)), 0); key(flap_piv, "rotation_euler", fr)
    kv(led_e, 1.5 * smooth(prog(t, ca + 0.1, ca + 0.3)) * dim, fr)
    pos, tgt, fs, lens = cam_pose(t); dp, dr = handheld(t)
    cam.location = pos + dp; e = (tgt - pos).to_track_quat("-Z", "Y").to_euler(); e.x += dr[0]; e.z += dr[1]; cam.rotation_euler = e
    key(cam, "location", fr); key(cam, "rotation_euler", fr)
    cam_d.lens = lens; cam_d.dof.focus_distance = (tgt - pos).length; cam_d.dof.aperture_fstop = fs
    cam_d.keyframe_insert("lens", frame=fr); cam_d.dof.keyframe_insert("focus_distance", frame=fr); cam_d.dof.keyframe_insert("aperture_fstop", frame=fr)

def check():
    """Every 0.25 s: the camera must be inside the room, and nothing may sit within 0.35 m in front of the lens."""
    dg = bpy.context.evaluated_depsgraph_get(); bad = []
    t = 0.0
    while t < END - 0.05:
        pos, tgt, fs, lens = cam_pose(t)
        inside = -RX + 0.1 < pos.x < RX - 0.1 and RY0 + 0.1 < pos.y < RY1 - 0.25 and 0.15 < pos.z < RH - 0.25
        d = (tgt - pos).normalized(); hit, loc, *_ = sc.ray_cast(dg, pos, d, distance=0.35)
        near = (tgt - pos).length > 0.45 and hit
        if not inside or near: bad.append(round(t, 2))
        t += 0.25
    return bad

def setup(width, samples, f0, f1):
    for f in range(max(0, f0 - 2), min(sc.frame_end, f1 + 2) + 1): apply(f / FPS)
    sc.render.resolution_x = width; sc.render.resolution_y = int(round(width * 16 / 9 / 2) * 2); C.samples = samples
    sc.render.image_settings.file_format = "PNG"; sc.render.image_settings.color_depth = "16"

if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[2] == "--check":
        bad = check(); print(json.dumps({"blocked": bad})); sys.exit(2 if bad else 0)
    if len(sys.argv) > 2 and sys.argv[2] == "--stills":
        out = sys.argv[3]; os.makedirs(out, exist_ok=True); setup(int(os.environ.get("W", "360")), int(os.environ.get("S", "20")), 0, sc.frame_end)
        for b in BEATS:
            if b["kind"] == "end": continue
            for frac in (0.3, 0.85):
                t = b["t0"] + (b["t1"] - b["t0"]) * frac; sc.frame_set(int(t * FPS)); sc.render.filepath = os.path.join(out, f"{t:05.2f}_{b['kind']}.png"); bpy.ops.render.render(write_still=True)
        sys.exit(0)
    out, width, samples, f0, f1 = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6])
    setup(width, samples, f0, f1); os.makedirs(out, exist_ok=True)
    for f in range(f0, f1 + 1):
        path = os.path.join(out, f"{f:05d}.png")
        if os.path.exists(path): continue
        sc.frame_set(f); sc.render.filepath = path; bpy.ops.render.render(write_still=True); print(f"frame {f}", flush=True)
