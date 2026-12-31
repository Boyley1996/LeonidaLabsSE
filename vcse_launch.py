# Copyright (C) 2026 Boyley1996 (LeonidaLabsSE, https://github.com/Boyley1996) - GNU GPL v3 with the additional terms in NOTICE.
# Vice City Save Editor - Boyley1996's private build of Save Garage (GNU GPL v3, see LICENSE and CREDITS.md).
"""Starts the editor's engine (if it isn't running already) and opens it in its own window (Microsoft Edge's app mode).
Its own data folder (%LOCALAPPDATA%\\ViceCitySaveEditor) and port (7284), so it never touches Save Garage's.
On first start it copies the Xbox sign-in from Save Garage's data folder, so there's no need to sign in again."""
import os, sys, shutil, subprocess, time, urllib.request

PORT = 7284
URL = 'http://127.0.0.1:%d/' % PORT
APP = os.path.dirname(os.path.abspath(__file__))
# LeonidaLabsSE 0.74: Windows, Mac and Linux. Windows keeps its old data folder name, so settings carry over.
if os.name == 'nt':
    LOCAL = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
    DATA, SG_DATA = os.path.join(LOCAL, 'ViceCitySaveEditor'), os.path.join(LOCAL, 'SaveGarage')
elif sys.platform == 'darwin':
    LOCAL = os.path.expanduser('~/Library/Application Support')
    DATA, SG_DATA = os.path.join(LOCAL, 'LeonidaLabsSE'), os.path.join(LOCAL, 'SaveGarage')
else:
    LOCAL = os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')
    DATA, SG_DATA = os.path.join(LOCAL, 'LeonidaLabsSE'), os.path.join(LOCAL, 'SaveGarage')


def running():
    try:
        with urllib.request.urlopen(URL + 'api/state', timeout=1.5) as r:
            return r.status < 500
    except urllib.error.HTTPError as e:
        return e.code < 500
    except Exception:
        return False


def first_start():
    os.makedirs(DATA, exist_ok=True)
    for name in ('xbox',):                       # the Xbox sign-in and keys: copied once, Save Garage's stay as they are
        src, dst = os.path.join(SG_DATA, name), os.path.join(DATA, name)
        if os.path.isdir(src) and not os.path.exists(dst):
            try:
                shutil.copytree(src, dst)
            except OSError:
                pass


def start_engine():
    env = dict(os.environ, VCSE='1', SAVEGARAGE_DESKTOP='1', SAVEGARAGE_NO_BROWSER='1',
               SAVEGARAGE_DATA=DATA, SAVEGARAGE_PORT=str(PORT))
    for k in ('SAVEGARAGE_TOKEN', 'SAVEGARAGE_HOST', 'SAVEGARAGE_ALLOW', 'SAVEGARAGE_LIFELINE'):
        env.pop(k, None)
    if os.name == 'nt':
        py = os.path.join(APP, 'python', 'pythonw.exe')
        if not os.path.exists(py):
            py = os.path.join(APP, 'python', 'python.exe')
    else:                                       # Mac / Linux: the installer's own Python (a venv in app/python)
        py = os.path.join(APP, 'python', 'bin', 'python3')
        if not os.path.exists(py):
            py = sys.executable
    log = open(os.path.join(DATA, 'engine.log'), 'a', encoding='utf-8')
    kw = {'creationflags': 0x00000008 | 0x00000200} if os.name == 'nt' else {'start_new_session': True}   # detached
    subprocess.Popen([py, os.path.join(APP, 'engine', 'main.py')], cwd=os.path.join(APP, 'engine'), env=env,
                     stdout=log, stderr=log, stdin=subprocess.DEVNULL, **kw)
    for _ in range(120):
        if running():
            return True
        time.sleep(0.5)
    return False


def app_browser():
    """A Chromium browser that can open the editor in its own window (app mode): Edge on Windows; Chrome, Edge,
    Brave or Chromium on Mac and Linux. None: the default browser opens it in a tab."""
    if os.name == 'nt':
        return edge()
    if sys.platform == 'darwin':
        for n in ('Google Chrome', 'Microsoft Edge', 'Brave Browser', 'Chromium'):
            for root in ('/Applications', os.path.expanduser('~/Applications')):
                p = os.path.join(root, n + '.app', 'Contents', 'MacOS', n)
                if os.path.exists(p):
                    return p
        return None
    for n in ('google-chrome', 'google-chrome-stable', 'microsoft-edge', 'brave-browser', 'chromium', 'chromium-browser'):
        p = shutil.which(n)
        if p:
            return p
    return None


def edge():
    for base in (os.environ.get('PROGRAMFILES(X86)'), os.environ.get('PROGRAMFILES'), LOCAL):
        if base:
            p = os.path.join(base, 'Microsoft', 'Edge', 'Application', 'msedge.exe')
            if os.path.exists(p):
                return p
    return None


def open_window():
    e = app_browser()
    if e:
        # LeonidaLabsSE (Alpha 0.4.4): opens full screen; F11 switches to a window (1400 x 900) and back
        subprocess.Popen([e, '--app=' + URL, '--user-data-dir=' + os.path.join(DATA, 'window'),
                          '--window-size=1400,900', '--start-fullscreen', '--no-first-run'])
    else:
        import webbrowser
        webbrowser.open(URL)


if __name__ == '__main__':
    first_start()
    if not running() and not start_engine():
        msg = 'LeonidaLabsSE could not start. The details are in\n' + os.path.join(DATA, 'engine.log')
        if os.name == 'nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, msg, 'LeonidaLabsSE', 0x10)
        elif sys.platform == 'darwin':
            subprocess.call(['osascript', '-e', 'display alert "LeonidaLabsSE" message "%s"' % msg.replace('"', "'")])
        else:
            print(msg, file=sys.stderr)
        sys.exit(1)
    open_window()
