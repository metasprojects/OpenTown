"""Real places as Teardown maps (Meta). Starts the local server on a free loopback port and opens a window.

    .venv\\Scripts\\pythonw.exe start.py          window (pywebview / Edge WebView2)
    .venv\\Scripts\\python.exe start.py --serve [--port N]   server only, prints the address
"""
import argparse
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "gen"))
import product  # noqa: E402  (the name is in product.json)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


TROUBLE = []                                                # what stopped the local server, for the message below


def _log():
    """The local server's errors go to logs/server.log (pythonw has no console), and into the problem report."""
    import logging
    folder = Path(__file__).resolve().parent / "logs"
    w = logging.getLogger("werkzeug")
    w.setLevel(logging.ERROR)
    if not w.handlers:
        try:
            folder.mkdir(exist_ok=True)
            w.addHandler(logging.FileHandler(folder / "server.log", mode="w", encoding="utf-8"))
        except OSError:
            w.addHandler(logging.NullHandler())


def _serve(port):
    try:
        serve(port)
    except BaseException:  # noqa: BLE001 - also SystemExit: that is how the server says the port is taken
        import traceback
        TROUBLE.append(traceback.format_exc()[-900:])


def answers(port, tries=60):
    """True once the tool's own page really comes back. Never through a proxy: the page is on this computer."""
    web = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    bad = len(TROUBLE)
    why = ""
    for _ in range(tries):
        try:
            with web.open(f"http://127.0.0.1:{port}/", timeout=5) as page:
                if page.status == 200 and page.read():
                    return True
                why = "an empty page"
        except Exception as e:  # noqa: BLE001 - not there yet, or an empty answer
            why = f"{type(e).__name__}: {e}"
        if len(TROUBLE) > bad:
            return False
        time.sleep(0.5)
    TROUBLE.append(why)
    return False


def serve(port):
    _log()
    from app.server import app, repair_towns
    try:
        repair_towns()
    except Exception as e:  # noqa: BLE001 - an old town must never keep the tool from opening
        print("repair:", e, file=sys.stderr)
    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False, threaded=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--port", type=int, default=0)
    a = ap.parse_args()
    port = a.port or free_port()
    if a.serve:
        print(f"http://127.0.0.1:{port}/", flush=True)
        serve(port)
        return
    threading.Thread(target=_serve, args=(port,), daemon=True).start()
    if not answers(port):                                   # once more on another port, then say it plainly instead of showing an empty window
        port = free_port()
        threading.Thread(target=_serve, args=(port,), daemon=True).start()
        if not answers(port, 20):
            _alert(f"{product.NAME} started, but its own page does not answer on this computer (127.0.0.1)." + chr(10) * 2
                   + "A VPN, antivirus or firewall can block that. Pause it, then open Start.bat again. If that does not help, send us the file "
                   + "logs\\launcher-error.txt." + chr(10) * 2 + chr(10).join(TROUBLE[-2:]))
            sys.exit(1)
    if not _has_webview2():                                 # an older Windows 10 without it: the normal browser shows the same page
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{port}/")
        _box(f"{product.NAME} is open in your web browser." + chr(10) * 2 + "Press OK here when you are done: that closes it.")
        return
    import webview
    webview.create_window(f"{product.NAME} {product.VERSION}", f"http://127.0.0.1:{port}/", width=1400, height=900)
    webview.start()


def _has_webview2():
    """Is Microsoft's WebView2 (the window's inside) on this computer? Part of Windows 11 and of most Windows 10."""
    try:
        import winreg
    except ImportError:
        return False
    key = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for root, path in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\" + key), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + key),
                       (winreg.HKEY_CURRENT_USER, "Software\\" + key)):
        try:
            with winreg.OpenKey(root, path) as k:
                if winreg.QueryValueEx(k, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            continue
    return False


def _box(msg):
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, msg, product.NAME, 0x40)


def _alert(msg):
    """pythonw has no console: say what went wrong in a message box and a log file instead of closing silently."""
    try:
        (Path(__file__).resolve().parent / "logs").mkdir(exist_ok=True)
        (Path(__file__).resolve().parent / "logs" / "launcher-error.txt").write_text(msg, encoding="utf-8")
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, msg[:1500], product.NAME, 0x10)
    except Exception:  # noqa: BLE001 - last resort
        print(msg, file=sys.stderr)


if __name__ == "__main__":
    if "--serve" not in sys.argv and sys.platform == "win32":
        import ctypes
        _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, f"Teardown{product.FILE}Tool")
        if ctypes.windll.kernel32.GetLastError() == 183:          # ERROR_ALREADY_EXISTS: one copy at a time
            _alert("The map tool is already open.")
            sys.exit(0)
    try:
        main()
    except Exception:  # noqa: BLE001
        import traceback
        _alert("The map tool could not start:" + chr(10) * 2 + traceback.format_exc()[-1200:] + chr(10)
               + "If you moved the folder, run Setup.bat again.")
        sys.exit(1)
