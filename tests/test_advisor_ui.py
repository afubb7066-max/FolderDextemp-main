# -*- coding: utf-8 -*-

# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Mohammad Jafari

"""Offscreen smoke test for the relocation advisor dialog.

The dialog must CONSTRUCT with and without registered roots, auto-persist
survey answers, and render suggestions without touching anything. The disk
type probe is faked (HDD for the "فیلم" root, SSD for the "AI Models" one)
so no real drive matters. Needs PySide6 (skipped automatically where Qt is
not installed) and runs fully offscreen.
"""

from __future__ import annotations

import os

import pytest

pytest.importorskip("PySide6.QtWidgets")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

import hwinfo  # noqa: E402
import relocation  # noqa: E402
from store import Store  # noqa: E402
from ui.advisor import RelocationAdvisorDialog  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture()
def demo_store(tmp_path, monkeypatch):
    """A store with two roots on (faked) different disk kinds.

    MC_DATA_DIR points into tmp so the advisor's own answers file
    (paths.user_data_dir / relocation.json) never lands in the repo."""
    d1 = tmp_path / "Movies"
    d1.mkdir()
    d2 = tmp_path / "AI"
    d2.mkdir()
    monkeypatch.setenv("MC_DATA_DIR", str(tmp_path / "mcdata"))

    def _probe(p):
        return "Movies" in str(p)          # True = HDD, False = SSD

    monkeypatch.setattr(hwinfo, "seek_penalty", _probe)
    monkeypatch.setattr(hwinfo, "seek_penalty_fresh", _probe)
    s = Store(tmp_path / "config.json")
    s.set_roots([{"path": str(d1), "category": "فیلم"},
                 {"path": str(d2), "category": "AI Models"}])
    yield s
    s.close()


def test_advisor_dialog_smoke(qapp, demo_store):
    dlg = RelocationAdvisorDialog(demo_store)
    assert dlg.cat_list.count() == 2
    # pick the AI category, answer the survey — answers auto-persist
    dlg.cat_list.setCurrentRow(1)
    dlg.survey_boxes["dep"].setCurrentIndex(
        dlg.survey_boxes["dep"].findData(relocation.DEP_NO))
    dlg.survey_boxes["usage"].setCurrentIndex(
        dlg.survey_boxes["usage"].findData(relocation.USE_OFTEN))
    got = dlg.survey.survey().get("AI Models")
    assert got and got["dep"] == relocation.DEP_NO
    assert got["usage"] == relocation.USE_OFTEN
    # the AI root sits on the faked SSD → already in the right place
    dlg._show_suggestions()
    host = dlg.results.widget()
    assert host is not None and host.layout().count() >= 1
    dlg.deleteLater()


def test_advisor_dialog_without_roots(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("MC_DATA_DIR", str(tmp_path / "mcdata"))
    s = Store(tmp_path / "config.json")
    try:
        dlg = RelocationAdvisorDialog(s)
        assert dlg.cat_list.count() == 1      # the "no roots yet" hint row
        dlg._show_suggestions()               # must not raise with zero roots
        host = dlg.results.widget()
        assert host is not None
        dlg.deleteLater()
    finally:
        s.close()
