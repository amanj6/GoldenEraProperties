"""Looking into an existing SQLite file without changing anything: no new file, no repair, no newer layout, no journal change.

SQLite's ordinary "read only" can still make or change helper files beside the database. So there is one way in only:
* nothing waits in the side files (-wal, -journal): the main file is complete and is read as it is, with SQLite's documented
  "immutable" setting, which uses no helper file and no lock. That setting trusts that nobody writes, so the files are
  compared before and after; if anything moved, what was read is thrown away (``Busy``).
* anything is waiting there (another window has it open, or the app or laptop stopped badly): ``Busy``, without opening it.
  Leaving that data out could overlook a reservation, and reading it can change the helper file (-shm) of a living writer.
  SQLite has a setting against that ("readonly_shm"), but it is not in its documentation and it did not prevent the change."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote


class Busy(Exception):
    """It could not be looked at without changing something, or it changed meanwhile."""


def _mark(path: Path) -> list:
    out = []
    for f in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-journal")):
        try:
            s = os.stat(f)
            out.append((s.st_ino, s.st_size, s.st_mtime_ns))
        except FileNotFoundError:
            out.append(None)
    return out


@contextmanager
def opened(path: Path):
    before = _mark(path)
    main, wal, journal = before
    if main is None:
        raise FileNotFoundError(path.name)
    if (journal and journal[1]) or (wal and wal[1]):
        raise Busy("it is in use or was not closed properly")
    c = sqlite3.connect(f"file:{quote(str(path))}?mode=ro&immutable=1", uri=True, isolation_level=None, check_same_thread=False)
    c.row_factory = sqlite3.Row
    try:
        try:
            yield c
        except Exception as e:
            if _mark(path) != before:
                raise Busy("it was changed meanwhile") from e
            raise
        if _mark(path) != before:
            raise Busy("it was changed meanwhile")
    finally:
        c.close()
