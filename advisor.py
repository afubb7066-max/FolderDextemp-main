# -*- coding: utf-8 -*-

# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Mohammad Jafari

"""Relocation advisor — stage 1 of the move feature: read-only suggestions.

The advisor answers, per category: "given what the user says about this
category and the drives this machine has, where does it belong?"  It never
moves, copies or deletes anything — the user performs the actual move
themselves and then points the category's root at the new location in
Settings (watch state and title info survive that, watch keys are relative).

Inputs are things the app already has — no extra probing of user files:
  · the scanned library (MediaItem list) for sizes and title counts
  · the roots table (category -> folder on some drive)
  · hwinfo.seek_penalty for SSD/HDD detection (persisted via config)
  · shutil.disk_usage for free/total space per drive

Four user answers drive the rules (per category, guessed by name first):
  replace (Q1):  irreplaceable | hard | easy
  speed   (Q2):  high | normal | any
  usage   (Q3):  frequent | sometimes | archive
  depends (Q4):  no | yes | unknown

Rules stay small and explainable; every suggestion carries its reason:
  · depends yes/unknown  -> warning only (installed games, Ollama models,
    seeding torrents break when their folder moves)
  · a category spread over several drives gets ONE consolidation target:
    the preferred tier first (any drive of that tier with headroom), else
    the current drive with the most free space — "all files of category X
    belong on drive Y" instead of a dead-end spread warning
  · speed high, or normal + frequent -> SSD tier
  · usage archive, or speed any + replace easy -> HDD tier
  · anything else -> stay, unless it sits on an SSD with real size to gain
  · an SSD target must keep SSD_HEADROOM_RATIO of its capacity free,
    an HDD target HDD_HEADROOM_RATIO
  · freeing less than SSD_FREE_GAIN_MIN off an SSD is no clear gain

One category at a time is only half the answer — the dialog shows a
whole-library plan(): every suggested move is placed sequentially, and
each move sees the space the earlier plan steps consumed and freed.
Phases run in the order that makes room before taking it: first the
moves that free an SSD (archives onto HDDs), then everything else that
should move (bigger categories pick first), then a re-check of what did
not fit once every free is applied. Whatever is still missing comes out
as an honest deficit: "about X more free space is needed on drive Y".
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace as _dc_replace
from i18n import T

import os
import re
import shutil
import sys

# ---------------------------------------------------------------- tunables
SSD_HEADROOM_RATIO = 0.15          # keep ~15% of an SSD's capacity free
HDD_HEADROOM_RATIO = 0.05          # keep ~5% of an HDD's capacity free
SSD_FREE_GAIN_MIN = 20 * (1 << 30)  # 20 GiB: moving less off an SSD gains nothing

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
    """The four user answers for one category (config-stored, English keys)."""
    replace: str = "hard"        # irreplaceable | hard | easy
    speed: str = "normal"        # high | normal | any
    usage: str = "sometimes"     # frequent | sometimes | archive
    depends: str = "no"          # no | yes | unknown

    def as_dict(self) -> dict:
        return {"replace": self.replace, "speed": self.speed,
                "usage": self.usage, "depends": self.depends}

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
        return p


@dataclass
class DriveInfo:
    """One drive/partition the advisor can see."""
    key: str              # canonical key ("C:" on Windows, mount point on Linux)
    total: int = 0
    free: int = 0
    kind: str = "unknown"  # ssd | hdd | unknown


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
class Advice:
    """The advisor's verdict for one category, with ready-to-display texts."""
    category: str
    kind: str             # ok | move | warn | nospace
    chip: str = ""        # short verdict shown next to the category
    target: str = ""      # suggested drive key (move only)
    reasons: list = field(default_factory=list)   # explainable reason lines
    deficit: int = 0      # bytes of extra free space still needed (nospace)
    deficit_drive: str = ""   # drive the deficit was measured on


@dataclass
class PlanReport:
    """Space accounting of a whole-library plan() — what lands where, what
    is vacated, and the free space that is still missing. The dialog draws
    its plan panel straight from this, without re-deriving the numbers."""
    incoming: dict = field(default_factory=dict)    # drive -> bytes landing
    freed: dict = field(default_factory=dict)       # drive -> bytes vacated
    deficit: int = 0                                # total bytes still missing
    deficit_by_drive: dict = field(default_factory=dict)  # drive -> bytes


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


def tier_of(prof: Profile) -> str:
    """Which drive tier this category prefers: "ssd" | "hdd" | "any"."""
    if prof.speed == "high":
        return "ssd"
    if prof.usage == "archive":
        return "hdd"
    if prof.speed == "normal" and prof.usage == "frequent":
        return "ssd"
    if prof.speed == "any" and prof.replace == "easy":
        return "hdd"          # movies/music: no SSD benefit to justify
    return "any"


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


def drive_map(paths, probe=None) -> dict:
    """DriveInfo per unique drive under `paths` — missing/unreadable drives
    are simply absent; kind comes from hwinfo.seek_penalty (config-persisted)."""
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
        sp = None
        try:
            import hwinfo
            sp = hwinfo.seek_penalty(p)
        except Exception:
            sp = None
        kind = "hdd" if sp is True else ("ssd" if sp is False else "unknown")
        out[key] = DriveInfo(key, total, free, kind)
    return out


# ------------------------------------------------------------- current map
def _norm(p) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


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
            pref = rk + os.sep
            for ip, it in normed:
                if ip == rk or ip.startswith(pref):
                    size += int(getattr(it, "size_bytes", 0) or 0)
                    n += 1
        rows.append(CatRow(category=cat, root=rp, drive=drive_key(rp) or "",
                           items=n, size=size, exists=exists))
    return rows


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


# ------------------------------------------------------------- suggestions
def pick_target(drives, tier, exclude_keys, total):
    """Best drive of `tier` for `total` bytes (respecting the tier's
    headroom), skipping the drives the category already sits on.
    Returns (key, best_free, need_with_best) — key None means either no
    drive of that tier exists (best_free 0) or none has enough space."""
    exclude = set(exclude_keys or ())
    cands = [(k, d) for k, d in (drives or {}).items()
             if d.kind == tier and k not in exclude]
    if not cands:
        return None, 0, total
    ratio = SSD_HEADROOM_RATIO if tier == "ssd" else HDD_HEADROOM_RATIO
    cands.sort(key=lambda kv: kv[1].free, reverse=True)
    best_free = cands[0][1].free
    need = total + int(cands[0][1].total * ratio)
    for k, d in cands:
        if d.free >= total + int(d.total * ratio):
            return k, best_free, need
    return None, best_free, need


def _spread_verdict(drive_keys, drives, prof, total):
    """A category spread over several drives: answer the user's actual
    question — "where do ALL files of this category belong?" — with one
    consolidation target instead of a dead-end warning. The preferred tier
    is tried first (any drive of that tier, keeping its headroom); if
    nothing of that tier fits, the current drive with the most free space
    is the fallback so the pieces at least end up in one place; if even
    that cannot hold the category, the verdict is an honest nospace.
    Returns (kind, chip, target, reasons)."""
    labels = "، ".join(drive_label(k) for k in drive_keys)
    spread_note = T("این دسته روی چند درایو پخش است ({0}) — همه‌ی بخش‌ها را "
                    "روی یک درایو یک‌جا کن؛ بعد از انتقالِ دستی، مکان تازه‌ی "
                    "هر ریشه را با «📍 مکان تازه را ثبت کن» معرفی کن.") \
        .format(labels)
    infos = [(k, drives[k]) for k in drive_keys if k in (drives or {})]
    tier = tier_of(prof)
    tier_txt = "SSD" if tier == "ssd" else T("دیسک مکانیکی (HDD)")
    no_tier = ""
    if tier in ("ssd", "hdd"):
        k, best_free, need = pick_target(drives, tier, [], total)
        if k:
            return ("move", _chip_move(k), k,
                    [T("همه‌ی فایل‌های این دسته بهتر است روی {0} ({1}) یک‌جا "
                       "شوند — مدیریت‌اش ساده‌تر می‌شود و دیگر دنبالِ "
                       "تکه‌هایش روی درایوهای مختلف نمی‌گردی.")
                     .format(drive_label(k), tier_txt),
                     spread_note])
        no_tier = (T("درایوی از نوع پیشنهادی ({0}) با جای کافی پیدا نشد "
                     "(لازم حدود {1})").format(tier_txt, _size(need))
                   if best_free else
                   T("درایوی از نوع پیشنهادی ({0}) روی این سیستم نیست یا "
                     "جای کافی ندارد").format(tier_txt))
    # fallback (and the whole "any" tier): consolidate onto the current
    # drive with the most free space — one place beats several
    if infos:
        k, d = max(infos, key=lambda kv: kv[1].free)
        if d.free >= total + int(d.total * HDD_HEADROOM_RATIO):
            if no_tier:
                why = T("{0} — فعلاً همه‌ی بخش‌ها را روی {1} یک‌جا کن تا "
                        "حداقل همه‌چیز یک‌جا باشد.").format(no_tier,
                                                            drive_label(k))
            else:
                why = T("مهم نیست کدام نوع درایو باشد — همه‌ی بخش‌ها را روی "
                        "{0} (بیشترین فضای خالی بین درایوهای فعلی) یک‌جا کن.") \
                    .format(drive_label(k))
            return ("move", _chip_move(k), k,
                    [why, spread_note])
        return ("nospace", _chip_nospace(), "",
                [T("هیچ درایوی جای کافی برای یک‌جا کردنِ این دسته ندارد — "
                   "لازم حدود {0}، بیشترین خالیِ درایوهای فعلی {1}.")
                 .format(_size(total + int(d.total * HDD_HEADROOM_RATIO)),
                         _size(d.free)),
                 spread_note])
    return ("warn", _chip_spread(), "", [spread_note])


# chips translate at CALL time — module-level T(...) constants would freeze
# the first import's language (Persian users could get English chips)


def _chip_ok():
    return T("✓ همین‌جا درست است")


def _chip_move(key):
    return T("→ ببر به {0}").format(drive_label(key))


def _chip_warn():
    return T("⚠ جابه‌جا نشود")


def _chip_nospace():
    return T("⚠ جای کافی نیست")


def _chip_spread():
    return T("• روی چند درایو است")


def _chip_offline():
    return T("⚠ مسیر در دسترس نیست")


def _min_shortfall(drives, tier, total):
    """Smallest extra free space that would make `total` fit on some drive
    (of `tier` when given, else any kind), keeping that drive's headroom.
    Returns (shortfall, key) — (0, "") when no candidate drive exists."""
    cands = [(k, d) for k, d in (drives or {}).items()
             if not tier or d.kind == tier]
    if not cands:
        return 0, ""
    best, key = None, ""
    for k, d in cands:
        ratio = SSD_HEADROOM_RATIO if d.kind == "ssd" else HDD_HEADROOM_RATIO
        sf = total + int(d.total * ratio) - d.free
        if best is None or sf < best:
            best, key = sf, k
    return max(int(best), 0), key


def _finish(cat, kind, chip, target, reasons, drives, tier, total) -> Advice:
    """Build the Advice; a nospace verdict gets the honest shortfall line —
    the least extra free space, measured on the drive where it would make
    this category fit."""
    if kind == "nospace":
        sf, key = _min_shortfall(drives, tier if tier in ("ssd", "hdd")
                                 else None, total)
        if sf > 0 and key:
            reasons.append(T("برای اینکه این دسته جا شود، حدود {0} فضای "
                             "خالیِ بیشتر روی {1} لازم است.")
                           .format(_size(sf), drive_label(key)))
        return Advice(cat, kind, chip, target, reasons, sf, key)
    return Advice(cat, kind, chip, target, reasons)


def _analyze_one(cat, crows, drives, profiles) -> Advice:
    """Verdict for one category — the per-category rules, pure dict/dataclass
    math, cheap enough to re-run on every answer change. `drives` may carry
    plan-adjusted free space (see plan())."""
    drives = drives or {}
    prof = profile_for(cat, profiles)
    tier = tier_of(prof)
    total = sum(r.size for r in crows)
    missing = [r for r in crows if not r.exists]
    if missing:
        reasons = [T("مسیرِ «{0}» الان در دسترس نیست (درایو وصل نیست؟) — "
                     "وصلش کن و «بررسی و تحلیل دوباره» را بزن.").format(m.root)
                   for m in missing]
        return _finish(cat, "warn", _chip_offline(), "", reasons,
                       drives, tier, total)
    if prof.depends in ("yes", "unknown"):
        reasons = [T("این دسته به برنامه‌ی دیگری وابسته است (بازیِ نصب‌شده، "
                     "مدل‌های Ollama/ComfyUI، تورنتِ در حال اشتراک‌گذاری و…) — "
                     "بعد از جابه‌جایی ممکن است از کار بیفتد. جابه‌جا نکن؛ یا "
                     "اگر مطمئنی، همین‌جا «نه» را انتخاب کن.")]
        return _finish(cat, "warn", _chip_warn(), "", reasons,
                       drives, tier, total)
    drive_keys: list = []
    for r in crows:
        if r.drive and r.drive not in drive_keys:
            drive_keys.append(r.drive)
    if len(drive_keys) > 1:
        kind, chip, target, reasons = _spread_verdict(
            drive_keys, drives, prof, total)
        if prof.replace == "irreplaceable":
            reasons.append(T("جابه‌جایی پشتیبان نیست — برای داده‌ی "
                             "جایگزین‌ناپذیر، دو نسخه روی دو دیسک فیزیکیِ "
                             "جدا نگه دار."))
        # the spread fallback already tried any current drive — the shortfall
        # is measured against every drive, not just the preferred tier
        return _finish(cat, kind, chip, target, reasons, drives, None, total)
    cur = drive_keys[0] if drive_keys else ""
    cur_info = drives.get(cur)
    kind = "ok"
    chip = _chip_ok()
    target = ""
    reasons: list = []
    if cur_info is None:
        reasons.append(T("نوع و فضای درایو فعلی خوانده نشد — "
                         "«بررسی و تحلیل دوباره» را بزن."))
    elif tier == "ssd":
        if cur_info.kind == "ssd":
            reasons.append(T("روی SSD است — سرعتِ لازم برای این دسته "
                             "تامین است."))
            if cur_info.total and \
                    cur_info.free / cur_info.total < SSD_HEADROOM_RATIO:
                reasons.append(T("فضای خالیِ این SSD کم است ({0} از {1}) — "
                                 "با جابه‌جا کردن دسته‌های آرشیوی یا "
                                 "کم‌استفاده می‌توانی جا آزاد کنی.")
                               .format(_size(cur_info.free),
                                       _size(cur_info.total)))
        else:
            k, best_free, need = pick_target(drives, "ssd", drive_keys, total)
            if k:
                kind, chip, target = "move", _chip_move(k), k
                reasons.append(T("سرعت برای این دسته مهم است — روی SSD "
                                 "بارگذاری و اجرا محسوس‌تر سریع است."))
                if cur_info.kind == "unknown":
                    reasons.append(T("نوع درایو فعلی تشخیص داده نشد؛ این "
                                     "پیشنهاد فقط از روی پاسخ‌های تو است."))
            elif best_free:
                kind, chip = "nospace", _chip_nospace()
                reasons.append(T("SSD‌ای با جای کافی پیدا نشد — لازم حدود "
                                 "{0} (با {1}٪ حاشیه)، بیشترین خالیِ SSDها "
                                 "{2}.").format(_size(need),
                                                _pct(SSD_HEADROOM_RATIO),
                                                _size(best_free)))
            else:
                reasons.append(T("SSD‌ای روی این سیستم پیدا نشد؛ "
                                 "همین‌جا بماند."))
    elif tier == "hdd":
        if cur_info.kind == "hdd":
            reasons.append(T("روی دیسک مکانیکی است؛ برای این دسته کافی است."))
        elif cur_info.kind == "ssd" and total < SSD_FREE_GAIN_MIN:
            reasons.append(T("حجمش حدود {0} است — جابه‌جایی سود محسوسی "
                             "برای SSD ندارد.").format(_size(total)))
        elif cur_info.kind == "ssd":
            k, best_free, need = pick_target(drives, "hdd", drive_keys, total)
            if k:
                kind, chip, target = "move", _chip_move(k), k
                reasons.append(T("این دسته به سرعت SSD نیاز ندارد — بردنش "
                                 "به دیسک مکانیکی حدود {0} از SSD آزاد "
                                 "می‌کند.").format(_size(total)))
            elif best_free:
                kind, chip = "nospace", _chip_nospace()
                reasons.append(T("دیسک مکانیکی‌ای با جای کافی پیدا نشد — "
                                 "لازم حدود {0}، بیشترین خالی {1}.")
                               .format(_size(need), _size(best_free)))
            else:
                reasons.append(T("دیسک مکانیکی‌ای پیدا نشد؛ همین‌جا بماند."))
        else:
            reasons.append(T("نوع درایو فعلی تشخیص داده نشد؛ تا وقتی "
                             "مشخص نیست، همین‌جا بماند."))
    else:  # tier "any"
        moved = False
        if (cur_info.kind == "ssd" and total >= SSD_FREE_GAIN_MIN
                and prof.speed == "any"):
            k, best_free, need = pick_target(drives, "hdd", drive_keys, total)
            if k:
                kind, chip, target = "move", _chip_move(k), k
                reasons.append(T("به سرعت SSD نیاز ندارد — بردنش به دیسک "
                                 "مکانیکی حدود {0} از SSD آزاد می‌کند.")
                               .format(_size(total)))
                moved = True
        if not moved:
            reasons.append(T("مهم نیست کجا باشد — همین‌جا خوب است."))
    if prof.replace == "irreplaceable":
        reasons.append(T("جابه‌جایی پشتیبان نیست — برای داده‌ی "
                         "جایگزین‌ناپذیر، دو نسخه روی دو دیسک فیزیکیِ "
                         "جدا نگه دار."))
    return _finish(cat, kind, chip, target, reasons, drives, tier, total)


def analyze(rows, drives, profiles) -> list:
    """Single-shot verdict per category — every category sees the raw drive
    state, with no sequencing between categories. The dialog uses plan(),
    which threads one global space budget through these same rules."""
    grouped: dict = {}
    for r in rows or []:
        grouped.setdefault(r.category, []).append(r)
    return [_analyze_one(cat, crows, drives, profiles)
            for cat, crows in grouped.items()]


def plan(rows, drives, profiles):
    """The whole-library answer to "where does every category go?" — the
    single-shot verdicts decide the order, then every suggested move is
    placed sequentially, each seeing the space the earlier plan steps
    consumed and freed. Phases make room before taking it:
      0. moves that free an SSD (archives onto HDDs) — they unlock space
      1. everything else suggested to move (bigger categories pick first)
      2. what did not fit — re-checked once every free is applied, so an
         earlier step can still turn a "nospace" into a target
    Returns (advices in the rows' category order, PlanReport) — the report
    carries per-drive incoming/freed bytes and the deficit (the free space
    still missing, per drive and in total) so the UI can draw the plan.
    Pure math over the current map: still read-only, still cheap enough
    to re-run on every answer change."""
    grouped: dict = {}
    for r in rows or []:
        grouped.setdefault(r.category, []).append(r)
    drives = drives or {}
    base = {cat: _analyze_one(cat, crows, drives, profiles)
            for cat, crows in grouped.items()}
    sizes = {cat: sum(r.size for r in crows)
             for cat, crows in grouped.items()}

    def _phase(cat):
        a = base[cat]
        if a.kind == "nospace":
            return 2
        if a.kind != "move":
            return -1          # ok / warn never interact with the budget
        tgt = drives.get(a.target)
        on_ssd = any(drives.get(r.drive) is not None
                     and drives[r.drive].kind == "ssd" for r in grouped[cat])
        return 0 if (tgt is not None and tgt.kind == "hdd" and on_ssd) else 1

    order = sorted(grouped, key=lambda c: (_phase(c), -sizes[c]))
    freed: dict = {}
    incoming: dict = {}
    out: dict = {}
    for cat in order:
        if _phase(cat) < 0:
            out[cat] = base[cat]
            continue
        eff = {k: DriveInfo(k, d.total,
                            max(d.free + freed.get(k, 0) - incoming.get(k, 0),
                                0), d.kind)
               for k, d in drives.items()}
        a = _analyze_one(cat, grouped[cat], eff, profiles)
        if a.kind == "move" and a.target:
            on_target = sum(r.size for r in grouped[cat]
                            if r.drive == a.target)
            incoming[a.target] = (incoming.get(a.target, 0)
                                  + sizes[cat] - on_target)
            for r in grouped[cat]:
                if r.drive and r.drive != a.target:
                    freed[r.drive] = freed.get(r.drive, 0) + r.size
        out[cat] = a

    # coherence pass: an unplaced category was measured before later plan
    # steps possibly shrank (or freed) its drive — re-measure every nospace
    # against the finished plan until stable, so the per-category shortfall
    # always matches the panel total. A re-check may even turn a nospace
    # into a move when earlier steps freed just enough space. Placed
    # categories are never un-placed, so this terminates.
    def _eff_now():
        return {k: DriveInfo(k, d.total,
                             max(d.free + freed.get(k, 0)
                                 - incoming.get(k, 0), 0), d.kind)
                for k, d in drives.items()}

    for _round in range(len(grouped) + 1):
        newly_placed = False
        for cat in order:
            if out[cat].kind != "nospace":
                continue
            fresh = _analyze_one(cat, grouped[cat], _eff_now(), profiles)
            if fresh.kind == "move" and fresh.target:
                on_target = sum(r.size for r in grouped[cat]
                                if r.drive == fresh.target)
                incoming[fresh.target] = (incoming.get(fresh.target, 0)
                                          + sizes[cat] - on_target)
                for r in grouped[cat]:
                    if r.drive and r.drive != fresh.target:
                        freed[r.drive] = freed.get(r.drive, 0) + r.size
                out[cat] = fresh
                newly_placed = True
        if not newly_placed:
            eff = _eff_now()       # frozen: nothing moves past this point
            for cat in order:
                if out[cat].kind == "nospace":
                    out[cat] = _analyze_one(cat, grouped[cat], eff, profiles)
            break

    demands = {}
    for cat in order:
        a = out[cat]
        if a.kind == "nospace" and a.deficit_drive:
            demands[a.deficit_drive] = (
                demands.get(a.deficit_drive, 0)
                + a.deficit + _eff_now()[a.deficit_drive].free)

    def _left(key):
        d = drives.get(key)
        if d is None:
            return 0
        return max(d.free + freed.get(key, 0) - incoming.get(key, 0), 0)

    by_drive = {k: max(v - _left(k), 0) for k, v in demands.items()}
    report = PlanReport(
        incoming=dict(incoming), freed=dict(freed),
        deficit=sum(by_drive.values()),
        deficit_by_drive={k: v for k, v in by_drive.items() if v > 0})
    return [out[c] for c in grouped], report


def _size(n) -> str:
    """human_size without dragging the whole scanner module in (same output)."""
    if n >= 1 << 30:
        return T("{0:.1f} گیگابایت").format(n / (1 << 30))
    if n >= 1 << 20:
        return T("{0:.1f} مگابایت").format(n / (1 << 20))
    if n >= 1 << 10:
        return T("{0:.0f} کیلوبایت").format(n / (1 << 10))
    return T("{0} بایت").format(n)


def _pct(ratio) -> str:
    from scanner import fa
    return fa(int(round(ratio * 100)))
