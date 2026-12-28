# One-time install: saves the worker as "autorender.py" in your Scripts folder (so it is one tap later), and adds a
# harmless launch check that only writes a line to a log when the app opens (to see if auto-start can work here).
import os, bpy, time, urllib.request, ssl
D = os.path.expanduser("~/Documents/autorender"); CTX = ssl.create_default_context(cafile=os.path.join(D, "cacert.pem"))
src = urllib.request.urlopen("https://raw.githubusercontent.com/nutthanonkamrati-sys/tiktok-videos/ff8353fc3fd4/ipad/worker.py", context=CTX).read().decode()
S = os.path.expanduser("~/Documents/Scripts"); os.makedirs(S, exist_ok=True)
open(os.path.join(S, "autorender.py"), "w").write(src)
print("Saved", os.path.join(S, "autorender.py"))
st = bpy.utils.user_resource("SCRIPTS", path="startup", create=True)
open(os.path.join(st, "autorender_launch_check.py"), "w").write(
    "import os, time\n"
    "def register():\n"
    "    open(os.path.expanduser('~/Documents/autorender/launch_check.txt'), 'a').write(time.strftime('%Y-%m-%d %H:%M:%S') + ' app opened\\n')\n"
    "def unregister(): pass\n")
print("Launch check saved in", st)
print("key file present:", os.path.exists(os.path.join(D, "key.txt")))
print("===== INSTALL DONE =====")
