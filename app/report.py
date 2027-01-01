"""Report a problem: one zip with what is needed to look into it, for the person to send. Nothing is sent from here.

In it: versions, this computer's Windows and memory, the job's log, setup log, and the settings, checks and build log of the newest map
(its place on the globe is part of them, the page says so). Left out: maps, downloads, and the Windows user name, which is replaced in every line.
"""
from __future__ import annotations

import json
import os
import platform
import re
import time
import zipfile

from . import paths

HOME = os.path.expanduser("~")


def clean(text):
    """Folder paths without the Windows user name, and the tool's own folder as <tool>."""
    for path, word in ((str(paths.BASE), "<tool>"), (HOME, "<home>")):
        for p in {path, path.replace("\\", "/"), path.replace("\\", "\\\\")}:
            if len(p) > 3:
                text = re.sub(re.escape(p), word, text, flags=re.I)
    return re.sub(r"([A-Za-z]:[\\/]+Users[\\/]+)[^\\/\"'<>|\r\n]+", r"\1<user>", text)


def _memory():
    try:
        import ctypes

        class M(ctypes.Structure):
            _fields_ = [("n", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(k, ctypes.c_ulonglong) for k in ("tot", "av", "tp", "ap", "tv", "avv", "x")]
        m = M()
        m.n = ctypes.sizeof(M)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return f"{m.tot / 2 ** 30:.0f} GB, {m.av / 2 ** 30:.1f} GB free"
    except Exception:  # noqa: BLE001 - only a hint
        return "unknown"


def make(what=""):
    P = paths.product
    out = paths.BASE / "reports_to_send"
    out.mkdir(exist_ok=True)
    f = out / f"report-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    kit = [p for p in (paths.DATA / "kit_catalog.json", paths.GEN / "kit_catalog.json") if p.exists()]
    lines = [f"{P.NAME} {P.VERSION} ({P.STAGE})", f"Windows: {platform.platform()}", f"Python: {platform.python_version()}", f"Memory: {_memory()}",
             f"Tool folder: {len(str(paths.BASE))} letters long{', with a space in it' if ' ' in str(paths.BASE) else ''}",
             f"Teardown parts read: {'yes' if kit else 'no'}", f"When: {time.strftime('%Y-%m-%d %H:%M')}", "", "What happened:", what.strip()[:4000] or "(nothing written)"]
    with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.txt", clean("\n".join(lines)))
        logs = [paths.LOGS / n for n in ("job.log", "job-before.log", "setup.log", "server.log", "launcher-error.txt")]
        newest = sorted(paths.BUILDS.glob("tdmaps_*"), key=lambda p: p.stat().st_mtime, reverse=True)[:1]
        for d in newest:
            logs += [d / "config.json", d / "build.json"]
        for p in logs:
            if p.is_file():
                z.writestr(p.name, clean(p.read_text(encoding="utf-8", errors="replace")[-400_000:]))
    return {"file": str(f), "kb": round(f.stat().st_size / 1024), "where": P.REPORT}


def show(path):
    """Opens the folder with the report in it."""
    p = (paths.BASE / "reports_to_send").resolve()
    if p.is_dir():
        os.startfile(p)  # noqa: S606 - a folder of our own
    return json.dumps(str(path))
