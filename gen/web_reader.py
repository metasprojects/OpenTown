"""The second way to read the map data: plain https requests from Python, for PCs where Windows does not start DuckDB's own web reader
(duck_ext.py). DuckDB asks this class for pieces of Overture's files instead; the questions and the answers are the same.
"""
import datetime
import io
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import fsspec
import requests

BUCKET = "overturemaps-us-west-2"
URL = f"https://{BUCKET}.s3.us-west-2.amazonaws.com/"
AHEAD = 12                                       # files whose table of contents is fetched before DuckDB asks for it
_mine = threading.local()


def _get(key="", tries=6, **kw):
    for k in range(tries):
        try:
            if not hasattr(_mine, "s"):
                _mine.s = requests.Session()     # one per thread; follows the proxy Windows is set to
            r = _mine.s.get(URL + key, timeout=(15, 60), **kw)
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            if k == tries - 1:
                raise OSError(f"map data server: {e}") from e
            _mine.__dict__.pop("s", None)
            time.sleep(min(20, 2 ** k))


def _bytes(key, start, end):
    """The bytes start up to end (not included) of one file."""
    for k in range(4):
        r = _get(key, headers={"Range": f"bytes={start}-{end - 1}"})
        if r.status_code == 206 and len(r.content) == end - start:
            return r.content
        time.sleep(2 ** k)                       # something on the way answered for the server, or cut the answer short
    raise OSError("map data server: the answer is not the piece that was asked for")


class _File(io.RawIOBase):
    def __init__(self, key, size, tail):
        self.key, self.size, self.tail, self.at = key, size, tail, 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.at

    def seek(self, to, whence=0):
        self.at = to + (0, self.at, self.size)[whence]
        return self.at

    def read(self, n=-1):
        a = self.at
        b = self.size if n is None or n < 0 else min(self.size, a + n)
        if b <= a:
            return b""
        if self.tail and a >= self.size - len(self.tail):
            i = a - (self.size - len(self.tail))
            data = self.tail[i:i + b - a]
        else:
            data = _bytes(self.key, a, b)
        self.at = b
        return data


class Overture(fsspec.AbstractFileSystem):
    protocol = "s3"
    cachable = False

    def __init__(self):
        super().__init__()
        self.sizes, self.order, self.tails = {}, {}, {}
        self.lock, self.pool = threading.Lock(), ThreadPoolExecutor(8)

    @staticmethod
    def _key(path):
        return path.split("://", 1)[-1].split(BUCKET + "/", 1)[-1]

    def glob(self, path, **_):
        """Only what OpenTown asks for: every file of one folder (.../*), or one file."""
        key = self._key(path)
        folder, name = key.rsplit("/", 1)
        found, more = [], {}
        while True:
            text = _get(params={"list-type": 2, "prefix": folder + "/" + ("" if name == "*" else name), **more}).text
            found += [(k, int(n)) for k, n in re.findall(r"<Key>([^<]+)</Key>.*?<Size>(\d+)</Size>", text, re.S) if int(n) and k.rsplit("/", 1)[0] == folder]
            nxt = re.search(r"<NextContinuationToken>([^<]+)</", text)
            if not nxt:
                break
            more = {"continuation-token": nxt[1]}
        keys = sorted(k for k, _n in found)
        with self.lock:
            self.sizes.update(found)
            self.order.update((k, (keys, i)) for i, k in enumerate(keys))
        return [f"s3://{BUCKET}/{k}" for k in keys]

    def _tail(self, key):
        """A parquet file's table of contents stands at its end: its length first, then all of it."""
        size = self.sizes[key]
        n = int.from_bytes(_bytes(key, size - 8, size)[:4], "little") + 8
        return _bytes(key, size - n, size) if 8 < n < min(size, 32_000_000) else b""

    def open(self, path, mode="rb", **_):
        key = self._key(path)
        if key not in self.sizes:
            self.glob(path)
        if key not in self.sizes:
            raise FileNotFoundError(path)
        with self.lock:
            keys, i = self.order[key]
            for k in keys[i:i + AHEAD]:
                if k not in self.tails:
                    self.tails[k] = self.pool.submit(self._tail, k)
            first, self.tails[key] = self.tails[key], None                 # handed over once; kept nowhere else
        return _File(key, self.sizes[key], first.result() if first else None)

    def info(self, path, **_):
        key = self._key(path)
        if key not in self.sizes:
            self.glob(path)
        if key not in self.sizes:
            raise FileNotFoundError(path)
        return {"name": path, "size": self.sizes[key], "type": "file"}

    def modified(self, path):
        return datetime.datetime(2026, 1, 1)                                # a release never changes


def attach(con):
    """From here on this connection reads s3://overturemaps-us-west-2/... through Python."""
    con.register_filesystem(Overture())
