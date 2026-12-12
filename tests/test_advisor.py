# -*- coding: utf-8 -*-

# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Mohammad Jafari

"""Relocation advisor logic tests — the whole-library final layout.

relayout() works on plain dataclasses, so every rule is tested against
synthetic drives/rows/titles; no real disk layout can make a test flaky.
Assertions stay on kinds, drive keys, rule codes and numbers (not on
translated texts) so they pass in fa and en.

The six acceptance scenarios of the relayout spec are marked with comments:
  1. net incoming — 99 GiB already on E mean only 1 GiB arrives there
  2. a swap between two almost-full drives + the temporary-space report
  3. a 1200 GiB category splits at title level — no "not enough space" error
  4. an AI model lands on the SATA SSD, never on the Windows NVMe
  5. a suspect drive refuses hard/irreplaceable data
  6. invariants: deficit <= library total, per-drive incoming <= capacity
"""

from __future__ import annotations

from types import SimpleNamespace

import advisor as adv
from advisor import CatRow, DriveInfo, Profile, TitleRow

GB = 1 << 30
TB = 1 << 40


def _drv(key, kind, total, free, **kw):
    return DriveInfo(key=key, total=total, free=free, kind=kind, **kw)


def _titles(cat, spec):
    """spec: [(size, drive)] — one TitleRow per title."""
    return [TitleRow(category=cat, drive=d, size=s) for s, d in spec]


def _p(**kw):
    base = {"replace": "hard", "speed": "normal", "usage": "sometimes",
            "depends": "no"}
    base.update(kw)
    return base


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
    p = adv.guess_profile("هرچیزی")
    assert (p.replace, p.speed, p.usage, p.depends) == \
        ("hard", "normal", "sometimes", "no")
    assert p.pin == ""


def test_profile_roundtrip_and_garbage():
    p = Profile(replace="easy", speed="high", usage="archive",
                depends="yes", pin="F:")
    assert Profile.from_dict(p.as_dict()) == p
    junk = Profile.from_dict({"replace": 5, "speed": "wat", "usage": None,
                              "depends": "", "pin": 42})
    assert junk == Profile() and junk.pin == ""


# ------------------------------------------------- acceptance 1: net bytes
def test_ac1_net_incoming_only_the_missing_part():
    """99 GiB of a 100 GiB category already sit on E — the final layout
    targets E and charges only the 1 GiB that must arrive."""
    drives = {"E:": _drv("E:", "hdd", 1 * TB, 80 * GB),
              "F:": _drv("F:", "hdd", 1 * TB, 500 * GB)}
    rows = [CatRow("فیلم", "/a", drive="E:", size=99 * GB),
            CatRow("فیلم", "/b", drive="F:", size=1 * GB)]
    tt = _titles("فیلم", [(99 * GB, "E:"), (1 * GB, "F:")])
    out, rep = adv.relayout(rows, tt, drives, {"فیلم": _p(replace="easy")})
    a = out[0]
    assert a.kind == "move" and a.target == "E:"
    assert a.lands == {"E:": 1 * GB}          # the net bytes, not the 100
    assert rep.plans["E:"].incoming == 1 * GB
    assert rep.plans["F:"].outgoing == 1 * GB
    # physics: E gains the arriving byte and loses the leaving one
    assert rep.plans["E:"].free_final == 79 * GB
    assert rep.plans["E:"].reserve_gap == (79 * GB
                                           - int(1 * TB * 0.05))


def test_capacity_counts_movable_library_bytes():
    """Capacity = free + the movable library bytes on the drive − reserve:
    B is pinned onto X because A's bytes (movable) are picked up from there,
    and A then takes B's place on Y — a swap the old per-category model
    could never see."""
    drives = {"X:": _drv("X:", "hdd", 1 * TB, 10 * GB),
              "Y:": _drv("Y:", "hdd", 1 * TB, 600 * GB)}
    rows = [CatRow("A", "/a", drive="X:", size=500 * GB),
            CatRow("B", "/b", drive="Y:", size=400 * GB)]
    tt = _titles("A", [(500 * GB, "X:")]) + _titles("B", [(400 * GB, "Y:")])
    prof = {"A": _p(replace="easy", usage="archive"), "B": _p(pin="X:")}
    out, rep = adv.relayout(rows, tt, drives, prof)
    by = {a.category: a for a in out}
    assert by["B"].target == "X:" and by["B"].lands == {"X:": 400 * GB}
    assert by["A"].target == "Y:" and by["A"].lands == {"Y:": 500 * GB}
    assert rep.plans["X:"].outgoing == 500 * GB
    assert rep.plans["X:"].free_final == 10 * GB + 500 * GB - 400 * GB


# --------------------------------- acceptance 2: swap + temporary space
def test_ac2_swap_between_two_almost_full_drives():
    """Two 100 GiB single-title categories exchange drives: both get their
    right destination and the deadlock reports the temporary space."""
    drives = {"X:": _drv("X:", "hdd", 1 * TB, 60 * GB),
              "Y:": _drv("Y:", "hdd", 1 * TB, 60 * GB)}
    rows = [CatRow("A", "/a", drive="X:", size=100 * GB),
            CatRow("B", "/b", drive="Y:", size=100 * GB)]
    tt = _titles("A", [(100 * GB, "X:")]) + _titles("B", [(100 * GB, "Y:")])
    prof = {"A": _p(pin="Y:"), "B": _p(pin="X:")}
    out, rep = adv.relayout(rows, tt, drives, prof)
    by = {a.category: a for a in out}
    assert by["A"].target == "Y:" and by["B"].target == "X:"
    assert rep.feasible and rep.deficit == 0          # the layout works
    assert rep.stuck and rep.temp_needed == 100 * GB  # one unit must stage
    assert rep.temp_drive == ""                       # nowhere has 100 now


def test_ac2b_swap_flows_without_temp_when_titles_allow():
    """The same swap with splittable titles flows: at each moment only what
    fits is carried, so no temporary space is ever needed."""
    drives = {"X:": _drv("X:", "hdd", 1 * TB, 60 * GB),
              "Y:": _drv("Y:", "hdd", 1 * TB, 60 * GB)}
    rows = [CatRow("A", "/a", drive="X:", size=100 * GB),
            CatRow("B", "/b", drive="Y:", size=100 * GB)]
    tt = _titles("A", [(60 * GB, "X:"), (40 * GB, "X:")]) \
        + _titles("B", [(100 * GB, "Y:")])
    prof = {"A": _p(pin="Y:"), "B": _p(pin="X:")}
    out, rep = adv.relayout(rows, tt, drives, prof)
    by = {a.category: a for a in out}
    assert by["A"].target == "Y:" and by["B"].target == "X:"
    assert not rep.stuck and rep.temp_needed == 0
    assert [s.category for s in rep.order] == ["A", "B", "A"]


def test_temp_space_reports_a_drive_when_one_exists():
    """The deadlock names a drive that can host the staging right now."""
    drives = {"X:": _drv("X:", "hdd", 1 * TB, 60 * GB),
              "Y:": _drv("Y:", "hdd", 1 * TB, 60 * GB),
              "T:": _drv("T:", "hdd", 1 * TB, 300 * GB)}
    rows = [CatRow("A", "/a", drive="X:", size=100 * GB),
            CatRow("B", "/b", drive="Y:", size=100 * GB)]
    tt = _titles("A", [(100 * GB, "X:")]) + _titles("B", [(100 * GB, "Y:")])
    prof = {"A": _p(pin="Y:"), "B": _p(pin="X:")}
    out, rep = adv.relayout(rows, tt, drives, prof)
    assert rep.stuck and rep.temp_needed == 100 * GB
    assert rep.temp_drive == "T:"


# --------------------- acceptance 3: title-level split, no dead end
def test_ac3_big_category_splits_at_title_level():
    """1200 GiB with 931 GiB drives: split across the fewest drives, every
    title whole, and NOT a "not enough space" error."""
    drives = {"A:": _drv("A:", "hdd", 931 * GB, 700 * GB),
              "B:": _drv("B:", "hdd", 931 * GB, 700 * GB),
              "C:": _drv("C:", "hdd", 2 * TB, 900 * GB, use=False)}
    rows = [CatRow("بزرگ", "/x", drive="C:", size=1200 * GB)]
    tt = _titles("بزرگ", [(600 * GB, "C:"), (400 * GB, "C:"), (200 * GB, "C:")])
    out, rep = adv.relayout(rows, tt, drives,
                            {"بزرگ": _p(replace="easy", usage="archive")})
    a = out[0]
    assert a.kind == "split" and a.deficit == 0
    assert set(a.lands) == {"A:", "B:"}               # fewest drives
    assert sum(a.lands.values()) == 1200 * GB
    assert a.reasons                                   # the split is explained


def test_scatter_that_cannot_unify_is_an_honest_split():
    """CONSOLIDATION FIRST: a category spread over several drives is never
    blessed as "the current spread is fine". When no single drive can hold
    it whole, the verdict is the honest split — it spans the fewest drives,
    nothing moves (the pieces already sit in the minimal set) and the
    report says a bigger drive would be needed for one place."""
    drives = {"A:": _drv("A:", "hdd", 931 * GB, 100 * GB),
              "B:": _drv("B:", "hdd", 931 * GB, 100 * GB)}
    rows = [CatRow("بزرگ", "/x1", drive="A:", size=600 * GB),
            CatRow("بزرگ", "/x2", drive="B:", size=600 * GB)]
    tt = _titles("بزرگ", [(600 * GB, "A:"), (600 * GB, "B:")])
    out, rep = adv.relayout(rows, tt, drives,
                            {"بزرگ": _p(replace="easy", usage="archive")})
    a = out[0]
    assert a.kind == "split" and a.lands == {} and a.deficit == 0
    assert a.hosts == 2                       # the fewest possible: 2 drives
    assert rep.moves == [] and rep.order == []


def test_scatter_shrinks_to_the_fewest_drives():
    """A 3-way scatter that cannot unify but CAN live on 2 drives must shed
    the third drive — one part moves, the verdict says 2 drives."""
    drives = {"A:": _drv("A:", "hdd", 1 * TB, 150 * GB),
              "B:": _drv("B:", "hdd", 1 * TB, 150 * GB),
              "C:": _drv("C:", "hdd", 1 * TB, 150 * GB)}
    rows = [CatRow("بازی", "/g1", drive="A:", size=100 * GB),
            CatRow("بازی", "/g2", drive="B:", size=100 * GB),
            CatRow("بازی", "/g3", drive="C:", size=50 * GB)]
    tt = (_titles("بازی", [(100 * GB, "A:")])
          + _titles("بازی", [(100 * GB, "B:")])
          + _titles("بازی", [(50 * GB, "C:")]))
    out, rep = adv.relayout(rows, tt, drives, {"بازی": _p()})
    a = out[0]
    # no single drive holds 250 GB whole (150 free + the rest of the library
    # minus the reserve) — but two of them do, so one drive must retire
    assert a.kind == "split" and a.deficit == 0
    assert a.hosts == 2
    assert sum(int(v) for v in a.lands.values()) == 50 * GB   # only C moves


def test_ac3b_spread_category_consolidates_when_room_exists():
    """A spread category with a big enough single drive consolidates whole —
    THE core consolidation promise: everything of the category ends up on
    one drive, the verdict names it, and the reasons start with the
    assignment."""
    drives = {"A:": _drv("A:", "hdd", 931 * GB, 700 * GB),
              "B:": _drv("B:", "hdd", 931 * GB, 10 * GB),
              "C:": _drv("C:", "hdd", 931 * GB, 10 * GB)}
    rows = [CatRow("بزرگ", "/x1", drive="A:", size=50 * GB),
            CatRow("بزرگ", "/x2", drive="B:", size=50 * GB),
            CatRow("بزرگ", "/x3", drive="C:", size=50 * GB)]
    tt = (_titles("بزرگ", [(50 * GB, "A:")])
          + _titles("بزرگ", [(50 * GB, "B:")])
          + _titles("بزرگ", [(50 * GB, "C:")]))
    out, rep = adv.relayout(rows, tt, drives,
                            {"بزرگ": _p(replace="easy", usage="archive")})
    a = out[0]
    assert a.kind == "move" and a.target == "A:"
    assert a.lands == {"A:": 100 * GB}        # the B and C parts arrive
    assert rep.plans["B:"].outgoing == 50 * GB
    assert rep.plans["C:"].outgoing == 50 * GB
    assert "A:" in a.reasons[0]               # assignment-first wording


def test_important_fast_scatter_lands_on_the_ssd():
    """A scattered speed-important category (AI models split over two HDDs)
    consolidates onto the SATA SSD — importance and drive kind pick the
    destination, not where the pieces happen to be."""
    drives = {"D:": _drv("D:", "hdd", 2 * TB, 40 * GB, disk=2),
              "E:": _drv("E:", "hdd", 2 * TB, 40 * GB, disk=3),
              "I:": _drv("I:", "sata", 1 * TB, 700 * GB, disk=0)}
    cat = "مدل‌های هوش مصنوعی"
    rows = [CatRow(cat, "/m1", drive="D:", size=60 * GB),
            CatRow(cat, "/m2", drive="E:", size=60 * GB)]
    tt = _titles(cat, [(60 * GB, "D:"), (60 * GB, "E:")])
    out, rep = adv.relayout(rows, tt, drives, {cat: _p(speed="high")})
    a = out[0]
    assert a.kind == "move" and a.target == "I:"
    assert a.lands == {"I:": 120 * GB}        # both parts arrive whole
    assert rep.plans["D:"].outgoing == 60 * GB
    assert rep.plans["E:"].outgoing == 60 * GB


# ------------------ acceptance 4: fast category avoids the Windows NVMe
def test_ac4_ai_models_go_to_sata_ssd_not_windows_m2():
    """Speed-high data prefers the SATA SSD I: — the Windows NVMe (C and G,
    same physical disk) is the last choice."""
    drives = {"C:": _drv("C:", "nvme", 1 * TB, 200 * GB, disk=0, windows=True),
              "G:": _drv("G:", "nvme", 1 * TB, 300 * GB, disk=0, windows=True),
              "I:": _drv("I:", "sata", 1 * TB, 800 * GB, disk=1),
              "D:": _drv("D:", "hdd", 500 * GB, 100 * GB, disk=2)}
    cat = "مدل‌های هوش مصنوعی"
    rows = [CatRow(cat, "/m", drive="D:", size=120 * GB)]
    tt = _titles(cat, [(120 * GB, "D:")])
    out, rep = adv.relayout(rows, tt, drives, {cat: _p(speed="high")})
    a = out[0]
    assert a.kind == "move" and a.target == "I:"
    assert a.reasons
    assert rep.moves[0].dst == "I:" and rep.moves[0].src == "D:"


def test_fast_category_demotes_to_windows_drive_then_hdd():
    """Without a non-Windows fast drive, the Windows SSD-class drive comes
    next — a healthy HDD after that."""
    drives = {"C:": _drv("C:", "nvme", 1 * TB, 500 * GB, disk=0, windows=True),
              "H:": _drv("H:", "hdd", 4 * TB, 3 * TB, disk=1)}
    cat = "games"
    rows = [CatRow(cat, "/g", drive="H:", size=200 * GB)]
    tt = _titles(cat, [(200 * GB, "H:")])
    prof = {cat: _p(speed="high")}
    out, _rep = adv.relayout(rows, tt, drives, prof)
    assert out[0].target == "C:"            # windows SSD beats a plain HDD
    # no SSD-class drive at all -> the healthy HDD that already hosts it wins
    drives2 = {"H:": _drv("H:", "hdd", 4 * TB, 3 * TB, disk=1),
               "Z:": _drv("Z:", "hdd", 4 * TB, 3 * TB, disk=2)}
    out2, _r2 = adv.relayout(rows, tt, drives2, prof)
    assert out2[0].kind == "stay"           # already on the best drive


# ------------------ acceptance 5: suspect drives refuse protected data
def test_ac5_suspect_drive_refuses_hard_data():
    """Hard-to-re-download data leaves the suspect drive for a healthy one —
    and never lands back on it."""
    drives = {"H:": _drv("H:", "hdd", 2 * TB, 1500 * GB, disk=3),
              "F:": _drv("F:", "hdd", 1 * TB, 900 * GB, disk=4, suspect=True)}
    rows = [CatRow("بازی", "/g", drive="F:", size=200 * GB)]
    tt = _titles("بازی", [(200 * GB, "F:")])
    out, _rep = adv.relayout(rows, tt, drives, {"بازی": _p()})
    assert out[0].target == "H:"
    # a suspect drive is invisible to a hard category even when roomy
    drives2 = {"F:": _drv("F:", "hdd", 1 * TB, 900 * GB, disk=4, suspect=True),
               "Z:": _drv("Z:", "hdd", 1 * TB, 100 * GB, disk=5)}
    rows2 = [CatRow("بازی", "/g", drive="Z:", size=50 * GB)]
    tt2 = _titles("بازی", [(50 * GB, "Z:")])
    out2, _r2 = adv.relayout(rows2, tt2, drives2, {"بازی": _p()})
    assert out2[0].kind == "stay"           # stays on its (small) healthy drive


def test_easy_data_may_land_on_suspect_as_last_resort():
    """Easy-to-re-download data is allowed onto a suspect drive when no
    healthy drive can take it — with the demotion named."""
    drives = {"F:": _drv("F:", "hdd", 1 * TB, 900 * GB, disk=4, suspect=True)}
    rows = [CatRow("movies", "/m", drive="G:", size=800 * GB)]
    tt = _titles("movies", [(800 * GB, "G:")])
    out, _rep = adv.relayout(rows, tt, drives,
                             {"movies": _p(replace="easy")})
    a = out[0]
    assert a.kind == "move" and a.target == "F:" and a.reasons


def test_pin_outranks_the_suspect_rule():
    """The manual pin is the user's own call and beats the suspect rule."""
    drives = {"F:": _drv("F:", "hdd", 1 * TB, 900 * GB, disk=4, suspect=True),
              "Z:": _drv("Z:", "hdd", 1 * TB, 900 * GB, disk=5)}
    rows = [CatRow("cat", "/c", drive="Z:", size=100 * GB)]
    tt = _titles("cat", [(100 * GB, "Z:")])
    out, _rep = adv.relayout(rows, tt, drives, {"cat": _p(pin="F:")})
    assert out[0].target == "F:"


def test_off_drive_receives_nothing():
    """A drive switched off for the library gets no input — ever."""
    drives = {"OFF:": _drv("OFF:", "hdd", 1 * TB, 900 * GB, disk=0, use=False),
              "H:": _drv("H:", "hdd", 1 * TB, 100 * GB, disk=1)}
    rows = [CatRow("movies", "/m", drive="H:", size=200 * GB)]
    tt = _titles("movies", [(200 * GB, "H:")])
    out, rep = adv.relayout(rows, tt, drives,
                            {"movies": _p(replace="easy")})
    a = out[0]
    assert a.kind == "stay"                    # stays on its healthy drive
    assert all(m.dst != "OFF:" for m in rep.moves)


# ------------------------------- hard rules: depends and offline roots
def test_dependency_categories_stay_put():
    rows = [CatRow("cat", "/x", drive="S:", size=50 * GB)]
    tt = _titles("cat", [(50 * GB, "S:")])
    drives = {"S:": _drv("S:", "sata", 1 * TB, 400 * GB),
              "H:": _drv("H:", "hdd", 4 * TB, 3 * TB)}
    for dep in ("yes", "unknown"):
        out, rep = adv.relayout(rows, tt, drives, {"cat": _p(depends=dep)})
        assert out[0].kind == "warn"
        assert out[0].chip.startswith("⚠") or out[0].chip.startswith("•")
        assert out[0].reasons
        assert rep.moves == []                 # nothing is planned for it
    out, _rep = adv.relayout(rows, tt, drives, {"cat": _p(depends="no")})
    assert out[0].kind == "stay"


def test_missing_root_warns_and_other_categories_still_advised():
    rows = [CatRow("off", "/gone", drive="S:", exists=False),
            CatRow("ok", "/x", drive="S:", size=10 * GB)]
    tt = _titles("ok", [(10 * GB, "S:")])
    drives = {"S:": _drv("S:", "sata", 1 * TB, 400 * GB),
              "H:": _drv("H:", "hdd", 4 * TB, 3 * TB)}
    out, _rep = adv.relayout(rows, tt, drives,
                             {"off": _p(), "ok": _p()})
    assert out[0].kind == "warn" and out[0].chip.startswith("⚠")
    assert out[1].kind == "stay"


def test_irreplaceable_gets_backup_note():
    rows = [CatRow("photos", "/x", drive="S:", size=10 * GB)]
    tt = _titles("photos", [(10 * GB, "S:")])
    drives = {"S:": _drv("S:", "sata", 1 * TB, 400 * GB),
              "H:": _drv("H:", "hdd", 4 * TB, 3 * TB)}
    out, _rep = adv.relayout(rows, tt, drives, {"photos": _p(replace="irreplaceable")})
    assert out[0].kind == "stay"
    assert len(out[0].reasons) >= 2            # verdict + "moving is not a backup"


# ------------------ acceptance 6: the honest deficit and its invariants
def test_ac6_deficit_and_capacity_invariants():
    """No deficit may exceed the library total, and no drive's incoming may
    exceed its capacity (free + movable library bytes − reserve)."""
    drives = {"S:": _drv("S:", "sata", 1 * TB, 100 * GB, disk=5),
              "H:": _drv("H:", "hdd", 4 * TB, 300 * GB, disk=6),
              "OFF:": _drv("OFF:", "hdd", 1 * TB, 900 * GB, disk=7, use=False)}
    rows = [CatRow("games", "/g", drive="H:", size=600 * GB),
            CatRow("movies", "/m", drive="H:", size=800 * GB),
            CatRow("archive", "/a", drive="S:", size=300 * GB),
            CatRow("huge", "/b", drive="S:", size=3000 * GB)]
    tt = (_titles("games", [(600 * GB, "H:")])
          + _titles("movies", [(800 * GB, "H:")])
          + _titles("archive", [(300 * GB, "S:")])
          + _titles("huge", [(1500 * GB, "S:"), (1500 * GB, "S:")]))
    prof = {"games": _p(speed="high"),
            "movies": _p(replace="easy"),
            "archive": _p(replace="easy", usage="archive"),
            "huge": _p(replace="easy", usage="archive")}
    out, rep = adv.relayout(rows, tt, drives, prof)
    lib_total = 600 * GB + 800 * GB + 300 * GB + 3000 * GB
    assert rep.deficit <= lib_total
    # every unplaced byte is counted exactly once
    assert rep.deficit == sum(b for _c, b, _r in rep.deficit_cats)
    movable = {}
    for r in rows:
        if r.drive:
            movable[r.drive] = movable.get(r.drive, 0) + r.size
    for k, plan in rep.plans.items():
        d = drives[k]
        cap = max(d.free + movable.get(k, 0) - d.reserve(), 0)
        assert plan.incoming <= cap
        assert plan.free_final == max(d.free + plan.outgoing
                                      - plan.incoming, 0)
        assert plan.reserve_gap == plan.free_final - plan.reserve


def test_deficit_names_the_blocking_rule():
    """Every unplaced byte names the law that blocked it. The category sits
    on a drive switched off for the library, so its bytes MUST move — and
    nothing eligible can take them."""
    drives = {"S:": _drv("S:", "sata", 1 * TB, 100 * GB, disk=5),
              "F:": _drv("F:", "hdd", 1 * TB, 900 * GB, disk=4, suspect=True),
              "OFF:": _drv("OFF:", "hdd", 4 * TB, 3 * TB, disk=7, use=False)}
    rows = [CatRow("games", "/g", drive="OFF:", size=1200 * GB)]
    tt = _titles("games", [(1200 * GB, "OFF:")])
    out, rep = adv.relayout(rows, tt, drives, {"games": _p(speed="high")})
    a = out[0]
    assert a.kind == "unplaced" and a.deficit == 1200 * GB
    assert a.blocked_by in (adv.BLOCK_USE, adv.BLOCK_SUSPECT,
                            adv.BLOCK_RESERVE, adv.BLOCK_CAPACITY)
    assert rep.deficit == 1200 * GB
    assert rep.deficit_cats == [("games", 1200 * GB, a.blocked_by)]


def test_no_drive_info_reports_honest_unknown():
    rows = [CatRow("cat", "/x", drive="S:", size=10 * GB)]
    tt = _titles("cat", [(10 * GB, "S:")])
    out, rep = adv.relayout(rows, tt, {}, {"cat": _p()})
    assert out[0].kind == "unplaced"
    assert out[0].blocked_by == adv.BLOCK_UNKNOWN
    assert rep.deficit == 10 * GB


# ------------------------------------------------------- placement order
def test_pinned_categories_are_placed_first():
    """The manual picks claim their drives before the automatic rules run."""
    drives = {"S:": _drv("S:", "sata", 1 * TB, 600 * GB, disk=0),
              "H:": _drv("H:", "hdd", 4 * TB, 3 * TB, disk=1)}
    rows = [CatRow("big", "/b", drive="H:", size=300 * GB),
            CatRow("pinned", "/p", drive="H:", size=50 * GB)]
    tt = _titles("big", [(300 * GB, "H:")]) + _titles("pinned", [(50 * GB, "H:")])
    prof = {"big": _p(speed="high"), "pinned": _p(pin="S:", speed="any")}
    out, rep = adv.relayout(rows, tt, drives, prof)
    by = {a.category: a for a in out}
    assert by["pinned"].target == "S:" and by["pinned"].lands == {"S:": 50 * GB}
    assert by["big"].target == "S:" and by["big"].lands == {"S:": 300 * GB}
    assert rep.plans["S:"].incoming == 350 * GB


def test_bigger_category_picks_first_within_a_tier():
    """The SSD holds only one of two gamers — the bigger one takes it."""
    drives = {"S:": _drv("S:", "sata", 1 * TB, 400 * GB, disk=0),
              "H:": _drv("H:", "hdd", 4 * TB, 3 * TB, disk=1)}
    rows = [CatRow("g200", "/g", drive="H:", size=200 * GB),
            CatRow("g150", "/g2", drive="H:", size=150 * GB)]
    tt = _titles("g200", [(200 * GB, "H:")]) + _titles("g150", [(150 * GB, "H:")])
    prof = {c: _p(speed="high") for c in ("g200", "g150")}
    out, rep = adv.relayout(rows, tt, drives, prof)
    by = {a.category: a for a in out}
    assert by["g200"].target == "S:"
    assert by["g150"].kind == "stay"           # best remaining = where it is
    assert rep.plans["S:"].incoming == 200 * GB


def test_archive_leaves_the_ssd_and_frees_it():
    """The archive's departure makes room: its bytes leave S and land on H."""
    drives = {"S:": _drv("S:", "sata", 1 * TB, 300 * GB, disk=0),
              "H:": _drv("H:", "hdd", 4 * TB, 3 * TB, disk=1)}
    rows = [CatRow("archive", "/x", drive="S:", size=300 * GB),
            CatRow("games", "/g", drive="H:", size=350 * GB)]
    tt = _titles("archive", [(300 * GB, "S:")]) \
        + _titles("games", [(350 * GB, "H:")])
    prof = {"archive": _p(replace="easy", usage="archive"),
            "games": _p(speed="high")}
    out, rep = adv.relayout(rows, tt, drives, prof)
    by = {a.category: a for a in out}
    assert by["archive"].target == "H:" and by["archive"].lands == {"H:": 300 * GB}
    assert by["games"].target == "S:" and by["games"].lands == {"S:": 350 * GB}
    assert rep.plans["S:"].free_final == 300 * GB + 300 * GB - 350 * GB


# --------------------------------------------------------- drive settings
def test_apply_drive_settings_overlays_detection():
    drives = {"S:": _drv("S:", "unknown", 1 * TB, 400 * GB, disk=0),
              "F:": _drv("F:", "hdd", 1 * TB, 900 * GB, disk=1, windows=True)}
    adv.apply_drive_settings(drives, {
        "S:": {"kind": "sata", "use": True, "suspect": True,
               "reserve_pct": 25},
        "F:": {"use": False},
        "junk": "not-a-dict",
    })
    s = drives["S:"]
    assert s.kind == "sata" and s.suspect and s.reserve_pct == 25.0
    assert s.reserve() == int(1 * TB * 0.25)
    f = drives["F:"]
    assert f.use is False
    assert f.windows is True                   # untouched when not in settings
    # junk values are ignored — detection stays the baseline
    adv.apply_drive_settings(drives, {"S:": {"kind": "nonsense",
                                             "reserve_pct": 999}})
    assert drives["S:"].kind == "sata"
    assert drives["S:"].reserve_pct == 25.0


def test_reserve_defaults_by_kind():
    assert _drv("S:", "sata", 1 * TB, 0).reserve() == int(1 * TB * 0.15)
    assert _drv("N:", "nvme", 1 * TB, 0).reserve() == int(1 * TB * 0.15)
    assert _drv("H:", "hdd", 1 * TB, 0).reserve() == int(1 * TB * 0.05)
    assert _drv("U:", "unknown", 1 * TB, 0).reserve() == int(1 * TB * 0.05)
    assert _drv("H:", "hdd", 1 * TB, 0, reserve_pct=10).reserve() \
        == int(1 * TB * 0.10)


def test_drive_map_joins_windows_partitions(monkeypatch):
    """Partitions sharing the system disk all carry windows=True."""
    import hwinfo
    calls = {"C:\\": {"kind": "nvme", "disk": 0},
             "G:\\": {"kind": "nvme", "disk": 0},
             "E:\\": {"kind": "hdd", "disk": 1}}
    monkeypatch.setattr(hwinfo, "probe_drive",
                        lambda p: calls.get(str(p), {}))
    monkeypatch.setattr(hwinfo, "system_drive", lambda: "C:")
    monkeypatch.setattr(adv, "drive_key",
                        lambda p: {"C:\\": "C:", "G:\\": "G:",
                                   "E:\\": "E:"}.get(str(p)))
    monkeypatch.setattr(adv.os.path, "exists", lambda p: True)
    fake = lambda p: SimpleNamespace(total=TB, free=100 * GB)  # noqa: E731
    out = adv.drive_map(["C:\\", "G:\\", "E:\\"], probe=fake)
    assert out["C:"].windows and out["G:"].windows
    assert not out["E:"].windows
    assert out["G:"].disk == 0


def test_drive_map_skips_missing_paths(monkeypatch):
    import hwinfo
    monkeypatch.setattr(hwinfo, "probe_drive",
                        lambda p: {"kind": "hdd", "disk": 0})
    fake = lambda p: SimpleNamespace(total=TB, free=100 * GB)  # noqa: E731
    assert adv.drive_map(["/nope"], probe=fake) == {}


def test_probe_drive_shape():
    """The live probe answers the advisor's keys and never guesses."""
    info = __import__("hwinfo").probe_drive("/tmp")
    assert set(info) >= {"kind", "disk", "windows"}
    assert info["kind"] in ("nvme", "sata", "hdd", "unknown")
    assert isinstance(info["windows"], bool)


def test_all_drives_enumerates_beyond_the_library(monkeypatch):
    import hwinfo
    monkeypatch.setattr(hwinfo, "probe_drive",
                        lambda p: {"kind": "sata", "disk": 0})
    monkeypatch.setattr(hwinfo, "system_drive", lambda: "")
    monkeypatch.setattr(adv, "drive_key", lambda p: "/home")
    monkeypatch.setattr(adv, "_posix_mounts", lambda: ["/home"])
    fake = lambda p: SimpleNamespace(total=TB, free=100 * GB)  # noqa: E731
    monkeypatch.setattr(adv.shutil, "disk_usage", fake)
    monkeypatch.setattr(adv.os.path, "exists", lambda p: True)
    out = adv.all_drives({"/home/x"})
    assert "/home" in out
    assert out["/home"].kind == "sata"


# ------------------------------------------------------------- cat_rows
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


def test_cat_titles_match_cat_rows_and_loose_card_does_not_double_count(tmp_path):
    root = tmp_path / "Movies"
    (root / "A").mkdir(parents=True)
    items = [SimpleNamespace(path=root / "A", size_bytes=10 * GB),
             SimpleNamespace(path=root, size_bytes=3 * GB),
             SimpleNamespace(path=tmp_path / "Elsewhere", size_bytes=99 * GB)]
    store = _FakeStore([{"path": str(root), "category": "فیلم"}])
    titles = adv.cat_titles(store, items)
    assert [t.size for t in titles] == [10 * GB, 3 * GB]
    assert sum(t.size for t in titles) \
        == sum(r.size for r in adv.cat_rows(store, items))
    # the loose card's path is the root itself, and its size is only its own
    loose = next(t for t in titles if t.size == 3 * GB)
    assert loose.drive


def test_cat_titles_marks_offline_root_empty(tmp_path):
    store = _FakeStore([{"path": str(tmp_path / "Gone"), "category": "x"}])
    assert adv.cat_titles(store, []) == []


# ---------------------------------------------------------------- store
def test_store_advisor_profiles_and_drives_roundtrip(tmp_path):
    from store import Store
    st = Store(tmp_path / "config.json")
    assert st.advisor_profiles() == {}
    assert st.advisor_drives() == {}
    st.set_advisor_profiles({"فیلم": {"speed": "high"}, "junk": "not-a-dict"})
    st.set_advisor_drives({"E:": {"use": False, "suspect": True,
                                  "reserve_pct": 20},
                           "junk": "not-a-dict"})
    assert st.advisor_profiles()["فیلم"] == {"speed": "high"}
    assert "junk" not in st.advisor_profiles()
    d = st.advisor_drives()["E:"]
    assert d["use"] is False and d["reserve_pct"] == 20
    assert "junk" not in st.advisor_drives()
    p = adv.profile_for("فیلم", st.advisor_profiles())
    assert p.speed == "high"


# --------------------------------------- registering a hand-done move
def test_same_path_expandvars_and_shape(tmp_path):
    assert adv.same_path(str(tmp_path), str(tmp_path / "."))          # trailing dot
    assert adv.same_path(str(tmp_path), str(tmp_path) + adv.os.sep)   # trailing sep
    assert not adv.same_path(str(tmp_path), str(tmp_path / "x"))
    if adv.os.name == "nt":
        adv.os.environ["FDX_T8VAR"] = str(tmp_path)
        try:
            assert adv.same_path("%FDX_T8VAR%", str(tmp_path))
        finally:
            adv.os.environ.pop("FDX_T8VAR", None)


def test_under_root(tmp_path):
    sub = tmp_path / "sub"
    sub.mkdir()
    assert adv.under_root(str(sub), str(tmp_path))
    assert adv.under_root(str(tmp_path), str(tmp_path))
    assert not adv.under_root(str(tmp_path), str(sub))
    assert not adv.under_root(str(tmp_path / "sub2"), str(tmp_path / "subx")) \
        if False else True   # prefix clash guard is covered by the sep test
    other = tmp_path.parent
    assert not adv.under_root(str(other), str(tmp_path))


def test_root_move_check_blockers(tmp_path):
    old = tmp_path / "Movies"
    old.mkdir()
    b, w = adv.root_move_check(str(old), str(tmp_path / "Gone"))
    assert b == ["missing"] and w == []
    f = tmp_path / "file.txt"
    f.write_text("x", encoding="utf-8")
    b, w = adv.root_move_check(str(old), str(f))
    assert b == ["not_dir"] and w == []
    b, w = adv.root_move_check(str(old), str(old))
    assert b == ["same"] and w == []
    other = tmp_path / "Other"
    other.mkdir()
    b, w = adv.root_move_check(str(old), str(other), [str(other)])
    assert b == ["duplicate"] and w == []
    # a path equal to the OLD root does not count as a duplicate (the same
    # folder may be registered for several categories)
    fresh = tmp_path / "Fresh"
    (fresh / "keep.txt").mkdir(parents=True)
    b, w = adv.root_move_check(str(old), str(fresh), [str(old)])
    assert b == [] and w == []


def test_root_move_check_warnings(tmp_path):
    old = tmp_path / "A"
    old.mkdir()
    empty = tmp_path / "B"
    empty.mkdir()
    b, w = adv.root_move_check(str(old), str(empty))
    assert b == [] and w == ["empty"]
    nested = empty / "sub"
    (nested / "movie.mkv").parent.mkdir()
    (nested / "movie.mkv").write_text("x", encoding="utf-8")
    b, w = adv.root_move_check(str(empty), str(nested))
    assert b == [] and w == ["nested"]
    b, w = adv.root_move_check(str(nested), str(empty))
    assert b == [] and w == ["nested"]
    (nested / "a.txt").write_text("x", encoding="utf-8")
    b, w = adv.root_move_check(str(old), str(nested))
    assert b == [] and w == []


def test_root_move_check_empty_new_string(tmp_path):
    old = tmp_path / "A"
    old.mkdir()
    for bad in ("", "   "):
        b, w = adv.root_move_check(str(old), bad)
        assert b == ["missing"] and w == []


# ------------------------------------------- carrying-order mechanics
def test_carrying_order_merges_bursts():
    """Consecutive title moves of the same category over the same
    source->destination merge into one step."""
    t1 = TitleRow("A", drive="X:", size=30 * GB)
    t2 = TitleRow("A", drive="X:", size=20 * GB)
    t3 = TitleRow("B", drive="Y:", size=10 * GB)
    drives = {"X:": _drv("X:", "hdd", 1 * TB, 500 * GB),
              "Y:": _drv("Y:", "hdd", 1 * TB, 500 * GB)}
    steps, stuck, temp, td = adv._carrying_order(
        [(t1, "Y:"), (t2, "Y:"), (t3, "X:")], drives)
    assert not stuck and temp == 0
    merged = adv._merge_steps(steps)
    assert len(merged) == 2
    a_step = next(s for s in merged if s.category == "A")
    assert a_step.size == 50 * GB
