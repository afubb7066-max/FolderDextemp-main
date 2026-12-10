# -*- coding: utf-8 -*-

# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Mohammad Jafari

"""Stage-1 relocation advisor — read-only suggestions, zero file operations.

The README promise ("without touching your files") is absolute: this module
NEVER moves, copies, renames or deletes anything. It reads the Store (config
roots + per-title info) and the drive table, and produces per-category
suggestions with a written reason. The user performs every move by hand.

Scope guard: only volumes that host program-known roots (store.roots()) are
looked at. Nothing else on the user's drives is ever enumerated or read.

Survey (per category, four questions, persisted by SurveyStore):
  · replaceability    — irreplaceable / hard to re-obtain / easy to re-obtain
  · speed importance  — high / normal / don't care
  · usage frequency   — frequent / sometimes / archive
  · external dependency — yes / no / unsure (Steam, Ollama, a seeding torrent
    client... break when a folder moves). "yes" AND "unsure" both mean:
    warn only, never suggest a move.

Suggestion rules (small, explainable — no magic scoring):
  · AI/model folders    → SSD (model load time); archive models → HDD
  · movies/series/anime → archive → HDD; frequently used → SSD
  · games               → frequent → SSD; archive → HDD
  · family/personal     → keep a second copy on another physical disk
    (said out loud: moving is NOT a backup)
  · everything else     → follows the speed/usage answers
  · an SSD target must keep the free-space floor (15% of capacity); a tight
    target is skipped, and with no healthy target the move downgrades to a
    warning instead of a suggestion.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from i18n import disp_cat
from pathlib import Path
import json
import os
import shutil

import hwinfo

# ---------------------------------------------------------------- disk kinds
KIND_SSD = "ssd"
KIND_HDD = "hdd"
KIND_UNKNOWN = "unknown"

# An SSD destination must keep at least this share of its capacity free —
# moving into a nearly full SSD hurts exactly the latency the move was
# supposed to buy.
SSD_FREE_FLOOR = 0.15

# ---------------------------------------------------------------- survey keys
# Stable ASCII values stored in the answers file; the display labels live in
# the dialog as translated UI strings.
REP_KEEP = "keep"            # irreplaceable
REP_HARD = "rehard"          # hard to re-obtain
REP_EASY = "reeasy"          # easy to re-obtain
SPD_HIGH = "high"
SPD_NORMAL = "normal"
SPD_NONE = "none"
USE_OFTEN = "often"
USE_SOMETIMES = "sometimes"
USE_ARCHIVE = "archive"
DEP_YES = "yes"
DEP_NO = "no"
DEP_UNSURE = "unsure"

# Safe-by-default answers: an unanswered category warns (dependency "unsure")
# instead of producing a confident move suggestion.
SURVEY_DEFAULT = {
    "replace": REP_KEEP,
    "speed": SPD_NORMAL,
    "usage": USE_SOMETIMES,
    "dep": DEP_UNSURE,
}

# --------------------------------------------------------------- suggestions
S_WARN = "warn"          # do not move — dependency or unknown facts
S_TO_SSD = "to_ssd"
S_TO_HDD = "to_hdd"
S_COPY = "copy"          # make a second copy (never a move)
S_OK = "ok"              # no move needed
S_INFO = "info"          # side note attached to another suggestion

# Reason templates — Persian UI strings (translated at the display site via
# T(template).format(*params); digits stay Latin, fa() shapes them).
R_DEP_YES = ("«{0}»: گفتی برنامه‌ی دیگری (مثل Steam یا Ollama یا تورنتِ سیدر) به مسیرش "
             "وابسته است — با جابه‌جایی از کار می‌افتد. هیچ پیشنهاد جابه‌جایی داده نمی‌شود.")
R_DEP_UNSURE = ("«{0}»: مطمئن نیستی برنامه‌ی دیگری به مسیر وابسته است یا نه — برای "
                "اطمینان، هیچ پیشنهاد جابه‌جایی داده نمی‌شود. اگر مطمئن شدی وابسته نیست، "
                "پاسخ سؤال ۴ را در پرسش‌نامه عوض کن.")
R_UNKNOWN_KIND = ("«{0}»: نوع دیسکِ {1} تشخیص داده نشد (درایو خارجی یا خاموش؟). در جدول "
                  "درایوها پایینِ همین پنجره نوعش را دستی مشخص کن تا پیشنهاد دقیق شود.")
R_OK = "«{0}»: فعلاً جابه‌جاییِ لازم نداری — همین‌جا مشکلی نیست."
R_ALREADY_SSD = "«{0}» روی {1} (SSD) است — برای همین کاربرد، جای بهتری در کار نیست."
R_ALREADY_HDD = "«{0}» روی {1} (هارد مکانیکی) است و برای کاربردِ آرشیوی درست همین‌جاست."
R_TO_SSD = ("«{0}» روی {1} (هارد مکانیکی) است و پرکاربرد است — انتقالش به {2} "
            "(SSD، {3} جا خالی) سرعت بازکردن فایل‌ها را بالا می‌برد. جابه‌جایی با خودت است.")
R_TO_SSD_AI = ("«{0}» (مدل هوش مصنوعی) روی {1} (هارد مکانیکی) است — انتقال به {2} "
               "(SSD، {3} جا خالی) زمانِ لودِ مدل را حسابی کم می‌کند.")
R_TO_HDD = ("«{0}» روی {1} (SSD) است ولی آرشیوی است — انتقال به {2} (هارد مکانیکی، "
            "{3} جا خالی) فضای SSD را برای کارهای سریع آزاد می‌کند.")
R_NO_SSD_TARGET = ("«{0}» بهتر است روی SSD باشد، ولی هیچ SSD با فضای خالیِ کافی "
                   "شناخته نشده (کفِ ایمنی: ۱۵٪ درایو خالی بماند). اول فضای SSD را "
                   "خالی کن یا درایو را در «⚙ تنظیمات» اضافه کن، بعد دوباره چک کن.")
R_NO_HDD_TARGET = ("«{0}» آرشیوی است ولی هارد مکانیکیِ شناخته‌شده‌ای به برنامه معرفی "
                   "نشده — فعلاً همین‌جا مشکلی نیست.")
R_COPY_FAMILY = ("«{0}» فقط روی {1} دیده می‌شود — برای فایل‌های خانوادگی/بی‌جایگزین یک "
                 "نسخه‌ی کامل روی دیسکِ فیزیکیِ دیگری ({2}) کپی کن. توجه: انتقال، "
                 "پشتیبان‌گیری نیست؛ کپیِ دوم روی دیسکِ دیگر لازم است.")
R_FAMILY_TARGET_MISSING = ("«{0}» فقط روی {1} است و درایو دیگری هم به برنامه معرفی "
                           "نشده — مقصدِ نسخه‌ی پشتیبان را در «⚙ تنظیمات» به‌عنوان روت "
                           "اضافه کن تا اینجا دیده شود.")
R_FAMILY_OK = ("«{0}» روی چند درایو ({1}) دیده می‌شود — فقط مطمئن شو این‌ها واقعاً "
               "دو دیسکِ فیزیکیِ جداست؛ دو پارتیشنِ یک هارد، پشتیبان حساب نمی‌شود.")
R_BACKUP_FIRST = ("قبل از هر جابه‌جایی برای «{0}» یک نسخه‌ی پشتیبان واقعی بگیر — "
                  "گفتی این دسته بی‌جایگزین است.")


# ---------------------------------------------------------------- persistence
class SurveyStore:
    """Self-contained persistence for the advisor: the four survey answers
    per category plus the user-confirmed disk kinds.

    Deliberately NOT in config.json: the advisor is a self-contained stage-1
    module and its answers live in their own small JSON file inside the
    app's data folder (paths.user_data_dir). A missing or corrupt file
    degrades to empty defaults — never a crash; writes are atomic
    (tmp file + os.replace). Pass a custom path in tests.
    """

    def __init__(self, path=None):
        if path is not None:
            self.path = Path(path)
        else:
            try:
                from paths import user_data_dir
                self.path = Path(user_data_dir()) / "relocation.json"
            except Exception:
                self.path = Path("relocation.json")

    def _load(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return d if isinstance(d, dict) else {}

    def _save(self, d: dict) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            try:
                self.path.with_name(self.path.name + ".tmp").unlink()
            except OSError:
                pass

    def survey(self) -> dict:
        """Per-category survey answers (category -> {replace, speed, usage, dep})."""
        d = self._load().get("survey")
        return dict(d) if isinstance(d, dict) else {}

    def set_survey_cat(self, cat: str, answers: dict) -> None:
        """Persist one category's four answers (only the known keys are kept)."""
        if not isinstance(answers, dict):
            return
        d = self._load()
        survey = d.setdefault("survey", {})
        clean = {k: str(v) for k, v in answers.items()
                 if k in ("replace", "speed", "usage", "dep") and v}
        if clean:
            survey[str(cat)] = clean
        else:
            survey.pop(str(cat), None)
        if not survey:
            d.pop("survey", None)
        self._save(d)

    def disk_kinds(self) -> dict:
        """User-confirmed disk kinds per drive key ("C:" -> "ssd" | "hdd")."""
        d = self._load().get("disk_kinds")
        return dict(d) if isinstance(d, dict) else {}

    def set_disk_kind(self, drive: str, kind: str) -> None:
        """Store the user's disk-kind answer for a drive key; an empty kind
        clears the override (back to auto-detection). Only the user's
        explicit answer is ever persisted here — detection results are
        re-asked each time."""
        d = self._load()
        kinds = d.setdefault("disk_kinds", {})
        k = str(kind or "").strip().lower()
        if k in (KIND_SSD, KIND_HDD):
            kinds[str(drive)] = k
        else:
            kinds.pop(str(drive), None)
        if not kinds:
            d.pop("disk_kinds", None)
        self._save(d)


def fmt_gb(n) -> str:
    """Human-readable size — digits stay Latin here; the UI's fa() shapes
    them for Persian. Unknown/invalid input renders as a question mark."""
    try:
        g = float(n) / (1024 ** 3)
    except (TypeError, ValueError, OSError):
        return "?"
    if g <= 0:
        return "0 GB"
    return f"{g:.1f} GB" if g < 100 else f"{g:.0f} GB"


# ---------------------------------------------------------------- drive table
@dataclass
class DriveInfo:
    """One known volume: identity, disk type and free space."""
    key: str                 # "C:" on Windows, "dev:<st_dev>" elsewhere
    kind: str = KIND_UNKNOWN
    free: int = 0            # bytes; meaningful only when free_known
    total: int = 0
    free_known: bool = False


@dataclass
class CategoryHome:
    """Where one known category currently lives — and on which drives."""
    category: str
    roots: list = field(default_factory=list)     # program-known root paths
    drives: dict = field(default_factory=dict)    # key -> DriveInfo
    titles: int = 0                               # known titles in the category


@dataclass
class AdvisorData:
    homes: list = field(default_factory=list)     # CategoryHome list
    drives: dict = field(default_factory=dict)    # key -> DriveInfo (all known)


@dataclass
class Suggestion:
    """One advice line — level + a translated reason + its parameters."""
    category: str
    level: str                     # S_* constant
    reason: str                    # Persian template constant (R_*)
    params: tuple = ()
    target: str = ""               # drive key for move suggestions


def drive_key(path) -> str:
    """Stable per-volume identity for a path: the Windows drive letter
    ("C:") or the posix filesystem id ("dev:<st_dev>").

    Drive letters are what the user knows, but they change when a USB drive
    is re-plugged — that is exactly why the advisor never *stores* a
    detection result per letter; it re-asks the drive each time (see
    disk_kind_for) and only the user's explicit answer is persisted."""
    try:
        if os.name == "nt":
            d = os.path.splitdrive(os.path.abspath(str(path)))[0]
            return d.rstrip("\\/").upper() if d else ""
        st = os.stat(str(path))
        return f"dev:{st.st_dev}"
    except OSError:
        return ""


def disk_kind_for(path, overrides=None) -> str:
    """SSD/HDD kind of the volume hosting path — user override wins, then a
    fresh probe, then hwinfo's in-memory answer.

    The worker-count cache in hwinfo is intentionally bypassed here: it is
    keyed by drive letter and seeded from config at boot, so a re-plugged
    external drive would answer with the *previous* drive's type. The
    advisor runs once per dialog open — correctness beats the microsecond
    cost of asking again. Unresolvable → KIND_UNKNOWN (never a guess)."""
    key = drive_key(path)
    if key and isinstance(overrides, dict):
        v = str(overrides.get(key, "") or "").strip().lower()
        if v in (KIND_SSD, KIND_HDD):
            return v
    try:
        if os.name == "nt":
            r = hwinfo.seek_penalty_fresh(path)
        else:
            r = hwinfo.seek_penalty(path)
    except Exception:
        r = None
    if r is True:
        return KIND_HDD
    if r is False:
        return KIND_SSD
    return KIND_UNKNOWN


def drive_report(path, overrides=None) -> DriveInfo:
    """One DriveInfo for the volume hosting path (free space + disk kind)."""
    key = drive_key(path)
    free = total = 0
    free_known = False
    try:
        u = shutil.disk_usage(str(path))
        free, total = int(u.free), int(u.total)
        free_known = total > 0
    except OSError:
        pass                       # unplugged/absent volume — still shown, marked unknown
    return DriveInfo(key=key or "?",
                     kind=disk_kind_for(path, overrides),
                     free=free, total=total, free_known=free_known)


def _title_counts(store) -> dict:
    """How many known titles sit in each category (direct + subcategories)."""
    counts: dict = {}
    try:
        for m in store.data.get("items", {}).values():
            cat = str((m or {}).get("category") or "").strip()
            if cat:
                counts[cat] = counts.get(cat, 0) + 1
    except Exception:
        pass
    # fold subcategory counts into their parents ("Anime/Watched" → "Anime")
    folded = dict(counts)
    for cat, n in counts.items():
        if "/" in cat:
            base = cat.rsplit("/", 1)[0]
            folded[base] = folded.get(base, 0) + n
    return folded


def advisor_data(store, overrides=None) -> AdvisorData:
    """The whole picture the dialog shows: per-category homes + the drive
    table. Built ONLY from store.roots() — folders the program already
    knows; nothing else is touched."""
    data = AdvisorData()
    counts = _title_counts(store)
    by_cat: dict = {}
    for r in store.roots():
        try:
            cat = str(r.get("category", "")).strip()
            path = str(r.get("path", "")).strip()
        except AttributeError:
            continue
        if not cat or not path:
            continue
        h = by_cat.get(cat)
        if h is None:
            h = CategoryHome(category=cat)
            by_cat[cat] = h
            data.homes.append(h)
        if path not in h.roots:
            h.roots.append(path)
    for h in data.homes:
        for p in h.roots:
            key = drive_key(p)
            if not key:
                continue
            if key not in h.drives:
                h.drives[key] = drive_report(p, overrides)
            if key not in data.drives:
                data.drives[key] = h.drives[key]
        h.titles = counts.get(h.category, 0)
    return data


# ---------------------------------------------------------------- classifier
_AI_HINTS = ("ai", "هوش مصنوعی", "مدل", "model", "ollama", "comfy", "llm",
             "diffusion", "hugging", "whisper", "tts")
_GAME_HINTS = ("بازی", "game", "گیم", "steam", "استیم", "گیمز")
_VIDEO_HINTS = ("فیلم", "سریال", "انیمه", "movie", "film", "series", "tv",
                "anime", "cartoon", "کارتون", "موزیک ویدیو")
_FAMILY_HINTS = ("خانواده", "عکس", "حافظه", "family", "photo", "personal",
                 "شخصی", "سند", "document", "پرونده")


def classify(category: str) -> str:
    """Rough content family of a category *name* — only a hint for the
    default suggestion; the user's survey answers stay authoritative."""
    s = str(category or "").casefold()
    if any(h in s for h in _AI_HINTS):
        return "ai"
    if any(h in s for h in _GAME_HINTS):
        return "game"
    if any(h in s for h in _VIDEO_HINTS):
        return "video"
    if any(h in s for h in _FAMILY_HINTS):
        return "family"
    return "general"


# ---------------------------------------------------------------- engine
def _pick_target(drives: dict, exclude: set, want) -> "DriveInfo | None":
    """Best destination of the wanted kind: most free bytes, keeping the
    free-share floor on SSDs. want=None accepts any known kind (backup
    copies prefer space over speed). Unplugged/free-unknown volumes never
    qualify."""
    cands = []
    for k, d in drives.items():
        if k in exclude or not d.free_known:
            continue
        if want is not None and d.kind != want:
            continue
        if d.total > 0 and (d.free / d.total) < SSD_FREE_FLOOR:
            continue
        cands.append(d)
    if not cands:
        return None
    cands.sort(key=lambda d: d.free, reverse=True)
    return cands[0]


def _move_suggestion(h: CategoryHome, all_drives: dict, a: dict, want: str,
                     cls: str) -> list:
    """Build the move suggestion (or its downgrade) for a category that
    prefers a disk kind it is not on yet."""
    name = disp_cat(h.category)
    already = sorted(k for k, d in h.drives.items() if d.kind == want)
    if already:
        t = R_ALREADY_SSD if want == KIND_SSD else R_ALREADY_HDD
        return [Suggestion(h.category, S_OK, t, (name, ", ".join(already)))]
    target = _pick_target(all_drives, exclude=set(h.drives), want=want)
    if target is None:
        t = R_NO_SSD_TARGET if want == KIND_SSD else R_NO_HDD_TARGET
        return [Suggestion(h.category, S_WARN, t, (name,))]
    cur = ", ".join(sorted(h.drives))
    if cls == "ai" and want == KIND_SSD:
        lvl, t = S_TO_SSD, R_TO_SSD_AI
    else:
        lvl = S_TO_SSD if want == KIND_SSD else S_TO_HDD
        t = R_TO_SSD if want == KIND_SSD else R_TO_HDD
    params = (name, cur, target.key, fmt_gb(target.free))
    out = [Suggestion(h.category, lvl, t, params, target.key)]
    if a.get("replace") == REP_KEEP:
        out.append(Suggestion(h.category, S_INFO, R_BACKUP_FIRST, (name,)))
    return out


def _family_suggestion(h: CategoryHome, all_drives: dict) -> list:
    """Family/irreplaceable content: the advice is a second copy on another
    PHYSICAL disk — never a move (moving is not a backup)."""
    name = disp_cat(h.category)
    keys = sorted(h.drives)
    if len(keys) >= 2:
        return [Suggestion(h.category, S_OK, R_FAMILY_OK, (name, ", ".join(keys)))]
    target = _pick_target(all_drives, exclude=set(keys), want=None)
    if target is None:
        return [Suggestion(h.category, S_WARN, R_FAMILY_TARGET_MISSING,
                           (name, ", ".join(keys)))]
    return [Suggestion(h.category, S_COPY, R_COPY_FAMILY,
                       (name, ", ".join(keys), target.key))]


def _suggest_home(h: CategoryHome, all_drives: dict, answers: dict) -> list:
    a = dict(SURVEY_DEFAULT)
    try:
        a.update({k: v for k, v in dict(answers or {}).items() if v})
    except (TypeError, ValueError):
        pass
    name = disp_cat(h.category)

    # 1) external dependency — the absolute veto. Both "yes" and "unsure"
    #    block every move suggestion; the reason text says why.
    if a["dep"] == DEP_YES:
        return [Suggestion(h.category, S_WARN, R_DEP_YES, (name,))]
    if a["dep"] == DEP_UNSURE:
        return [Suggestion(h.category, S_WARN, R_DEP_UNSURE, (name,))]

    # 2) facts must be known — an unmeasured volume never gets a confident
    #    suggestion (re-plugged USB drives change letters; no stale guesses).
    unknown = sorted(k for k, d in h.drives.items() if d.kind == KIND_UNKNOWN)
    if unknown:
        return [Suggestion(h.category, S_WARN, R_UNKNOWN_KIND,
                           (name, ", ".join(unknown)))]

    # 3) what does this content want?
    cls = classify(h.category)
    usage, speed = a["usage"], a["speed"]
    if cls == "family":
        return _family_suggestion(h, all_drives)
    want = None
    if cls == "ai":
        want = KIND_HDD if usage == USE_ARCHIVE else KIND_SSD
    elif cls in ("video", "game"):
        if usage == USE_ARCHIVE:
            want = KIND_HDD
        elif usage == USE_OFTEN:
            want = KIND_SSD
    else:
        if speed == SPD_HIGH and usage != USE_ARCHIVE:
            want = KIND_SSD
        elif usage == USE_ARCHIVE and speed != SPD_HIGH:
            want = KIND_HDD
    if want is None:
        return [Suggestion(h.category, S_OK, R_OK, (name,))]
    return _move_suggestion(h, all_drives, a, want, cls)


def make_suggestions(data: AdvisorData, survey: dict) -> list:
    """Suggestions for every known category — one to three lines each,
    always with a written reason. Pure function: no store writes, no file
    operations, nothing."""
    out = []
    for h in data.homes:
        answers = {}
        try:
            answers = (survey or {}).get(h.category) or {}
        except AttributeError:
            answers = {}
        out.extend(_suggest_home(h, data.drives, answers))
    return out
