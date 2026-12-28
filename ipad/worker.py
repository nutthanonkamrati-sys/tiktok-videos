# Claude's auto-render worker for Blender Local on Teeras's iPad.
# Start: the 3-line paste + Run Script. Stop: close the app (frames already sent are kept).
# Jobs are DRAFT releases (private to the repo owner) named job-..., each with job.blend (the built shot).
# For each job it renders whole frames on the GPU (with the denoiser), from the last frame backwards, and uploads each
# frame as a release asset f0000.png. Frames the cloud machine has already done (cloud_done.json) are skipped.
import bpy, os, json, time, math, ssl, urllib.request, urllib.error
from mathutils import Matrix, Euler, Vector

REPO = "nutthanonkamrati-sys/tiktok-videos"; API = "https://api.github.com/repos/" + REPO; UP = "https://uploads.github.com/repos/" + REPO
D = os.path.expanduser("~/Documents/autorender"); os.makedirs(D, exist_ok=True)
CTX = ssl.create_default_context(cafile=os.path.join(D, "cacert.pem"))
KEY = open(os.path.join(D, "key.txt")).read().strip()
LOG = os.path.join(D, "worker_log.txt")


def say(m):
    m = time.strftime("%H:%M:%S ") + m; print(m, flush=True)
    with open(LOG, "a") as f: f.write(m + "\n")


def call(url, data=None, method=None, ctype=None, raw=False, timeout=120):
    h = {"Accept": "application/vnd.github+json", "User-Agent": "ipad-worker", "Authorization": "Bearer " + KEY, "X-GitHub-Api-Version": "2022-11-28"}
    if ctype: h["Content-Type"] = ctype
    with urllib.request.urlopen(urllib.request.Request(url, data=data, method=method, headers=h), timeout=timeout, context=CTX) as f:
        b = f.read()
    return b if raw else (json.loads(b) if b else None)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None


def download_asset(aid, path):
    op = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=CTX))
    req = urllib.request.Request(f"{API}/releases/assets/{aid}", headers={"Accept": "application/octet-stream", "User-Agent": "ipad-worker", "Authorization": "Bearer " + KEY})
    try:
        body = op.open(req, timeout=120).read(); loc = None
    except urllib.error.HTTPError as e:
        if e.code not in (301, 302, 303, 307, 308): raise
        loc = e.headers["Location"]
    if loc:   # signed storage link: fetched WITHOUT the key
        with urllib.request.urlopen(urllib.request.Request(loc, headers={"User-Agent": "ipad-worker"}), timeout=600, context=CTX) as f: body = f.read()
    open(path + ".part", "wb").write(body); os.replace(path + ".part", path)


def assets(rid):
    out, page = {}, 1
    while True:
        a = call(f"{API}/releases/{rid}/assets?per_page=100&page={page}")
        out.update({x["name"]: x for x in a})
        if len(a) < 100: return out
        page += 1


def find_job():
    rels = sorted([r for r in call(f"{API}/releases?per_page=50") if r["tag_name"].startswith("job-")], key=lambda r: r["tag_name"])
    for r in rels:
        names = assets(r["id"])
        if "done.txt" not in names and "job.blend" in names: return r, names
    return None, None


J = {}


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
    try:
        cp.compute_device_type = "METAL"; cp.refresh_devices()
        for d in cp.devices: d.use = True
        sc.cycles.device = "GPU"
    except Exception:
        sc.cycles.device = "CPU"
    sc.cycles.use_denoising = True; sc.cycles.samples = J["shot"].get("samples", 8) if "samples" in J["shot"] else 8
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


def cloud_done(names):
    if "cloud_done.json" not in names: return set()
    p = os.path.join(D, "cloud_done.json"); download_asset(names["cloud_done.json"]["id"], p); return set(json.load(open(p)))


say("Worker started. Keep this app open with the screen on; close it any time to stop.")
idle = 0
while True:
    try:
        rel, names = find_job()
        if not rel:
            if idle % 5 == 0: say("No shots waiting. Checking every minute.")
            idle += 1; time.sleep(60); continue
        idle = 0; tag = rel["tag_name"]; path = os.path.join(D, tag + ".blend")
        if not os.path.exists(path): say(f"{tag}: downloading the shot ..."); download_asset(names["job.blend"]["id"], path)
        load_job(path); n = len(J["states"]); times = []
        say(f"{tag}: {n} frames, rendering on the {J['sc'].cycles.device}")
        skip = cloud_done(names); k = 0
        for i in range(n - 1, -1, -1):
            if f"f{i:04d}.png" in names or i in skip: continue
            out = os.path.join(D, f"{tag}_f{i:04d}.png"); apply_state(J["states"][i]); J["sc"].render.filepath = out
            t = time.time(); bpy.ops.render.render(write_still=True, scene=J["sc"].name); times.append(time.time() - t)
            call(f"{UP}/releases/{rel['id']}/assets?name=f{i:04d}.png", data=open(out, "rb").read(), method="POST", ctype="image/png")
            os.remove(out); k += 1; say(f"{tag}: frame {i} done in {times[-1]:.1f} s and sent ({k} this session)")
            if k % 10 == 0:
                names = assets(rel["id"]); skip = cloud_done(names)
        names = assets(rel["id"]); skip = cloud_done(names)
        if all(f"f{i:04d}.png" in names or i in skip for i in range(n)):
            call(f"{UP}/releases/{rel['id']}/assets?name=done.txt", data=json.dumps({"seconds": [round(x, 2) for x in times]}).encode(), method="POST", ctype="text/plain")
            say(f"{tag}: finished.")
            try: os.remove(path)
            except Exception: pass
    except Exception as e:
        say(f"Problem: {e!r}. Trying again in a minute."); time.sleep(60)
