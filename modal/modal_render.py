"""TikTok render helper on Modal (modal.com). Start it from the laptop:
    py -3.12 -m modal run --detach modal_render.py
It starts a few computers with a graphics card, renders the waiting shots exactly like the other devices, and STOPS BY ITSELF
when nothing is waiting, when a computer has no working graphics card, or after HOURS. Your GitHub key is read from
Documents/autorender/key.txt on the laptop, goes to your own Modal account only, and is never printed."""
import os, subprocess, sys, time
import modal

COMPUTERS = 3      # how many work at the same time
HOURS = 3          # no computer runs longer than this
PRICE = .72        # about what one costs per hour in dollars (T4 + 2 CPU cores + 10 GB memory)
REPO = "nutthanonkamrati-sys/tiktok-videos"

image = (modal.Image.debian_slim(python_version="3.12")
         .apt_install("wget", "xz-utils", "ca-certificates", "libxi6", "libxkbcommon0", "libsm6", "libgl1", "libegl1", "libxrender1", "libxxf86vm1", "libxfixes3", "libgomp1")
         .run_commands("v=$(wget -qO- https://download.blender.org/release/Blender5.3/ | grep -o 'blender-5\\.3\\.[0-9]*-linux-x64\\.tar\\.xz' | sort -uV | tail -1) && wget -q https://download.blender.org/release/Blender5.3/$v -O /b.tar.xz && mkdir -p /blender && tar -xf /b.tar.xz -C /blender --strip-components=1 && rm /b.tar.xz && /blender/blender --version")
         .env({"NVIDIA_DRIVER_CAPABILITIES": "all"}))


def key():
    if not modal.is_local(): return {}
    p = os.path.join(os.path.expanduser("~"), "Documents", "autorender", "key.txt")
    if not os.path.exists(p): sys.exit("I can't find key.txt in Documents\\autorender. Tell Claude (never send the key itself).")
    return {"GITHUB_TOKEN": open(p).read().strip()}


app = modal.App("tiktok-render")


def watch(cmd, env, limit):
    """run the worker, show the useful lines, and stop it the moment it would only cost money"""
    t0 = time.time(); done = bad = 0; why = "the worker ended"
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    import threading
    clock = threading.Timer(limit, p.kill); clock.start()
    for line in p.stdout:
        if any(k in line for k in ("Worker", "done in", "rendering on", "Problem", "rror", "No shots", "finished")): print(env["AUTORENDER_DEVICE"], line.rstrip()[:200], flush=True)
        if "done in" in line: done += 1; bad = 0
        if "Problem" in line: bad += 1
        if bad >= 5: why = "it kept getting errors"; break
        if "No shots waiting" in line: why = "nothing is waiting"; break
        if "rendering on the CPU" in line: why = "this computer has no working graphics card"; break
    clock.cancel(); p.kill(); p.wait()
    if time.time() - t0 >= limit: why = "time limit"
    return done, why, (time.time() - t0) / 3600


@app.function(image=image, gpu="T4", cpu=2.0, memory=10240, timeout=HOURS * 3600, max_containers=COMPUTERS, retries=0, secrets=[modal.Secret.from_dict(key())])
def render(n):
    import shutil, urllib.request
    d = os.path.expanduser("~/Documents/autorender"); os.makedirs(d, exist_ok=True); shutil.copy("/etc/ssl/certs/ca-certificates.crt", os.path.join(d, "cacert.pem"))
    env = dict(os.environ, AUTORENDER_DEVICE=f"modal{n}"); k = env.pop("GITHUB_TOKEN")
    with open(os.path.join(d, "key.txt"), "w") as f: f.write(k)
    urllib.request.urlretrieve(f"https://raw.githubusercontent.com/{REPO}/main/ipad/worker.py", os.path.join(d, "worker.py")); time.sleep(n * 12)
    return n, *watch(["/blender/blender", "-b", "-P", os.path.join(d, "worker.py")], env, HOURS * 3600 - 240)


@app.function(image=modal.Image.debian_slim(python_version="3.12"), cpu=.125, memory=128, timeout=HOURS * 3600 + 900, retries=0)
def boss():
    """runs on Modal and starts the computers, so they go on when the laptop window is closed"""
    out = []
    for n, done, why, hours in render.map(range(1, COMPUTERS + 1)): out.append(f"Computer {n}: {done} frames in {hours:.1f} h, about ${hours * PRICE:.2f}. Stopped because {why}."); print(out[-1], flush=True)
    return out


@app.local_entrypoint()
def main():
    print(f"Starting {COMPUTERS} computers, at most {HOURS} hours each (at most about ${COMPUTERS * HOURS * PRICE:.0f} of your free $30). You can close this window.")
    print("\n".join(boss.remote()))
