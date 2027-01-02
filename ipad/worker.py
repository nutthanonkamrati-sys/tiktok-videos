# Claude's auto-render worker for Blender Local on Teeras's iPad.
# Start: the 3-line paste + Run Script. Stop: close the app (frames already sent are kept).
# Jobs: Claude puts each built shot on the "ipad-jobs" branch (jobs/<tag>/job.blend, listed in jobs/queue.json).
# This worker renders frames on the GPU (with the denoiser), from the last frame backwards, and saves each one to the
# same branch as jobs/<tag>/frames/f0000.png. Frames Claude's machine already has (jobs/<tag>/cloud_done.json) are skipped.
import bpy, os, json, time, math, ssl, urllib.request, urllib.error
from mathutils import Matrix, Euler, Vector

REPO = "nutthanonkamrati-sys/tiktok-videos"; API = "https://api.github.com/repos/" + REPO
D = os.path.expanduser("~/Documents/autorender"); os.makedirs(D, exist_ok=True)
CTX = ssl.create_default_context(cafile=os.path.join(D, "cacert.pem"))
KEY = open(os.path.join(D, "key.txt")).read().strip()
LOG = os.path.join(D, "worker_log.txt")


RECENT = []


def say(m):
    m = time.strftime("%H:%M:%S ") + m; print(m, flush=True); RECENT.append(m); del RECENT[:-8]
    with open(LOG, "a") as f: f.write(m + "\n")


def call(url, data=None, method=None, ctype=None, raw=False, timeout=120):
    h = {"Accept": "application/vnd.github+json", "User-Agent": "ipad-worker", "Authorization": "Bearer " + KEY, "X-GitHub-Api-Version": "2022-11-28"}
    if ctype: h["Content-Type"] = ctype
    with urllib.request.urlopen(urllib.request.Request(url, data=data, method=method, headers=h), timeout=timeout, context=CTX) as f:
        b = f.read()
    return b if raw else (json.loads(b) if b else None)


def branch_file(path, binary=False):
    """a file on the ipad-jobs branch, straight from the API (no cache), or None if it isn't there"""
    req = urllib.request.Request(f"{API}/contents/{path}?ref=ipad-jobs", headers={"Accept": "application/vnd.github.raw", "User-Agent": "ipad-worker", "Authorization": "Bearer " + KEY})
    try:
        with urllib.request.urlopen(req, timeout=600, context=CTX) as f: b = f.read()
    except urllib.error.HTTPError as e:
        if e.code == 404: return None
        raise
    return b if binary else b.decode()


def frames_there(tag):
    try: return {x["name"] for x in call(f"{API}/contents/jobs/{tag}/frames?ref=ipad-jobs")}
    except urllib.error.HTTPError as e:
        if e.code == 404: return set()
        raise


def put_file(path, data, msg, update=False):
    """save a file on the jobs branch. Several devices save at once, so GitHub often answers 409 Conflict (the branch moved
    under us) or 422 (the file's version changed): then wait a random 1-4 s, fetch the version again and retry, up to 8 times,
    instead of dropping the frame and pausing a whole minute"""
    import base64, random
    for attempt in range(8):
        body = {"message": msg, "content": base64.b64encode(data).decode(), "branch": "ipad-jobs"}
        if update:   # replacing a file needs its current version id
            try: body["sha"] = call(f"{API}/contents/{path}?ref=ipad-jobs")["sha"]
            except urllib.error.HTTPError as e:
                if e.code != 404: raise
        try:
            call(f"{API}/contents/{path}", data=json.dumps(body).encode(), method="PUT", ctype="application/json"); return
        except urllib.error.HTTPError as e:
            if e.code not in (409, 422) or attempt == 7: raise
            if e.code == 422 and not update: update = True   # the file is already there (another device saved it): replace it
            time.sleep(random.uniform(1, 4))


import platform
ME = os.environ.get('AUTORENDER_DEVICE') or platform.machine()   # e.g. iPad15,5 or iPhone18,2; cloud computers set their own name (colab, kaggle)


HB = [0]


def heartbeat(force=False):
    """every 5 minutes, tell Claude's machine what this device is doing (jobs/status/<device>.json), so a stuck device is seen at once"""
    if not force and time.time() - HB[0] < 300: return
    HB[0] = time.time()
    try: put_file(f"jobs/status/{ME}.json", json.dumps({"device": ME, "at": time.time(), "log": RECENT}).encode(), f"status {ME}", update=True)
    except Exception as e: print("status not sent:", e)


def download_job(tag, path):
    """the shot file, from GitHub's file server in 1 MB pieces; a broken connection carries on from where it stopped"""
    size = next(x["size"] for x in call(f"{API}/contents/jobs/{tag}?ref=ipad-jobs") if x["name"] == "job.blend")
    url = f"https://raw.githubusercontent.com/{REPO}/ipad-jobs/jobs/{tag}/job.blend"; part = path + ".part"; tries = 0
    if os.path.exists(part) and os.path.getsize(part) > size: os.remove(part)
    while (os.path.getsize(part) if os.path.exists(part) else 0) < size:
        have = os.path.getsize(part) if os.path.exists(part) else 0
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ipad-worker", "Range": f"bytes={have}-"})
            with urllib.request.urlopen(req, timeout=60, context=CTX) as f, open(part, "ab" if f.status == 206 else "wb") as out:
                while True:
                    c = f.read(1 << 20)
                    if not c: break
                    out.write(c)
        except Exception as e:
            tries += 1; say(f"{tag}: download paused at {have // 1000000} of {size // 1000000} MB ({e!r}), carrying on")
            if tries > 30: raise
            time.sleep(5)
    os.replace(part, path)


def claim(tag, left=None):
    """mark this shot as mine for the next few minutes (refreshed while rendering), with how many frames are still to do"""
    put_file(f"jobs/{tag}/claim.json", json.dumps({"device": ME, "at": time.time(), "left": left}).encode(), f"{tag} claimed by {ME}", update=True)


def other_claim(tag):
    """the claim of another device that is still on this shot (or None)"""
    b = branch_file(f"jobs/{tag}/claim.json")
    if not b: return None
    c = json.loads(b)
    return c if c.get("device") != ME and time.time() - c.get("at", 0) < 1200 else None


def claimed_by_other(tag):
    return other_claim(tag) is not None   # 20 min, so a slow device (a laptop CPU at ~3 min a frame) keeps its shot


def taken_by_others(tag):
    """frames another device has started and not yet sent (jobs/<tag>/taking/<device>.json, under 20 minutes old)"""
    out = set()
    try: items = call(f"{API}/contents/jobs/{tag}/taking?ref=ipad-jobs")
    except urllib.error.HTTPError as e:
        if e.code == 404: return out
        raise
    for x in items:
        if x["name"] in (f"{ME}.json", f"{ME}-b.json"): continue
        b = branch_file(f"jobs/{tag}/taking/{x['name']}")
        try: c = json.loads(b) if b else {}
        except Exception: c = {}
        if c and time.time() - c.get("at", 0) < 1200: out.add(c.get("f"))
    return out


def take(tag, i, slot=""):
    """tell the other devices which frame this one is rendering now, so nobody starts the same frame"""
    put_file(f"jobs/{tag}/taking/{ME}{slot}.json", json.dumps({"device": ME, "f": i, "at": time.time()}).encode(), f"{tag} {ME} on frame {i}", update=True)


HV = os.path.join(D, "heavy.json")   # can this iPad do the heavy shots? untested -> trying -> ok, or no (also when the app was closed while trying)


def heavy_busy(on):
    """a note that a heavy frame is being rendered; still there at the next start = the app was closed in the middle of it"""
    try: d = json.load(open(HV))
    except Exception: d = {}
    d["busy"] = on
    with open(HV, "w") as f: f.write(json.dumps(d))


def heavy_state(new=None):
    if new is not None:
        try: d = json.load(open(HV))
        except Exception: d = {}
        d["state"] = new
        with open(HV, "w") as f: f.write(json.dumps(d))
        return new
    try: return json.load(open(HV))["state"]
    except Exception: return "untested"


SKIP = {}   # shots whose last frames are all being rendered by other devices: look elsewhere until this time


SMALL = ME.startswith(("iPad", "iPhone"))   # too little memory for the big outdoor shots (queue.json "heavy"): these devices leave them to the laptop and the cloud


HEAVY = set()
WIDE = [False]


def render_frame(tag):
    """render; on the iPad, when Cycles says it is out of memory, give it the larger share the app itself uses after such an error
    (Blender Local starts with 384 MB on an 8 GB iPad and its Render panel then goes to a quarter of the app's memory) and try once more"""
    try: bpy.ops.render.render(write_still=True, scene=J["sc"].name); return
    except RuntimeError as e:
        k = "CYCLES_METAL_WORKING_SET_PERCENT"; was = os.environ.get(k)
        if not SMALL or WIDE[0] or "memory" not in str(e).lower() or not was: raise
        now = str(max(2, min(40, round(int(was) * 3.3)))); os.environ[k] = now; WIDE[0] = True
        say(f"{tag}: needs more memory than the first {was}%, trying again with {now}%")
    bpy.ops.render.render(write_still=True, scene=J["sc"].name)


def video_of(tag):
    """job-taca-t9-v1 -> taca: shots of one video share this name"""
    parts = tag.split("-"); return parts[1] if len(parts) > 2 else tag


def find_job():
    """finish one video before starting the next (Teeras, 31 Dec): take a shot of the first unfinished video that nobody
    is on; if every open shot of that video already has a device, help on one of them (the helper works up from frame 0
    while the first device works down from the end, so they meet in the middle). Only then move on to the next video."""
    q = json.loads(branch_file("jobs/queue.json") or '{"queue": []}'); order = []; open_by_video = {}
    for tag in q.get("queue", []):
        if tag in q.get("consumed", []) or SKIP.get(tag, 0) > time.time() or (SMALL and tag in q.get("heavy", []) and heavy_state() == "no") or branch_file(f"jobs/{tag}/done.txt") is not None: continue
        v = video_of(tag)
        if v not in open_by_video: open_by_video[v] = []; order.append(v)
        open_by_video[v].append(tag)
    HEAVY.clear(); HEAVY.update(q.get("heavy", []))
    if SMALL and heavy_state() == "untested":   # try one frame of a heavy shot first, while somebody is there to see it
        for v in order:
            for tag in open_by_video[v]:
                if tag in HEAVY: return tag, True
    for v in order:
        helping = []
        if SMALL: open_by_video[v].sort(key=lambda t: t in HEAVY)
        for tag in open_by_video[v]:
            if SMALL and tag in HEAVY: helping.append((0, tag)); continue   # the laptop's shots: only help, from frame 0 up
            c = other_claim(tag)
            if c:
                helping.append((c.get("left") or 0, tag)); continue
            return tag, False
        if helping: return max(helping)[1], True   # help on the shot with the most frames still to do
    return None, False


def cloud_done(tag):
    b = branch_file(f"jobs/{tag}/cloud_done.json")
    return set(json.loads(b)) if b else set()


J = {}
PRM = {}   # extra settings for a job (jobs/<tag>/params.json): {"from": another job's tag to reuse its shot file, "samples": n}


def O(n): return J["obj"].get(n)


BEST = {"kind": None, "log": [], "done": False}   # older NVIDIA cards (GTX): which of the two ways to render is faster here? measured once at the start


def gpu_kind(kind):
    """use this way of rendering (OPTIX or CUDA) from the next frame on"""
    cp = bpy.context.preferences.addons["cycles"].preferences; cp.compute_device_type = kind; cp.refresh_devices(); hit = False
    for d in cp.devices: d.use = (d.type == kind); hit = hit or d.use
    return hit


def try_ways(tag, sec):
    """GTX cards have no ray tracing cores, so OptiX is not always the fastest: 2 frames with OptiX, 2 with CUDA, then keep the faster one"""
    if BEST["done"]: return
    try:
        cp = bpy.context.preferences.addons["cycles"].preferences; names = [d.name for d in cp.devices if d.use]
        if SMALL or not names or not any("GTX" in n for n in names) or cp.compute_device_type not in ("OPTIX", "CUDA"): BEST["done"] = True; return
        BEST["log"].append(sec); k = len(BEST["log"])
        if k == 2 and not gpu_kind("CUDA"): gpu_kind("OPTIX"); BEST["done"] = True
        elif k == 4:
            a, b = BEST["log"][1], BEST["log"][3]; BEST["kind"] = "OPTIX" if a <= b else "CUDA"; gpu_kind(BEST["kind"]); BEST["done"] = True; say(f"{names[0]}: OptiX {a:.1f} s, CUDA {b:.1f} s a frame, so it uses {BEST['kind']}.")
    except Exception as e: BEST["done"] = True; print("could not compare OptiX and CUDA:", e)


def load_job(path):
    old = J.get("sc")
    if old is not None:
        for o in list(old.objects): bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.scenes.remove(old)
        for t in list(bpy.data.texts):
            if t.name.startswith("anim_"): bpy.data.texts.remove(t)
        bpy.data.orphans_purge(do_recursive=True)
    J.clear()
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.scenes = list(src.scenes[:1]); dst.texts = [t for t in src.texts if t.startswith("anim_")]
    sc = dst.scenes[0]; J["sc"] = sc; J["obj"] = {o.get("jobname", o.name): o for o in sc.objects}
    tx = {t.name.split(".")[0]: t for t in dst.texts}
    J["states"] = json.loads(tx["anim_states"].as_string()); J["shot"] = json.loads(tx["anim_shot"].as_string()); J["brows"] = None
    if "anim_brows" in tx:
        import numpy as np
        b = json.loads(tx["anim_brows"].as_string()); bsz = np.array(b["bsz"])
        J["brows"] = (np.array(b["bp0"]), np.repeat(np.arange(len(bsz)), bsz), {k: np.array(v) for k, v in b["keys"].items()})
    cp = bpy.context.preferences.addons["cycles"].preferences
    sc.cycles.device = "CPU"
    for kind in ((BEST["kind"],) if BEST["kind"] else ()) + ("METAL", "OPTIX", "CUDA"):   # iPad/iPhone: Metal; a cloud computer with an NVIDIA card (Colab, Kaggle): OptiX or CUDA
        try:
            cp.compute_device_type = kind; cp.refresh_devices()
            if not any(d.type == kind for d in cp.devices): continue
            for d in cp.devices: d.use = (d.type == kind)
            sc.cycles.device = "GPU"; break
        except Exception: continue
    sc.cycles.use_denoising = True; sc.cycles.samples = PRM.get("samples") or (J["shot"].get("samples", 8) if "samples" in J["shot"] else 8)
    im = sc.render.image_settings
    try: im.media_type = "IMAGE"
    except Exception: pass
    im.file_format = "PNG"; im.color_depth = "8"


def _lid(prefix, body):
    kbs = body.data.shape_keys.key_blocks
    for nm, kk in (("L", "eye-left-closure"), ("R", "eye-right-closure")):
        pv = O(prefix + "lidpivot." + nm); kb = kbs.get(kk)
        if pv and kb:
            if "base" not in pv: pv["base"] = [list(r) for r in pv.matrix_basis]
            pv.matrix_basis = Matrix(pv["base"]) @ Matrix.Rotation(math.radians(42 * kb.value), 4, "X")


def apply_state(stt):
    """the same posing as render.py's apply_state on the cloud machine"""
    sh = J["shot"]; body, rig, sc = O("human"), O("rig"), J["sc"]; cam = sc.camera; kbs = body.data.shape_keys.key_blocks
    for kb in kbs[1:]: kb.value = 0.0
    for k, v in {**json.loads(body.get("base_expr", "{}")), **sh.get("expr", {}), **stt.get("expr", {})}.items():
        if kbs.get(k): kbs[k].value = v
    for pb in rig.pose.bones: pb.rotation_mode = "XYZ"; pb.rotation_euler = (0, 0, 0)
    for bn, rr in {**sh.get("pose", {}), **stt.get("pose", {})}.items():
        if bn in rig.pose.bones: rig.pose.bones[bn].rotation_euler = Euler([math.radians(a) for a in rr])
    if J["brows"] is not None and O("brows") is not None and J["brows"][2]:
        bp0, bstrand, keys = J["brows"]; dlt = sum(kbs[k].value * d for k, d in keys.items() if k in kbs)
        O("brows").data.position_data.foreach_set("vector", (bp0 + dlt[bstrand]).ravel()); O("brows").data.update_tag()
    for nm_, tr_ in stt.get("objs", {}).items():
        o_ = O(nm_)
        if o_:
            o_.location = tr_[:3]; o_.rotation_euler = [math.radians(a) for a in (tr_[3:6] if len(tr_) >= 6 else (0, 0, 0))]
            if len(tr_) >= 9: o_.scale = tr_[6:9]
    for kind in ("ik", "pole"):
        for sd_, at_ in stt.get(kind, {}).items():
            if O(kind + "_" + sd_): O(kind + "_" + sd_).location = at_
    if "root" in stt:
        rr = stt["root"]; rig.location = rr[:3]; rig.rotation_euler = (math.radians(rr[4]) if len(rr) > 4 else 0, 0, math.radians(rr[3] if len(rr) > 3 else 0))
    if "cam" in stt:
        c = stt["cam"]; cam.location = c["loc"]; cam.rotation_euler = (Vector(c["look"]) - Vector(c["loc"])).to_track_quat("-Z", "Y").to_euler()
        cam.data.dof.focus_distance = (Vector(c.get("focus", c["look"])) - Vector(c["loc"])).length
    for nx in sh.get("extras", []):
        st = stt.get("extras", {}).get(nx, {}); xr, xb = O(nx + ":rig"), O(nx + ":human"); xk = xb.data.shape_keys.key_blocks
        for kb in xk[1:]: kb.value = 0.0
        for k, v in {**json.loads(xb.get("base_expr", "{}")), **st.get("expr", {})}.items():
            if xk.get(k): xk[k].value = v
        for pb in xr.pose.bones: pb.rotation_mode = "XYZ"; pb.rotation_euler = (0, 0, 0)
        for bn, rr in st.get("pose", {}).items():
            if bn in xr.pose.bones: xr.pose.bones[bn].rotation_euler = Euler([math.radians(a) for a in rr])
        for sd in ("L", "R"):
            for tag, bone in (("", "lowerarm02."), ("F", "lowerleg02.")):
                key = tag + sd; c = next((c for c in xr.pose.bones[bone + sd].constraints if c.type == "IK"), None)
                if c is None: continue
                on = key in st.get("ik", {}); c.influence = 1.0 if on else 0.0
                if on: O(f"{nx}:ik_{key}").location = st["ik"][key]; O(f"{nx}:pole_{key}").location = st["pole"][key]
        rr = st.get("root", [0, 0, -50]); xr.location = rr[:3]; xr.rotation_euler = (math.radians(rr[4]) if len(rr) > 4 else 0, 0, math.radians(rr[3] if len(rr) > 3 else 0))
        _lid(nx + ":", xb)
    _lid("", body)
    for vl in sc.view_layers: vl.update()


LOCK = None
if not SMALL:   # a laptop: only one render window at a time (two windows made the same frames and deleted each other's files)
    import socket
    try: LOCK = socket.socket(socket.AF_INET, socket.SOCK_STREAM); LOCK.bind(("127.0.0.1", 47631)); LOCK.listen(1)
    except OSError:
        print("\nALREADY RENDERING in another window on this computer. You can close this one.\n", flush=True); time.sleep(3); os._exit(0)
say(f"Worker started on {ME}. Keep this app open with the screen on; close it any time to stop.")
if SMALL:
    try: hd = json.load(open(HV))
    except Exception: hd = {}
    if hd.get("busy") and hd.get("state") != "no":
        hd["closed"] = hd.get("closed", 0) + 1; hd["busy"] = False
        if hd["closed"] >= 2: hd["state"] = "no"; say("The app was closed twice during a heavy shot, so this iPad leaves those to the laptop.")
        elif hd.get("state") == "trying": hd["state"] = "untested"
        with open(HV, "w") as f: f.write(json.dumps(hd))
if SMALL:   # Blender Local freezes (and iPadOS closes it) when a script runs on the main thread: say which one this is
    try:
        import ctypes
        on_main = bool(ctypes.CDLL(None).pthread_main_np())
        say("SETTING IS OFF: in Scripting > Options turn ON 'Run Scripts Off the Main Thread', then run this again." if on_main else "SETTING IS ON: good, the app stays awake while it renders.")
    except Exception as e: say(f"could not check the setting: {e!r}")


if os.name == "nt":   # Windows: keep the laptop awake while this runs, no freeze when somebody clicks in the window, and note why the window closed
    try:
        import ctypes
        K32 = ctypes.windll.kernel32; WHY = os.path.join(D, "closed.txt")
        if os.path.exists(WHY): say("Last time: " + open(WHY).read().strip()); os.remove(WHY)
        else: say("Last time: no note of a normal close (first start, a crash, or the power went off).")
        K32.SetThreadExecutionState(0x80000000 | 0x00000001)   # no sleep while rendering; the screen may still turn off; ends with this program
        K32.GetStdHandle.restype = ctypes.c_void_p; h_ = ctypes.c_void_p(K32.GetStdHandle(-10)); m_ = ctypes.c_uint(0)
        if K32.GetConsoleMode(h_, ctypes.byref(m_)): K32.SetConsoleMode(h_, (m_.value | 0x80) & ~0x40)
        def _closing(kind):
            try:
                with open(WHY, "w") as f: f.write(time.strftime("%H:%M:%S ") + {0: "stopped with Ctrl+C", 1: "stopped with Ctrl+Break", 2: "the window was closed (X, or something closed it)", 5: "Windows signed out", 6: "Windows shut down or restarted"}.get(kind, str(kind)))
            except Exception: pass
            return 0
        CLOSING = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)(_closing); K32.SetConsoleCtrlHandler(CLOSING, 1)
    except Exception as e: print("window notes are off:", e)


def fast_shot(tag, path, helping):
    """laptops and cloud computers: the scene stays loaded between frames, and the last frame is sent while the next one renders
    (pictures are identical to the one-by-one way; tested 2 Jan 2027). Returns the render times."""
    from concurrent.futures import ThreadPoolExecutor
    n = len(J["states"]); times = []; mine = set(); J["sc"].render.use_persistent_data = True; jobs = []; count = [0]; turn = [0]
    def pick(now=None):
        names = frames_there(tag); skip = cloud_done(tag); busy = taken_by_others(tag)
        left = [i for i in range(n - 1, -1, -1) if f"f{i:04d}.png" not in names and i not in skip and i not in busy and i not in mine and i != now]
        if not left: return None, bool(busy)
        i = left[-1] if helping else left[0]; turn[0] += 1; take(tag, i, "-b" if turn[0] % 2 else ""); return i, bool(busy)   # two notes in turn: the frame being rendered and the next one
    def send(i, out, sec, left):
        put_file(f"jobs/{tag}/frames/f{i:04d}.png", open(out, "rb").read(), f"{tag} frame {i}")
        try: os.remove(out)
        except OSError: pass
        count[0] += 1; say(f"{tag}: frame {i} done in {sec:.1f} s and sent ({count[0]} this session)")
        if not helping: claim(tag, left)
        heartbeat()
    with ThreadPoolExecutor(1) as EX:   # one helper, so everything is sent in order
        i, busy = pick()
        while i is not None:
            nxt = EX.submit(pick, i); out = os.path.join(D, f"{tag}_f{i:04d}.png"); apply_state(J["states"][i]); J["sc"].render.filepath = out
            t = time.time(); render_frame(tag); times.append(time.time() - t); mine.add(i)
            try_ways(tag, times[-1])
            jobs.append(EX.submit(send, i, out, times[-1], n - len(mine)))
            for f in [f for f in jobs if f.done()]: jobs.remove(f); f.result()   # a frame that could not be sent is an error here, and is done again later
            i, busy = nxt.result()
            if branch_file(f"jobs/{tag}/done.txt") is not None: break   # stopped from my side
        for f in jobs: f.result()
    if busy: SKIP[tag] = time.time() + 600   # the rest is in progress elsewhere: go and help on another shot
    return times


idle = 0
tag = None
while True:
    try:
        tag, helping = find_job()
        if not tag:
            if idle % 5 == 0: say("No shots waiting. Checking every minute."); heartbeat(True)
            heartbeat()
            idle += 1; time.sleep(60); continue
        PRM.clear(); PRM.update(json.loads(branch_file(f"jobs/{tag}/params.json") or "{}")); src = PRM.get("from", tag)
        idle = 0; path = os.path.join(D, src + ".blend")
        if not os.path.exists(path):
            say(f"{tag}: downloading the shot ..."); heartbeat(True); download_job(src, path)
        if not helping: claim(tag)
        load_job(path); n = len(J["states"]); times = []; k = 0
        say(f"{tag}: {n} frames, rendering on the {J['sc'].cycles.device}" + (" (helping another device)" if helping else ""))
        if not SMALL: times = fast_shot(tag, path, helping)
        while SMALL:
            names = frames_there(tag); skip = cloud_done(tag); busy = taken_by_others(tag)   # fresh every frame, so no frame is rendered twice by two devices
            left = [i for i in range(n - 1, -1, -1) if f"f{i:04d}.png" not in names and i not in skip and i not in busy]
            if not left:
                if busy: SKIP[tag] = time.time() + 600   # the rest is in progress elsewhere: go and help on another shot
                break
            i = left[-1] if helping else left[0]   # the first device works down from the end; a helper works up from frame 0, and they meet in the middle
            take(tag, i)
            if k > 0: load_job(path)   # a fresh copy of the scene for every frame: on this app, frames after the first one in a session showed spiky geometry
            out = os.path.join(D, f"{tag}_f{i:04d}.png"); apply_state(J["states"][i]); J["sc"].render.filepath = out
            testing = SMALL and tag in HEAVY and heavy_state() == "untested"
            if testing: heavy_state("trying"); say(f"{tag}: testing if this iPad can do the heavy shots ...")
            hv = SMALL and tag in HEAVY
            if hv: heavy_busy(True)
            try: t = time.time(); render_frame(tag); times.append(time.time() - t)
            finally:
                if hv: heavy_busy(False)
            if testing: heavy_state("ok"); say("HEAVY SHOTS WORK on this iPad.")
            if f"f{i:04d}.png" not in frames_there(tag):
                put_file(f"jobs/{tag}/frames/f{i:04d}.png", open(out, "rb").read(), f"{tag} frame {i}")
            os.remove(out); k += 1; say(f"{tag}: frame {i} done in {times[-1]:.1f} s and sent ({k} this session)")
            if not helping: claim(tag, len(left) - 1)   # every frame (it used to be every 10, which let a slow device's claim run out)
            heartbeat()
            if branch_file(f"jobs/{tag}/done.txt") is not None: break   # stopped from my side
            if testing: break   # one frame is enough to know; back to the normal order
        names = frames_there(tag); skip = cloud_done(tag)
        if all(f"f{i:04d}.png" in names or i in skip for i in range(n)):
            put_file(f"jobs/{tag}/done.txt", json.dumps({"seconds": [round(x, 2) for x in times]}).encode(), f"{tag} done")
            say(f"{tag}: finished.")
            try: os.remove(path)
            except Exception: pass
    except Exception as e:
        if isinstance(e, RuntimeError) and ("Rendering" in str(e) or "memory" in str(e).lower()) and tag:   # this app cannot render this shot (e.g. a feature it lacks): leave it to the other devices
            SKIP[tag] = time.time() + 12 * 3600; say(f"{tag}: this device can't render this shot, so it leaves it to the others and moves on. ({str(e).strip()[:110]})")
            if SMALL and tag in HEAVY and heavy_state() == "trying": heavy_state("no")
        elif not SMALL and "context" in str(e).lower() and ("CUDA" in str(e) or "OptiX" in str(e)):   # the graphics card was taken away (a game, sleep, a driver restart)
            say("The graphics card is busy or was restarted (a game?). Starting again in 2 minutes."); heartbeat(True); time.sleep(120); os._exit(75)   # the start file opens it again
        else:
            say(f"Problem: {e!r}. Trying again in a minute."); time.sleep(60)
