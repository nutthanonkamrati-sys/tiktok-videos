# Claude's iPad test. Downloads the test scene, opens it, renders one real frame twice, prints the results.
import bpy, os, urllib.request, time, ssl
PEM = os.path.expanduser("~/Documents/autorender/cacert.pem")   # certificate list downloaded once with curl in the Terminal
CTX = ssl.create_default_context(cafile=PEM) if os.path.exists(PEM) else ssl.create_default_context()
print("certificates:", PEM if os.path.exists(PEM) else "none")
d = os.path.expanduser("~/Documents/autorender"); os.makedirs(d, exist_ok=True); f = os.path.join(d, "iPad_test.blend")
print("Downloading the test scene (18 MB) ..."); t = time.time()
if not os.path.exists(f): open(f, "wb").write(urllib.request.urlopen("https://raw.githubusercontent.com/nutthanonkamrati-sys/tiktok-videos/main/ipad/iPad_test.blend", context=CTX, timeout=300).read())
print(f"Downloaded in {time.time() - t:.0f} s. Opening it ...")
bpy.ops.wm.open_mainfile(filepath=f)
print("Opened. Rendering: the first frame is slow while the GPU warms up, so give it a few minutes.")
import bpy, time, os, platform, urllib.request

R = []
def add(k, v):
    R.append(f"{k}: {v}"); print(k, v)

add("Blender", bpy.app.version_string)
add("Device", f"{platform.system()} {platform.machine()}")
try:
    import _cycles
    oidn = bool(getattr(_cycles, "with_openimagedenoise", False))
except Exception:
    oidn = False
add("Denoiser", "yes" if oidn else "no")

gpu = "none"
try:
    cp = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("METAL", "CUDA", "OPTIX", "HIP", "ONEAPI"):
        try:
            cp.compute_device_type = kind; cp.refresh_devices()
            ds = [d for d in cp.devices if d.type == kind]
            if ds:
                gpu = kind + " (" + ", ".join(d.name for d in ds) + ")"; break
        except Exception:
            pass
    for d in cp.devices: d.use = True
except Exception as e:
    gpu = f"error: {e}"
add("GPU", gpu)

try:
    t = time.time()
    r = urllib.request.urlopen(urllib.request.Request("https://api.github.com/repos/nutthanonkamrati-sys/tiktok-videos",
                                                      headers={"User-Agent": "ipad-test"}), timeout=20, context=CTX)
    add("Internet", f"OK ({r.status}, {time.time() - t:.1f} s)")
except Exception as e:
    add("Internet", f"FAILED: {e}")
add("Timers", "yes" if hasattr(bpy.app, "timers") else "no")
try:
    import numpy; add("NumPy", numpy.__version__)
except Exception as e:
    add("NumPy", f"missing: {e}")

sc = bpy.context.scene
sc.cycles.device = "GPU" if gpu.split(" ")[0] in ("METAL", "CUDA", "OPTIX", "HIP", "ONEAPI") else "CPU"
sc.cycles.samples = 8; sc.cycles.use_denoising = oidn
im = sc.render.image_settings
try: im.media_type = "IMAGE"
except Exception: pass
im.file_format = "PNG"; im.color_depth = "8"
folder = bpy.utils.user_resource("DATAFILES", path="autorender", create=True)
for k in (1, 2):   # the first one includes the GPU warm-up, the second is the real speed
    sc.render.filepath = os.path.join(folder, f"test_frame_{k}.png"); t = time.time()
    try:
        bpy.ops.render.render(write_still=True); add(f"Frame {k}", f"{time.time() - t:.1f} s on {sc.cycles.device}")
    except Exception as e:
        add(f"Frame {k}", f"FAILED: {e}"); break
add("Cloud machine", "about 24 s for this frame")

txt = bpy.data.texts.get("TEST_RESULTS") or bpy.data.texts.new("TEST_RESULTS"); txt.clear(); txt.write("\n".join(R))

def draw(self, context):
    for line in R: self.layout.label(text=line)
try:
    bpy.context.window_manager.popup_menu(draw, title="Test results", icon="INFO")
except Exception as e:
    print("no window for the popup:", e)

print("\n===== TEST RESULTS =====\n" + "\n".join(R))
