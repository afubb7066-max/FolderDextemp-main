# -*- coding: utf-8 -*-

# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Mohammad Jafari

"""English strings for the relocation advisor's graphical report.

Kept in its own module so the 800-line hand-maintained i18n_en.py does not
need rewriting for advisor iterations: i18n.T() merges EN_REPORT over the
base EN dictionary at load time (report keys win), and
tests/test_i18n_coverage.py counts these keys too. Moving entries back into
i18n_en.py stays safe at any time."""

EN_REPORT = {
    # "Check and analyze again" (the renamed refresh button) and the reason
    # lines that point at it
    "نوع و فضای درایو فعلی خوانده نشد — «بررسی و تحلیل دوباره» را بزن.":
        "Could not read the current drive's type or space — hit “Check and analyze again”.",
    "مسیرِ «{0}» الان در دسترس نیست (درایو وصل نیست؟) — وصلش کن و «بررسی و تحلیل دوباره» را بزن.":
        "“{0}” is not reachable right now (drive unplugged?) — connect it and hit “Check and analyze again”.",
    "🔄 بررسی و تحلیل دوباره": "🔄 Check and analyze again",
    "درایوها، فضای خالی و نوع دیسک‌ها را دوباره می‌خواند و تحلیل را از نو می‌سازد":
        "Re-reads drives, free space and disk types, then rebuilds the analysis",
    # spread categories now get one consolidation target
    ("این دسته روی چند درایو پخش است ({0}) — همه‌ی بخش‌ها را روی یک درایو یک‌جا کن؛ بعد از انتقالِ دستی، مکان تازه‌ی هر ریشه را با «📍 مکان تازه را ثبت کن» معرفی کن."):
        ("This category is spread over several drives ({0}) — gather all its parts onto one "
         "drive; after moving them by hand, register each root's new place with “📍 Register new location”."),
    ("همه‌ی فایل‌های این دسته بهتر است روی {0} ({1}) یک‌جا شوند — مدیریت‌اش ساده‌تر می‌شود و دیگر دنبالِ تکه‌هایش روی درایوهای مختلف نمی‌گردی."):
        ("All files of this category belong together on {0} ({1}) — simpler to manage, and you stop "
         "hunting for its pieces across drives."),
    "درایوی از نوع پیشنهادی ({0}) با جای کافی پیدا نشد (لازم حدود {1})":
        "No {0} with enough space was found (needs about {1})",
    "درایوی از نوع پیشنهادی ({0}) روی این سیستم نیست یا جای کافی ندارد":
        "No {0} exists on this system, or none has enough room",
    "{0} — فعلاً همه‌ی بخش‌ها را روی {1} یک‌جا کن تا حداقل همه‌چیز یک‌جا باشد.":
        "{0} — for now gather all its parts on {1}, so at least everything sits in one place.",
    "مهم نیست کدام نوع درایو باشد — همه‌ی بخش‌ها را روی {0} (بیشترین فضای خالی بین درایوهای فعلی) یک‌جا کن.":
        "Any drive type works — gather all its parts on {0} (the most free space among its current drives).",
    ("هیچ درایوی جای کافی برای یک‌جا کردنِ این دسته ندارد — لازم حدود {0}، بیشترین خالیِ درایوهای فعلی {1}."):
        ("No drive can hold this category in one place — it needs about {0}; the most free space "
         "among its current drives is {1}."),
    # the graphical overall report panel
    "←": "→",
    "📊 گزارش کل": "📊 Overall report",
    "⟶ {0} دسته آماده‌ی جابه‌جایی": "⟶ {0} categories ready to move",
    "✓ {0} دسته سر جای درست": "✓ {0} categories already in the right place",
    "⚠ {0} دسته نیازمند تصمیم تو": "⚠ {0} categories need your decision",
    "همه‌ی دسته‌ها سر جای درست خودشان هستند ✓": "Every category already sits in the right place ✓",
    "هنوز جابه‌جایی روشنی پیشنهاد نشد — پاسخ‌های هر دسته را مرور کن.":
        "No clear move is suggested yet — review the per-category answers.",
    "همه‌ی فایل‌های دسته «{0}» بهتر است روی {1} ({2}) قرار بگیرند.":
        "All files of category “{0}” belong on {1} ({2}).",
    "خالی: {0} از {1}": "Free: {0} of {1}",
    "خالی: {0} — پس از انتقالِ این دسته: {1}":
        "Free: {0} — after this category moves in: {1}",
    "حجمِ این دسته روی این درایو: {0}": "This category's size on this drive: {0}",
}
