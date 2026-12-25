"""legacylift.files: statuses, key order, and durability of updates."""

from pathlib import Path

import pytest

from legacylift.files import IndexedFile, SequentialWriter, read_records


def test_indexed_reads_and_rewrite(tmp_path: Path) -> None:
    p = tmp_path / "F.dat"
    p.write_bytes(b"02bY01aX")
    f = IndexedFile(p, 4, key=(0, 2), alternate_key=(2, 3))
    assert [f.read_next() for _ in range(3)] == [("00", b"01aX"), ("00", b"02bY"), ("10", None)]
    assert f.read(b"02") == ("00", b"02bY")
    assert f.read(b"99") == ("23", None)
    assert f.read_alternate(b"b") == ("00", b"02bY")
    assert f.read_alternate(b"z") == ("23", None)
    assert f.rewrite(b"01aZ") == "00"
    assert p.read_bytes() == b"01aZ02bY"  # on disk immediately, in key order
    assert f.rewrite(b"99aZ") == "23"


def test_indexed_create_and_write(tmp_path: Path) -> None:
    p = tmp_path / "F.dat"
    p.write_bytes(b"old!")
    f = IndexedFile(p, 4, key=(0, 2), create=True)
    assert p.read_bytes() == b""  # OPEN OUTPUT empties the file even if nothing is written
    assert [f.write(b"02b1"), f.write(b"01a1"), f.write(b"02zz")] == ["00", "00", "22"]
    assert p.read_bytes() == b"01a102b1"


def test_missing_and_malformed_files(tmp_path: Path) -> None:
    f = IndexedFile(tmp_path / "none.dat", 4, key=(0, 2))
    assert (f.status, f.read_next(), f.read(b"01")) == ("35", ("10", None), ("23", None))
    (tmp_path / "bad.dat").write_bytes(b"12345")
    with pytest.raises(ValueError):
        read_records(tmp_path / "bad.dat", 4)


def test_sequential_writer_is_durable(tmp_path: Path) -> None:
    w = SequentialWriter(tmp_path / "o.dat", 3)
    w.write(b"abc")
    assert (tmp_path / "o.dat").read_bytes() == b"abc"  # before close, as after an abend
    with pytest.raises(ValueError):
        w.write(b"toolong")
    w.close()
