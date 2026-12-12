# -*- coding: utf-8 -*-

# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Mohammad Jafari

"""Relocation advisor dialog — three pages around one whole-library answer.

Page 1 (questions): every category is one compact expandable row with the
five answers (the four classic questions + an optional "must be on this
drive" pin). Changing an answer SAVES it but never auto-analyzes — the
primary Analyze button is what runs the whole-library layout.

Drive page: one small settings sheet per physical drive — partitions of the
same disk sit together. Kind (NVMe / SATA SSD / HDD), "use for the library",
"not sure about its health", the reserve percent and the Windows flag come
auto-detected (hwinfo.probe_drive, live — never a persisted per-letter
guess) and stay manually correctable.

Page 2 (result): the final layout — the "📋 What goes where" list first
(one explicit line per category: where it sits now → the ONE drive it must
end up on → the bytes to move), then the per-drive cards with the
four-line space accounting (free now / after the outgoing / what must
arrive / final free and its distance to the reserve), the from→to list,
the suggested manual carrying order (only what fits at each moment; a
deadlock names the temporary space it needs) and the honest deficit.
"Register new location" lives here: a fully-moved root is re-pointed, a
partly-moved one gains a NEW root for the same category, and the moved
titles' info (watch state, rating, cover) travels to the new path via
store.move_item.

All the reasoning lives in advisor.py; this module is only the Qt skin. No
file operation ever happens here — the user moves folders by hand.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea, QSpinBox,
    QStackedWidget, QVBoxLayout, QWidget,
)

import advisor as adv
import os
import qss
from i18n import T, disp_cat
from scanner import fa, human_size
from ui.widgets import open_path

_KIND_CHIP = {"stay": "AdvChipOk", "move": "AdvChipMove",
              "split": "AdvChipMove", "unplaced": "AdvChipNospace",
              "warn": "AdvChipWarn"}
_GOLD = "#e2b648"         # the "this category lands here" segment


class _NoWheelCombo(QComboBox):
    """Combo that ignores the wheel — scrolling the dialog must not flip answers."""

    def wheelEvent(self, e):
        e.ignore()


class _Expander(QWidget):
    """One collapsible row — the compact per-category question sheet."""

    def __init__(self, title, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        self.btn = QPushButton(title)
        self.btn.setCheckable(True)
        self.btn.setObjectName("AdvExpander")
        self.btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn.clicked.connect(self._toggle)
        self.body = QWidget()
        self.body.setVisible(False)
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(12, 4, 12, 8)
        self.body_lay.setSpacing(6)
        v.addWidget(self.btn)
        v.addWidget(self.body)

    def _toggle(self, on):
        self.body.setVisible(on)

    def set_title(self, text):
        self.btn.setText(text)


class _DriveBar(QWidget):
    """Themed usage bar for one drive drawn as it will look AFTER the plan:
    the filled part is used space, the rest free; a gold segment marks the
    bytes that arrive with this layout. Painting follows the layout
    direction, so it fills from the right in the Persian RTL UI."""

    def __init__(self, colors, parent=None):
        super().__init__(parent)
        self._c = colors
        self._used = 0.0          # fraction of the drive used after the plan
        self._mark = 0.0          # fraction taken by the incoming bytes
        self._label = ""
        self.drive_key = ""
        self.setFixedHeight(22)
        self.setMinimumWidth(140)

    def set_data(self, key, total, free_after, incoming=0, label=""):
        total = max(int(total or 0), 1)
        self.drive_key = str(key or "")
        used_after = max(total - max(int(free_after or 0), 0), 0)
        self._used = min(used_after / total, 1.0)
        self._mark = min(max(int(incoming or 0) / total, 0.0), self._used)
        self._label = str(label or "")
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width() - 1, self.height() - 1
        r = QRectF(0, 0, w, h)
        c = self._c
        p.setPen(QPen(QColor(c.get("border2", "#26334a")), 1))
        p.setBrush(QColor(c.get("panel2", "#131b29")))
        p.drawRoundedRect(r, 9, 9)
        rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft

        def seg(frm, ln):
            x = (w - (frm + ln) * w) if rtl else frm * w
            return QRectF(x, 0, ln * w, h)

        if self._used > 0:
            grad = QLinearGradient(0, 0, w, 0)
            grad.setColorAt(0, QColor(c.get("accent", "#3d5af1")))
            grad.setColorAt(1, QColor(c.get("accent2", "#6a5cff")))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad)
            p.save()
            p.setClipRect(seg(0, self._used))
            p.drawRoundedRect(r, 9, 9)
            p.restore()
        if self._mark > 0:
            p.save()
            p.setClipRect(seg(self._used - self._mark, self._mark))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(_GOLD))
            p.drawRoundedRect(r, 9, 9)
            p.restore()
        if self._label:
            p.setPen(QColor(c.get("muted", "#93a1b5")))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self._label)


class AdvisorDialog(QDialog):
    """Read-only relocation advisor — questions page, drive page, result page.

    Answers are saved into the config as they change; the layout runs only
    on the Analyze press. Nothing is moved here — the user does the moves and then
    registers the new locations from the result page."""

    def __init__(self, store, items, parent=None):
        super().__init__(parent)
        self.store = store
        self.items = list(items or [])
        self._rows: dict = {}       # category -> widgets + CatRow list
        self._drives: dict = {}     # drive key -> DriveInfo (refreshed per run)
        self._titles: list = []     # TitleRow list (atomic units for splits)
        self._rows_all: list = []   # the current CatRow map
        self._advices: list = []    # last relayout verdicts
        self._report = adv.LayoutReport()   # last relayout report
        self._last_advice: dict = {}  # category -> target drive (register start)
        self.rescan_needed = False  # a hand-done move was registered
        try:
            self._colors = qss.THEMES.get(store.theme(), qss.THEMES["dark"])
        except Exception:
            self._colors = qss.THEMES["dark"]

        self.setWindowTitle(T("🧭 مشاور جابه‌جایی"))
        self.setMinimumSize(820, 560)
        self.resize(900, 680)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        self._stack = QStackedWidget()
        lay.addWidget(self._stack, 1)
        self.page_q = self._make_questions_page()
        self.page_d = self._make_drives_page()
        self.page_r = self._make_result_page()
        self._stack.addWidget(self.page_q)
        self._stack.addWidget(self.page_d)
        self._stack.addWidget(self.page_r)

        self.rebuild()

    # ------------------------------------------------------------ scaffolding
    @staticmethod
    def _page(host_layout) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(8)
        v.setContentsMargins(0, 0, 0, 0)
        host_layout.addWidget(w)
        return w

    def _make_questions_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)
        intro = QLabel(T(
            "این پنجره فقط می‌خواند و پیشنهاد می‌دهد — هیچ فایلی جابه‌جا یا حذف "
            "نمی‌شود. تو به هر دسته می‌گویی چه می‌خواهی، «تحلیل» را می‌زنی و "
            "برنامه بهترین چیدمانِ نهایی همه‌ی دسته‌ها را روی پارتیشن‌ها نشان "
            "می‌دهد: هر دسته کجا باید باشد و برای رسیدن به آن چقدر فضا لازم "
            "است. هر دسته‌ای که روی چند درایو پخش است، در چیدمان نهایی "
            "یک‌جا می‌شود؛ فقط دسته‌های بزرگ‌تر از هر درایو تقسیم می‌شوند. "
            "بعد خودت پوشه‌ها را جابه‌جا می‌کنی و با «📍 مکان تازه را ثبت "
            "کن» مسیرهای تازه را معرفی می‌کنی؛ وضعیت تماشا و اطلاعاتِ "
            "عنوان‌ها حفظ می‌شود."))
        intro.setWordWrap(True)
        v.addWidget(intro)

        self._q_scroll = QScrollArea()
        self._q_scroll.setWidgetResizable(True)
        self._q_host = QWidget()
        self._q_vbox = QVBoxLayout(self._q_host)
        self._q_vbox.setSpacing(6)
        self._q_scroll.setWidget(self._q_host)
        v.addWidget(self._q_scroll, 1)

        btns = QHBoxLayout()
        btn_drives = QPushButton(T("⚙ درایوها"))
        btn_drives.setObjectName("FlatBtn")
        btn_drives.setToolTip(T(
            "نوع هر دیسک (NVMe / SSD ساتا / HDD)، دیسک ویندوز، سلامت، رزرو و "
            "این‌که برای کتابخانه استفاده شود یا نه — با تشخیص خودکار و قابل "
            "اصلاح"))
        btn_drives.clicked.connect(lambda: self._open_drives_page())
        self.btn_analyze = QPushButton(T("🔍 تحلیل"))
        self.btn_analyze.setObjectName("PrimaryBtn")
        self.btn_analyze.setToolTip(T(
            "بهترین چیدمانِ نهایی همه‌ی دسته‌ها را حساب می‌کند — صفحه‌ی نتیجه"))
        self.btn_analyze.clicked.connect(self._analyze)
        btn_close = QPushButton(T("بستن"))
        btn_close.clicked.connect(self.accept)
        btns.addWidget(btn_drives)
        btns.addStretch(1)
        btns.addWidget(self.btn_analyze)
        btns.addWidget(btn_close)
        v.addLayout(btns)
        return page

    def _make_drives_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)
        note = QLabel(T(
            "برای هر دیسک: نوع (با تشخیص خودکار)، این‌که ویندوز روی آن است، "
            "این‌که برای کتابخانه استفاده شود، سلامتش، و فضایی که باید خالی "
            "بماند. دو پارتیشنِ یک دیسک کنار هم نشان داده می‌شوند. هر چیزی "
            "را که دقیق نیست، خودت اصلاح کن — «نامشخص» حدس نمی‌زند."))
        note.setWordWrap(True)
        v.addWidget(note)
        self._d_scroll = QScrollArea()
        self._d_scroll.setWidgetResizable(True)
        self._d_host = QWidget()
        self._d_vbox = QVBoxLayout(self._d_host)
        self._d_vbox.setSpacing(6)
        self._d_scroll.setWidget(self._d_host)
        v.addWidget(self._d_scroll, 1)
        btns = QHBoxLayout()
        back = QPushButton(T("← بازگشت به سؤال‌ها"))
        back.setObjectName("FlatBtn")
        back.clicked.connect(lambda: self._stack.setCurrentWidget(self.page_q))
        btns.addStretch(1)
        btns.addWidget(back)
        v.addLayout(btns)
        return page

    def _make_result_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(8)
        self._verdict = QLabel()
        self._verdict.setWordWrap(True)
        v.addWidget(self._verdict)
        self._temp_note = QLabel()
        self._temp_note.setWordWrap(True)
        self._temp_note.setObjectName("AdvVerdictWarn")
        self._temp_note.hide()
        v.addWidget(self._temp_note)
        self._r_scroll = QScrollArea()
        self._r_scroll.setWidgetResizable(True)
        self._r_host = QWidget()
        self._r_vbox = QVBoxLayout(self._r_host)
        self._r_vbox.setSpacing(10)
        self._r_scroll.setWidget(self._r_host)
        v.addWidget(self._r_scroll, 1)
        btns = QHBoxLayout()
        back = QPushButton(T("← بازگشت و تغییر پاسخ‌ها"))
        back.setObjectName("FlatBtn")
        back.clicked.connect(lambda: self._stack.setCurrentWidget(self.page_q))
        btns.addWidget(back)
        btns.addStretch(1)
        btn_close = QPushButton(T("بستن"))
        btn_close.setObjectName("PrimaryBtn")
        btn_close.clicked.connect(self.accept)
        btns.addWidget(btn_close)
        v.addLayout(btns)
        return page

    # ------------------------------------------------------------ questions
    def _questions(self):
        """The four answers + the optional pin, rebuilt per call so the texts
        follow the language."""
        return (
            ("replace", T("اگر پاک شود چه می‌شود؟"), (
                ("irreplaceable", T("جایگزین‌ناپذیر")),
                ("hard", T("دانلود دوباره‌اش سخت است")),
                ("easy", T("دانلود دوباره‌اش آسان است")),
            )),
            ("speed", T("سرعت چقدر مهم است؟"), (
                ("high", T("خیلی مهم است")),
                ("normal", T("معمولی")),
                ("any", T("مهم نیست")),
            )),
            ("usage", T("چند وقت یک‌بار استفاده می‌شود؟"), (
                ("frequent", T("زیاد")),
                ("sometimes", T("گاهی")),
                ("archive", T("تقریباً آرشیو")),
            )),
            ("depends", T("برنامه‌ی دیگری به مسیرش وابسته است؟"), (
                ("no", T("نه")),
                ("yes", T("بله")),
                ("unknown", T("نمی‌دانم")),
            )),
        )

    def _pin_options(self):
        """The "must it be on this drive?" answer — automatic by default; the
        user's pick outranks every automatic rule."""
        out = [("", T("خودکار"))]
        for k in sorted(self._drives):
            d = self._drives[k]
            kind = {"nvme": "NVMe", "sata": T("SSD ساتا"),
                    "hdd": T("دیسک مکانیکی (HDD)")}.get(d.kind, T("نامشخص"))
            out.append((k, T("{0} ({1})").format(adv.drive_label(k), kind)))
        return out

    def rebuild(self):
        """Fresh map + compact question rows + fresh drive sheet. Cheap:
        sizes come from the scanned library, drives are one disk_usage call
        per unique drive, and the layout itself runs only on the Analyze press."""
        self._rows_all = adv.cat_rows(self.store, self.items)
        self._titles = adv.cat_titles(self.store, self.items)
        self._drives = adv.all_drives({r.root for r in self._rows_all})
        adv.apply_drive_settings(self._drives, self.store.advisor_drives())
        self._build_questions()
        self._build_drives()
        self._stack.setCurrentWidget(self.page_q)

    def _build_questions(self):
        while self._q_vbox.count():
            item = self._q_vbox.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)   # out of the paint tree right now
                w.deleteLater()
        self._rows = {}
        self._last_advice = {}
        roots = self.store.roots() or []
        if not roots:
            empty = QLabel(T("هنوز مسیری ثبت نشده — از «⚙ تنظیمات» یک مسیر اضافه کن."))
            empty.setWordWrap(True)
            self._q_vbox.addWidget(empty)
            self._q_vbox.addStretch(1)
            return
        if not self.items:
            note = QLabel(T("برای دیدن حجم‌ها و تعداد عنوان‌ها، اول «🔄 اسکن مجدد» را بزن."))
            note.setWordWrap(True)
            self._q_vbox.addWidget(note)

        saved = self.store.advisor_profiles()
        grouped: dict = {}
        for r in self._rows_all:
            grouped.setdefault(r.category, []).append(r)
        for cat, crows in grouped.items():
            self._q_vbox.addWidget(self._group(cat, crows, saved))
        self._q_vbox.addStretch(1)

    def _group(self, cat, crows, saved):
        saved_prof = saved.get(cat) if isinstance(saved.get(cat), dict) else None
        base = adv.Profile.from_dict(saved_prof or {}) \
            if saved_prof else adv.guess_profile(cat)
        total = sum(r.size for r in crows)
        drives = sorted({r.drive for r in crows if r.drive})
        where = "، ".join(adv.drive_label(k) for k in drives) or "؟"
        head = T("{0} — {1} عنوان · {2} · روی {3}").format(
            disp_cat(cat), fa(sum(r.items for r in crows)),
            human_size(total), where)
        exp = _Expander(head)
        form_host = QWidget()
        grid = QGridLayout(form_host)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)

        entry = {"rows": crows, "combos": {}, "expander": exp}
        for i, (key, qtext, opts) in enumerate(self._questions()):
            grid.addWidget(QLabel(qtext), i, 0)
            combo = _NoWheelCombo()
            for val, label in opts:
                combo.addItem(label, val)
            cur = getattr(base, key, opts[0][0])
            idx = combo.findData(cur)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
            combo.currentIndexChanged.connect(self._save_profiles)
            grid.addWidget(combo, i, 1)
            entry["combos"][key] = combo
        pin_lbl = QLabel(T("حتماً روی این درایو باشد؟"))
        pin_lbl.setToolTip(T(
            "اختیاری — انتخابِ تو از قانون‌های خودکار بالاتر است. پیش‌فرض: "
            "خودکار، یعنی مشاور خودش بهترین درایو را انتخاب می‌کند."))
        grid.addWidget(pin_lbl, 4, 0)
        pin = _NoWheelCombo()
        for val, label in self._pin_options():
            pin.addItem(label, val)
        idx = pin.findData(base.pin or "")
        pin.setCurrentIndex(idx if idx >= 0 else 0)
        pin.currentIndexChanged.connect(self._save_profiles)
        grid.addWidget(pin, 4, 1)
        entry["combos"]["pin"] = pin
        exp.body_lay.addWidget(form_host)
        self._rows[cat] = entry
        return exp

    def _read_profiles(self) -> dict:
        profiles = {}
        for cat, entry in self._rows.items():
            p = adv.Profile()
            for key, combo in entry["combos"].items():
                setattr(p, key, str(combo.currentData() or ""))
            profiles[cat] = p.as_dict()
        return profiles

    def _save_profiles(self, *_a):
        """Collect the answers and store them — deliberately WITHOUT running
        the layout: the user presses Analyze when they want the answer."""
        try:
            self.store.set_advisor_profiles(self._read_profiles())
        except Exception:
            pass

    def _collect_profiles(self) -> dict:
        self._save_profiles()
        return self._read_profiles()

    # ------------------------------------------------------------ drive sheet
    def _open_drives_page(self):
        self._drives = adv.all_drives({r.root for r in self._rows_all})
        adv.apply_drive_settings(self._drives, self.store.advisor_drives())
        self._build_drives()
        self._stack.setCurrentWidget(self.page_d)

    def _build_drives(self):
        while self._d_vbox.count():
            item = self._d_vbox.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)   # out of the paint tree right now
                w.deleteLater()
        saved = self.store.advisor_drives()
        keys = sorted(self._drives,
                      key=lambda k: (self._drives[k].disk is None,
                                     self._drives[k].disk
                                     if self._drives[k].disk is not None else 0,
                                     k))
        by_disk: dict = {}
        for k in keys:
            d = self._drives[k]
            by_disk.setdefault(("n", d.disk) if d.disk is not None
                               else ("u", k), []).append(k)
        order = sorted(by_disk, key=lambda g: (g[0] == "u", g[0], g[1]))
        for g in order:
            keys_g = by_disk[g]
            d0 = self._drives[keys_g[0]]
            if g[0] == "n":
                title = T("دیسک فیزیکی شماره‌ی {0}").format(fa(d0.disk))
                if d0.windows:
                    title += T(" — ویندوز")
            else:
                title = T("دیسک فیزیکی: نامشخص")
            box = QGroupBox(title)
            v = QVBoxLayout(box)
            v.setSpacing(6)
            for k in keys_g:
                v.addWidget(self._drive_row(k, saved))
            self._d_vbox.addWidget(box)
        self._d_vbox.addStretch(1)

    def _drive_row(self, key, saved):
        d = self._drives[key]
        s = saved.get(key) if isinstance(saved.get(key), dict) else {}
        kind_names = {"nvme": "NVMe", "sata": T("SSD ساتا"),
                      "hdd": T("دیسک مکانیکی (HDD)"), "unknown": T("نامشخص")}
        detected = kind_names.get(d.kind, T("نامشخص"))
        head = QLabel("💾 " + T("{0} — {1} از {2} خالی")
                      .format(adv.drive_label(key), human_size(d.free),
                              human_size(d.total)))
        head.setObjectName("AdvReportLine")
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        v.addWidget(head)

        kind_combo = _NoWheelCombo()
        kind_combo.addItem(T("خودکار ({0})").format(detected), "")
        for kk in ("nvme", "sata", "hdd", "unknown"):
            kind_combo.addItem(kind_names[kk], kk)
        cur = str(s.get("kind") or "")
        idx = kind_combo.findData(cur)
        kind_combo.setCurrentIndex(idx if idx >= 0 else 0)
        lbl = QLabel(T("نوع:"))
        lbl.setToolTip(T("اگر تشخیص ممکن نبود «نامشخص» نشان داده می‌شود — "
                         "خودت اصلاحش کن. این مقدار از کش ذخیره‌شده خوانده "
                         "نمی‌شود؛ هر بار زنده تشخیص داده می‌شود."))
        kind_row = QHBoxLayout()
        kind_row.setSpacing(10)
        kind_row.addWidget(lbl)
        kind_row.addWidget(kind_combo)
        use = QCheckBox(T("برای کتابخانه استفاده شود"))
        use.setChecked(bool(s.get("use", True)))
        kind_row.addWidget(use)
        kind_row.addStretch(1)
        v.addLayout(kind_row)

        suspect = QCheckBox(T("به سلامتش اطمینان ندارم"))
        suspect.setChecked(bool(s.get("suspect", False)))
        suspect.setToolTip(T("داده‌ی جایگزین‌ناپذیر یا سخت‌دانلود روی این "
                             "درایو نمی‌رود؛ داده‌ی آسان‌دانلود فقط وقتی "
                             "چیزی بهتر نمانده اجازه دارد بیاید."))
        win = QCheckBox(T("دیسک ویندوز"))
        win.setChecked(bool(s.get("windows", d.windows)))
        win.setToolTip(T("دیسکی که ویندوز روی آن است آخرین انتخاب برای هر "
                         "دسته است؛ پارتیشن‌های هم‌دیسک با ویندوز همین "
                         "قانون را دارند."))
        flags_row = QHBoxLayout()
        flags_row.setSpacing(10)
        flags_row.addWidget(suspect)
        flags_row.addWidget(win)
        badge = QLabel(self._drive_badges(d, s))
        badge.setObjectName("AdvMeta")
        flags_row.addWidget(badge, 1)
        v.addLayout(flags_row)

        res_lbl = QLabel(T("فضای خالیِ باقی‌مانده (رزرو):"))
        res = QSpinBox()
        res.setRange(0, 100)
        res.setSuffix("٪")
        default_pct = adv.SSD_RESERVE_PCT if d.kind in ("nvme", "sata") \
            else adv.HDD_RESERVE_PCT
        res.setValue(int(round(float(s.get("reserve_pct", default_pct)))))
        res.setToolTip(T("این درصد از ظرفیت درایو برای خودش خالی می‌ماند — "
                         "پیش‌فرض: SSD ۱۵٪، دیسک مکانیکی ۵٪."))
        res_row = QHBoxLayout()
        res_row.setSpacing(10)
        res_row.addWidget(res_lbl)
        res_row.addWidget(res)
        res_row.addStretch(1)
        v.addLayout(res_row)

        def _save(*_a):
            st = {"kind": str(kind_combo.currentData() or ""),
                  "use": use.isChecked(),
                  "suspect": suspect.isChecked(),
                  "reserve_pct": int(res.value()),
                  "windows": win.isChecked()}
            saved_all = dict(self.store.advisor_drives())
            saved_all[key] = st
            try:
                self.store.set_advisor_drives(saved_all)
            except Exception:
                pass

        for sig in (kind_combo.currentIndexChanged, use.toggled,
                    suspect.toggled, win.toggled, res.valueChanged):
            sig.connect(_save)
        return w

    def _drive_badges(self, d, s) -> str:
        bits = []
        if d.disk is not None:
            bits.append(T("دیسک فیزیکی {0}").format(fa(d.disk)))
        if bool(s.get("windows", d.windows)):
            bits.append(T("ویندوز"))
        if bool(s.get("suspect", False)):
            bits.append(T("مشکوک"))
        if not bool(s.get("use", True)):
            bits.append(T("خارج از استفاده"))
        bits.append({"nvme": "NVMe", "sata": T("SSD ساتا"),
                     "hdd": T("دیسک مکانیکی (HDD)")}.get(
                         str(s.get("kind") or "") or d.kind, T("نامشخص")))
        return " · ".join(bits)

    # ------------------------------------------------------------ analyze
    def _analyze(self):
        """Collect answers -> whole-library final layout -> result page."""
        profiles = self._collect_profiles()
        self._rows_all = adv.cat_rows(self.store, self.items)
        self._titles = adv.cat_titles(self.store, self.items)
        self._drives = adv.all_drives({r.root for r in self._rows_all})
        adv.apply_drive_settings(self._drives, self.store.advisor_drives())
        self._advices, self._report = adv.relayout(
            self._rows_all, self._titles, self._drives, profiles)
        self._last_advice = {a.category: a.target for a in self._advices
                             if a.kind in ("move", "stay") and a.target}
        self._render_result()
        self._stack.setCurrentWidget(self.page_r)

    # ------------------------------------------------------------ result
    def _kind_name(self, d) -> str:
        return {"nvme": "NVMe", "sata": T("SSD ساتا"),
                "hdd": T("دیسک مکانیکی (HDD)")}.get(d.kind, T("نامشخص"))

    def _render_result(self):
        report = self._report
        while self._r_vbox.count():
            item = self._r_vbox.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)   # out of the paint tree right now
                w.deleteLater()
        self._verdict.setObjectName("AdvVerdictOk" if report.feasible
                                    else "AdvVerdictWarn")
        st = self._verdict.style()
        st.unpolish(self._verdict)
        st.polish(self._verdict)
        if report.feasible and not report.stuck:
            self._verdict.setText(T("✓ چیدمان نهایی شدنی است — ترتیبِ "
                                    "پیشنهادی زیر فقط با فضای خالیِ همین "
                                    "لحظه اجرا می‌شود."))
        elif report.feasible:
            self._verdict.setText(T("✓ چیدمان نهایی شدنی است — همه‌ی دسته‌ها "
                                    "جای درستشان را گرفتند."))
        else:
            self._verdict.setText(T("⚠ چیدمان کامل نمی‌شود — {0} از عناوین "
                                    "کتابخانه روی هیچ درایو مجازی جا "
                                    "نمی‌شود (جزئیات پایین صفحه).")
                                  .format(human_size(report.deficit)))
        # the two messages stay SEPARATE: feasibility above, temporary
        # space for the carrying order here
        if report.stuck and report.feasible:
            if report.temp_drive:
                self._temp_note.setText(T(
                    "⚠ اما انتقالش فعلاً فضای موقت می‌خواهد: در بن‌بستِ "
                    "ترتیبِ پیشنهادی، حدود {0} فضای موقت روی {1} لازم است "
                    "(چیزی را موقتاً آن‌جا بگذار، بقیه را بچین، بعد برگردان).")
                    .format(human_size(report.temp_needed),
                            adv.drive_label(report.temp_drive)))
            else:
                self._temp_note.setText(T(
                    "⚠ اما انتقالش فعلاً فضای موقت می‌خواهد: حدود {0} — و "
                    "هیچ درایوی الان این‌قدر خالی ندارد.")
                    .format(human_size(report.temp_needed)))
            self._temp_note.show()
        else:
            self._temp_note.hide()

        self._assignment_section()
        self._drive_cards(report)
        self._from_to_section(report)
        self._order_section(report)
        if report.deficit > 0:
            self._deficit_section(report)
        self._register_section()
        self._r_vbox.addStretch(1)

    def _assignment_section(self):
        """The FIRST thing the result page shows: one explicit line per
        category — where it sits now, and the ONE drive it must end up on
        (or the honest "cannot be one place" verdict)."""
        title = QLabel(T("📋 تکلیف هر دسته"))
        title.setObjectName("AdvSectionTitle")
        self._r_vbox.addWidget(title)
        note = QLabel(T("هر دسته فقط روی یک درایو می‌نشیند؛ فقط دسته‌هایی "
                        "که از هر درایو بزرگ‌ترند تقسیم می‌شوند."))
        note.setObjectName("AdvMeta")
        note.setWordWrap(True)
        self._r_vbox.addWidget(note)
        if not self._advices:
            self._r_vbox.addWidget(QLabel(T("چیزی برای چیدن پیدا نشد.")))
            return
        cur: dict = {}
        for r in self._rows_all:
            if r.drive and r.size > 0:
                cur.setdefault(r.category, set()).add(r.drive)
        for a in self._advices:
            srcs = "، ".join(adv.drive_label(k)
                             for k in sorted(cur.get(a.category, ())))
            if a.kind == "move":
                line = T("دسته «{0}» {1} · {2} جابه‌جایی (الان روی {3})")
                text = line.format(disp_cat(a.category), a.chip,
                                   human_size(sum(int(v)
                                                  for v in a.lands.values())),
                                   srcs or "؟")
            elif a.kind == "stay":
                text = T("دسته «{0}» {1} · همه‌ی فایل‌هایش همین حالا "
                         "یک‌جاست").format(disp_cat(a.category), a.chip)
            elif a.kind == "split":
                text = T("دسته «{0}» {1}").format(disp_cat(a.category),
                                                    a.chip)
            elif a.kind == "unplaced":
                text = T("دسته «{0}» {1} ({2})").format(
                    disp_cat(a.category), a.chip, human_size(a.deficit))
            else:
                first = a.reasons[0] if a.reasons else ""
                text = T("دسته «{0}» {1}").format(disp_cat(a.category),
                                                    first)
            lbl = QLabel(text)
            lbl.setWordWrap(True)
            lbl.setObjectName("AdvReportLine")
            if a.reasons:
                lbl.setToolTip("\n".join(a.reasons))
            self._r_vbox.addWidget(lbl)

    def _drive_cards(self, report):
        title = QLabel(T("🎯 درایوها پس از چیدمان"))
        title.setObjectName("AdvSectionTitle")
        self._r_vbox.addWidget(title)
        if not report.plans:
            self._r_vbox.addWidget(QLabel(T("چیزی برای چیدن پیدا نشد.")))
            return
        for key in sorted(report.plans):
            plan = report.plans[key]
            info = self._drives.get(key)
            box = QGroupBox("💾 " + adv.drive_label(key))
            v = QVBoxLayout(box)
            v.setSpacing(4)
            head_bits = []
            if info is not None:
                head_bits.append(self._kind_name(info))
                if info.disk is not None:
                    head_bits.append(T("دیسک فیزیکی {0}").format(fa(info.disk)))
                if info.windows:
                    head_bits.append(T("ویندوز"))
                if info.suspect:
                    head_bits.append(T("مشکوک"))
                if not info.use:
                    head_bits.append(T("خارج از استفاده"))
            meta = QLabel(" · ".join(head_bits))
            meta.setObjectName("AdvMeta")
            v.addWidget(meta)
            for line in (
                    T("خالی الان: {0}").format(human_size(plan.free_now)),
                    T("خالی بعد از خارج کردنِ دسته‌هایی که باید بروند: {0}")
                    .format(human_size(plan.free_after_out)),
                    T("حجمی که باید بیاید (بدون آنچه از قبل همین‌جاست): {0}")
                    .format(human_size(plan.incoming)),
                    T("خالی نهایی: {0}").format(human_size(plan.free_final))):
                lbl = QLabel(line)
                lbl.setObjectName("AdvReportLine")
                lbl.setWordWrap(True)
                v.addWidget(lbl)
            gap_line = T("فاصله‌ی خالی نهایی تا رزرو ({0}): {1}").format(
                human_size(plan.reserve),
                human_size(plan.reserve_gap)
                if plan.reserve_gap >= 0 else
                T("{0} زیر رزرو").format(human_size(-plan.reserve_gap)))
            gap = QLabel(gap_line)
            gap.setWordWrap(True)
            gap.setObjectName("AdvStatOk" if plan.reserve_gap >= 0
                              else "AdvStatWarn")
            v.addWidget(gap)
            if info is not None and info.total:
                bar = _DriveBar(self._colors)
                bar.set_data(key, info.total, plan.free_final, plan.incoming)
                if plan.incoming:
                    bar.setToolTip(T("حجمِ دسته‌هایی که به این درایو می‌آیند: {0}")
                                   .format(human_size(plan.incoming)))
                v.addWidget(bar)
            for cat, note, inc in plan.cats:
                extra = T(" ({0} می‌آید)").format(human_size(inc)) if inc else ""
                line = QLabel("• " + T("دسته «{0}»{1}").format(
                    disp_cat(cat), extra) + " — " + note)
                line.setWordWrap(True)
                line.setObjectName("AdvReportLine")
                v.addWidget(line)
            if plan.outgoing and not plan.incoming:
                freed = QLabel(T("با اجرای طرح حدود {0} از این درایو آزاد "
                                 "می‌شود.").format(human_size(plan.outgoing)))
                freed.setWordWrap(True)
                v.addWidget(freed)
            self._r_vbox.addWidget(box)

    def _from_to_section(self, report):
        title = QLabel(T("📦 از کجا به کجا"))
        title.setObjectName("AdvSectionTitle")
        self._r_vbox.addWidget(title)
        if not report.moves:
            lbl = QLabel(T("چیزی جابه‌جا نمی‌شود — هر دسته همین حالا یک‌جا "
                           "روی درایو درستش است ✓"))
            lbl.setObjectName("AdvStatOk")
            self._r_vbox.addWidget(lbl)
            return
        for m in report.moves:
            row = QLabel(T("دسته «{0}»: {1} ⟵ {2} · {3}").format(
                disp_cat(m.category), adv.drive_label(m.src),
                adv.drive_label(m.dst), human_size(m.size)))
            row.setWordWrap(True)
            row.setObjectName("AdvReportLine")
            row.setToolTip(T("مبدأ: {0} — مقصد: {1} — حجم این انتقال: {2}")
                           .format(adv.drive_label(m.src),
                                   adv.drive_label(m.dst),
                                   human_size(m.size)))
            self._r_vbox.addWidget(row)

    def _order_section(self, report):
        title = QLabel(T("🧾 ترتیب پیشنهادی جابه‌جایی دستی"))
        title.setObjectName("AdvSectionTitle")
        self._r_vbox.addWidget(title)
        if not report.order:
            lbl = QLabel(T("چیزی برای جابه‌جا کردن نیست ✓"))
            lbl.setObjectName("AdvStatOk")
            self._r_vbox.addWidget(lbl)
            return
        for i, m in enumerate(report.order, 1):
            lbl = QLabel(T("{0}. دسته «{1}»: از {2} به {3} ({4})").format(
                fa(i), disp_cat(m.category), adv.drive_label(m.src),
                adv.drive_label(m.dst), human_size(m.size)))
            lbl.setWordWrap(True)
            lbl.setObjectName("AdvReportLine")
            self._r_vbox.addWidget(lbl)
        note = QLabel(T("در هر قدم فقط چیزی که همان لحظه در مقصد جا می‌شود "
                        "منتقل شده — ترتیب با فضای خالیِ واقعیِ همین لحظه "
                        "شبیه‌سازی شده است."))
        note.setObjectName("AdvMeta")
        note.setWordWrap(True)
        self._r_vbox.addWidget(note)
        if report.stuck:
            if report.temp_drive:
                lbl = QLabel(T("⚠ ترتیب بالا به بن‌بست می‌رسد: حدود {0} فضای "
                               "موقت روی {1} لازم است تا جریانِ جابه‌جایی "
                               "باز شود.").format(
                                   human_size(report.temp_needed),
                                   adv.drive_label(report.temp_drive)))
            else:
                lbl = QLabel(T("⚠ ترتیب بالا به بن‌بست می‌رسد: حدود {0} فضای "
                               "موقت لازم است — و هیچ درایوی الان این‌قدر "
                               "خالی ندارد.").format(
                                   human_size(report.temp_needed)))
            lbl.setObjectName("AdvStatWarn")
            lbl.setWordWrap(True)
            self._r_vbox.addWidget(lbl)

    def _deficit_section(self, report):
        title = QLabel(T("🚫 آنچه جا نمی‌شود"))
        title.setObjectName("AdvSectionTitle")
        self._r_vbox.addWidget(title)
        for cat, bytes_, rule in report.deficit_cats:
            lbl = QLabel(T("دسته «{0}»: {1} روی هیچ درایو مجازی جا نمی‌شود.")
                         .format(disp_cat(cat), human_size(bytes_)))
            lbl.setWordWrap(True)
            lbl.setObjectName("AdvStatWarn")
            self._r_vbox.addWidget(lbl)
            if rule:
                text = adv._blocked_text(rule)
                if text:
                    r = QLabel("· " + text)
                    r.setObjectName("AdvMeta")
                    r.setWordWrap(True)
                    self._r_vbox.addWidget(r)

    def _register_section(self):
        title = QLabel(T("📍 بعد از جابه‌جاییِ دستی"))
        title.setObjectName("AdvSectionTitle")
        self._r_vbox.addWidget(title)
        note = QLabel(T(
            "پوشه‌ها را خودت جابه‌جا کرده‌ای؟ مکان تازه‌شان را این‌جا ثبت کن. "
            "اگر کل ریشه جابه‌جا شده، مسیرش عوض می‌شود؛ اگر فقط بخشی از آن، "
            "یک ریشه‌ی تازه برای همان دسته اضافه می‌شود — و اطلاعاتِ "
            "عنوان‌های جابه‌جاشده (وضعیت تماشا، امتیاز، کاور) به مسیر تازه "
            "منتقل می‌شود. بعد از بستن پنجره، کتابخانه دوباره اسکن "
            "می‌شود."))
        note.setObjectName("AdvMeta")
        note.setWordWrap(True)
        self._r_vbox.addWidget(note)
        for r in self._rows_all:
            h = QHBoxLayout()
            h.setSpacing(6)
            lbl = QLabel("📂 " + r.root)
            lbl.setToolTip(r.root)
            h.addWidget(lbl, 1)
            btn_open = QPushButton(T("📂 باز کردن"))
            btn_open.setObjectName("FlatBtn")
            btn_open.setToolTip(r.root)
            btn_open.clicked.connect(lambda _c=False, p=r.root: open_path(p))
            h.addWidget(btn_open)
            btn = QPushButton(T("📍 مکان تازه را ثبت کن"))
            btn.setObjectName("FlatBtn")
            btn.setToolTip(T(
                "بعد از اینکه خودت پوشه را جابه‌جا کردی، مکان تازه‌اش را "
                "انتخاب کن — هیچ فایلی از داخل برنامه جابه‌جا نمی‌شود"))
            btn.clicked.connect(lambda _c=False, row=r: self._register_moved(row))
            h.addWidget(btn)
            host = QWidget()
            host.setLayout(h)
            self._r_vbox.addWidget(host)

    # ------------------------------------------------- user moved it by hand
    def _register_moved(self, r):
        """The user moved this root's folder (or part of it) by hand — record
        the new place and carry the moved titles' info over. Only stored
        paths and the app's own database change here; the files were already
        moved by the user (that is the read-only contract). Afterwards the
        library needs one rescan to see the titles under the new path."""
        start = self._last_advice.get(r.category) or ""
        start = (start + "\\") if start.endswith(":") else start
        if not start:
            start = r.root
        new = QFileDialog.getExistingDirectory(
            self, T("پوشه‌ی تازه‌ی «{0}» را انتخاب کن").format(disp_cat(r.category)),
            start)
        if not new:
            return
        partial = os.path.isdir(r.root)   # old root still there -> only a part moved
        roots = self.store.roots() or []
        if partial:
            # the old root stays registered — a NEW root joins the category
            others = [str(x.get("path") or "") for x in roots]
        else:
            # a full move re-points every root sitting at the old path
            others = [str(x.get("path") or "") for x in roots
                      if not adv.same_path(x.get("path"), r.root)]
        blockers, warns = adv.root_move_check(r.root, new, others)
        if blockers:
            msgs = {
                "missing": T("این مسیر پیدا نشد."),
                "not_dir": T("این مسیر پوشه نیست."),
                "same": T("این همان مسیرِ فعلی است — چیزی عوض نشد."),
                "duplicate": T("این مسیر قبلاً برای یک ریشه‌ی دیگر ثبت شده — "
                               "یک پوشه نمی‌تواند دو ریشه باشد."),
            }
            QMessageBox.warning(self, T("🧭 مشاور جابه‌جایی"),
                                "\n".join(msgs.get(b, b) for b in blockers))
            return
        warn_msgs = {
            "empty": T("پوشه‌ی انتخاب‌شده خالی است — مطمئنی همان پوشه‌ی "
                       "جابه‌جا شده را انتخاب کرده‌ای؟"),
            "nested": T("پوشه‌ی تازه داخل پوشه‌ی فعلی است (یا برعکس) — "
                        "عنوان‌هایی که بیرونِ آن بمانند از کتابخانه می‌افتند."),
        }
        texts = [warn_msgs[w] for w in warns if w in warn_msgs]
        if texts and QMessageBox.question(
                self, T("🧭 مشاور جابه‌جایی"),
                "\n".join(texts)) != QMessageBox.StandardButton.Yes:
            return
        if partial:
            roots.append({"path": new, "category": r.category})
            done = T("ریشه‌ی تازه برای دسته «{0}» ثبت شد: {1}\nریشه‌ی قبلی "
                     "سر جایش ماند — بخشی که جابه‌جا نشده همان‌جا دیده "
                     "می‌شود. اطلاعاتِ عنوان‌های جابه‌جاشده به مسیر تازه "
                     "منتقل شد.").format(disp_cat(r.category), new)
        else:
            changed = 0
            for rd in roots:
                if adv.same_path(rd.get("path"), r.root):
                    rd["path"] = new
                    changed += 1
            if not changed:
                QMessageBox.warning(self, T("🧭 مشاور جابه‌جایی"),
                                    T("این ریشه در تنظیمات پیدا نشد — "
                                      "«⚙ تنظیمات» را باز کن و مسیر را "
                                      "همان‌جا عوض کن."))
                return
            done = T("ثبت شد: {0} ← {1}\nاطلاعاتِ عنوان‌های جابه‌جاشده به "
                     "مسیر تازه منتقل شد.").format(r.root, new)
        moved = self._transfer_meta(r.root, new)
        self.store.set_roots(roots)
        self.rescan_needed = True
        if moved:
            done += "\n" + T("{0} عنوان به مسیر تازه منتقل شد.").format(fa(moved))
        QMessageBox.information(self, T("🧭 مشاور جابه‌جایی"), done)
        self.rebuild()
        self._analyze()          # the map changed — refresh the result page

    def _transfer_meta(self, old_root, new_root) -> int:
        """Carry the stored info of titles that really moved (watch state,
        rating, cover, …) to the new path. Watch keys are relative to the
        title folder, so a moved title keeps everything once its meta entry
        sits at the new path. Nothing on disk is touched here."""
        moved = 0
        try:
            for it in self.items:
                p = str(getattr(it, "path", "") or "")
                if not p or not adv.under_root(p, old_root):
                    continue
                if os.path.exists(p):
                    continue          # still at the old place — did not move
                rel = os.path.relpath(os.path.normpath(p),
                                      os.path.normpath(old_root))
                newp = os.path.normpath(os.path.join(new_root, rel))
                if os.path.exists(newp) and self.store.move_item(p, newp):
                    moved += 1
        except Exception:
            pass
        return moved
