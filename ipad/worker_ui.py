# Claude's auto-render worker for Blender Local on Teeras's iPad.
# This is the version that keeps the app responsive: everything runs in short steps from a timer, and the render runs as Blender's own
# render job (like pressing F12), so iPadOS does not close the app for "not responding" (0x8badf00d, seen 4 times on 1-2 Jan 2027).
# Start: Run Script. Stop: close the app (frames already sent are kept). Running it again replaces the old run.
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


def call(url, data=None, method=None, ctype=None, raw=False, timeout=9):
    h = {"Accept": "application/vnd.github+json", "User-Agent": "ipad-worker", "Authorization": "Bearer " + KEY, "X-GitHub-Api-Version": "2022-11-28"}
    if ctype: h["Content-Type"] = ctype
    with urllib.request.urlopen(urllib.request.Request(url, data=data, method=method, headers=h), timeout=timeout, context=CTX) as f:
        b = f.read()
    return b if raw else (json.loads(b) if b else None)


def branch_file(path, binary=False):
    """a file on the ipad-jobs branch, straight from the API (no cache), or None if it isn't there"""
    req = urllib.request.Request(f"{API}/contents/{path}?ref=ipad-jobs", headers={"Accept": "application/vnd.github.raw", "User-Agent": "ipad-worker", "Authorization": "Bearer " + KEY})
    try:
        with urllib.request.urlopen(req, timeout=9, context=CTX) as f: b = f.read()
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
    """the shot file, from GitHub's file server in 1 MB pieces, a step per piece; a broken connection carries on from where it stopped"""
    size = next(x["size"] for x in call(f"{API}/contents/jobs/{tag}?ref=ipad-jobs") if x["name"] == "job.blend"); yield 0
    url = f"https://raw.githubusercontent.com/{REPO}/ipad-jobs/jobs/{tag}/job.blend"; part = path + ".part"; tries = 0
    if os.path.exists(part) and os.path.getsize(part) > size: os.remove(part)
    while (os.path.getsize(part) if os.path.exists(part) else 0) < size:
        have = os.path.getsize(part) if os.path.exists(part) else 0
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ipad-worker", "Range": f"bytes={have}-"})
            with urllib.request.urlopen(req, timeout=8, context=CTX) as f, open(part, "ab" if f.status == 206 else "wb") as out:
                while True:
                    c = f.read(1 << 19)
                    if not c: break
                    out.write(c); yield 0
        except Exception as e:
            tries += 1; say(f"{tag}: download paused at {have // 1000000} of {size // 1000000} MB ({e!r}), carrying on")
            if tries > 60: raise
            yield 5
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
        if x["name"] == f"{ME}.json": continue
        b = branch_file(f"jobs/{tag}/taking/{x['name']}")
        try: c = json.loads(b) if b else {}
        except Exception: c = {}
        if c and time.time() - c.get("at", 0) < 1200: out.add(c.get("f"))
    return out


def take(tag, i):
    """tell the other devices which frame this one is rendering now, so nobody starts the same frame"""
    put_file(f"jobs/{tag}/taking/{ME}.json", json.dumps({"device": ME, "f": i, "at": time.time()}).encode(), f"{tag} {ME} on frame {i}", update=True)


SKIP = {}   # shots whose last frames are all being rendered by other devices: look elsewhere until this time


SMALL = ME.startswith(("iPad", "iPhone"))   # too little memory for the big outdoor shots (queue.json "heavy"): these devices leave them to the laptop and the cloud


def video_of(tag):
    """job-taca-t9-v1 -> taca: shots of one video share this name"""
    parts = tag.split("-"); return parts[1] if len(parts) > 2 else tag


DONE = set()   # shots already finished: no need to ask again


def find_job():
    """finish one video before starting the next: take a shot of the first unfinished video that nobody is on; if every open
    shot of that video already has a device, help on the one with the most frames left. One question to GitHub per step."""
    q = json.loads(branch_file("jobs/queue.json") or '{"queue": []}'); yield 0
    now_v, helping, old = None, [], set(q.get("consumed", [])) | set(q.get("paused", []))
    for tag in q.get("queue", []):
        if tag in old or tag in DONE or SKIP.get(tag, 0) > time.time() or (SMALL and tag in q.get("heavy", [])): continue
        if branch_file(f"jobs/{tag}/done.txt") is not None: DONE.add(tag); yield 0; continue
        yield 0; v = video_of(tag)
        if now_v is not None and v != now_v and helping: break   # nothing free in this video: help on it before the next one
        now_v = v; c = other_claim(tag); yield 0
        if c: helping.append((c.get("left") or 0, tag)); continue
        return tag, False
    if helping: return max(helping)[1], True
    return None, False


def cloud_done(tag):
    b = branch_file(f"jobs/{tag}/cloud_done.json")
    return set(json.loads(b)) if b else set()


J = {}
PRM = {}   # extra settings for a job (jobs/<tag>/params.json): {"from": another job's tag to reuse its shot file, "samples": n}


def O(n): return J["obj"].get(n)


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
    for kind in ("METAL", "OPTIX", "CUDA"):   # iPad/iPhone: Metal; a cloud computer with an NVIDIA card (Colab, Kaggle): OptiX or CUDA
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



# ---- rendering as Blender's own job, so the app keeps answering ----
ST = {"end": None}


def _done(*a): ST["end"] = ST["end"] or "done"
def _stop(*a): ST["end"] = "stopped"


def status(m):
    try:
        for w in bpy.context.window_manager.windows: w.workspace.status_text_set("Autorender: " + m if m else None)
    except Exception: pass


def render(out):
    """one frame; returns the seconds it took. First as a background job; if that gives no picture 3 times, once the old way"""
    sc = J["sc"]; t0 = time.time()
    try: bpy.context.preferences.view.render_display_type = "NONE"
    except Exception: pass
    sc.render.use_lock_interface = True
    for attempt in range(3):
        if ST.get("plain"): break
        if os.path.exists(out): os.remove(out)
        ST["end"] = None; t0 = time.time()
        try:
            wins = bpy.context.window_manager.windows
            if not len(wins): break
            with bpy.context.temp_override(window=wins[0]): r = bpy.ops.render.render("INVOKE_DEFAULT", write_still=True, scene=sc.name)
        except Exception as e: say(f"background render did not start: {e!r}"); r = {"CANCELLED"}
        if "RUNNING_MODAL" in r:
            quiet = 0
            while ST["end"] is None and quiet < 20 and time.time() - t0 < 1500:   # is_job_running can say False for a moment, so wait for 20 quiet checks
                yield .25
                quiet = 0 if bpy.app.is_job_running("RENDER") else quiet + 1
            while bpy.app.is_job_running("RENDER") and time.time() - t0 < 1500: yield .2
            yield .3
            if os.path.exists(out) and os.path.getsize(out) > 10000: return time.time() - t0
        elif "FINISHED" in r and os.path.exists(out) and os.path.getsize(out) > 10000: return time.time() - t0
        yield 2
    if not ST.get("plain"): say("The background render gave no picture, so this frame is rendered the old way.")
    t0 = time.time(); yield .1
    bpy.ops.render.render(write_still=True, scene=sc.name); ST["bad"] = ST.get("bad", 0) + 1
    if ST["bad"] >= 3 and not ST.get("plain"): ST["plain"] = True; say("Using the old way from now on.")
    return time.time() - t0


def work():
    idle = 0; tag = None
    while bpy.app.is_job_running("RENDER"): yield 1   # started again in the middle of a frame: let that frame end first
    while True:
        try:
            tag, helping = yield from find_job()
            if not tag:
                if idle % 5 == 0: say("No shots waiting. Checking every minute."); heartbeat(True)
                heartbeat(); status("no shots waiting"); idle += 1; yield 60; continue
            PRM.clear(); PRM.update(json.loads(branch_file(f"jobs/{tag}/params.json") or "{}")); src = PRM.get("from", tag); yield 0
            idle = 0; path = os.path.join(D, src + ".blend")
            if not os.path.exists(path):
                say(f"{tag}: downloading the shot ..."); status("downloading the next shot"); heartbeat(True); yield 0; yield from download_job(src, path)
            if not helping: claim(tag); yield 0
            load_job(path); yield .1; n = len(J["states"]); times = []; k = 0
            say(f"{tag}: {n} frames, rendering on the {J['sc'].cycles.device}" + (" (helping another device)" if helping else ""))
            while True:
                names = frames_there(tag); yield 0
                skip = cloud_done(tag); yield 0
                busy = taken_by_others(tag); yield 0
                left = [i for i in range(n - 1, -1, -1) if f"f{i:04d}.png" not in names and i not in skip and i not in busy]
                if not left:
                    if busy: SKIP[tag] = time.time() + 600
                    break
                i = left[-1] if helping else left[0]
                take(tag, i); yield 0
                if k > 0: load_job(path); yield .1   # a fresh copy of the scene for every frame (spiky geometry without it on this app)
                out = os.path.join(D, f"{tag}_f{i:04d}.png"); apply_state(J["states"][i]); J["sc"].render.filepath = out
                status(f"rendering {tag} frame {i} ({k} done this session). You can leave this screen open."); yield .1
                times.append((yield from render(out))); yield 0
                if f"f{i:04d}.png" not in frames_there(tag):
                    yield 0; put_file(f"jobs/{tag}/frames/f{i:04d}.png", open(out, "rb").read(), f"{tag} frame {i}")
                os.remove(out); k += 1; say(f"{tag}: frame {i} done in {times[-1]:.1f} s and sent ({k} this session)"); yield 0
                if not helping: claim(tag, len(left) - 1); yield 0
                heartbeat(); yield 0
                if branch_file(f"jobs/{tag}/done.txt") is not None: break
                yield 0
            names = frames_there(tag); yield 0
            skip = cloud_done(tag); yield 0
            if all(f"f{i:04d}.png" in names or i in skip for i in range(n)):
                if branch_file(f"jobs/{tag}/done.txt") is None: put_file(f"jobs/{tag}/done.txt", json.dumps({"seconds": [round(x, 2) for x in times]}).encode(), f"{tag} done")
                DONE.add(tag); say(f"{tag}: finished.")
                try: os.remove(path)
                except Exception: pass
        except Exception as e:
            if isinstance(e, RuntimeError) and ("Rendering" in str(e) or "memory" in str(e).lower()) and tag:
                SKIP[tag] = time.time() + 12 * 3600; say(f"{tag}: this device can't render this shot, so it leaves it to the others and moves on.")
            else:
                say(f"Problem: {e!r}. Trying again in a minute."); status("waiting a minute, then trying again"); yield 60


_NS = bpy.app.driver_namespace; _NS["autorender_run"] = RUN = time.time(); G = work()
for hs, fn in ((bpy.app.handlers.render_complete, _done), (bpy.app.handlers.render_cancel, _stop)):
    for h in list(hs):
        if getattr(h, "__name__", "") in ("_done", "_stop"): hs.remove(h)
    hs.append(bpy.app.handlers.persistent(fn))


def pump():
    if _NS.get("autorender_run") != RUN: return None   # a newer run has taken over
    try: d = next(G)
    except StopIteration: return None
    return max(.03, d or 0)


say(f"Worker started on {ME} (new version that keeps the app responsive). Keep this app open with the screen on; close it any time to stop.")
bpy.app.timers.register(pump, first_interval=.5, persistent=True)
