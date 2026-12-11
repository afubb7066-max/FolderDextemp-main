# -*- coding: utf-8 -*-

# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Mohammad Jafari

"""Headless UI regression test.

Every GUI bug in the changelog was found by users after the release — this
smoke test at least proves the window still CONSTRUCTS, a demo root still
SCANS, and the details page still OPENS/CLOSES on every push. It needs
PySide6 (skipped automatically where Qt is not installed, e.g. the
repo-integrity job) and runs fully offscreen; all writes stay in tmp_path.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

pytest.importorskip("PySide6.QtWidgets")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

import main as app_main  # noqa: E402
from scanner import scan_roots  # noqa: E402
from store import Store  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _demo_root(tmp: Path) -> Path:
    demo = tmp / "demo"
    (demo / "Movie A").mkdir(parents=True)
    (demo / "Movie B").mkdir()
    icon = Path(__file__).resolve().parent.parent / "assets" / "icon.png"
    if icon.is_file():
        shutil.copy(str(icon), str(demo / "Movie A" / "poster.png"))
    (demo / "Movie B" / "readme.txt").write_text("demo", encoding="utf-8")
    return demo


def test_main_window_smoke(qapp, tmp_path, monkeypatch):
    tmp = Path(tempfile.mkdtemp(prefix="folderdex-uis-"))
    monkeypatch.setattr(app_main, "CACHE_DIR", tmp / ".thumb_cache")
    demo = _demo_root(tmp)
    store = Store(tmp / "config.json")
    try:
        store.set_roots([{"path": str(demo), "category": ""}])
        w = app_main.MainWindow(store)
        items = scan_roots(store.roots(),
                           include_image_fallback=store.include_image_fallback)
        assert items, "demo scan produced no items"
        w.on_scan_finished((items, None, None))
        qapp.processEvents()
        # The smart-pick dialog must construct and pick — a broken import here
        # used to kill the button silently (no console in the packaged exe).
        from ui.library import _LuckDialog  # noqa: E402
        dlg = _LuckDialog(w.library, w.library._filtered(), w.library)
        assert dlg.title.text(), "smart-pick dialog produced no pick"
        dlg.deleteLater()
        w.details.set_item(items[0])
        w.stack.setCurrentWidget(w.details)
        qapp.processEvents()
        w.close()
        qapp.processEvents()
    finally:
        store.close()
        shutil.rmtree(str(tmp), ignore_errors=True)


def test_advisor_dialog_smoke(qapp, tmp_path, monkeypatch):
    """The relocation advisor must construct offscreen, draw the graphical
    verdict (colored chip, source→target flow) plus the suggested-plan
    panel (bar grouped by target drive, plan line naming the category),
    save the four answers into the store and rebuild around a re-pointed
    root."""
    from types import SimpleNamespace

    import advisor as adv
    from PySide6.QtWidgets import QLabel
    from ui.advisor import AdvisorDialog, _DriveBar

    # synthetic drives: the demo root sits on a nearly-full HDD, an SSD exists
    monkeypatch.setattr(adv, "drive_key", lambda p: "H:")
    monkeypatch.setattr(adv, "drive_map", lambda paths, probe=None: {
        "H:": adv.DriveInfo("H:", 2 << 40, 200 << 30, "hdd"),
        "S:": adv.DriveInfo("S:", 1 << 40, 400 << 30, "ssd")})

    demo = _demo_root(tmp_path)
    store = Store(tmp_path / "config.json")
    try:
        store.set_roots([{"path": str(demo), "category": "فیلم"}])
        items = [SimpleNamespace(path=demo, size_bytes=100 << 30)]
        dlg = AdvisorDialog(store, items, None)
        qapp.processEvents()
        assert dlg._rows, "advisor dialog built no category rows"
        entry = dlg._rows["فیلم"]
        assert store.advisor_profiles(), "answers were not saved to the config"
        assert dlg._summary is not None, "the suggested-plan panel is missing"
        # asking for speed must produce a graphical move verdict to the SSD
        combo = entry["combos"]["speed"]
        combo.setCurrentIndex(combo.findData("high"))
        qapp.processEvents()
        assert entry["chip"].objectName() == "AdvChipMove"
        assert not entry["flow_host"].isHidden(), "no source→target flow row"
        flow_texts = " ".join(w.text() for w in
                              entry["flow_host"].findChildren(QLabel))
        assert "S:" in flow_texts, "the flow row must name the target drive"
        # the plan panel must group the move by target drive with a bar
        # (drawn after the plan: gold = the incoming category) and the
        # source drive must appear as the drive the plan frees
        bars = dlg._summary.findChildren(_DriveBar)
        assert len(bars) == 2, "the plan needs one bar per involved drive"
        assert bars[0]._used > 0
        assert any(b._mark > 0 for b in bars), "no gold segment for the move"
        texts = " ".join(w.text() for w in dlg._summary.findChildren(QLabel))
        from i18n import disp_cat  # the category display name follows the language
        assert disp_cat("فیلم") in texts and "S:" in texts, \
            "the plan must name the category and the target drive"
        # answers survive a rebuild (the map reads them back from the store)
        dlg.rebuild()
        qapp.processEvents()
        assert dlg._rows["فیلم"]["chip"].objectName() == "AdvChipMove"
        assert not getattr(dlg, "rescan_needed")
        dlg.deleteLater()
        qapp.processEvents()
    finally:
        store.close()


def test_advisor_register_moved_flow(qapp, tmp_path, monkeypatch):
    """“Register new location” must re-point the stored root, flag the
    rescan and rebuild the map around the new place — no file touched."""
    import advisor as adv
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from ui.advisor import AdvisorDialog

    demo = _demo_root(tmp_path)
    store = Store(tmp_path / "config.json")
    try:
        store.set_roots([{"path": str(demo), "category": "فیلم"}])
        dlg = AdvisorDialog(store, [], None)
        qapp.processEvents()
        cat = next(iter(dlg._rows))
        row = dlg._rows[cat]["rows"][0]

        moved = tmp_path / "moved-place"
        (moved / "Movie A").mkdir(parents=True)
        monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                            staticmethod(lambda *a, **k: str(moved)))
        monkeypatch.setattr(QMessageBox, "information",
                            staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok))
        dlg._register_moved(row)
        qapp.processEvents()

        assert dlg.rescan_needed, "registering a move must request a rescan"
        assert adv.same_path(store.roots()[0]["path"], str(moved))
        newrow = dlg._rows[cat]["rows"][0]     # rebuilt around the new place
        assert adv.same_path(newrow.root, str(moved))

        # picking the SAME path again is blocked before anything is stored
        dlg.rescan_needed = False
        monkeypatch.setattr(QMessageBox, "warning",
                            staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok))
        dlg._register_moved(row)
        qapp.processEvents()
        assert not dlg.rescan_needed, "same-path pick must not register anything"
        assert adv.same_path(store.roots()[0]["path"], str(moved))
        dlg.deleteLater()
        qapp.processEvents()
    finally:
        store.close()
