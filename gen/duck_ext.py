"""DuckDB's web reader ("httpfs"): the part that reads the map data straight from Overture's server.

It comes with OpenTown (assets/duckdb, the official signed file, unchanged) and is unpacked once into the tool's own data folder.
DuckDB would otherwise download it while a map is being made, over plain http and with one try, and a blocked or half-finished
download then stopped every map. Only if the shipped file is missing or damaged is it downloaded, over https with retries.
"""
import gzip
import hashlib
import os
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

VERSION, PLATFORM, NAME = "v2.0.0", "windows_amd64", "httpfs.duckdb_extension"      # must match duckdb in requirements.txt
SHA256 = "fc9bca12ff438f944c7d08ec424fce0d09e6b04379502ac9a7d8ee53df8a15c6"          # of the unpacked file
SHIPPED = Path(__file__).resolve().parents[1] / "assets" / "duckdb" / f"httpfs-{VERSION}-{PLATFORM}.duckdb_extension.gz"
URL = f"https://extensions.duckdb.org/{VERSION}/{PLATFORM}/{NAME}.gz"
DATA_HOST = "overturemaps-us-west-2.s3.us-west-2.amazonaws.com"

NO_FILE = ("OpenTown's map reader is missing and could not be downloaded. Unpack the OpenTown zip again into a new folder and run "
           "Setup.bat there; if it happens again, your antivirus may be removing the file.")
NO_WRITE = "OpenTown cannot write in its own folder. Move it to a folder of your own, for example C:\\Games\\OpenTown, run Setup.bat there and try again."
NO_LOAD = ("Windows or your antivirus blocked OpenTown's map reader (httpfs.duckdb_extension). Allow the OpenTown folder in your "
           "antivirus, then try again.")
NO_DATA = ("OpenTown could not reach the map data server (overturemaps on amazonaws.com). Check your internet connection, "
           "firewall or VPN, then try again.")


class NotReady(Exception):
    """str() is one plain sentence for the player; the technical reason is printed for the log."""


def _good(data):
    return hashlib.sha256(data).hexdigest() == SHA256


def _download(tries=3):
    import requests                                          # follows the proxy Windows is set to
    for k in range(tries):
        try:
            r = requests.get(URL, timeout=(15, 60))
            r.raise_for_status()
            data = gzip.decompress(r.content)
            if _good(data):
                return data
            print("  map reader: the downloaded file is not the expected one", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"  map reader: download {k + 1} of {tries} failed: {e}", flush=True)
        if k < tries - 1:
            time.sleep(3 * (k + 1))
    return None


def ready(cache):
    """The unpacked file's path; puts it in place first when it is missing or damaged."""
    dest = Path(cache) / "ext" / VERSION / PLATFORM / NAME
    try:
        if _good(dest.read_bytes()):
            return dest
        print("  map reader: the unpacked file is damaged, replacing it", flush=True)
    except OSError:
        pass
    data = None
    try:
        data = gzip.decompress(SHIPPED.read_bytes())
    except (OSError, EOFError, ValueError) as e:
        print(f"  map reader: the shipped file cannot be used: {e}", flush=True)
    except Exception as e:  # noqa: BLE001 - zlib.error on a damaged file
        print(f"  map reader: the shipped file is damaged: {e}", flush=True)
    if data is None or not _good(data):
        data = _download()
    if data is None:
        raise NotReady(NO_FILE)
    tmp = dest.with_name(f"{NAME}.{os.getpid()}.writing")     # renamed only once complete: never a half file
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(data)
        tmp.replace(dest)
    except OSError as e:
        print(f"  map reader: cannot write {dest}: {e}", flush=True)
        raise NotReady(NO_WRITE) from e
    return dest


def system_proxy():
    """host:port of the proxy Windows is set to, or "". DuckDB does not look at that setting by itself."""
    try:
        if urllib.request.proxy_bypass(DATA_HOST):
            return ""
        p = urllib.request.getproxies()
        u = urlsplit(p.get("https") or p.get("http") or "")
        return f"{u.hostname}:{u.port}" if u.scheme in ("http", "https") and u.hostname and u.port else ""
    except Exception:  # noqa: BLE001 - an odd setting: go without
        return ""


def load(con, cache):
    path = ready(cache)
    try:
        con.execute("LOAD '" + path.as_posix().replace("'", "''") + "'")
    except Exception as e:  # noqa: BLE001
        print(f"  map reader: {e}", flush=True)
        raise NotReady(NO_LOAD) from e
    proxy = system_proxy()
    if proxy:
        con.execute(f"SET http_proxy = '{proxy}'")


def check(cache):
    """For Setup.bat: unpack it and load it once."""
    import duckdb
    con = duckdb.connect()
    try:
        load(con, cache)
    finally:
        con.close()
