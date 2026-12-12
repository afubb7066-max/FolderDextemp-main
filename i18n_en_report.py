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
    # the graphical suggested-plan panel — the whole-library plan grouped
    # by target drive, with the free space that is still missing
    "←": "→",
    ("این پنجره فقط می‌خواند و پیشنهاد می‌دهد — هیچ فایلی جابه‌جا یا حذف نمی‌شود. اگر پیشنهاد داد، خودت پوشه را جابه‌جا می‌کنی و بعد با "
     "«📍 مکان تازه را ثبت کن» مسیرِ تازه را معرفی می‌کنی؛ وضعیت تماشا و اطلاعاتِ عنوان‌ها حفظ می‌شود. «برنامه‌ی پیشنهادی» همه‌ی دسته‌ها را "
     "با هم می‌چیند — می‌گوید هر دسته کجا بهتر است و اگر جا نشود، چند فضای خالیِ بیشتر لازم است."):
        ("This window only reads and suggests — no file is moved or deleted. If it suggests a move, you move the folder "
         "yourself and then use “📍 Register new location” to introduce its new place; watch state and title info survive "
         "that. The “📊 Suggested plan” places every category together — it says where each one belongs and, when nothing "
         "fits, how much more free space is needed."),
    "📊 برنامه‌ی پیشنهادی": "📊 Suggested plan",
    "⟶ {0} دسته آماده‌ی جابه‌جایی": "⟶ {0} categories ready to move",
    "✓ {0} دسته سر جای درست": "✓ {0} categories already in the right place",
    "⚠ {0} دسته نیازمند تصمیم تو": "⚠ {0} categories need your decision",
    "همه‌ی دسته‌ها سر جای درست خودشان هستند ✓": "Every category already sits in the right place ✓",
    "هنوز جابه‌جایی روشنی پیشنهاد نشد — پاسخ‌های هر دسته را مرور کن.":
        "No clear move is suggested yet — review the per-category answers.",
    # the honest deficit — per category and for the whole plan
    "برای اینکه این دسته جا شود، حدود {0} فضای خالیِ بیشتر روی {1} لازم است.":
        "For this category to fit, about {0} more free space is needed on {1}.",
    "⚠ برای جا شدنِ همه‌ی دسته‌ها حدود {0} فضای خالیِ بیشتر لازم است.":
        "⚠ About {0} more free space is needed to fit every category.",
    "· روی {0} حدود {1} فضای خالیِ بیشتر لازم است.":
        "· On {0}, about {1} more free space is needed.",
    # one group per target drive: the bar is drawn AFTER the plan
    "خالی: {0} — پس از طرح: {1}": "Free: {0} — after the plan: {1}",
    "حجمِ دسته‌هایی که به این درایو می‌آیند: {0}":
        "Total size of the categories moving onto this drive: {0}",
    "دسته «{0}» ({1}) اینجا جای می‌گیرد.": "Category “{0}” ({1}) will land here.",
    "حجمِ این دسته: {0}": "This category's size: {0}",
    "با اجرای طرح حدود {0} از این درایو آزاد می‌شود.":
        "Once the plan is carried out, about {0} of this drive is freed.",

    # ---- the whole-library final layout (relayout) ----
    "✓ روی {0} بماند": "✓ Keep it on {0}",
    "⇄ یک‌جا جا نمی‌شود — روی {0} درایو":
        "⇄ Cannot sit in one place — spans {0} drives",
    "⚠ بخشی از آن جا نمی‌شود": "⚠ Part of it has no place",
    "⚠ هیچ جایی برای این دسته نیست": "⚠ No place for this category at all",
    "مانع: درایوی برای کتابخانه غیرفعال شده است.":
        "Blocked by: a drive is switched off for the library.",
    "مانع: داده‌ی جایگزین‌ناپذیر یا سخت‌دانلود روی درایو مشکوک نمی‌رود.":
        "Blocked by: irreplaceable or hard-to-re-download data never goes onto a suspect drive.",
    "مانع: فضای رزروِ درایوها.":
        "Blocked by: the drives' reserved space.",
    "مانع: فضای خالیِ هیچ درایوی به اندازه‌ی باقی‌مانده نیست.":
        "Blocked by: no drive's free space matches what is left over.",
    "فضای درایوها خوانده نشد — «🔄 بررسی و تحلیل دوباره» را بزن.":
        "The drives' space could not be read — hit “🔄 Check and analyze again”.",
    "درایو سریعِ غیرویندوزیِ دیگری جای کافی نداشت — {0} بهترین گزینه‌ی باقی‌مانده است.":
        "No other non-Windows fast drive had room — {0} is the best remaining option.",
    "سرعت برای این دسته مهم است — {0} این سرعت را می‌دهد.":
        "Speed matters for this category — {0} provides it.",
    "دیسک مکانیکی سالمی با جای کافی نبود — درایو مشکوک فقط برای داده‌ی آسان‌دانلود مجاز است و چیزی بهتر نمانده است.":
        "No healthy spinning disk had room — a suspect drive is only allowed for easy-to-re-download data, and nothing better was left.",
    "این دسته به سرعت نیاز ندارد — روی دیسک مکانیکی درست است و درایوهای سریع برای کارهای سریع خالی می‌مانند.":
        "This category doesn't need speed — a spinning disk is right, and the fast drives stay free for speed-hungry work.",
    "هیچ درایو سالمی جای کافی نداشت — {0} تنها گزینه‌ی باقی‌مانده بود.":
        "No healthy drive had room — {0} was the only option left.",
    "جایگزین‌ناپذیر — روی درایوی سالم نشسته است.":
        "Irreplaceable — it sits on a healthy drive.",
    "بین درایوهای جا‌دار، {0} بهترین تطابق را با حجم، اهمیت و نوع این دسته داشت.":
        "Among the drives with room, {0} matched this category's size, importance and kind best.",
    "حجمی که باید جابه‌جا شود: {0}.":
        "Data that has to move: {0}.",
    "درایوِ انتخاب دستی تو ({0}) پیدا نشد یا برای کتابخانه غیرفعال است — قانون‌های خودکار جای آن را گرفتند.":
        "Your manually picked drive ({0}) was not found or is switched off for the library — the automatic rules took over.",
    "انتخاب دستی تو: این دسته باید روی {0} باشد.":
        "Your manual choice: this category belongs on {0}.",
    "جای درستِ این دسته {0} است — همه‌ی فایل‌هایش همین حالا یک‌جا همان‌جاست.":
        "This category's RIGHT place is {0} — all of its files are already together there.",
    "همه‌ی فایل‌های این دسته باید روی {0} یک‌جا شوند.":
        "All files of this category must sit together on {0}.",
    "الان روی {0} پخش است — برای یک‌جا شدن، {1} باید جابه‌جا شود.":
        "It is currently spread over {0} — {1} has to move for it to become one place.",
    "این دسته از هر درایوی بزرگ‌تر است — کاملِ یک‌جا جا نمی‌شود؛ هیچ عنوانی دو تکه نمی‌شود؛ کمترین حالت: بین {0} درایو.":
        ("This category is bigger than every drive — it cannot sit in one place; no title is ever cut in two; "
         "the minimum: {0} drives."),
    "هیچ درایوی این دسته را کامل جا نمی‌دهد — کمترین حالت: بین {0} درایو؛ هیچ عنوانی دو تکه نمی‌شود.":
        ("No drive can hold this category whole — the minimum: {0} drives; no title is ever cut in two."),
    "بهترین چیدمان: بیشترینِ ممکن روی {0}{1}.":
        "The best layout: as much as possible on {0}{1}.",
    "؛ سرریز روی {0}": "; the overflow on {0}",
    "تکه‌ها سر جایشان می‌مانند — برای یک‌جا شدنِ کامل، حدود {0} فضای بیشتر لازم است (بیشترین خالیِ درایوهای مجاز الان {1} است).":
        ("The pieces stay where they are — to sit in one place, about {0} more room is needed "
         "(the most free room on any eligible drive right now: {1})."),
    "این دسته کامل روی {0} است — جای بهتری که کامل جا شود پیدا نشد؛ سر جایش می‌ماند.":
        "This category is whole on {0} — no better place that fits whole was found; it stays.",
    "عنوانی از این دسته برای چیدن پیدا نشد — چیزی برای جابه‌جا کردن نیست.":
        "No titles of this category were found to place — there is nothing to move.",
    "{0} به {1} می‌آید.": "{0} arrives on {1}.",
    "روی {0} کامل جا نشد — بقیه در سطح عنوان تقسیم شد.":
        "It did not fit whole on {0} — the rest is split at title level.",
    "{0} از عناوین این دسته روی هیچ درایو مجازی جا نمی‌شود ({1}).":
        "{0} of this category's titles fit on no eligible drive ({1}).",
    "مسیرِ «{0}» الان در دسترس نیست (درایو وصل نیست؟) — وصلش کن و دوباره «تحلیل» را بزن.":
        "“{0}” is not reachable right now (drive unplugged?) — connect it and run “Analyze” again.",
    "این دسته به برنامه‌ی دیگری وابسته است (بازیِ نصب‌شده، مدل‌های Ollama/ComfyUI، تورنتِ در حال اشتراک‌گذاری و…) — سر جایش می‌ماند و بقیه‌ی چیدمان دور آن ساخته می‌شود. اگر مطمئنی، پاسخ «نه» را انتخاب کن.":
        ("This category depends on another program (an installed game, Ollama/ComfyUI models, a seeding torrent, …) — "
         "it stays where it is and the rest of the layout is built around it. If you are sure, pick “No”."),

    # ---- the three-page dialog ----
    "این پنجره فقط می‌خواند و پیشنهاد می‌دهد — هیچ فایلی جابه‌جا یا حذف نمی‌شود. تو به هر دسته می‌گویی چه می‌خواهی، «تحلیل» را می‌زنی و برنامه بهترین چیدمانِ نهایی همه‌ی دسته‌ها را روی پارتیشن‌ها نشان می‌دهد: هر دسته کجا باید باشد و برای رسیدن به آن چقدر فضا لازم است. هر دسته‌ای که روی چند درایو پخش است، در چیدمان نهایی یک‌جا می‌شود؛ فقط دسته‌های بزرگ‌تر از هر درایو تقسیم می‌شوند. بعد خودت پوشه‌ها را جابه‌جا می‌کنی و با «📍 مکان تازه را ثبت کن» مسیرهای تازه را معرفی می‌کنی؛ وضعیت تماشا و اطلاعاتِ عنوان‌ها حفظ می‌شود.":
        ("This window only reads and suggests — no file is moved or deleted. You tell each category what it is, press “Analyze”, "
         "and the app shows the best FINAL arrangement of all categories across the partitions: where each one belongs and how much "
         "space it takes to get there. A category spread over several drives is gathered onto ONE drive in the final layout; only "
         "categories bigger than every drive are split. You then move the folders yourself and register the new places with "
         "“📍 Register new location”; watch state and title info survive that."),
    "⚙ درایوها": "⚙ Drives",
    "نوع هر دیسک (NVMe / SSD ساتا / HDD)، دیسک ویندوز، سلامت، رزرو و این‌که برای کتابخانه استفاده شود یا نه — با تشخیص خودکار و قابل اصلاح":
        ("Each disk's kind (NVMe / SATA SSD / HDD), the Windows disk, health, reserve and whether it may host the library — "
         "auto-detected and manually correctable"),
    "🔍 تحلیل": "🔍 Analyze",
    "بهترین چیدمانِ نهایی همه‌ی دسته‌ها را حساب می‌کند — صفحه‌ی نتیجه":
        "Computes the best final arrangement of every category — the result page",
    "بستن": "Close",
    "← بازگشت به سؤال‌ها": "← Back to the questions",
    "← بازگشت و تغییر پاسخ‌ها": "← Back and change the answers",
    "حتماً روی این درایو باشد؟": "Must it be on this drive?",
    "اختیاری — انتخابِ تو از قانون‌های خودکار بالاتر است. پیش‌فرض: خودکار، یعنی مشاور خودش بهترین درایو را انتخاب می‌کند.":
        "Optional — your pick outranks the automatic rules. Default: automatic, i.e. the advisor picks the best drive itself.",
    "خودکار": "Automatic",
    "SSD ساتا": "SATA SSD",
    "نامشخص": "Unknown",
    "{0} — {1} عنوان · {2} · روی {3}": "{0} — {1} titles · {2} · on {3}",
    "برای هر دیسک: نوع (با تشخیص خودکار)، این‌که ویندوز روی آن است، این‌که برای کتابخانه استفاده شود، سلامتش، و فضایی که باید خالی بماند. دو پارتیشنِ یک دیسک کنار هم نشان داده می‌شوند. هر چیزی را که دقیق نیست، خودت اصلاح کن — «نامشخص» حدس نمی‌زند.":
        "Per disk: its kind (auto-detected), whether Windows sits on it, whether it may host the library, its health, and the space to keep free. Two partitions of one disk are shown together. Correct anything you know better — “Unknown” never guesses.",
    "دیسک فیزیکی شماره‌ی {0}": "Physical disk #{0}",
    "دیسک فیزیکی {0}": "Physical disk {0}",
    " — ویندوز": " — Windows",
    "دیسک فیزیکی: نامشخص": "Physical disk: unknown",
    "{0} — {1} از {2} خالی": "{0} — {1} of {2} free",
    "نوع:": "Kind:",
    "اگر تشخیص ممکن نبود «نامشخص» نشان داده می‌شود — خودت اصلاحش کن. این مقدار از کش ذخیره‌شده خوانده نمی‌شود؛ هر بار زنده تشخیص داده می‌شود.":
        "When detection is impossible, “Unknown” is shown — correct it yourself. This never reads the persisted cache; it is probed live every time.",
    "خودکار ({0})": "Automatic ({0})",
    "برای کتابخانه استفاده شود": "Use for the library",
    "به سلامتش اطمینان ندارم": "Not sure about its health",
    "داده‌ی جایگزین‌ناپذیر یا سخت‌دانلود روی این درایو نمی‌رود؛ داده‌ی آسان‌دانلود فقط وقتی چیزی بهتر نمانده اجازه دارد بیاید.":
        "Irreplaceable or hard-to-re-download data never goes here; easy-to-re-download data may only arrive when nothing better was left.",
    "دیسک ویندوز": "Windows disk",
    "دیسکی که ویندوز روی آن است آخرین انتخاب برای هر دسته است؛ پارتیشن‌های هم‌دیسک با ویندوز همین قانون را دارند.":
        "The disk Windows boots from is the last choice for every category; partitions sharing that disk follow the same rule.",
    "فضای خالیِ باقی‌مانده (رزرو):": "Free space kept aside (reserve):",
    "این درصد از ظرفیت درایو برای خودش خالی می‌ماند — پیش‌فرض: SSD ۱۵٪، دیسک مکانیکی ۵٪.":
        "This percent of the drive's capacity stays free for the drive itself — default: SSD 15%, spinning disk 5%.",
    "ویندوز": "Windows",
    "مشکوک": "suspect",
    "خارج از استفاده": "out of use",

    # ---- the result page ----
    "✓ چیدمان نهایی شدنی است — ترتیبِ پیشنهادی زیر فقط با فضای خالیِ همین لحظه اجرا می‌شود.":
        "✓ The final layout is achievable — the suggested order below runs on today's free space alone.",
    "✓ چیدمان نهایی شدنی است — همه‌ی دسته‌ها جای درستشان را گرفتند.":
        "✓ The final layout is achievable — every category got its right place.",
    "⚠ اجرای کامل این چیدمان به {0} فضای بیشتر نیاز دارد — کارتِ هر درایو نشان می‌دهد کدام درایو کمبود دارد و کدام دسته‌ها روی آن می‌نشینند.":
        ("⚠ Carrying this layout out fully needs {0} more room — each drive's card shows which drive falls short "
         "and which categories land on it."),
    "⚠ چیدمان کامل نمی‌شود — {0} از عناوین کتابخانه روی هیچ درایو مجازی جا نمی‌شود (جزئیات پایین صفحه).":
        "⚠ The layout cannot be completed — {0} of the library's titles fit on no eligible drive (details at the bottom).",
    "⚠ اما انتقالش فعلاً فضای موقت می‌خواهد: در بن‌بستِ ترتیبِ پیشنهادی، حدود {0} فضای موقت روی {1} لازم است (چیزی را موقتاً آن‌جا بگذار، بقیه را بچین، بعد برگردان).":
        ("⚠ But carrying it out currently wants temporary space: at the suggested order's deadlock, about {0} of temporary room is "
         "needed on {1} (stage something there, carry out the rest, then move it back)."),
    "⚠ اما انتقالش فعلاً فضای موقت می‌خواهد: حدود {0} — و هیچ درایوی الان این‌قدر خالی ندارد.":
        "⚠ But carrying it out currently wants temporary space: about {0} — and no drive has that much free right now.",
    "🎯 درایوها پس از چیدمان": "🎯 The drives after the layout",
    "چیزی برای چیدن پیدا نشد.": "Nothing to lay out was found.",
    # the per-category assignment list — the first section of the result
    "📋 تکلیف هر دسته": "📋 What goes where",
    "هر دسته فقط روی یک درایو می‌نشیند؛ فقط دسته‌هایی که از هر درایو بزرگ‌ترند تقسیم می‌شوند.":
        "Every category sits on ONE drive; only categories bigger than every drive are split.",
    "دسته «{0}» {1} · {2} جابه‌جایی (الان روی {3})":
        "Category “{0}” — {1} · {2} to move (now on {3})",
    "دسته «{0}» {1} · همه‌ی فایل‌هایش همین حالا یک‌جاست":
        "Category “{0}” — {1} · all of its files are already in one place",
    "دسته «{0}» {1}": "Category “{0}” {1}",
    "دسته «{0}» {1} ({2})": "Category “{0}” {1} ({2})",
    "خالی الان: {0}": "Free now: {0}",
    "خالی بعد از خارج کردنِ دسته‌هایی که باید بروند: {0}":
        "Free after the categories that must leave are out: {0}",
    "حجمی که باید بیاید (بدون آنچه از قبل همین‌جاست): {0}":
        "Data that must arrive (minus what is already here): {0}",
    "خالی نهایی: {0}": "Final free: {0}",
    "فاصله‌ی خالی نهایی تا رزرو ({0}): {1}":
        "Final free vs the reserve ({0}): {1}",
    "{0} زیر رزرو": "{0} below the reserve",
    "این درایو همین حالا {0} زیر رزرو است — این چیدمان آن را بدتر نمی‌کند.":
        "This drive is already {0} below its reserve — this layout does not make it worse.",
    "این درایو همین حالا {0} زیر رزرو است — این چیدمان چیزی از فضایش کم نمی‌کند.":
        "This drive is already {0} below its reserve — this layout does not take any more of its space.",
    "دسته «{0}»{1}": "Category “{0}”{1}",
    " ({0} می‌آید)": " ({0} arrives)",
    "📦 از کجا به کجا": "📦 From where to where",
    "چیزی جابه‌جا نمی‌شود — هر دسته همین حالا یک‌جا روی درایو درستش است ✓":
        "Nothing moves — every category is already in one place on its right drive ✓",
    "دسته «{0}»: {1} ⟵ {2} · {3}":
        "Category “{0}”: {2} ⟵ {1} · {3}",
    "مبدأ: {0} — مقصد: {1} — حجم این انتقال: {2}":
        "Source: {0} — destination: {1} — size of this transfer: {2}",
    "🧾 ترتیب پیشنهادی جابه‌جایی دستی":
        "🧾 Suggested order of the manual moves",
    "چیزی برای جابه‌جا کردن نیست ✓": "Nothing to carry over ✓",
    "{0}. دسته «{1}»: از {2} به {3} ({4})":
        "{0}. Category “{1}”: {2} → {3} ({4})",
    "در هر قدم فقط چیزی که همان لحظه در مقصد جا می‌شود منتقل شده — ترتیب با فضای خالیِ واقعیِ همین لحظه شبیه‌سازی شده است.":
        "At every step only what fits in the destination at that moment is carried — the order is simulated against today's real free space.",
    "⚠ ترتیب بالا به بن‌بست می‌رسد: حدود {0} فضای موقت روی {1} لازم است تا جریانِ جابه‌جایی باز شود.":
        "⚠ The order above deadlocks: about {0} of temporary room on {1} would break it open.",
    "⚠ ترتیب بالا به بن‌بست می‌رسد: حدود {0} فضای موقت لازم است — و هیچ درایوی الان این‌قدر خالی ندارد.":
        "⚠ The order above deadlocks: about {0} of temporary room is needed — and no drive has that much free right now.",
    "🚫 آنچه جا نمی‌شود": "🚫 What has no place",
    "دسته «{0}»: {1} روی هیچ درایو مجازی جا نمی‌شود.":
        "Category “{0}”: {1} fits on no eligible drive.",
    "📍 بعد از جابه‌جاییِ دستی": "📍 After the manual move",
    "پوشه‌ها را خودت جابه‌جا کرده‌ای؟ مکان تازه‌شان را این‌جا ثبت کن. اگر کل ریشه جابه‌جا شده، مسیرش عوض می‌شود؛ اگر فقط بخشی از آن، یک ریشه‌ی تازه برای همان دسته اضافه می‌شود — و اطلاعاتِ عنوان‌های جابه‌جاشده (وضعیت تماشا، امتیاز، کاور) به مسیر تازه منتقل می‌شود. بعد از بستن پنجره، کتابخانه دوباره اسکن می‌شود.":
        ("You moved the folders yourself? Register their new places here. If a whole root moved, its path is re-pointed; if only part "
         "of it, a NEW root is added for the same category — and the moved titles' info (watch state, rating, cover) travels to the "
         "new path. Once you close this window, the library is rescanned."),
    "بعد از اینکه خودت پوشه را جابه‌جا کردی، مکان تازه‌اش را انتخاب کن — هیچ فایلی از داخل برنامه جابه‌جا نمی‌شود":
        ("After you have moved the folder yourself, pick its new place — no file is moved from inside the app"),
    "این همان مسیرِ فعلی است — چیزی عوض نشد.": "This is the current path itself — nothing changed.",
    "پوشه‌ی تازه داخل پوشه‌ی فعلی است (یا برعکس) — عنوان‌هایی که بیرونِ آن بمانند از کتابخانه می‌افتند.":
        "The new folder is inside the current one (or the other way around) — titles left outside it will drop out of the library.",
    "ریشه‌ی تازه برای دسته «{0}» ثبت شد: {1}\nریشه‌ی قبلی سر جایش ماند — بخشی که جابه‌جا نشده همان‌جا دیده می‌شود. اطلاعاتِ عنوان‌های جابه‌جاشده به مسیر تازه منتقل شد.":
        ("New root registered for “{0}”: {1}\nThe old root stayed — the part you did not move is still seen there. The moved titles' "
         "info was carried to the new path."),
    "ثبت شد: {0} ← {1}\nاطلاعاتِ عنوان‌های جابه‌جاشده به مسیر تازه منتقل شد.":
        "Registered: {0} ← {1}\nThe moved titles' info was carried to the new path.",
    "{0} عنوان به مسیر تازه منتقل شد.": "{0} titles were carried to the new path.",
}
