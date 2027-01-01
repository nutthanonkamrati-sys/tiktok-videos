"""Restart the Kaggle render notebook when its last run has finished (runs every 4 h from Windows Task Scheduler).
Reads the user's own %USERPROFILE%\\.kaggle\\kaggle.json (never printed). Log: Documents\\autorender\\kaggle_restart_log.txt"""
import json, os, subprocess, sys, datetime
NOTEBOOK = 'notebookd38086896e'
home = os.path.expanduser('~'); d = os.path.join(home, 'Documents', 'autorender'); os.makedirs(d, exist_ok=True)
log = open(os.path.join(d, 'kaggle_restart_log.txt'), 'a')
def say(m): log.write(f'{datetime.datetime.now():%Y-%m-%d %H:%M} {m}\n'); log.flush()
def run(*a): r = subprocess.run([sys.executable, '-m', 'kaggle.cli', *a], capture_output=True, text=True); return (r.stdout + r.stderr).strip()
try:
    user = json.load(open(os.path.join(home, '.kaggle', 'kaggle.json')))['username']; ref = f'{user}/{NOTEBOOK}'
    st = run('kernels', 'status', ref).lower(); say('status: ' + st.splitlines()[-1][:160] if st else 'status: (none)')
    if 'running' in st or 'queued' in st: say('still running, nothing to do'); sys.exit()
    p = os.path.join(d, 'kaggle_nb'); os.makedirs(p, exist_ok=True)
    say('pull: ' + run('kernels', 'pull', ref, '-p', p, '-m')[:200])
    mp = os.path.join(p, 'kernel-metadata.json'); m = json.load(open(mp))
    m['enable_gpu'] = True; m['enable_internet'] = True; json.dump(m, open(mp, 'w'), indent=1)
    say('push: ' + run('kernels', 'push', '-p', p)[:300])
except Exception as e:
    say('error: ' + repr(e)[:300])
