# TikTok render helper for Kaggle (one cell). Settings on the right: Accelerator = GPU T4 x2, Internet = On.
# Add-ons > Secrets: GITHUB_TOKEN (your fine-grained key), attached to this notebook.
# Then Save Version > Save & Run All (Commit): it renders in the background for up to 12 hours.
import os, re, subprocess, urllib.request, shutil, certifi
subprocess.run('nvidia-smi --query-gpu=name --format=csv,noheader', shell=True)
if not os.path.exists('/kaggle/blender/blender'):
    subprocess.run('apt-get -qq update && apt-get -qq install -y libxi6 libxkbcommon0 libsm6 libgl1 libxrender1 libxxf86vm1 libxfixes3 > /dev/null', shell=True)
    page = urllib.request.urlopen('https://download.blender.org/release/Blender5.3/').read().decode()
    v = sorted(set(re.findall(r'blender-5\.3\.(\d+)-linux-x64\.tar\.xz', page)), key=int)[-1]
    subprocess.run(f'wget -q https://download.blender.org/release/Blender5.3/blender-5.3.{v}-linux-x64.tar.xz -O /kaggle/b.tar.xz && mkdir -p /kaggle/blender && tar -xf /kaggle/b.tar.xz -C /kaggle/blender --strip-components=1 && rm /kaggle/b.tar.xz', shell=True, check=True)
from kaggle_secrets import UserSecretsClient
D = os.path.expanduser('~/Documents/autorender'); os.makedirs(D, exist_ok=True)
shutil.copy(certifi.where(), os.path.join(D, 'cacert.pem'))
open(os.path.join(D, 'key.txt'), 'w').write(UserSecretsClient().get_secret('GITHUB_TOKEN').strip())
urllib.request.urlretrieve('https://raw.githubusercontent.com/nutthanonkamrati-sys/tiktok-videos/main/ipad/worker.py', os.path.join(D, 'worker.py'))
os.environ['AUTORENDER_DEVICE'] = 'kaggle'
p = subprocess.Popen(['/kaggle/blender/blender', '-b', '-P', os.path.join(D, 'worker.py')], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
for line in p.stdout:
    if any(k in line for k in ('Worker', 'done in', 'rendering on', 'rror', 'No shots')): print(line.rstrip(), flush=True)
