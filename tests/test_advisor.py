# -*- coding: utf-8 -*-

# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Mohammad Jafari

"""Relocation advisor (stage 1) logic tests — pure, no Qt, no real drives.

analyze() works on plain dataclasses, so every rule is tested against
synthetic drives/rows; drive_map() is probed with a fake disk_usage so no
real disk layout can make the test flaky. Assertions stay on kinds, drive
keys and chip symbols (not on translated texts) so they pass in fa and en.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import advisor as adv
from advisor import CatRow, DriveInfo, Profile

GB = 1 << 30
TB = 1 << 40


def _drv(key, kind, total, free):
    return DriveInfo(key=key, total=total, free=free, kind=kind)


def _ssd(key="S:", free=400 * GB, total=1 * TB):
    return _drv(key, "ssd", total, free)


def _hdd(key="H:", free=2 * TB, total=4 * TB):
    return _drv(key, "hdd", total, free)


# ---------------------------------------------------------------- presets
def test_guess_profile_presets():
    assert adv.guess_profile("مدل‌های هوش مصنوعی").speed == "high"
    assert adv.guess_profile("AI Models").speed == "high"
    assert adv.guess_profile("فیلم").replace == "easy"
    assert adv.guess_profile("Movies").replace == "easy"
    assert adv.guess_profile("بازی").usage == "frequent"
    assert adv.guess_profile("Steam Games").usage == "frequent"
    assert adv.guess_profile("عکس خانوادگی").replace == "irreplaceable"
    assert adv.guess_profile("Family Photos").replace == "irreplaceable"


def test_guess_profile_word_boundary_and_default():
    # "details" contains "ai" — only a word-start match may count
    assert adv.guess_profile("details").speed == "normal"
    assert adv.guess_profile("هرچیزی").speed == "normal"
    p = adv.guess_profile("هرچیزی")
    assert (p.replace, p.usage, p.depends) == ("hard", "sometimes", "no")


def test_profile_roundtrip_and_garbage():
    p = Profile(replace="easy", speed="high", usage="archive", depends="yes")
    assert Profile.from_dict(p.as_dict()) == p
    junk = Profile.from_dict({"replace": 5, "speed": "wat", "usage": None,
                              "depends": ""})
    assert junk == Profile()


def test_tier_rules():
    assert adv.tier_of(Profile(speed="high")) == "ssd"
    assert adv.tier_of(Profile(usage="archive")) == "hdd"
    assert adv.tier_of(Profile(speed="normal", usage="frequent")) == "ssd"
    assert adv.tier_of(Profile(speed="any", replace="easy")) == "hdd"
    assert adv.tier_of(Profile(speed="any", replace="hard")) == "any"


# ---------------------------------------------------------------- analyze
def test_dependency_blocks_every_move():
    rows = [CatRow("cat", "/x", drive="S:", items=2, size=50 * GB)]
    drives = {"S:": _ssd(), "H:": _hdd()}
    for dep in ("yes", "unknown"):
        out = adv.analyze(rows, drives, {"cat": {"depends": dep}})
        assert out[0].kind == "warn"
        assert out[0].chip.startswith("⚠")
        assert out[0].target == ""
    out = adv.analyze(rows, drives, {"cat": {"depends": "no"}})
    assert out[0].kind != "warn"


def test_speed_moves_hdd_category_to_ssd():
    rows = [CatRow("games", "/x", drive="H:", items=3, size=80 * GB)]
    drives = {"H:": _hdd(), "S:": _ssd(free=400 * GB)}
    out = adv.analyze(rows, drives,
                      {"games": {"speed": "high", "depends": "no"}})
    a = out[0]
    assert a.kind == "move"
    assert a.target == "S:"
    assert a.chip.startswith("→")


def test_speed_nospace_when_ssd_cannot_fit():
    rows = [CatRow("games", "/x", drive="H:", items=3, size=80 * GB)]
    # 80 GiB + 15% of 100 GiB headroom = 95 GiB > 50 GiB free
    drives = {"H:": _hdd(), "S:": _ssd(free=50 * GB, total=100 * GB)}
    out = adv.analyze(rows, drives,
                      {"games": {"speed": "high", "depends": "no"}})
    assert out[0].kind == "nospace"
    assert out[0].chip.startswith("⚠")


def test_speed_ok_when_no_ssd_exists():
    rows = [CatRow("games", "/x", drive="H:", items=3, size=80 * GB)]
    drives = {"H:": _hdd()}
    out = adv.analyze(rows, drives,
                      {"games": {"speed": "high", "depends": "no"}})
    assert out[0].kind == "ok"
    assert out[0].target == ""


def test_ssd_headroom_boundary():
    rows = [CatRow("cat", "/x", drive="H:", items=1, size=100 * GB)]
    drives = {"H:": _hdd(), "S:": _ssd(total=1000 * GB)}
    prof = {"cat": {"speed": "high", "depends": "no"}}
    drives["S:"].free = 250 * GB          # 100 + 15% of 1000 = 250 → fits
    assert adv.analyze(rows, drives, prof)[0].kind == "move"
    drives["S:"].free = 249 * GB          # one byte short → does not fit
    assert adv.analyze(rows, drives, prof)[0].kind == "nospace"


def test_speed_on_ssd_already_ok_with_low_free_note():
    rows = [CatRow("cat", "/x", drive="S:", items=1, size=10 * GB)]
    drives = {"S:": _ssd(free=10 * GB, total=100 * GB)}   # 10% free < 15%
    out = adv.analyze(rows, drives, {"cat": {"speed": "high", "depends": "no"}})
    a = out[0]
    assert a.kind == "ok" and len(a.reasons) == 2   # verdict + low-free note


def test_archive_on_ssd_moves_to_hdd_and_frees_it():
    rows = [CatRow("cat", "/x", drive="S:", items=5, size=300 * GB)]
    drives = {"S:": _ssd(), "H:": _hdd()}
    out = adv.analyze(rows, drives, {"cat": {"usage": "archive", "depends": "no"}})
    a = out[0]
    assert a.kind == "move" and a.target == "H:"
    assert any("SSD" in r for r in a.reasons)   # the benefit names the SSD


def test_small_archive_on_ssd_stays():
    rows = [CatRow("cat", "/x", drive="S:", items=1, size=5 * GB)]
    drives = {"S:": _ssd(), "H:": _hdd()}
    out = adv.analyze(rows, drives, {"cat": {"usage": "archive", "depends": "no"}})
    assert out[0].kind == "ok"


def test_movies_on_hdd_ok_on_ssd_moves():
    rows = [CatRow("cat", "/x", drive="H:", items=9, size=250 * GB)]
    drives = {"H:": _hdd(), "S:": _ssd()}
    out = adv.analyze(rows, drives, {"cat": {"replace": "easy", "speed": "any",
                                             "depends": "no"}})
    assert out[0].kind == "ok"
    rows = [CatRow("cat", "/x", drive="S:", items=9, size=250 * GB)]
    out = adv.analyze(rows, drives, {"cat": {"replace": "easy", "speed": "any",
                                             "depends": "no"}})
    assert out[0].kind == "move" and out[0].target == "H:"


def test_any_tier_big_on_ssd_moves_only_when_speed_any():
    prof = {"cat": {"speed": "any", "replace": "hard", "usage": "sometimes",
                    "depends": "no"}}
    rows = [CatRow("cat", "/x", drive="S:", items=2, size=60 * GB)]
    drives = {"S:": _ssd(), "H:": _hdd()}
    assert adv.analyze(rows, drives, prof)[0].kind == "move"
    prof["cat"]["speed"] = "normal"
    assert adv.analyze(rows, drives, prof)[0].kind == "ok"


def test_spread_category_gets_consolidation_target():
    # a spread category with tier "any" consolidates onto the current drive
    # with the most free space — "all files belong on one drive"
    rows = [CatRow("cat", "/x", drive="S:", items=1, size=10 * GB),
            CatRow("cat", "/y", drive="H:", items=1, size=10 * GB)]
    drives = {"S:": _ssd(), "H:": _hdd()}
    a = adv.analyze(rows, drives, {"cat": {"depends": "no"}})[0]
    assert a.kind == "move"
    assert a.target == "H:"          # 2 TB free beats 400 GB free
    assert a.chip.startswith("→")
    assert a.reasons


def test_spread_prefers_tier_drive_when_it_fits():
    rows = [CatRow("cat", "/x", drive="S:", items=1, size=10 * GB),
            CatRow("cat", "/y", drive="H:", items=1, size=20 * GB)]
    drives = {"S:": _ssd(free=400 * GB), "H:": _hdd()}
    a = adv.analyze(rows, drives,
                    {"cat": {"speed": "high", "depends": "no"}})[0]
    assert a.kind == "move" and a.target == "S:"

    # the tier drive exists but is too small -> fallback consolidation
    drives = {"S:": _ssd(free=40 * GB, total=100 * GB), "H:": _hdd()}
    a = adv.analyze(rows, drives,
                    {"cat": {"speed": "high", "depends": "no"}})[0]
    assert a.kind == "move" and a.target == "H:"


def test_spread_nospace_when_even_biggest_current_cannot_hold():
    rows = [CatRow("cat", "/x", drive="H:", items=1, size=3 * TB),
            CatRow("cat", "/y", drive="S:", items=1, size=1 * TB)]
    drives = {"S:": _ssd(free=400 * GB, total=1 * TB),
              "H:": _hdd(free=2 * TB, total=4 * TB)}
    a = adv.analyze(rows, drives, {"cat": {"depends": "no"}})[0]
    assert a.kind == "nospace"
    assert a.chip.startswith("⚠") and a.target == ""


def test_spread_no_drive_info_stays_warn():
    rows = [CatRow("cat", "/x", drive="S:", items=1, size=10 * GB),
            CatRow("cat", "/y", drive="H:", items=1, size=10 * GB)]
    a = adv.analyze(rows, {}, {"cat": {"depends": "no"}})[0]
    assert a.kind == "warn" and a.chip.startswith("•")


def test_spread_irreplaceable_still_gets_backup_note():
    rows = [CatRow("cat", "/x", drive="S:", items=1, size=10 * GB),
            CatRow("cat", "/y", drive="H:", items=1, size=10 * GB)]
    drives = {"S:": _ssd(), "H:": _hdd()}
    prof = {"cat": {"replace": "irreplaceable", "depends": "no"}}
    a = adv.analyze(rows, drives, prof)[0]
    assert a.kind == "move"
    assert len(a.reasons) >= 2


def test_missing_root_warns_and_other_categories_still_advised():
    rows = [CatRow("off", "/gone", drive="S:", exists=False),
            CatRow("ok", "/x", drive="S:", items=1, size=10 * GB)]
    drives = {"S:": _ssd(), "H:": _hdd()}
    out = adv.analyze(rows, drives, {"off": {}, "ok": {"depends": "no"}})
    assert out[0].kind == "warn" and out[0].chip.startswith("⚠")
    assert out[1].kind in ("ok", "move")


def test_irreplaceable_gets_backup_note():
    rows = [CatRow("cat", "/x", drive="S:", items=1, size=10 * GB)]
    drives = {"S:": _ssd(), "H:": _hdd()}
    prof = {"cat": {"replace": "irreplaceable", "speed": "normal",
                    "usage": "sometimes", "depends": "no"}}
    a = adv.analyze(rows, drives, prof)[0]
    assert a.kind == "ok"
    assert len(a.reasons) >= 2      # verdict + the "moving is not a backup" note


# ---------------------------------------------------------------- helpers
def test_pick_target_respects_headroom_and_excludes_current():
    drives = {"A:": _ssd("A:", free=200 * GB, total=1000 * GB),
              "B:": _ssd("B:", free=500 * GB, total=1000 * GB),
              "H:": _hdd()}
    k, best, need = adv.pick_target(drives, "ssd", ["A:"], 100 * GB)
    assert k == "B:" and best == 500 * GB
    assert need == 100 * GB + int(1000 * GB * adv.SSD_HEADROOM_RATIO)
    # everything of the tier is excluded -> no candidate, best_free 0
    assert adv.pick_target(drives, "ssd", ["A:", "B:"], 1 * GB) == (None, 0, 1 * GB)
    # no hdd can hold 3 TB -> None but best_free reported
    k, best, need = adv.pick_target(drives, "hdd", [], 3 * TB)
    assert k is None and best == 2 * TB


def test_drive_key_on_posix(tmp_path):
    if adv.os.name == "nt":
        pytest.skip("posix-only shape check")
    assert adv.drive_key(tmp_path) == adv.drive_key(tmp_path / "sub")
    assert adv.drive_key(tmp_path)  # non-empty key


def test_drive_map_with_fake_probe(tmp_path):
    fake = lambda p: SimpleNamespace(total=TB, free=100 * GB)  # noqa: E731
    out = adv.drive_map([tmp_path], probe=fake)
    assert len(out) == 1
    info = next(iter(out.values()))
    assert info.total == TB and info.free == 100 * GB
    assert info.kind in ("ssd", "hdd", "unknown")
    # missing paths are skipped silently
    assert adv.drive_map([tmp_path / "nope"], probe=fake) == {}


class _FakeStore:
    def __init__(self, roots):
        self._roots = roots

    def roots(self):
        return self._roots


def test_cat_rows_groups_and_counts(tmp_path):
    root = tmp_path / "Movies"
    (root / "A").mkdir(parents=True)
    items = [SimpleNamespace(path=root / "A", size_bytes=10 * GB),
             SimpleNamespace(path=root / "B", size_bytes=20 * GB),   # gone file, still counted
             SimpleNamespace(path=root, size_bytes=3 * GB),          # loose-group card
             SimpleNamespace(path=tmp_path / "Elsewhere", size_bytes=99 * GB)]
    store = _FakeStore([{"path": str(root), "category": "فیلم"}])
    rows = adv.cat_rows(store, items)
    assert len(rows) == 1
    r = rows[0]
    assert r.category == "فیلم" and r.items == 3 and r.size == 33 * GB
    assert r.exists is True


def test_cat_rows_marks_offline_root(tmp_path):
    store = _FakeStore([{"path": str(tmp_path / "Gone"), "category": "x"}])
    rows = adv.cat_rows(store, [])
    assert rows[0].exists is False and rows[0].items == 0


def test_cat_rows_falls_back_to_folder_name(tmp_path):
    root = tmp_path / "NoCatName"
    root.mkdir()
    store = _FakeStore([{"path": str(root), "category": ""}])
    assert adv.cat_rows(store, [])[0].category == "NoCatName"


def test_analyze_unknown_drive_info_is_ok():
    rows = [CatRow("cat", "/x", drive="S:", items=1, size=10 * GB)]
    out = adv.analyze(rows, {}, {"cat": {"depends": "no"}})
    assert out[0].kind == "ok" and out[0].reasons


# ---------------------------------------------------------------- store
def test_store_advisor_profiles_roundtrip(tmp_path):
    from store import Store
    st = Store(tmp_path / "config.json")
    assert st.advisor_profiles() == {}
    st.set_advisor_profiles({"فیلم": {"speed": "high"}, "junk": "not-a-dict"})
    saved = st.advisor_profiles()
    assert saved["فیلم"] == {"speed": "high"}
    assert "junk" not in saved
    p = adv.profile_for("فیلم", saved)
    assert p.speed == "high"


# --------------------------------------- registering a hand-done move
def test_same_path_expandvars_and_shape(tmp_path):
    assert adv.same_path(str(tmp_path), str(tmp_path / "."))          # trailing dot
    assert adv.same_path(str(tmp_path), str(tmp_path) + adv.os.sep)   # trailing sep
    assert not adv.same_path(str(tmp_path), str(tmp_path / "x"))
    if adv.os.name == "nt":
        # %VAR% roots must compare equal to their expanded form
        adv.os.environ["FDX_T8VAR"] = str(tmp_path)
        try:
            assert adv.same_path("%FDX_T8VAR%", str(tmp_path))
        finally:
            adv.os.environ.pop("FDX_T8VAR", None)


def test_root_move_check_blockers(tmp_path):
    old = tmp_path / "Movies"
    old.mkdir()
    # path does not exist at all
    b, w = adv.root_move_check(str(old), str(tmp_path / "Gone"))
    assert b == ["missing"] and w == []
    # exists but is a file
    f = tmp_path / "file.txt"
    f.write_text("x", encoding="utf-8")
    b, w = adv.root_move_check(str(old), str(f))
    assert b == ["not_dir"] and w == []
    # the old path itself
    b, w = adv.root_move_check(str(old), str(old))
    assert b == ["same"] and w == []
    # another root already sits there
    other = tmp_path / "Other"
    other.mkdir()
    b, w = adv.root_move_check(str(old), str(other), [str(other)])
    assert b == ["duplicate"] and w == []
    # ...but a path equal to the OLD root does not count as a duplicate
    # (the same folder may be registered for several categories and all
    # of them are re-pointed together)
    fresh = tmp_path / "Fresh"
    (fresh / "keep.txt").mkdir(parents=True)
    b, w = adv.root_move_check(str(old), str(fresh), [str(old)])
    assert b == [] and w == []


def test_root_move_check_warnings(tmp_path):
    old = tmp_path / "A"
    old.mkdir()
    empty = tmp_path / "B"
    empty.mkdir()
    # an empty folder is suspicious — probably the wrong pick
    b, w = adv.root_move_check(str(old), str(empty))
    assert b == [] and w == ["empty"]
    # nested: the new folder sits inside the old one
    nested = empty / "sub"
    (nested / "movie.mkv").parent.mkdir()
    (nested / "movie.mkv").write_text("x", encoding="utf-8")
    b, w = adv.root_move_check(str(empty), str(nested))
    assert b == [] and w == ["nested"]
    # ...and the reverse: the new folder contains the old one
    b, w = adv.root_move_check(str(nested), str(empty))
    assert b == [] and w == ["nested"]
    # a normal sibling-to-sibling move produces nothing at all
    (nested / "a.txt").write_text("x", encoding="utf-8")
    b, w = adv.root_move_check(str(old), str(nested))
    assert b == [] and w == []


def test_root_move_check_empty_new_string(tmp_path):
    old = tmp_path / "A"
    old.mkdir()
    for bad in ("", "   "):
        b, w = adv.root_move_check(str(old), bad)
        assert b == ["missing"] and w == []
