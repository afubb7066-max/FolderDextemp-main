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


def analyze(rows, drives, profiles) -> list:
    """Verdict per category — pure dict/dataclass math over the current map,
    so it is cheap enough to re-run on every answer change."""
    grouped: dict = {}
    for r in rows or []:
        grouped.setdefault(r.category, []).append(r)
    out: list = []
    for cat, crows in grouped.items():
        prof = profile_for(cat, profiles)
        total = sum(r.size for r in crows)
        missing = [r for r in crows if not r.exists]
        if missing:
            reasons = [T("مسیرِ «{0}» الان در دسترس نیست (درایو وصل نیست؟) — "
                         "وصلش کن و «بررسی و تحلیل دوباره» را بزن.").format(m.root)
                       for m in missing]
            out.append(Advice(cat, "warn", _chip_offline(), "", reasons))
            continue
        if prof.depends in ("yes", "unknown"):
            reasons = [T("این دسته به برنامه‌ی دیگری وابسته است (بازیِ نصب‌شده، "
                         "مدل‌های Ollama/ComfyUI، تورنتِ در حال اشتراک‌گذاری و…) — "
                         "بعد از جابه‌جایی ممکن است از کار بیفتد. جابه‌جا نکن؛ یا "
                         "اگر مطمئنی، همین‌جا «نه» را انتخاب کن.")]
            out.append(Advice(cat, "warn", _chip_warn(), "", reasons))
            continue
        drive_keys: list = []
        for r in crows:
            if r.drive and r.drive not in drive_keys:
                drive_keys.append(r.drive)
        reasons: list = []
        if len(drive_keys) > 1:
            kind, chip, target, reasons = _spread_verdict(
                drive_keys, drives, prof, total)
            if prof.replace == "irreplaceable":
                reasons.append(T("جابه‌جایی پشتیبان نیست — برای داده‌ی "
                                 "جایگزین‌ناپذیر، دو نسخه روی دو دیسک فیزیکیِ "
                                 "جدا نگه دار."))
            out.append(Advice(cat, kind, chip, target, reasons))
            continue
        cur = drive_keys[0] if drive_keys else ""
        cur_info = (drives or {}).get(cur)
        tier = tier_of(prof)
        kind = "ok"
        chip = _chip_ok()
        target = ""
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
        out.append(Advice(cat, kind, chip, target, reasons))
    return out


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
