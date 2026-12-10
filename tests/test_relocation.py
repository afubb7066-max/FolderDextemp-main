# -*- coding: utf-8 -*-

# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Mohammad Jafari

"""Unit tests for the stage-1 relocation advisor — pure logic, no GUI.

The advisor's core promise is "no file operations": these tests feed fake
drive tables and fake disk probes into the rules engine and pin every
suggestion shape (the dependency veto, unknown disk kinds, AI → SSD,
archive → HDD, the backup-copy advice for family content, the SSD
free-space floor) plus the persistence of the survey answers
(relocation.SurveyStore on a temp file). shutil.disk_usage and the
disk-type probes are faked — no real drive is touched and nothing is ever
moved.
"""

from __future__ import annotations

import os

import pytest

import hwinfo
import relocation as rel
from store import Store


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "config.json")
    yield s
    s.close()


def _drive(key, kind, free=0, total=0):
    return rel.DriveInfo(key=key, kind=kind, free=free, total=total,
                         free_known=total > 0)


def _data(homes, drives):
    d = rel.AdvisorData()
    d.homes = homes
    d.drives = drives
    return d


GIB = 1024 ** 3


# ------------------------------------------------------------ persistence
def test_survey_round_trip(tmp_path):
    ss = rel.SurveyStore(tmp_path / "relocation.json")
    assert ss.survey() == {}
    ss.set_survey_cat("فیلم", {"replace": rel.REP_KEEP,
                               "speed": rel.SPD_HIGH,
                               "usage": rel.USE_OFTEN,
                               "dep": rel.DEP_NO,
                               "junk": "must not persist"})
    got = ss.survey()
    assert got["فیلم"] == {"replace": rel.REP_KEEP, "speed": rel.SPD_HIGH,
                           "usage": rel.USE_OFTEN, "dep": rel.DEP_NO}
    ss2 = rel.SurveyStore(tmp_path / "relocation.json")   # survives a reload
    assert ss2.survey()["فیلم"]["usage"] == rel.USE_OFTEN
    ss.set_survey_cat("فیلم", {})                  # empty answers clear it
    assert "فیلم" not in ss.survey()


def test_survey_store_survives_corrupt_file(tmp_path):
    p = tmp_path / "relocation.json"
    p.write_text("{ not json", encoding="utf-8")
    ss = rel.SurveyStore(p)
    assert ss.survey() == {}                       # degrades, never crashes
    ss.set_survey_cat("x", {"dep": rel.DEP_NO})    # and heals on next write
    assert ss.survey()["x"]["dep"] == rel.DEP_NO


def test_disk_kind_override_round_trip(tmp_path):
    ss = rel.SurveyStore(tmp_path / "relocation.json")
    ss.set_disk_kind("D:", "ssd")
    assert ss.disk_kinds() == {"D:": "ssd"}
    ss.set_disk_kind("D:", "hdd")
    assert ss.disk_kinds()["D:"] == "hdd"
    ss.set_disk_kind("D:", "")          # empty kind clears the override
    assert ss.disk_kinds() == {}


# ------------------------------------------------------------ disk kinds
def test_disk_kind_user_override_beats_probe(monkeypatch, tmp_path):
    monkeypatch.setattr(hwinfo, "seek_penalty_fresh", lambda p: None)
    monkeypatch.setattr(hwinfo, "seek_penalty", lambda p: None)
    key = rel.drive_key(tmp_path)          # platform-correct drive key
    assert rel.disk_kind_for(tmp_path, {key: "ssd"}) == rel.KIND_SSD
    assert rel.disk_kind_for(tmp_path, {key: "hdd"}) == rel.KIND_HDD


def test_disk_kind_probe_results(monkeypatch):
    monkeypatch.setattr(hwinfo, "seek_penalty_fresh", lambda p: True)
    monkeypatch.setattr(hwinfo, "seek_penalty", lambda p: True)
    assert rel.disk_kind_for("C:/x") == rel.KIND_HDD
    monkeypatch.setattr(hwinfo, "seek_penalty_fresh", lambda p: False)
    monkeypatch.setattr(hwinfo, "seek_penalty", lambda p: False)
    assert rel.disk_kind_for("C:/x") == rel.KIND_SSD
    monkeypatch.setattr(hwinfo, "seek_penalty_fresh", lambda p: None)
    monkeypatch.setattr(hwinfo, "seek_penalty", lambda p: None)
    assert rel.disk_kind_for("C:/x") == rel.KIND_UNKNOWN


@pytest.mark.skipif(os.name != "nt", reason="Windows drive-letter probe")
def test_seek_penalty_fresh_windows_fallback(monkeypatch):
    monkeypatch.setattr(hwinfo, "_win_seek_penalty", lambda drv: False)
    assert hwinfo.seek_penalty_fresh("C:\\x") is False
    monkeypatch.setattr(hwinfo, "_win_seek_penalty", lambda drv: None)
    hwinfo._SEEK_CACHE["w:c:"] = True                 # seeded earlier answer
    try:
        assert hwinfo.seek_penalty_fresh("C:\\x") is True   # cache fallback
    finally:
        hwinfo._SEEK_CACHE.pop("w:c:", None)
    assert hwinfo.seek_penalty_fresh("C:\\x") is None      # nothing left


def test_drive_key_shapes():
    if os.name == "nt":
        assert rel.drive_key("C:\\x") == "C:"
    else:
        assert rel.drive_key(os.getcwd()).startswith("dev:")
    assert rel.drive_key("") == ""


# ------------------------------------------------------------ drive table
def test_advisor_data_groups_roots_and_titles(store, tmp_path, monkeypatch):
    d1 = tmp_path / "a"
    d1.mkdir()
    d2 = tmp_path / "b"
    d2.mkdir()
    store.set_roots([{"path": str(d1), "category": "AI Models"},
                     {"path": str(d2), "category": "AI Models"},
                     {"path": str(tmp_path / "gone"), "category": "فیلم"}])
    store.set_category(str(d1 / "Model X"), "AI Models")
    monkeypatch.setattr(hwinfo, "seek_penalty", lambda p: False)
    data = rel.advisor_data(store)
    assert [h.category for h in data.homes] == ["AI Models", "فیلم"]
    assert data.homes[0].titles == 1
    assert len(data.homes[0].roots) == 2
    # tmp_path and its two children share one filesystem → one known drive
    assert len(data.drives) == 1
    assert next(iter(data.drives.values())).kind == rel.KIND_SSD


# ------------------------------------------------------------ engine rules
def test_default_survey_is_safe_no_answers_means_warn():
    homes = [rel.CategoryHome(category="Games", roots=["C:/G"],
                              drives={"C:": _drive("C:", rel.KIND_HDD)})]
    out = rel.make_suggestions(_data(homes, dict(homes[0].drives)), {})
    assert len(out) == 1
    assert out[0].level == rel.S_WARN
    assert out[0].reason == rel.R_DEP_UNSURE


def test_dependency_yes_and_unsure_block_moves():
    homes = [rel.CategoryHome(category="Games", roots=["C:/G"],
                              drives={"C:": _drive("C:", rel.KIND_HDD)})]
    drives = dict(homes[0].drives)
    for dep, why in ((rel.DEP_YES, rel.R_DEP_YES),
                     (rel.DEP_UNSURE, rel.R_DEP_UNSURE)):
        out = rel.make_suggestions(_data(homes, drives),
                                   {"Games": {"dep": dep}})
        assert len(out) == 1 and out[0].level == rel.S_WARN
        assert out[0].reason == why


def test_unknown_disk_kind_warns_instead_of_guessing():
    homes = [rel.CategoryHome(category="Games", roots=["E:/G"],
                              drives={"E:": _drive("E:", rel.KIND_UNKNOWN)})]
    out = rel.make_suggestions(_data(homes, dict(homes[0].drives)),
                               {"Games": {"dep": rel.DEP_NO}})
    assert out[0].level == rel.S_WARN
    assert out[0].reason == rel.R_UNKNOWN_KIND
    assert "E:" in out[0].params[1]


def test_ai_model_on_hdd_targets_the_ssd():
    homes = [rel.CategoryHome(category="AI Models", roots=["D:/AI"],
                              drives={"D:": _drive("D:", rel.KIND_HDD)})]
    drives = dict(homes[0].drives)
    drives["C:"] = _drive("C:", rel.KIND_SSD, free=5 * GIB, total=20 * GIB)
    out = rel.make_suggestions(_data(homes, drives),
                               {"AI Models": {"dep": rel.DEP_NO}})
    assert out[0].level == rel.S_TO_SSD
    assert out[0].target == "C:"
    assert out[0].reason == rel.R_TO_SSD_AI
    assert out[0].params[3].endswith("GB")


def test_ai_already_on_ssd_is_ok():
    homes = [rel.CategoryHome(category="AI Models", roots=["C:/AI"],
                              drives={"C:": _drive("C:", rel.KIND_SSD)})]
    out = rel.make_suggestions(_data(homes, dict(homes[0].drives)),
                               {"AI Models": {"dep": rel.DEP_NO}})
    assert out[0].level == rel.S_OK
    assert out[0].reason == rel.R_ALREADY_SSD


def test_archive_video_moves_to_hdd_when_one_exists():
    homes = [rel.CategoryHome(category="فیلم", roots=["C:/Movies"],
                              drives={"C:": _drive("C:", rel.KIND_SSD)})]
    drives = dict(homes[0].drives)
    drives["D:"] = _drive("D:", rel.KIND_HDD, free=300 * GIB, total=1000 * GIB)
    out = rel.make_suggestions(_data(homes, drives),
                               {"فیلم": {"dep": rel.DEP_NO,
                                         "usage": rel.USE_ARCHIVE}})
    assert out[0].level == rel.S_TO_HDD
    assert out[0].target == "D:"
    assert out[0].reason == rel.R_TO_HDD


def test_archive_video_without_hdd_is_a_warn():
    homes = [rel.CategoryHome(category="فیلم", roots=["C:/Movies"],
                              drives={"C:": _drive("C:", rel.KIND_SSD)})]
    out = rel.make_suggestions(_data(homes, dict(homes[0].drives)),
                               {"فیلم": {"dep": rel.DEP_NO,
                                         "usage": rel.USE_ARCHIVE}})
    assert out[0].level == rel.S_WARN
    assert out[0].reason == rel.R_NO_HDD_TARGET


def test_ssd_free_space_floor_blocks_tight_target():
    homes = [rel.CategoryHome(category="AI Models", roots=["D:/AI"],
                              drives={"D:": _drive("D:", rel.KIND_HDD)})]
    drives = dict(homes[0].drives)
    # 10% free — below the 15% safety floor → not a valid target
    drives["C:"] = _drive("C:", rel.KIND_SSD, free=1 * GIB, total=10 * GIB)
    out = rel.make_suggestions(_data(homes, drives),
                               {"AI Models": {"dep": rel.DEP_NO}})
    assert out[0].level == rel.S_WARN
    assert out[0].reason == rel.R_NO_SSD_TARGET
    # a roomier SSD takes over as the target
    drives["F:"] = _drive("F:", rel.KIND_SSD, free=4 * GIB, total=20 * GIB)
    out = rel.make_suggestions(_data(homes, drives),
                               {"AI Models": {"dep": rel.DEP_NO}})
    assert out[0].level == rel.S_TO_SSD
    assert out[0].target == "F:"


def test_irreplaceable_move_carries_a_backup_note():
    homes = [rel.CategoryHome(category="AI Models", roots=["D:/AI"],
                              drives={"D:": _drive("D:", rel.KIND_HDD)})]
    drives = dict(homes[0].drives)
    drives["C:"] = _drive("C:", rel.KIND_SSD, free=5 * GIB, total=20 * GIB)
    out = rel.make_suggestions(_data(homes, drives),
                               {"AI Models": {"dep": rel.DEP_NO,
                                              "replace": rel.REP_KEEP}})
    assert [s.level for s in out] == [rel.S_TO_SSD, rel.S_INFO]
    assert out[1].reason == rel.R_BACKUP_FIRST


def test_family_single_drive_gets_copy_advice():
    homes = [rel.CategoryHome(category="عکس خانواده", roots=["C:/Photos"],
                              drives={"C:": _drive("C:", rel.KIND_SSD)})]
    drives = dict(homes[0].drives)
    drives["D:"] = _drive("D:", rel.KIND_HDD, free=400 * GIB, total=1000 * GIB)
    out = rel.make_suggestions(_data(homes, drives),
                               {"عکس خانواده": {"dep": rel.DEP_NO}})
    assert out[0].level == rel.S_COPY
    assert out[0].reason == rel.R_COPY_FAMILY
    assert out[0].target == ""


def test_family_without_other_drive_warns():
    homes = [rel.CategoryHome(category="عکس خانواده", roots=["C:/Photos"],
                              drives={"C:": _drive("C:", rel.KIND_SSD)})]
    out = rel.make_suggestions(_data(homes, dict(homes[0].drives)),
                               {"عکس خانواده": {"dep": rel.DEP_NO}})
    assert out[0].level == rel.S_WARN
    assert out[0].reason == rel.R_FAMILY_TARGET_MISSING


def test_family_on_two_drives_is_ok():
    homes = [rel.CategoryHome(category="عکس خانواده", roots=["C:/Photos"],
                              drives={"C:": _drive("C:", rel.KIND_SSD),
                                      "D:": _drive("D:", rel.KIND_HDD)})]
    out = rel.make_suggestions(_data(homes, dict(homes[0].drives)),
                               {"عکس خانواده": {"dep": rel.DEP_NO}})
    assert out[0].level == rel.S_OK
    assert out[0].reason == rel.R_FAMILY_OK


def test_empty_store_yields_no_suggestions():
    assert rel.make_suggestions(rel.AdvisorData(), {}) == []


# ------------------------------------------------------------ helpers
def test_classify():
    assert rel.classify("هوش مصنوعی") == "ai"
    assert rel.classify("AI Models") == "ai"
    assert rel.classify("ComfyUI") == "ai"
    assert rel.classify("فیلم‌های سینمایی") == "video"
    assert rel.classify("Anime") == "video"
    assert rel.classify("بازی") == "game"
    assert rel.classify("Steam Games") == "game"
    assert rel.classify("عکس خانواده") == "family"
    assert rel.classify("دوره‌های آموزشی") == "general"


def test_fmt_gb():
    assert rel.fmt_gb(0) == "0 GB"
    assert rel.fmt_gb(int(1.5 * GIB)) == "1.5 GB"
    assert rel.fmt_gb(int(200 * GIB)) == "200 GB"
    assert rel.fmt_gb(None) == "?"
