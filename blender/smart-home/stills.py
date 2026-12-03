"""Check stills: T="1.0,6.5" W=540 S=32 OUT=st HDRI=rooftop_night python stills.py"""
import os, runpy, time
HERE = os.path.dirname(os.path.abspath(__file__))
TIMES = [float(x) for x in os.environ.get("T", "1.0,4.0,6.5,11.5,15.5,18.5,20.5,25.0").split(",")]
g = runpy.run_path(os.path.join(HERE, "smart_home.py"), run_name="lib")
import bpy
sc = bpy.context.scene
g["setup"](int(os.environ.get("W", "270")), int(os.environ.get("S", "16")), 0, sc.frame_end)
out = os.environ.get("OUT", "st"); os.makedirs(out, exist_ok=True)
for t in TIMES:
    t0 = time.time(); sc.frame_set(int(t * 24)); sc.render.filepath = os.path.join(out, f"{os.environ.get('HDRI', 'x')}_{t:05.1f}.png")
    bpy.ops.render.render(write_still=True); print("rendered", t, round(time.time() - t0, 1), "s", flush=True)
