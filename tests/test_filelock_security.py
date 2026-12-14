"""Lock acquisition must not reveal whether a symlink target exists."""

import errno
import os

import pytest
from filelock import FileLock


@pytest.mark.skipif(os.name != "posix", reason="POSIX lock permission boundary")
def test_denied_creation_does_not_follow_symlinks(tmp_path, monkeypatch):
    regular = tmp_path / "regular.lock"
    with FileLock(regular, timeout=0):
        assert regular.is_file()
    victim = tmp_path / "private.txt"
    victim.write_text("Protected synthetic data")
    missing = tmp_path / "missing.txt"
    link = tmp_path / "shared.lock"
    real_open = os.open

    def deny_creation(path, flags, *args, **kwargs):
        if os.fspath(path) == str(link) and flags & os.O_CREAT:
            raise PermissionError(errno.EACCES, "Fixture denies creation")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", deny_creation)
    for target in (victim, missing):
        link.symlink_to(target)
        try:
            with pytest.raises(OSError) as caught:
                FileLock(link, timeout=0).acquire()
            assert caught.value.errno == errno.ELOOP
        finally:
            link.unlink()
    assert victim.read_text() == "Protected synthetic data"
    assert not missing.exists()
