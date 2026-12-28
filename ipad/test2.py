# Claude's iPad test, step by step. Every step is written to a log file first, so if the app crashes,
# the next run shows how far it got.
import bpy, os, time, platform, ssl, urllib.request

D = os.path.expanduser("~/Documents/autorender"); os.makedirs(D, exist_ok=True)
LOG = os.path.join(D, "log.txt")
if os.path.exists(LOG):
    print("===== LAST RUN GOT THIS FAR =====\n" + open(LOG).read())
open(LOG, "w").close()

def step(msg):
    with open(LOG, "a") as f: f.write(msg + "\n")
    print(msg, flush=True)

step(f"Blender {bpy.app.version_string} on {platform.system()} {platform.machine()}")
try:
    import _cycles; oidn = bool(getattr(_cycles, "with_openimagedenoise", False))
except Exception:
    oidn = False
step(f"Denoiser: {'yes' if oidn else 'no'}")
gpu = "none"
try:
    cp = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("METAL", "CUDA", "OPTIX", "HIP", "ONEAPI"):
        try:
            cp.compute_device_type = kind; cp.refresh_devices()
            ds = [d for d in cp.devices if d.type == kind]
            if ds: gpu = kind + " (" + ", ".join(d.name for d in ds) + ")"; break
        except Exception: pass
    for d in cp.devices: d.use = True
except Exception as e:
    gpu = f"error: {e}"
step(f"GPU: {gpu}")
dev = "GPU" if gpu.split(" ")[0] in ("METAL", "CUDA", "OPTIX", "HIP", "ONEAPI") else "CPU"

def render(sc, path, label):
    sc.render.engine = "CYCLES"; sc.cycles.device = dev; sc.cycles.use_denoising = oidn
    im = sc.render.image_settings
    try: im.media_type = "IMAGE"
    except Exception: pass
    im.file_format = "PNG"; im.color_depth = "8"; sc.render.filepath = path
    step(f"{label}: starting on {dev} ...")
    t = time.time(); bpy.ops.render.render(write_still=True, scene=sc.name)
    step(f"{label}: {time.time() - t:.1f} s")

# 1) a tiny render of the scene that is open now (tests the GPU on its own)
sc0 = bpy.context.scene; sc0.render.resolution_x, sc0.render.resolution_y = 256, 256; sc0.cycles.samples = 8
render(sc0, os.path.join(D, "tiny.png"), "Step 1, tiny test render")

# 2) bring in our real shot WITHOUT opening it (appending is safe on this app)
f = os.path.join(D, "iPad_test.blend")
step(f"Step 2, scene file present: {os.path.exists(f)} ({os.path.getsize(f) // 1048576 if os.path.exists(f) else 0} MB)")
with bpy.data.libraries.load(f, link=False) as (src, dst):
    dst.scenes = list(src.scenes[:1])
sc = dst.scenes[0]; sc.cycles.samples = 8
step(f"Step 2, loaded: {len(sc.objects)} objects")

# 3) the real frame, twice (the first includes GPU warm-up)
for k in (1, 2):
    render(sc, os.path.join(D, f"test_frame_{k}.png"), f"Step 3, real frame {k}")
step("Cloud machine: about 24 s for this frame")
step("===== TEST RESULTS DONE =====")
