"""File access for migrated programs: flat fixed-length records, sequential or keyed.

Golden cases store every file as fixed-length records with no newlines. INDEXED (VSAM KSDS)
files are in primary-key order. Methods return COBOL file-status codes where a program would
test them: "00" ok, "10" end of file, "22" duplicate key, "23" key not found, "35" no file.

Keys are (start, end) byte ranges in the record, 0-based and end-exclusive.
"""

from __future__ import annotations

from bisect import insort
from collections.abc import Iterable
from pathlib import Path

Key = tuple[int, int]


def read_records(path: Path, record_length: int) -> list[bytes]:
    """All records of a flat file. A partial last record is an error, not silently dropped."""
    data = Path(path).read_bytes()
    if len(data) % record_length:
        raise ValueError(f"{path}: {len(data)} bytes is not a multiple of {record_length}")
    return [data[i:i + record_length] for i in range(0, len(data), record_length)]


def write_records(path: Path, records: Iterable[bytes], record_length: int) -> None:
    out = [bytes(r) for r in records]
    for i, r in enumerate(out):
        if len(r) != record_length:
            raise ValueError(f"{path}: record {i} is {len(r)} bytes, expected {record_length}")
    Path(path).write_bytes(b"".join(out))


class SequentialWriter:
    """OPEN OUTPUT file. Records reach disk as written, so they survive a later abend."""

    def __init__(self, path: Path, record_length: int) -> None:
        self.record_length = record_length
        self._f = Path(path).open("wb")  # noqa: SIM115 (held open until close())

    def write(self, record: bytes) -> str:
        if len(record) != self.record_length:
            raise ValueError(f"record is {len(record)} bytes, expected {self.record_length}")
        self._f.write(record)
        self._f.flush()
        return "00"

    def close(self) -> None:
        self._f.close()


class IndexedFile:
    """Keyed file held in memory. write() and rewrite() save at once, so updates survive a later abend.

    Opens an existing file (INPUT or I-O); ``create=True`` is OPEN OUTPUT: starts empty, on disk too.
    """

    def __init__(self, path: Path, record_length: int, key: Key, alternate_key: Key | None = None,
                 create: bool = False) -> None:
        self.path, self.record_length = Path(path), record_length
        self.key, self.alternate_key = key, alternate_key
        self._records: dict[bytes, bytes] = {}
        self._order: list[bytes] = []
        self._pos = 0
        self.status = "00"
        if create:
            self.path.write_bytes(b"")
        if not self.path.exists():
            self.status = "35"
            return
        for r in read_records(self.path, record_length):
            k = r[slice(*key)]
            if k in self._records:
                raise ValueError(f"{path}: duplicate key {k!r}")
            self._records[k] = r
        self._order = sorted(self._records)

    def read_next(self) -> tuple[str, bytes | None]:
        """Next record in key order, or ("10", None) at end of file."""
        if self._pos >= len(self._order):
            return "10", None
        r = self._records[self._order[self._pos]]
        self._pos += 1
        return "00", r

    def read(self, key: bytes) -> tuple[str, bytes | None]:
        """Random read by primary key, or ("23", None)."""
        r = self._records.get(key)
        return ("00", r) if r is not None else ("23", None)

    def read_alternate(self, key: bytes) -> tuple[str, bytes | None]:
        """Random read by alternate key (first match in primary-key order), or ("23", None)."""
        if self.alternate_key is None:
            raise ValueError(f"{self.path}: no alternate key declared")
        for k in self._order:
            if self._records[k][slice(*self.alternate_key)] == key:
                return "00", self._records[k]
        return "23", None

    def write(self, record: bytes) -> str:
        """Add a record; "22" if its key already exists."""
        k = self._key_of(record)
        if k in self._records:
            return "22"
        insort(self._order, k)
        self._save(k, record)
        return "00"

    def rewrite(self, record: bytes) -> str:
        """Replace the record with the same key; "23" if there is none."""
        k = self._key_of(record)
        if k not in self._records:
            return "23"
        self._save(k, record)
        return "00"

    def _key_of(self, record: bytes) -> bytes:
        if len(record) != self.record_length:
            raise ValueError(f"record is {len(record)} bytes, expected {self.record_length}")
        return bytes(record[slice(*self.key)])

    def _save(self, key: bytes, record: bytes) -> None:
        self._records[key] = bytes(record)
        write_records(self.path, (self._records[x] for x in self._order), self.record_length)
