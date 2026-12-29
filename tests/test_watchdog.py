import os
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication  # noqa: E402

from tuxstudio.watchdog import Watchdog, prune  # noqa: E402


def test_watchdog_writes_stacks_when_main_thread_blocks(tmp_path):
    app = QCoreApplication.instance() or QCoreApplication([])
    dog = Watchdog(threshold=1.5, again=60, folder=tmp_path)
    dog.start()
    try:
        app.processEvents()
        time.sleep(3.5)
        files = list(tmp_path.glob("hang-*.txt"))
        assert len(files) == 1
        text = files[0].read_text()
        assert "main thread stalled" in text
        assert "test_watchdog_writes_stacks_when_main_thread_blocks" in text
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.05)
        assert "responded again" in files[0].read_text()
    finally:
        dog.stop()


def test_prune_keeps_newest(tmp_path):
    for index in range(13):
        path = tmp_path / f"hang-{index:02d}.txt"
        path.write_text("x")
        stamp = 1_700_000_000 + index

        os.utime(path, (stamp, stamp))
    prune(tmp_path, keep=10)
    assert sorted(path.name for path in tmp_path.glob("hang-*.txt"))[0] == "hang-03.txt"
