# -*- coding: utf-8 -*-

# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Mohammad Jafari

"""Relocation advisor — the whole-library final layout (read-only).

The advisor answers ONE question about the whole library: "if we could lay
every category out from scratch, where would each one belong, and how much
space is needed to get there?"  It never asks "does this category fit in the
CURRENT free space?" — all library titles are treated as picked up and
re-placed. That is what makes swaps possible (two categories exchanging
drives), what charges only the NET bytes (99 GiB of a category already on E
mean just 1 GiB has to arrive there), and what lets the report state an
honest global deficit instead of a dead-end "not enough space".

CONSOLIDATION FIRST: a category scattered over several drives is gathered
onto exactly ONE drive — chosen by the category's size, its importance
(the user's answers: irreplaceable / speed / usage) and each drive's kind
(NVMe / SATA SSD / HDD). The verdict is always an explicit assignment
("this category belongs on drive X"), never a blessing of the current
scatter. Only a category too big for ANY single drive may span more than
one drive — it then spreads over the FEWEST drives possible, still whole
per title, and the report says so honestly.

Read-only contract: nothing is moved, copied or deleted. The user performs
the moves by hand and then registers the new locations (the dialog's result
page); only the recorded root paths and the titles' meta move in the app.

Inputs (everything the app already has — no extra probing of file contents):
  · the scanned library (MediaItem list) for sizes and title counts
  · the roots table (category -> folder on some drive)
  · hwinfo.probe_drive for the kind (NVMe / SATA SSD / HDD), the physical
    disk number and the Windows drive — detected live, never from the
    persisted per-letter kind cache; unknown stays unknown
  · shutil.disk_usage for free/total space per drive
  · per-drive user settings (store.advisor_drives): use / suspect / reserve

Per category the user answers five questions (config-stored, English keys):
  replace (Q1):  irreplaceable | hard | easy
  speed   (Q2):  high | normal | any
  usage   (Q3):  frequent | sometimes | archive
  depends (Q4):  no | yes | unknown
  pin     (Q5):  "" = automatic, else a drive key the user insists on

Hard rules, in order of strength:
  1. a drive switched off for the library receives nothing
  2. path-dependent categories (depends yes/unknown) and categories with an
     offline root stay exactly where they are (with the reason shown)
  3. a manual pin wins over every automatic preference
  4. irreplaceable / hard-to-re-download data never lands on a suspect drive

Capacity model: capacity(D) = free(D) + movable library bytes on D − reserve.
Categories kept fixed are NOT movable, so they free nothing. Arrivals consume
capacity net of what is already on the target. When a category does not fit
whole on ANY eligible drive — even after everything else is re-laid — it
spans the FEWEST drives at TITLE level (a title is never cut in two); only
titles that fit nowhere count into the deficit — each byte exactly once,
with the blocking rule named.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace as _dc_replace
from i18n import T

import os
import re
import shutil
import sys

# ---------------------------------------------------------------- tunables
SSD_RESERVE_PCT = 15.0     # keep ~15% of an SSD's capacity free
HDD_RESERVE_PCT = 5.0      # keep ~5% of an HDD's capacity free

DRIVE_KINDS = ("nvme", "sata", "hdd", "unknown")

# blocked-rule codes for the honest deficit (tests stay translation-free)
BLOCK_USE = "use"          # a drive is switched off for the library
BLOCK_SUSPECT = "suspect"  # suspect drive refused hard/irreplaceable data
BLOCK_RESERVE = "reserve"  # fits only if the drive reserve were ignored
BLOCK_CAPACITY = "capacity"  # simply not enough space anywhere
BLOCK_UNKNOWN = "unknown"  # drive sizes could not be read

# ----------------------------------------------------- option values (config)
REPLACE_OPTIONS = ("irreplaceable", "hard", "easy")
SPEED_OPTIONS = ("high", "normal", "any")
USAGE_OPTIONS = ("frequent", "sometimes", "archive")
DEP_OPTIONS = ("no", "yes", "unknown")

_OPT_MAP = {
    "replace": REPLACE_OPTIONS,
    "speed": SPEED_OPTIONS,
    "usage": USAGE_OPTIONS,
    "depends": DEP_OPTIONS,
}


# ---------------------------------------------------------------- data types
@dataclass
class Profile:
    """The user's answers for one category (config-stored, English keys).

    pin: "" = let the automatic rules choose, else a drive key the user
    insists on — the manual choice outranks every preference rule."""
    replace: str = "hard"        # irreplaceable | hard | easy
    speed: str = "normal"        # high | normal | any
    usage: str = "sometimes"     # frequent | sometimes | archive
    depends: str = "no"          # no | yes | unknown
    pin: str = ""                # "" | drive key

    def as_dict(self) -> dict:
        return {"replace": self.replace, "speed": self.speed,
                "usage": self.usage, "depends": self.depends,
                "pin": self.pin}

    @staticmethod
    def from_dict(d) -> "Profile":
        """Safe parse of a config dict — unknown values fall back to defaults."""
        p = Profile()
        if not isinstance(d, dict):
            return p
        for key, allowed in _OPT_MAP.items():
            v = str(d.get(key) or "").strip()
            if v in allowed:
                setattr(p, key, v)
        pin = d.get("pin")
        p.pin = pin.strip() if isinstance(pin, str) else ""
        return p


@dataclass
class DriveInfo:
    """One drive/partition the advisor can lay the library out on.

    kind: nvme | sata | hdd | unknown (hwinfo.probe_drive, user-correctable)
    disk: physical disk number — two partitions of one disk share it
    windows: sits on the physical disk Windows boots from (the LAST choice
      for every tier — G on the C-disk counts as the Windows disk too)
    use: the user lets the library use this drive
    suspect: the user is not sure about this drive's health
    reserve_pct: percent of capacity kept free; None = the kind's default"""
    key: str              # canonical key ("C:" on Windows, mount point elsewhere)
    total: int = 0
    free: int = 0
    kind: str = "unknown"
    disk: "int | None" = None
    windows: bool = False
    use: bool = True
    suspect: bool = False
    reserve_pct: "float | None" = None

    def reserve(self) -> int:
        pct = self.reserve_pct
        if pct is None:
            pct = SSD_RESERVE_PCT if self.kind in ("nvme", "sata") \
                else HDD_RESERVE_PCT
        try:
            pct = float(pct)
        except (TypeError, ValueError):
            pct = HDD_RESERVE_PCT
        pct = min(max(pct, 0.0), 100.0)
        return int(self.total * pct / 100.0)

    def is_fast(self) -> bool:
        return self.kind in ("nvme", "sata")


@dataclass
class CatRow:
    """Current placement of one root (one category may own several roots)."""
    category: str
    root: str
    drive: str = ""
    items: int = 0
    size: int = 0
    exists: bool = True


@dataclass
class TitleRow:
    """One library title — the atomic unit when a category must split.
    The "root direct files" card (loose_group) is one unit: its path is the
    root itself and its size covers only its own files, so it never
    double-counts against the subfolder titles."""
    category: str
    root: str = ""
    drive: str = ""
    size: int = 0


@dataclass
class Advice:
    """The final-layout verdict for one category, with display texts."""
    category: str
    kind: str             # stay | move | split | unplaced | warn
    chip: str = ""
    target: str = ""      # the one destination (unified placement only)
    reasons: list = field(default_factory=list)   # first line = card summary
    lands: dict = field(default_factory=dict)     # drive -> net bytes arriving
    deficit: int = 0      # bytes of titles that fit nowhere (counted once)
    blocked_by: str = ""  # BLOCK_* code naming the rule that blocked
    hosts: int = 0        # drives hosting the category under the verdict


@dataclass
class DrivePlan:
    """Space accounting of one drive under the final layout — what the
    result page draws. free_final may dip below reserve exactly by the
    bytes of deficit titles that had to stay."""
    key: str
    free_now: int = 0
    outgoing: int = 0        # library bytes that leave this drive
    incoming: int = 0        # net library bytes that arrive
    free_after_out: int = 0
    free_final: int = 0
    reserve: int = 0
    reserve_gap: int = 0     # free_final − reserve (negative = below reserve)
    cats: list = field(default_factory=list)  # (category, note, incoming)


@dataclass
class MoveStep:
    """One "from -> to" line: a piece of a category carried to its place.
    A category split across drives produces several steps; the carrying
    order may split one step further (only what fits right now)."""
    category: str
    src: str = ""
    dst: str = ""
    size: int = 0
    partial: bool = False    # the step carries only part of the category


@dataclass
class LayoutReport:
    """Everything the result page needs, derived once. feasible and
    needs_temp are two SEPARATE messages: the layout can be perfectly
    achievable while carrying it out still wants temporary space."""
    plans: dict = field(default_factory=dict)   # drive key -> DrivePlan
    moves: list = field(default_factory=list)   # MoveStep, rows order
    order: list = field(default_factory=list)   # suggested manual order
    feasible: bool = True                       # deficit == 0
    stuck: bool = False                         # order hit a deadlock
    temp_needed: int = 0
    temp_drive: str = ""
    deficit: int = 0
    deficit_cats: list = field(default_factory=list)  # (cat, bytes, rule)


# ------------------------------------------------------- name-based presets
# First matching bucket wins; family/personal data is checked before the
# content buckets because "irreplaceable" is the safer assumption.
_PRESETS = (
    (("خانواد", "عکس", "شخصی", "سند", "اسناد", "گالری", "حساب",
      "family", "photo", "personal", "document", "gallery", "private"),
     Profile(replace="irreplaceable", speed="any", usage="sometimes",
             depends="no")),
    (("مدل", "هوش", "شبکه عصبی", "دیپ", "ai", "llm", "model", "ollama",
      "comfy", "diffusion", "checkpoint"),
     Profile(replace="hard", speed="high", usage="sometimes",
             depends="unknown")),
    (("بازی", "گیم", "game", "steam", "retro", "emul", "rom"),
     Profile(replace="hard", speed="normal", usage="frequent",
             depends="unknown")),
    (("فیلم", "سریال", "انیمه", "موزیک", "موسیقی", "آهنگ", "پادکست",
      "مستند", "کلیپ", "movie", "film", "series", "season", "anime",
      "music", "song", "podcast", "documentary", "clip"),
     Profile(replace="easy", speed="any", usage="sometimes", depends="no")),
)


def guess_profile(cat) -> Profile:
    """Starting answers for a category from its name (user data — display
    only; the config value stays whatever the user actually picks)."""
    low = str(cat or "").strip().lower()
    for keys, prof in _PRESETS:
        for k in keys:
            if k.isascii():
                # word-start match so "ai" does not hit "detail"
                if re.search(r"\b" + re.escape(k), low):
                    return _dc_replace(prof)
            elif k in low:
                return _dc_replace(prof)
    return Profile()


def profile_for(cat, profiles) -> Profile:
    """Saved answers if the user already picked some, otherwise the guess."""
    raw = (profiles or {}).get(str(cat or ""))
    if isinstance(raw, dict):
        return Profile.from_dict(raw)
    return guess_profile(cat)


# ---------------------------------------------------------------- drive map
_MOUNT_CACHE: list | None = None
_MOUNT_AT: float = 0.0

_MOUNT_SKIP_FS = {
    "proc", "sysfs", "devpts", "devtmpfs", "securityfs", "cgroup", "cgroup2",
    "pstore", "bpf", "debugfs", "tracefs", "configfs", "mqueue", "hugetlbfs",
    "fusectl", "ramfs", "autofs", "binfmt_misc", "efivarfs", "overlay",
}


def _posix_mounts() -> list:
    """Real filesystem mount points, longest first (cached for a minute —
    enough to survive a USB plug-in mid-session without re-reading often)."""
    global _MOUNT_CACHE, _MOUNT_AT
    import time
    now = time.monotonic()
    if _MOUNT_CACHE is not None and now - _MOUNT_AT < 60:
        return _MOUNT_CACHE
    out = set()
    try:
        with open("/proc/self/mounts", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) < 3:
                    continue
                m = parts[1].replace("\\040", " ").replace("\\011", "\t")
                if parts[2] in _MOUNT_SKIP_FS or not m.startswith("/"):
                    continue
                if m == "/snap" or m.startswith("/snap/"):
                    continue
                out.add(m)
    except OSError:
        pass
    out.add("/")
    _MOUNT_CACHE = sorted(out, key=len, reverse=True)
    _MOUNT_AT = now
    return _MOUNT_CACHE


def drive_key(path) -> "str | None":
    """Canonical drive/partition key for a path: "C:" on Windows, the deepest
    real mount point on Linux, "/" on macOS. None = cannot resolve."""
    try:
        p = os.path.abspath(str(path))
        if os.name == "nt":
            d = os.path.splitdrive(p)[0]
            if len(d) >= 2 and d[1] == ":":
                return d.upper()
            return None
        if sys.platform == "darwin":
            return "/"
        best = "/"
        for m in _posix_mounts():
            if p == m or p.startswith(m.rstrip("/") + "/"):
                best = m
                break
        return best
    except Exception:
        return None


def drive_label(key) -> str:
    """Display text for a drive key ("Drive D:" on Windows, mount path on Linux)."""
    k = str(key or "")
    if not k:
        return ""
    if os.name == "nt" or (len(k) == 2 and k.endswith(":")):
        return T("درایو {0}").format(k)
    return k


def all_drives(root_paths) -> dict:
    """Every volume the machine shows — the library drives plus the rest, so
    the drive page can also switch a drive on that hosts no library yet."""
    paths = {str(p) for p in (root_paths or [])}
    if os.name == "nt":
        import string
        for ch in string.ascii_uppercase:
            p = ch + ":\\"
            if os.path.exists(p):
                paths.add(p)
    else:
        try:
            paths.update(_posix_mounts())
        except Exception:
            pass
    return drive_map(paths)


def drive_map(paths, probe=None) -> dict:
    """DriveInfo per unique drive under `paths` — missing/unreadable drives
    are simply absent. The kind (NVMe / SATA SSD / HDD), the physical disk
    number and the Windows flag come from hwinfo.probe_drive, live — never
    from the persisted per-letter kind cache. Partitions that share the
    system disk all carry windows=True (the system disk is the last choice)."""
    probe = probe or shutil.disk_usage
    out: dict = {}
    seen: set = set()
    for raw in paths or []:
        p = str(raw or "").strip()
        if not p or not os.path.exists(p):
            continue
        key = drive_key(p)
        if not key or key in seen:
            continue
        seen.add(key)
        try:
            du = probe((key + "\\") if os.name == "nt" else key)
            total, free = int(du.total), int(du.free)
        except OSError:
            continue
        info = {}
        try:
            import hwinfo
            info = hwinfo.probe_drive(p) or {}
        except Exception:
            info = {}
        kind = str(info.get("kind") or "unknown")
        if kind not in DRIVE_KINDS:
            kind = "unknown"
        out[key] = DriveInfo(key=key, total=total, free=free, kind=kind,
                             disk=info.get("disk"))
    # the Windows physical disk: %SystemDrive%'s disk number; partitions
    # sharing that disk (G on the C-disk) inherit the flag
    sysdrive = ""
    sysdisk = None
    try:
        import hwinfo
        sysdrive = hwinfo.system_drive()
    except Exception:
        sysdrive = ""
    if sysdrive:
        for d in out.values():
            if d.key.upper() == sysdrive:
                sysdisk = d.disk
                break
    for d in out.values():
        d.windows = bool(sysdrive and d.key.upper() == sysdrive) \
            or (sysdisk is not None and d.disk is not None
                and d.disk == sysdisk)
    return out


def apply_drive_settings(drives, settings) -> dict:
    """Overlay the user's per-drive choices (the drive page) onto the
    detected DriveInfos. Junk values are ignored — detection stays the
    baseline and unknown keeps meaning unknown."""
    for key, d in (drives or {}).items():
        s = (settings or {}).get(key)
        if not isinstance(s, dict):
            continue
        k = str(s.get("kind") or "").strip().lower()
        if k in DRIVE_KINDS:
            d.kind = k
        d.use = bool(s.get("use", True))
        d.suspect = bool(s.get("suspect", False))
        rp = s.get("reserve_pct")
        if isinstance(rp, (int, float)) and 0 <= float(rp) <= 100:
            d.reserve_pct = float(rp)
        if "windows" in s:
            d.windows = bool(s.get("windows"))
    return drives


# ------------------------------------------------------------- current map
def _norm(p) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def _root_prefix_matches(ip, rk) -> bool:
    return ip == rk or ip.startswith(rk + os.sep)


def cat_rows(store, items) -> list:
    """One CatRow per root — sizes/title counts come from the already-scanned
    library (fast, read-only); titles outside every root are never counted,
    because only those are the program's business."""
    try:
        roots = list(store.roots() or [])
    except Exception:
        roots = []
    normed = []
    for it in items or []:
        ip = str(getattr(it, "path", "") or "")
        if ip:
            normed.append((_norm(ip), it))
    rows: list = []
    seen: set = set()
    for r in roots:
        rp = os.path.expandvars(str(r.get("path") or "").strip())
        if not rp:
            continue
        cat = str(r.get("category") or "").strip() \
            or os.path.basename(rp.rstrip("\\/"))
        rk = _norm(rp)
        dedupe = (rk, cat)
        if dedupe in seen:
            continue
        seen.add(dedupe)
        exists = os.path.isdir(rp)
        size = 0
        n = 0
        if exists:
            for ip, it in normed:
                if _root_prefix_matches(ip, rk):
                    size += int(getattr(it, "size_bytes", 0) or 0)
                    n += 1
        rows.append(CatRow(category=cat, root=rp, drive=drive_key(rp) or "",
                           items=n, size=size, exists=exists))
    return rows


def cat_titles(store, items) -> list:
    """One TitleRow per title under a registered root — the atomic units for
    title-level splitting. Totals match cat_rows exactly: the loose
    "direct files" card (its path IS the root) counts only its own files and
    never overlaps with the subfolder titles."""
    try:
        roots = list(store.roots() or [])
    except Exception:
        roots = []
    normed = []
    for it in items or []:
        ip = str(getattr(it, "path", "") or "")
        if ip:
            normed.append((_norm(ip), it))
    out: list = []
    seen: set = set()
    for r in roots:
        rp = os.path.expandvars(str(r.get("path") or "").strip())
        if not rp:
            continue
        cat = str(r.get("category") or "").strip() \
            or os.path.basename(rp.rstrip("\\/"))
        rk = _norm(rp)
        dedupe = (rk, cat)
        if dedupe in seen:
            continue
        seen.add(dedupe)
        if not os.path.isdir(rp):
            continue
        for ip, it in normed:
            if _root_prefix_matches(ip, rk):
                out.append(TitleRow(category=cat, root=rp,
                                    drive=drive_key(rp) or "",
                                    size=int(getattr(it, "size_bytes", 0) or 0)))
    return out


# ----------------------------------------- registering a hand-done move
def _normx(p) -> str:
    """Like _norm but expands %VAR% first (roots may store such paths)."""
    return os.path.normcase(os.path.abspath(os.path.expandvars(str(p or ""))))


def same_path(a, b) -> bool:
    """Case/separator/variable-insensitive equality of two paths."""
    try:
        return _normx(a) == _normx(b)
    except Exception:
        return False


def under_root(path, root) -> bool:
    """True when path is root itself or lives inside it (case/separator-safe)."""
    try:
        rp = _normx(root)
        pp = _normx(path)
        return pp == rp or pp.startswith(rp.rstrip(os.sep) + os.sep)
    except Exception:
        return False


def root_move_check(old, new, other_paths=()):
    """Validate the new location the user registered after moving one root
    folder by hand — stage 1 keeps every file operation in the user's hands;
    the app only records where the folder now lives.

    Returns (blockers, warnings) as code lists — the UI turns them into
    messages, tests stay translation-free:
      blockers: missing (path absent) | not_dir (exists, not a folder)
                | same (the old path itself) | duplicate (another root)
      warnings: empty (no entries inside) | nested (inside each other)
    """
    blockers: list = []
    warnings: list = []
    n = str(new or "").strip()
    if not n or not os.path.exists(n):
        blockers.append("missing")
        return blockers, warnings
    if not os.path.isdir(n):
        blockers.append("not_dir")
        return blockers, warnings
    if same_path(old, n):
        blockers.append("same")
    for p in other_paths or ():
        ps = str(p or "").strip()
        if ps and same_path(ps, n) and not same_path(ps, old):
            blockers.append("duplicate")
            break
    if blockers:
        return blockers, warnings
    try:
        if not os.listdir(n):
            warnings.append("empty")
    except OSError:
        pass
    try:
        no, nn = _normx(old), _normx(n)
        sep = os.sep
        if nn != no and (nn.startswith(no.rstrip(sep) + sep)
                         or no.startswith(nn.rstrip(sep) + sep)):
            warnings.append("nested")
    except Exception:
        pass
    return blockers, warnings


# ------------------------------------------------------------- preferences
def _prefers_fast(prof) -> bool:
    """Speed matters: SATA SSD or NVMe — and the Windows disk comes last."""
    return prof.speed == "high"


def _prefers_hdd(prof) -> bool:
    """Easy-to-re-download and rarely-used data belongs on a spinning disk."""
    return prof.usage == "archive" or (prof.speed == "any"
                                       and prof.replace == "easy")


def _suspect_forbidden(prof) -> bool:
    """Irreplaceable / hard-to-re-download data never touches a suspect drive."""
    return prof.replace in ("irreplaceable", "hard")


def _eligible(d: DriveInfo, prof, pin: str) -> "tuple[bool, str]":
    """(eligible, rule) — rule names the hard law that excludes the drive:
    "use" (switched off) or "suspect" (refuses hard data). A manual pin
    outranks the suspect rule (both are the user's own decisions); the
    off switch outranks everything."""
    if not d.use:
        return False, BLOCK_USE
    if pin and str(prof.pin or "") == pin:
        return True, ""
    if d.suspect and _suspect_forbidden(prof):
        return False, BLOCK_SUSPECT
    return True, ""


def _drive_rank(d: DriveInfo, prof) -> tuple:
    """Preference score of one eligible drive (lower = better).
    Class first (the tier's media), then the Windows disk demotion, then
    suspect, then how much data would actually move, then roominess."""
    if _prefers_fast(prof):
        cls = 0 if (d.is_fast() and not d.windows) \
            else (1 if d.is_fast() else 2)
    elif _prefers_hdd(prof):
        cls = 0 if d.kind == "hdd" else 1
    else:
        cls = 0                      # irreplaceable / flexible: churn decides
    win = 1 if d.windows else 0
    susp = 2 if d.suspect else 0
    return (cls, win, susp)


def _rank_drives(drives, prof, size, on, remaining, pin=""):
    """Eligible drives of one category, best first. `on` maps drive -> bytes
    the category already has there; ties prefer less data movement, then the
    roomier drive. Roomless drives stay in the list: they can still host
    stays when a category splits."""
    scored = []
    for k, d in (drives or {}).items():
        ok, _rule = _eligible(d, prof, k)
        if not ok:
            continue
        churn = size - on.get(k, 0)
        room = remaining.get(k, 0) - churn
        scored.append((k, _drive_rank(d, prof) + (churn, -room)))
    scored.sort(key=lambda kv: kv[1])
    return [k for k, _s in scored]


def _blocked_rule(drives, prof, missing, movable):
    """Which law is to blame when `missing` bytes fit nowhere eligible? The
    first rule that, lifted, would have found room for them — in the order
    the hard rules are written. Returns a BLOCK_* code."""
    if not drives:
        return BLOCK_UNKNOWN
    need = missing
    for k, d in (drives or {}).items():
        if not d.use:
            raw = d.free + movable.get(k, 0) - d.reserve()
            if raw >= need:
                return BLOCK_USE
    for k, d in (drives or {}).items():
        if d.use and d.suspect and _suspect_forbidden(prof) \
                and str(prof.pin or "") != k:
            raw = d.free + movable.get(k, 0) - d.reserve()
            if raw >= need:
                return BLOCK_SUSPECT
    for k, d in (drives or {}).items():
        if d.use and not (d.suspect and _suspect_forbidden(prof)):
            raw = d.free + movable.get(k, 0)
            if raw >= need:
                return BLOCK_RESERVE
    return BLOCK_CAPACITY


# ----------------------------------------------------------------- chips
# chips translate at CALL time — module-level T(...) constants would freeze
# the first import's language (Persian users could get English chips)


def _chip_stay(key):
    """The assignment-first chip for a category whose place is drive `key`."""
    return T("✓ روی {0} بماند").format(drive_label(key))


def _chip_move(key):
    return T("→ ببر به {0}").format(drive_label(key))


def _chip_split(n):
    """Unification is physically impossible — say so with the drive count."""
    return T("⇄ یک‌جا جا نمی‌شود — روی {0} درایو").format(_fa_num(n))


def _chip_unplaced():
    return T("⚠ بخشی از آن جا نمی‌شود")


def _chip_warn():
    return T("⚠ جابه‌جا نشود")


def _chip_offline():
    return T("⚠ مسیر در دسترس نیست")


def _fa_num(n) -> str:
    from scanner import fa
    return fa(int(n))


def _size(n) -> str:
    """human_size without dragging the whole scanner module in (same output)."""
    if n >= 1 << 30:
        return T("{0:.1f} گیگابایت").format(n / (1 << 30))
    if n >= 1 << 20:
        return T("{0:.1f} مگابایت").format(n / (1 << 20))
    if n >= 1 << 10:
        return T("{0:.0f} کیلوبایت").format(n / (1 << 10))
    return T("{0} بایت").format(n)


def _blocked_text(rule) -> str:
    """The named law behind a deficit — each byte counted once gets a reason."""
    return {
        BLOCK_USE: T("مانع: درایوی برای کتابخانه غیرفعال شده است."),
        BLOCK_SUSPECT: T("مانع: داده‌ی جایگزین‌ناپذیر یا سخت‌دانلود روی درایو "
                         "مشکوک نمی‌رود."),
        BLOCK_RESERVE: T("مانع: فضای رزروِ درایوها."),
        BLOCK_CAPACITY: T("مانع: فضای خالیِ هیچ درایوی به اندازه‌ی باقی‌مانده "
                          "نیست."),
        BLOCK_UNKNOWN: T("فضای درایوها خوانده نشد — «🔄 بررسی و تحلیل دوباره» "
                         "را بزن."),
    }.get(rule) or ""


def _place_reasons(prof, d, lands, reasons):
    """Why this destination — the rules behind the verdict. Appended AFTER
    the assignment lines (the assignment is always the first thing the user
    reads; the rationale follows)."""
    moved_in = sum(int(v) for v in (lands or {}).values())
    if d is not None:
        if _prefers_fast(prof) and d.is_fast():
            if d.windows:
                reasons.append(T("درایو سریعِ غیرویندوزیِ دیگری جای کافی "
                                 "نداشت — {0} بهترین گزینه‌ی باقی‌مانده "
                                 "است.").format(drive_label(d.key)))
            else:
                reasons.append(T("سرعت برای این دسته مهم است — {0} این "
                                 "سرعت را می‌دهد.").format(drive_label(d.key)))
        elif _prefers_hdd(prof) and d.kind == "hdd":
            if d.suspect:
                reasons.append(T("دیسک مکانیکی سالمی با جای کافی نبود — "
                                 "درایو مشکوک فقط برای داده‌ی آسان‌دانلود "
                                 "مجاز است و چیزی بهتر نمانده است."))
            else:
                reasons.append(T("این دسته به سرعت نیاز ندارد — روی دیسک "
                                 "مکانیکی درست است و درایوهای سریع برای "
                                 "کارهای سریع خالی می‌مانند."))
        elif d.suspect:
            reasons.append(T("هیچ درایو سالمی جای کافی نداشت — {0} تنها "
                             "گزینه‌ی باقی‌مانده بود.")
                           .format(drive_label(d.key)))
        elif prof.replace == "irreplaceable":
            reasons.append(T("جایگزین‌ناپذیر — روی درایوی سالم نشسته "
                             "است."))
        else:
            reasons.append(T("بین درایوهای جا‌دار، {0} بهترین تطابق را با "
                             "حجم، اهمیت و نوع این دسته داشت.")
                           .format(drive_label(d.key)))
    if moved_in > 0:
        reasons.append(T("حجمی که باید جابه‌جا شود: {0}.").format(_size(moved_in)))
    if prof.replace == "irreplaceable":
        reasons.append(T("جابه‌جایی پشتیبان نیست — برای داده‌ی "
                         "جایگزین‌ناپذیر، دو نسخه روی دو دیسک فیزیکیِ "
                         "جدا نگه دار."))
    return reasons


# ---------------------------------------------------------------- placement
@dataclass
class _Placement:
    lands: dict = field(default_factory=dict)     # drive -> net arriving
    out: dict = field(default_factory=dict)       # drive -> leaving
    rows: dict = field(default_factory=dict)      # (src, dst) -> bytes
    assigns: list = field(default_factory=list)   # (TitleRow, dst) moved
    stays: set = field(default_factory=set)       # drives keeping some titles
    stays_bytes: dict = field(default_factory=dict)  # drive -> stayed bytes
    unplaced: list = field(default_factory=list)  # TitleRow with no place
    blocked_by: str = ""


def _distribute(titles, chosen, remaining):
    """Fill `chosen` drives with WHOLE titles, preference order first, each
    drive until its room runs out; titles already on a chosen drive stay
    (they cost nothing). `remaining` supplies the room budgets and is NOT
    mutated — the caller applies the returned placement's cost (lands +
    stays) to the shared capacity, so trials can run freely."""
    p = _Placement()
    pool = sorted(titles, key=lambda t: -int(t.size))
    assigned = [False] * len(pool)
    chosen_set = set(chosen or ())
    # titles already on a chosen drive keep their place — zero cost
    for i, t in enumerate(pool):
        if t.drive in chosen_set:
            assigned[i] = True
            p.stays.add(t.drive)
            p.stays_bytes[t.drive] = p.stays_bytes.get(t.drive, 0) + int(t.size)
    # then fill the drives in order with the biggest titles that fit
    for k in chosen or []:
        room = int(remaining.get(k, 0))
        for i, t in enumerate(pool):
            if assigned[i] or t.size > room:
                continue
            assigned[i] = True
            room -= t.size
            p.lands[k] = p.lands.get(k, 0) + t.size
            p.stays.add(k)
            if t.drive and t.drive != k:
                p.out[t.drive] = p.out.get(t.drive, 0) + t.size
            p.rows[(t.drive, k)] = p.rows.get((t.drive, k), 0) + t.size
            p.assigns.append((t, k))
    p.unplaced = [t for i, t in enumerate(pool) if not assigned[i]]
    return p


def _unify(titles, target):
    """Whole category onto one drive — the titles already there stay."""
    p = _Placement()
    for t in titles:
        if t.drive == target:
            p.stays.add(target)
            p.stays_bytes[target] = p.stays_bytes.get(target, 0) + int(t.size)
            continue
        p.lands[target] = p.lands.get(target, 0) + int(t.size)
        if t.drive:
            p.out[t.drive] = p.out.get(t.drive, 0) + int(t.size)
            p.rows[(t.drive, target)] = \
                p.rows.get((t.drive, target), 0) + int(t.size)
        p.assigns.append((t, target))
    return p


def _place_one(cat, prof, titles, drives, remaining, on, movable, total):
    """The final-layout verdict for one movable category — consolidation
    first.

    The verdict is always an explicit assignment: the category belongs on
    ONE drive (a manual pin picks it). Only when no eligible drive can hold
    the category whole — even after everything else is re-laid — does it
    span the FEWEST drives at title level; that split is stated honestly,
    never dressed up as "the current spread is fine". Only titles that fit
    NOWHERE count into the deficit, each byte exactly once, with the
    blocking rule named."""
    reasons: list = []
    pin = str(prof.pin or "")
    pin_ok = bool(pin) and pin in (drives or {}) and drives[pin].use
    if pin and not pin_ok:
        reasons.append(T("درایوِ انتخاب دستی تو ({0}) پیدا نشد یا برای "
                         "کتابخانه غیرفعال است — قانون‌های خودکار جای آن "
                         "را گرفتند.").format(drive_label(pin)))
    ranked = _rank_drives(drives, prof, total, on, remaining,
                          pin if pin_ok else "")
    src_drives = sorted(k for k, v in (on or {}).items() if v > 0)
    scattered = len(src_drives) > 1
    # A category landing on k frees only the OTHER movable bytes there — its
    # own bytes stay. The on-drive terms cancel out of the fit test, so the
    # test is against the WHOLE size, and landing consumes exactly total
    # (stays leave the freeable pool, arrivals consume the free space).
    if pin_ok and remaining.get(pin, 0) >= total:
        p = _unify(titles, pin)
        remaining[pin] -= total
        a = Advice(cat, "stay" if not p.lands.get(pin) else "move",
                   _chip_stay(pin) if not p.lands.get(pin)
                   else _chip_move(pin),
                   pin, [], p.lands)
        if a.kind == "stay":
            a.reasons.append(T("جای این دسته {0} است — همه‌ی فایل‌هایش "
                                "همین حالا یک‌جا همان‌جاست.")
                             .format(drive_label(pin)))
        else:
            a.reasons.append(T("همه‌ی فایل‌های این دسته باید روی {0} "
                               "یک‌جا شوند.").format(drive_label(pin)))
        a.reasons.append(T("انتخاب دستی تو: این دسته باید روی {0} باشد.")
                         .format(drive_label(pin)))
        _place_reasons(prof, drives.get(pin), p.lands, a.reasons)
        return a, p

    target = None
    for k in ranked:
        if (not pin_ok or k != pin) and remaining.get(k, 0) >= total:
            target = k
            break
    if target is not None:
        p = _unify(titles, target)
        remaining[target] -= total
        kind = "move" if p.lands.get(target) else "stay"
        chip = _chip_stay(target) if kind == "stay" else _chip_move(target)
        a = Advice(cat, kind, chip, target, [], p.lands)
        if kind == "stay":
            a.reasons.append(T("جای این دسته {0} است — همه‌ی فایل‌هایش "
                                "همین حالا یک‌جا همان‌جاست.")
                             .format(drive_label(target)))
        else:
            a.reasons.append(T("همه‌ی فایل‌های این دسته باید روی {0} "
                               "یک‌جا شوند.").format(drive_label(target)))
            if scattered:
                a.reasons.append(T("الان روی {0} پخش است — برای یک‌جا شدن، "
                                   "{1} باید جابه‌جا شود.")
                                 .format("، ".join(drive_label(k)
                                                   for k in src_drives),
                                         _size(sum(int(v) for v
                                                   in p.lands.values()))))
        _place_reasons(prof, drives.get(target), p.lands, a.reasons)
        return a, p

    # no eligible drive holds the category whole — the honest consolidation
    # answer: span the FEWEST drives (pin first, then where its pieces
    # already sit, then the roomiest), then retire any drive that only
    # barely made the cut. A title is never cut in two.
    chosen: list = []
    if pin_ok:
        chosen.append(pin)
    chosen += [k for k in ranked if on.get(k, 0) > 0 and k not in chosen]
    acc = sum(remaining.get(k, 0) for k in chosen)
    for k in sorted((k for k in ranked if k not in chosen),
                    key=lambda k: -remaining.get(k, 0)):
        if acc >= total and chosen:
            break
        if remaining.get(k, 0) <= 0:
            continue
        chosen.append(k)
        acc += remaining.get(k, 0)
    p = _distribute(titles, chosen, remaining)
    deficit = sum(int(t.size) for t in p.unplaced)
    if deficit == 0:
        # retire expendable drives while every title keeps a place AND no
        # drive is pushed past its real capacity (net arrivals must fit
        # what is truly free after this category's own bytes stop counting
        # as freeable) — the fewest hosting drives is the closest a
        # too-big category gets to one place
        hosts = len(p.stays | set(p.lands))
        while True:
            picked = None
            for k in sorted((x for x in chosen if not (pin_ok and x == pin)),
                            key=lambda x: (remaining.get(x, 0), x)):
                trial = [x for x in chosen if x != k]
                if not trial:
                    continue
                p2 = _distribute(titles, trial, remaining)
                d2 = sum(int(t.size) for t in p2.unplaced)
                h2 = len(p2.stays | set(p2.lands))
                fits = all(remaining.get(kk, 0) - int(p2.lands.get(kk, 0))
                           - int(p2.stays_bytes.get(kk, 0)) >= 0
                           for kk in trial)
                if d2 == 0 and h2 < hosts and fits:
                    picked = (trial, p2, h2)
                    break
            if picked is None:
                break
            chosen, p, hosts = picked
    for k, v in p.lands.items():
        remaining[k] = remaining.get(k, 0) - int(v)
    for k, v in p.stays_bytes.items():
        remaining[k] = remaining.get(k, 0) - int(v)
    hosts_set = p.stays | set(p.lands)
    if deficit == 0 and len(hosts_set) <= 1:
        # whole on ONE drive — a true single-place verdict (the reserve or
        # another rule may have blocked the formal fit test, but nothing
        # moves and nothing is scattered)
        host = next(iter(hosts_set), "")
        a = Advice(cat, "stay",
                   _chip_stay(host) if host else _chip_warn(),
                   host, list(reasons), p.lands)
        if host:
            a.reasons.append(T("جای این دسته {0} است — همه‌ی فایل‌هایش "
                                "همین حالا یک‌جا همان‌جاست.")
                             .format(drive_label(host)))
        else:
            a.reasons.append(T("عنوانی از این دسته برای چیدن پیدا نشد — "
                               "چیزی برای جابه‌جا کردن نیست."))
        _place_reasons(prof, drives.get(host), p.lands, a.reasons)
        return a, p
    kind = "split"
    chip = _chip_split(len(hosts_set))
    if deficit:
        kind = "unplaced"
        chip = _chip_unplaced() if deficit < total \
            else T("⚠ هیچ جایی برای این دسته نیست")
        rule = _blocked_rule(drives, prof, deficit, movable)
        p.blocked_by = rule
        reasons.append(T("{0} از عناوین این دسته روی هیچ درایو مجازی جا "
                         "نمی‌شود ({1}).").format(_size(deficit),
                                                  _blocked_text(rule)))
    elif pin_ok:
        reasons.append(T("روی {0} کامل جا نشد — بقیه در سطح عنوان تقسیم شد.")
                       .format(drive_label(pin)))
    if len(hosts_set) > 1:
        reasons.insert(0, T("این دسته از هر درایوی بزرگ‌تر است — کاملِ "
                            "یک‌جا جا نمی‌شود؛ کمترین حالت: بین {0} درایو "
                            "پخش می‌شود؛ هیچ عنوانی دو تکه نمی‌شود.")
                       .format(_fa_num(len(hosts_set))))
        if not p.lands:
            reasons.append(T("هیچ جابه‌جایی لازم نیست — تکه‌ها همین‌طور "
                             "پخش می‌مانند؛ برای یک‌جا شدن به درایوی "
                             "بزرگ‌تر نیاز است."))
    for k in sorted(p.lands, key=lambda x: -p.lands[x]):
        if p.lands[k]:
            reasons.append(T("{0} به {1} می‌آید.").format(_size(p.lands[k]),
                                                          drive_label(k)))
    a = Advice(cat, kind, chip, "", reasons, p.lands, deficit,
               p.blocked_by, len(hosts_set))
    return a, p


def _place_order(grouped, profiles, sizes):
    """Placement order: pinned (manual) categories first, then irreplaceable,
    then speed-important, then the rest — bigger categories pick first."""
    def bucket(cat):
        prof = profile_for(cat, profiles)
        if prof.pin:
            return 0
        if prof.replace == "irreplaceable":
            return 1
        if prof.speed == "high":
            return 2
        return 3
    return sorted(grouped, key=lambda c: (bucket(c), -sizes.get(c, 0), c))


def _carrying_order(assigns, drives):
    """Suggested manual carrying order, simulated against the REAL free
    space: at every moment only what fits in the destination is carried,
    title by title — so a swap between two almost-full drives flows without
    a staging drive when the titles allow it. A deadlock reports the least
    temporary space that would break it (the smallest title still waiting)
    and a drive that could host it right now. Returns (steps, stuck, temp,
    temp_drive)."""
    free = {k: int(d.free) for k, d in (drives or {}).items()}
    pending = [(t, dst) for t, dst in assigns or [] if t.drive != dst]
    pending.sort(key=lambda x: -int(x[0].size))
    steps: list = []
    while True:
        moved = False
        still = []
        for t, dst in pending:
            if int(t.size) <= free.get(dst, 0):
                free[dst] = free.get(dst, 0) - int(t.size)
                if t.drive:
                    free[t.drive] = free.get(t.drive, 0) + int(t.size)
                steps.append(MoveStep(t.category, t.drive, dst, int(t.size)))
                moved = True
            else:
                still.append((t, dst))
        pending = still
        if not moved or not pending:
            break
    stuck = bool(pending)
    temp_needed = 0
    temp_drive = ""
    if stuck:
        temp_needed = min(int(t.size) for t, _d in pending)
        cands = sorted(((k, v) for k, v in free.items()), key=lambda kv: -kv[1])
        if cands and cands[0][1] >= temp_needed:
            temp_drive = cands[0][0]
    return steps, stuck, temp_needed, temp_drive


def _merge_steps(steps):
    """Merge consecutive steps of the same category over the same
    source->destination into one line (the title-by-title simulation
    naturally produces bursts)."""
    out: list = []
    for s in steps or []:
        if out and out[-1].category == s.category \
                and out[-1].src == s.src and out[-1].dst == s.dst:
            out[-1].size += s.size
        else:
            out.append(MoveStep(s.category, s.src, s.dst, s.size))
    return out


def _force_stay(cat, prof, titles, drives, movable):
    """Last resort of the coherence pass: every title keeps its current
    drive when the hard rules allow it; titles whose drive is not eligible
    (off / suspect-forbidden) have no place and count into the deficit.
    A category spread over several drives keeps its pieces apart — the
    verdict then says honestly that it could not be consolidated, never
    that the scatter is "fine"."""
    p = _Placement()
    reasons = [T("چیدمان به این دسته اجازه‌ی جابه‌جایی نمی‌دهد — سر جایش "
                 "می‌ماند تا فضای درایوها اجازه دهد.")]
    for t in titles or []:
        d = (drives or {}).get(t.drive)
        ok = d is not None and _eligible(d, prof, t.drive)[0]
        if ok:
            p.stays.add(t.drive)
            p.stays_bytes[t.drive] = p.stays_bytes.get(t.drive, 0) + int(t.size)
        else:
            p.unplaced.append(t)
    deficit = sum(int(t.size) for t in p.unplaced)
    host_drives = {k for k, v in p.stays_bytes.items() if v > 0}
    if deficit:
        kind = "unplaced"
        chip = _chip_unplaced() if deficit < sum(int(t.size)
                                                 for t in titles or []) \
            else T("⚠ هیچ جایی برای این دسته نیست")
        rule = _blocked_rule(drives, prof, deficit, movable)
        p.blocked_by = rule
        reasons.append(T("{0} از عناوین این دسته روی هیچ درایو مجازی جا "
                         "نمی‌شود ({1}).").format(_size(deficit),
                                                  _blocked_text(rule)))
    elif len(host_drives) > 1:
        kind = "split"
        chip = _chip_split(len(host_drives))
    elif host_drives:
        kind = "stay"
        chip = _chip_stay(next(iter(host_drives)))
    else:
        kind = "stay"
        chip = _chip_warn()
    return Advice(cat, kind, chip, "", reasons, dict(p.lands), deficit,
                  p.blocked_by, len(host_drives)), p


def relayout(rows, titles, drives, profiles):
    """The whole-library answer: "if we laid every category out from scratch,
    where would each one belong, and what does it take to get there?"

    Every movable library byte is treated as picked up: a drive's capacity
    for the library is its free space plus the movable bytes it hosts, minus
    the reserve. Path-dependent and offline categories are fixed — they free
    nothing and never move. Every movable category gets ONE assigned drive
    (consolidation first); a category too big for any single drive spans the
    fewest possible. Returns (advices in the rows' category order,
    LayoutReport). Pure math over cached data: read-only, cheap enough to
    run on every Analyze press."""
    grouped: dict = {}
    for r in rows or []:
        grouped.setdefault(r.category, []).append(r)
    drives = drives or {}
    profiles = profiles or {}
    trows: dict = {}
    for t in titles or []:
        trows.setdefault(t.category, []).append(t)

    sizes: dict = {}
    on: dict = {}
    for cat, crows in grouped.items():
        sizes[cat] = sum(int(r.size) for r in crows)
        for r in crows:
            if r.drive:
                on[(cat, r.drive)] = on.get((cat, r.drive), 0) + int(r.size)

    fixed_depends: set = set()
    fixed_offline: set = set()
    for cat, crows in grouped.items():
        prof = profile_for(cat, profiles)
        if prof.depends in ("yes", "unknown"):
            fixed_depends.add(cat)
        if any(not r.exists for r in crows):
            fixed_offline.add(cat)
    fixed = fixed_depends | fixed_offline

    # capacity: everything movable is picked up; fixed bytes stay put
    movable: dict = {}
    for cat, crows in grouped.items():
        if cat in fixed:
            continue
        for r in crows:
            if r.drive:
                movable[r.drive] = movable.get(r.drive, 0) + int(r.size)
    remaining: dict = {}
    for k, d in drives.items():
        remaining[k] = max(d.free + movable.get(k, 0) - d.reserve(), 0)

    advices: dict = {}
    placements: dict = {}
    for cat in _place_order(grouped, profiles, sizes):
        if cat in fixed:
            reasons = []
            chip = _chip_warn()
            if cat in fixed_offline:
                chip = _chip_offline()
                first = next(r for r in grouped[cat] if not r.exists)
                reasons.append(T("مسیرِ «{0}» الان در دسترس نیست (درایو وصل "
                                 "نیست؟) — وصلش کن و دوباره «تحلیل» را بزن.")
                               .format(first.root))
            if cat in fixed_depends:
                reasons.append(T("این دسته به برنامه‌ی دیگری وابسته است "
                                 "(بازیِ نصب‌شده، مدل‌های Ollama/ComfyUI، "
                                 "تورنتِ در حال اشتراک‌گذاری و…) — سر جایش "
                                 "می‌ماند و بقیه‌ی چیدمان دور آن ساخته "
                                 "می‌شود. اگر مطمئنی، پاسخ «نه» را انتخاب کن."))
            advices[cat] = Advice(cat, "warn", chip, "", reasons)
            placements[cat] = _Placement()
            continue
        prof = profile_for(cat, profiles)
        a, p = _place_one(cat, prof, trows.get(cat, []), drives, remaining,
                          {k: v for (c, k), v in on.items() if c == cat},
                          movable, sizes.get(cat, 0))
        advices[cat] = a
        placements[cat] = p

    # ---------------- coherence pass ----------------
    # An early arrival counted on another category's bytes leaving; if that
    # category ended up staying, the drive cannot afford the arrival any
    # more. Cancel the largest arrival on every over-committed drive and
    # place that category again — a re-placement may only arrive strictly
    # less, otherwise it becomes a pure stay. Nothing here can loop forever:
    # every repair step strictly reduces the total bytes in flight.
    for _round in range(len(grouped) + 1):
        out_l: dict = {}
        in_l: dict = {}
        for p in placements.values():
            for k, v in p.out.items():
                out_l[k] = out_l.get(k, 0) + int(v)
            for k, v in p.lands.items():
                in_l[k] = in_l.get(k, 0) + int(v)
        bad_cat = ""
        bad_size = -1
        for k, d in drives.items():
            ff = d.free + out_l.get(k, 0) - in_l.get(k, 0)
            if ff >= d.reserve() or in_l.get(k, 0) <= 0:
                continue
            for cat, p in placements.items():
                v = int(p.lands.get(k, 0))
                if v > bad_size:
                    bad_cat, bad_size = cat, v
        if not bad_cat:
            break
        p = placements[bad_cat]
        prev_lands = sum(int(v) for v in p.lands.values())
        for kk, v in p.lands.items():
            remaining[kk] = remaining.get(kk, 0) + int(v)
        for kk, v in p.stays_bytes.items():
            remaining[kk] = remaining.get(kk, 0) + int(v)
        prof = profile_for(bad_cat, profiles)
        a, fresh = _place_one(bad_cat, prof, trows.get(bad_cat, []), drives,
                              remaining,
                              {k: v for (c, k), v in on.items()
                               if c == bad_cat},
                              movable, sizes.get(bad_cat, 0))
        if sum(int(v) for v in fresh.lands.values()) >= prev_lands:
            a, fresh = _force_stay(bad_cat, prof, trows.get(bad_cat, []),
                                   drives, movable)
        advices[bad_cat] = a
        placements[bad_cat] = fresh

    # ---------------- per-drive accounting ----------------
    plans: dict = {}
    involved: set = set()
    for cat, p in placements.items():
        involved |= set(p.lands) | set(p.out) | p.stays
    for cat, crows in grouped.items():
        if cat in fixed:
            for r in crows:
                if r.drive:
                    involved.add(r.drive)
    for k in involved:
        d = drives.get(k)
        plans[k] = DrivePlan(
            key=k,
            free_now=int(d.free) if d else 0,
            reserve=int(d.reserve()) if d else 0)
    for cat, p in placements.items():
        for k, v in p.out.items():
            plans[k].outgoing += int(v)
        for k, v in p.lands.items():
            plans[k].incoming += int(v)
    for plan in plans.values():
        plan.free_after_out = plan.free_now + plan.outgoing
        plan.free_final = max(plan.free_after_out - plan.incoming, 0)
        plan.reserve_gap = plan.free_final - plan.reserve
    # which category ends up (partly) on which drive, with its card note
    for cat, p in placements.items():
        note = advices[cat].reasons[0] if advices[cat].reasons else ""
        for k in (p.stays | set(p.lands)):
            if k in plans:
                plans[k].cats.append((cat, note, int(p.lands.get(k, 0))))
    for cat in fixed:
        note = advices[cat].reasons[0] if advices[cat].reasons else ""
        for r in grouped[cat]:
            if r.drive and r.drive in plans:
                plans[r.drive].cats.append((cat, note, 0))

    # ---------------- from -> to, carrying order, deficit ----------------
    moves: list = []
    for cat, p in placements.items():
        for (src, dst), v in sorted(p.rows.items()):
            if src and v > 0:
                moves.append(MoveStep(cat, src, dst, int(v)))
    steps, stuck, temp_needed, temp_drive = _carrying_order(
        [x for p in placements.values() for x in p.assigns], drives)
    deficit = sum(a.deficit for a in advices.values())
    deficit_cats = [(cat, a.deficit, a.blocked_by)
                    for cat, a in advices.items() if a.deficit > 0]
    report = LayoutReport(
        plans=plans,
        moves=moves,
        order=_merge_steps(steps),
        feasible=deficit == 0,
        stuck=stuck,
        temp_needed=int(temp_needed),
        temp_drive=temp_drive,
        deficit=int(deficit),
        deficit_cats=deficit_cats)
    return [advices[c] for c in grouped], report
