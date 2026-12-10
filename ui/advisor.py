# -*- coding: utf-8 -*-

# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Mohammad Jafari

"""Relocation advisor dialog (stage 1 — read-only).

Renders the current category map, the four per-category questions and the
resulting suggestions. All the actual reasoning lives in advisor.py; this
module is only the Qt skin around it. No file operation happens here —
the "open folder" buttons only show the folders in the system file manager;
the user does the real move and then updates the root path in Settings.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout,
    QLabel, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

import advisor as adv
from i18n import T, disp_cat
from scanner import fa, human_size
from ui.widgets import open_path


class _NoWheelCombo(QComboBox):
    """Combo that ignores the wheel — scrolling the dialog must not flip answers."""

    def wheelEvent(self, e):
        e.ignore()


class AdvisorDialog(QDialog):
    """Read-only relocation advisor.

    Layout per category: the current map (root, drive + kind, titles, size),
    the four questions and the live suggestion with its reasons. Answers are
    saved into the config on every change so the advisor remembers them.
    """

    def __init__(self, store, items, parent=None):
        super().__init__(parent)
        self.store = store
        self.items = list(items or [])
        self._rows: dict = {}       # category -> widgets + CatRow list
        self._drives: dict = {}     # drive key -> DriveInfo (refreshed in rebuild)

        self.setWindowTitle(T("🧭 مشاور جابه‌جایی"))
        self.setMinimumSize(780, 540)
        self.resize(860, 660)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        intro = QLabel(T(
            "این پنجره فقط می‌خواند و پیشنهاد می‌دهد — هیچ فایلی جابه‌جا یا حذف "
            "نمی‌شود. اگر پیشنهاد داد، خودت پوشه را جابه‌جا می‌کنی و بعد با "
            "«📍 مکان تازه را ثبت کن» مسیرِ تازه را معرفی می‌کنی؛ وضعیت تماشا و "
            "اطلاعاتِ عنوان‌ها حفظ می‌شود."))
        self.rescan_needed = False   # a hand-done move was registered
        intro.setWordWrap(True)
        lay.addWidget(intro)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._host = QWidget()
        self._vbox = QVBoxLayout(self._host)
        self._vbox.setSpacing(10)
        self._scroll.setWidget(self._host)
        lay.addWidget(self._scroll, 1)

        btns = QHBoxLayout()
        self.btn_refresh = QPushButton(T("🔁 به‌روزرسانی نقشه"))
        self.btn_refresh.setObjectName("FlatBtn")
        self.btn_refresh.setToolTip(T("درایوها، فضای خالی و نوع دیسک‌ها را دوباره می‌خواند"))
        self.btn_refresh.clicked.connect(self.rebuild)
        btn_close = QPushButton(T("بستن"))
        btn_close.setObjectName("PrimaryBtn")
        btn_close.clicked.connect(self.accept)
        btns.addWidget(self.btn_refresh)
        btns.addStretch(1)
        btns.addWidget(btn_close)
        lay.addLayout(btns)

        self.rebuild()

    # ------------------------------------------------------------ questions
    def _questions(self):
        """The four answers, rebuilt per call so the texts follow the language."""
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

    # ------------------------------------------------------------ build
    def rebuild(self):
        """Fresh map + groups + suggestions. Cheap: sizes come from the
        scanned library, drives are one disk_usage call per unique drive."""
        while self._vbox.count():
            item = self._vbox.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._rows = {}

        roots = self.store.roots() or []
        if not roots:
            empty = QLabel(T("هنوز مسیری ثبت نشده — از «⚙ تنظیمات» یک مسیر اضافه کن."))
            empty.setWordWrap(True)
            self._vbox.addWidget(empty)
            self._vbox.addStretch(1)
            return
        if not self.items:
            note = QLabel(T("برای دیدن حجم‌ها و تعداد عنوان‌ها، اول «🔄 اسکن مجدد» را بزن."))
            note.setWordWrap(True)
            self._vbox.addWidget(note)

        rows = adv.cat_rows(self.store, self.items)
        self._drives = adv.drive_map({r.root for r in rows})
        grouped: dict = {}
        for r in rows:
            grouped.setdefault(r.category, []).append(r)
        saved = self.store.advisor_profiles()
        for cat, crows in grouped.items():
            self._vbox.addWidget(self._group(cat, crows, saved))
        self._vbox.addStretch(1)
        self._apply()

    def _group(self, cat, crows, saved):
        box = QGroupBox(disp_cat(cat))
        v = QVBoxLayout(box)
        v.setSpacing(6)
        saved_prof = saved.get(cat) if isinstance(saved.get(cat), dict) else None
        base = adv.Profile.from_dict(saved_prof or {}) \
            if saved_prof else adv.guess_profile(cat)

        entry = {"rows": crows, "combos": {}, "target": ""}
        # current map: one line per root with an "open folder" button
        for r in crows:
            h = QHBoxLayout()
            h.setSpacing(6)
            lbl = QLabel(self._map_text(r))
            lbl.setWordWrap(False)
            h.addWidget(lbl, 1)
            btn = QPushButton(T("📂 باز کردن"))
            btn.setObjectName("FlatBtn")
            btn.setToolTip(r.root)
            btn.clicked.connect(lambda _c=False, p=r.root: open_path(p))
            h.addWidget(btn)
            btn_moved = QPushButton(T("📍 مکان تازه را ثبت کن"))
            btn_moved.setObjectName("FlatBtn")
            btn_moved.setToolTip(T(
                "بعد از اینکه خودت پوشه را جابه‌جا کردی، مکان تازه‌اش را انتخاب "
                "کن تا مسیرِ همین ریشه به‌روز شود — هیچ فایلی جابه‌جا نمی‌شود"))
            btn_moved.clicked.connect(lambda _c=False, row=r: self._register_moved(row))
            h.addWidget(btn_moved)
            v.addLayout(h)

        # the four questions in a 2x2 grid
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        for i, (key, qtext, opts) in enumerate(self._questions()):
            grid.addWidget(QLabel(qtext), i // 2, (i % 2) * 2)
            combo = _NoWheelCombo()
            for val, label in opts:
                combo.addItem(label, val)
            cur = getattr(base, key, opts[0][0])
            idx = combo.findData(cur)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
            combo.currentIndexChanged.connect(self._apply)
            grid.addWidget(combo, i // 2, (i % 2) * 2 + 1)
            entry["combos"][key] = combo
        v.addLayout(grid)

        # verdict: chip + reasons + open-target button
        chip = QLabel()
        chip.setWordWrap(False)
        reason = QLabel()
        reason.setWordWrap(True)
        v.addWidget(chip)
        v.addWidget(reason)
        btn_target = QPushButton(T("📂 باز کردن مقصد پیشنهادی"))
        btn_target.setObjectName("FlatBtn")
        btn_target.setVisible(False)
        btn_target.clicked.connect(lambda _c=False, c=cat: self._open_target(c))
        v.addWidget(btn_target)
        entry["chip"] = chip
        entry["reason"] = reason
        entry["btn_target"] = btn_target
        self._rows[cat] = entry
        return box

    # ------------------------------------------------------------ render
    def _map_text(self, r) -> str:
        if not r.exists:
            return T("⚠ {0} — مسیر در دسترس نیست (درایو وصل نیست؟)").format(r.root)
        parts = ["📂 " + r.root]
        info = self._drives.get(r.drive)
        if info is not None:
            kind = {"ssd": "SSD",
                    "hdd": T("دیسک مکانیکی (HDD)")}.get(info.kind, T("نوع نامشخص"))
            parts.append(T("{0} ({1})").format(adv.drive_label(r.drive), kind))
        if r.items:
            parts.append(T("{0} عنوان").format(fa(r.items)))
        if r.size:
            parts.append(human_size(r.size))
        return "  ·  ".join(parts)

    def _apply(self, *_a):
        """Collect answers -> save them -> analyze -> show verdicts. Pure
        math on top of the cached map, so it can run on every combo change."""
        profiles = {}
        for cat, entry in self._rows.items():
            p = adv.Profile()
            for key, combo in entry["combos"].items():
                setattr(p, key, str(combo.currentData() or ""))
            profiles[cat] = p.as_dict()
        try:
            self.store.set_advisor_profiles(profiles)
        except Exception:
            pass
        rows = [r for entry in self._rows.values() for r in entry["rows"]]
        for a in adv.analyze(rows, self._drives, profiles):
            entry = self._rows.get(a.category)
            if entry is None:
                continue
            entry["chip"].setText(a.chip)
            entry["reason"].setText("\n".join(a.reasons))
            entry["target"] = a.target if a.kind == "move" else ""
            entry["btn_target"].setVisible(bool(entry["target"]))

    def _open_target(self, cat):
        entry = self._rows.get(cat)
        key = entry.get("target") if entry else ""
        if not key:
            return
        open_path((key + "\\") if key.endswith(":") else key)

    # ------------------------------------------------- user moved it by hand
    def _register_moved(self, r):
        """The user moved this root's folder by hand — record the new place.
        Only the stored root path changes here; the files were already moved
        by the user (that is the stage-1 contract). Afterwards the library
        needs one rescan to find the titles under the new path."""
        entry = self._rows.get(r.category, {})
        start = entry.get("target") or ""
        start = (start + "\\") if start.endswith(":") else start
        if not start:
            start = r.root
        new = QFileDialog.getExistingDirectory(
            self, T("پوشه‌ی تازه‌ی «{0}» را انتخاب کن").format(disp_cat(r.category)),
            start)
        if not new:
            return
        others = [str(x.get("path") or "") for x in (self.store.roots() or [])]
        blockers, warns = adv.root_move_check(r.root, new, others)
        if blockers:
            msgs = {
                "missing": T("این مسیر پیدا نشد."),
                "not_dir": T("این مسیر پوشه نیست."),
                "same": T("این همان مسیرِ قبلی است — چیزی عوض نشد."),
                "duplicate": T("این مسیر قبلاً برای یک ریشه‌ی دیگر ثبت شده — "
                               "یک پوشه نمی‌تواند دو ریشه باشد."),
            }
            QMessageBox.warning(self, T("🧭 مشاور جابه‌جایی"),
                                "\n".join(msgs.get(b, b) for b in blockers))
            return
        warn_msgs = {
            "empty": T("پوشه‌ی انتخاب‌شده خالی است — مطمئنی همان پوشه‌ی "
                       "جابه‌جا شده را انتخاب کرده‌ای؟"),
            "nested": T("پوشه‌ی تازه داخل پوشه‌ی قبلی است (یا برعکس) — "
                        "عنوان‌هایی که بیرونِ آن بمانند از کتابخانه می‌افتند."),
        }
        texts = [warn_msgs[w] for w in warns if w in warn_msgs]
        if texts and QMessageBox.question(
                self, T("🧭 مشاور جابه‌جایی"),
                "\n".join(texts)) != QMessageBox.StandardButton.Yes:
            return
        # re-point every stored root that sits at the old path (same folder
        # may be registered for more than one category)
        roots = self.store.roots() or []
        changed = 0
        for rd in roots:
            if adv.same_path(rd.get("path"), r.root):
                rd["path"] = new
                changed += 1
        if not changed:
            QMessageBox.warning(self, T("🧭 مشاور جابه‌جایی"),
                                T("این ریشه در تنظیمات پیدا نشد — «⚙ تنظیمات» "
                                  "را باز کن و مسیر را همان‌جا عوض کن."))
            return
        self.store.set_roots(roots)
        self.rescan_needed = True
        QMessageBox.information(
            self, T("🧭 مشاور جابه‌جایی"),
            T("ثبت شد: «{0}» → «{1}»\nبعد از بستن این پنجره، کتابخانه برای "
              "شناختنِ مکان تازه دوباره اسکن می‌شود.").format(r.root, new))
        self.rebuild()
