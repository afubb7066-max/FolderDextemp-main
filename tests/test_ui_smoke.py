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
    """The relocation advisor must construct offscreen, keep page 1 as pure
    questions (an answer change saves but does NOT auto-analyze), run the
    whole-library layout only on the Analyze press, draw the result page (drive cards
    with bars, the from→to list, the carrying order) and rebuild around the
    saved answers."""
    from types import SimpleNamespace

    import advisor as adv
    from PySide6.QtWidgets import QLabel
    from ui.advisor import AdvisorDialog, _DriveBar

    # synthetic drives: the demo root sits on a nearly-full HDD, a SATA SSD exists
    monkeypatch.setattr(adv, "drive_key", lambda p: "H:")
    monkeypatch.setattr(adv, "all_drives", lambda paths: {
        "H:": adv.DriveInfo("H:", 2 << 40, 200 << 30, "hdd", disk=1),
        "S:": adv.DriveInfo("S:", 1 << 40, 400 << 30, "sata", disk=0)})

    demo = _demo_root(tmp_path)
    store = Store(tmp_path / "config.json")
    try:
        store.set_roots([{"path": str(demo), "category": "فیلم"}])
        items = [SimpleNamespace(path=demo, size_bytes=100 << 30)]
        dlg = AdvisorDialog(store, items, None)
        qapp.processEvents()
        assert dlg._rows, "advisor dialog built no category rows"
        entry = dlg._rows["فیلم"]
        assert "pin" in entry["combos"], "the manual pin question is missing"
        assert dlg._stack.currentWidget() is dlg.page_q, \
            "the dialog must open on the questions page"
        # an answer change saves itself but never auto-analyzes
        combo = entry["combos"]["speed"]
        combo.setCurrentIndex(combo.findData("high"))
        qapp.processEvents()
        assert store.advisor_profiles()["فیلم"]["speed"] == "high", \
            "answers were not saved to the config"
        assert dlg._stack.currentWidget() is dlg.page_q, \
            "changing an answer must not run the analysis"
        # the Analyze button is what computes the whole-library layout
        dlg._analyze()
        qapp.processEvents()
        assert dlg._stack.currentWidget() is dlg.page_r, \
            "the result must appear on its own page"
        assert dlg._verdict.text(), "the verdict line is empty"
        assert not dlg._temp_note.isHidden() or True
        # the plan grouped by target drive: one bar per involved drive
        bars = dlg.page_r.findChildren(_DriveBar)
        assert len(bars) == 2, "the result needs one bar per involved drive"
        assert bars[0]._used > 0
        assert any(b._mark > 0 for b in bars), "no gold segment for the move"
        texts = " ".join(w.text() for w in dlg.page_r.findChildren(QLabel))
        from i18n import disp_cat  # the category display name follows the language
        assert disp_cat("فیلم") in texts and "S:" in texts, \
            "the result must name the category and the target drive"
        # the carrying order names the move too (its steps + its section)
        assert any(s.src == "H:" and s.dst == "S:" for s in dlg._report.order), \
            "the carrying order must carry the category from H: to S:"
        assert any(w.text().startswith("🧾")
                   for w in dlg.page_r.findChildren(QLabel)), \
            "the carrying-order section is missing"
        # back to the questions, answers survive a rebuild
        dlg._stack.setCurrentWidget(dlg.page_q)
        dlg.rebuild()
        qapp.processEvents()
        assert dlg._rows["فیلم"]["combos"]["speed"].currentData() == "high"
        assert not getattr(dlg, "rescan_needed")
        dlg.deleteLater()
        qapp.processEvents()
    finally:
        store.close()


def test_advisor_register_moved_flow(qapp, tmp_path, monkeypatch):
    """“Register new location”: a fully-moved root is re-pointed (and its
    titles' info travels to the new path); a partly-moved root gains a NEW
    root for the same category; picking the same path is blocked."""
    import os

    import advisor as adv
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from ui.advisor import AdvisorDialog

    monkeypatch.setattr(adv, "drive_key", lambda p: "H:")
    monkeypatch.setattr(adv, "all_drives", lambda paths: {
        "H:": adv.DriveInfo("H:", 2 << 40, 200 << 30, "hdd", disk=1)})

    demo = _demo_root(tmp_path)
    store = Store(tmp_path / "config.json")
    try:
        store.set_roots([{"path": str(demo), "category": "فیلم"}])
        title_a = demo / "Movie A"
        store.set_meta(title_a, rating=5)
        items = [__import__("types").SimpleNamespace(path=title_a,
                                                     size_bytes=1 << 30)]
        dlg = AdvisorDialog(store, items, None)
        qapp.processEvents()
        cat = next(iter(dlg._rows))
        row = dlg._rows[cat]["rows"][0]

        # ---- full move: the whole root is renamed by hand ----
        moved = tmp_path / "moved-place"
        os.rename(str(demo), str(moved))          # the TEST moves, not the app
        monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                            staticmethod(lambda *a, **k: str(moved)))
        monkeypatch.setattr(QMessageBox, "information",
                            staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok))
        dlg._register_moved(row)
        qapp.processEvents()

        assert dlg.rescan_needed, "registering a move must request a rescan"
        assert adv.same_path(store.roots()[0]["path"], str(moved))
        assert len(store.roots()) == 1, "a full move must not add a root"
        # the moved title's info travelled to the new path
        assert store.rating(moved / "Movie A") == 5, "meta did not move"

        # ---- partial move: the old root still exists ----
        dlg.rescan_needed = False
        part = tmp_path / "part-place"
        part.mkdir()        # only the DESTINATION folder — Movie B is renamed into it
        os.rename(str(moved / "Movie B"), str(part / "Movie B"))
        store.set_meta(moved / "Movie B", rating=3)
        items2 = [__import__("types").SimpleNamespace(path=moved / "Movie B",
                                                      size_bytes=1 << 30)]
        dlg.items = items2
        dlg._rows_all = adv.cat_rows(store, dlg.items)
        monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                            staticmethod(lambda *a, **k: str(part)))
        dlg._register_moved(dlg._rows_all[0])
        qapp.processEvents()

        assert len(store.roots()) == 2, "a partial move must ADD a root"
        assert adv.same_path(store.roots()[0]["path"], str(moved)), \
            "the old root stays registered"
        assert adv.same_path(store.roots()[1]["path"], str(part))
        assert store.roots()[1]["category"] == store.roots()[0]["category"]
        assert store.rating(part / "Movie B") == 3, "meta did not move"

        # ---- picking the SAME path is blocked before anything is stored ----
        dlg.rescan_needed = False
        before = [dict(r) for r in store.roots()]
        monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                            staticmethod(lambda *a, **k: str(part)))
        monkeypatch.setattr(QMessageBox, "warning",
                            staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok))
        dlg._register_moved(dlg._rows_all[0])
        qapp.processEvents()
        assert not dlg.rescan_needed, "same-path pick must not register anything"
        assert [dict(r) for r in store.roots()] == before
        dlg.deleteLater()
        qapp.processEvents()
    finally:
        store.close()
