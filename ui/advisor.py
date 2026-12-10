# -*- coding: utf-8 -*-

# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Mohammad Jafari

"""Relocation advisor dialog (stage 1) — suggestions only, zero file ops.

The window shows where every known category lives, asks the four survey
questions per category, lets the user name the disk kind the machine could
not detect (re-plugged externals), and turns the answers into suggestions
with written reasons. It performs NO file operations — the README promise
("without touching your files") stays intact and every move remains in the
user's own hands. The rules engine lives in relocation.py.
"""
from __future__ import annotations

from i18n import T, disp_cat
from scanner import fa

from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QListWidget, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

import relocation
from store import Store
from ui.dialogs import NoWheelComboBox
from watchtime import dbg_log

_LEVEL_ICON = {
    relocation.S_WARN: "⚠",
    relocation.S_TO_SSD: "⚡",
    relocation.S_TO_HDD: "📦",
    relocation.S_COPY: "🛡",
    relocation.S_OK: "✅",
    relocation.S_INFO: "ℹ",
}


class RelocationAdvisorDialog(QDialog):
    """Suggestions-only relocation advisor (stage 1)."""

    def __init__(self, store: Store, parent=None):
        super().__init__(parent)
        self.store = store
        # the advisor's own answers file — config.json stays untouched
        self.survey = relocation.SurveyStore()
        self.setWindowTitle(T("🧭 پیشنهاد جابه‌جایی — فقط مشاوره"))
        self.setMinimumSize(880, 640)
        # Guards: loading saved answers into the combos (and re-building the
        # drive table) must never re-trigger the auto-save handlers.
        self._loading = False
        self._cat_of_rows: list = []
        self.data = None

        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        banner = QLabel(T(
            "این پنجره هیچ فایلی را جابه‌جا، کپی یا حذف نمی‌کند — فقط پیشنهاد می‌دهد و "
            "انتقال با خودت است. یادت باشد انتقال، پشتیبان‌گیری نیست؛ برای فایل‌های "
            "بی‌جایگزین یک نسخه‌ی پشتیبان جدا داشته باش."))
        banner.setWordWrap(True)
        banner.setObjectName("MutedLabel")
        lay.addWidget(banner)

        top = QHBoxLayout()
        # ------------------------------------------------- left: category homes
        left_col = QVBoxLayout()
        self.left_lbl = QLabel(T("دسته‌ها و محل فعلی‌شان"))
        left_col.addWidget(self.left_lbl)
        self.cat_list = QListWidget()
        self.cat_list.setObjectName("CatListBox")
        self.cat_list.currentRowChanged.connect(self._on_cat_pick)
        left_col.addWidget(self.cat_list, 1)
        top.addLayout(left_col, 1)

        # ------------------------------------------- right: survey + drives
        right_col = QVBoxLayout()
        self.q_title = QLabel("")
        self.q_title.setObjectName("SideLabel")
        self.q_title.setWordWrap(True)
        right_col.addWidget(self.q_title)

        form = QFormLayout()
        form.setSpacing(6)
        self.survey_boxes: dict = {}
        for key, question, options in (
            ("replace",
             T("۱. اگر پاک شود، دوباره می‌شود تهیه‌اش کرد؟"),
             ((relocation.REP_KEEP, T("بی‌جایگزین است")),
              (relocation.REP_HARD, T("سخت، ولی شدنی است")),
              (relocation.REP_EASY, T("راحت دوباره دانلود/تهیه می‌شود")))),
            ("speed",
             T("۲. سرعت چقدر برایت مهم است؟"),
             ((relocation.SPD_HIGH, T("بالا")),
              (relocation.SPD_NORMAL, T("معمولی")),
              (relocation.SPD_NONE, T("مهم نیست")))),
            ("usage",
             T("۳. چقدر پرکاربرد است؟"),
             ((relocation.USE_OFTEN, T("پرکاربرد")),
              (relocation.USE_SOMETIMES, T("گاهی")),
              (relocation.USE_ARCHIVE, T("آرشیو — به‌ندرت")))),
            ("dep",
             T("۴. برنامه‌ی دیگری به مسیرش وابسته است؟ (Steam، Ollama، تورنتِ سیدر…)"),
             ((relocation.DEP_YES, T("بله — وابسته است")),
              (relocation.DEP_NO, T("خیر")),
              (relocation.DEP_UNSURE, T("مطمئن نیستم")))),
        ):
            box = NoWheelComboBox()
            for val, label in options:
                box.addItem(label, val)
            box.currentIndexChanged.connect(self._save_answers)
            self.survey_boxes[key] = box
            lbl = QLabel(question)
            lbl.setWordWrap(True)
            form.addRow(lbl)
            form.addRow(box)
        right_col.addLayout(form)

        right_col.addWidget(QLabel(T(
            "درایوهای شناخته‌شده (فقط روت‌های ثبت‌شده در برنامه)")))
        self.drive_tbl = QTableWidget(0, 4)
        self.drive_tbl.setHorizontalHeaderLabels([
            T("درایو"), T("نوع دیسک"), T("جا خالی"), T("ظرفیت")])
        self.drive_tbl.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch)
        self.drive_tbl.setColumnWidth(1, 200)   # the kind combo fits fully
        self.drive_tbl.setColumnWidth(2, 90)
        self.drive_tbl.setColumnWidth(3, 90)
        self.drive_tbl.verticalHeader().hide()
        self.drive_tbl.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.drive_tbl.setMaximumHeight(140)
        right_col.addWidget(self.drive_tbl)

        self.results = QScrollArea()
        self.results.setWidgetResizable(True)
        right_col.addWidget(self.results, 1)
        top.addLayout(right_col, 2)
        lay.addLayout(top, 1)

        btns = QHBoxLayout()
        self.btn_suggest = QPushButton(T("🔍 نمایش پیشنهادها"))
        self.btn_suggest.setObjectName("PrimaryBtn")
        self.btn_suggest.clicked.connect(self._show_suggestions)
        btn_close = QPushButton(T("بستن"))
        btn_close.setObjectName("PrimaryBtn")
        btn_close.clicked.connect(self.accept)
        btns.addWidget(self.btn_suggest)
        btns.addStretch(1)
        btns.addWidget(btn_close)
        lay.addLayout(btns)

        self._load()
        self._render_results(None)

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _kind_label(kind: str) -> str:
        if kind == relocation.KIND_HDD:
            return T("هارد مکانیکی")
        if kind == relocation.KIND_SSD:
            return T("SSD")
        return T("ناشناخته")

    # ------------------------------------------------------------ data load
    def _load(self):
        """(Re)build the category list and the drive table from the store."""
        self.data = relocation.advisor_data(
            self.store, self.survey.disk_kinds())
        self._loading = True
        try:
            self.cat_list.clear()
            self._cat_of_rows = []
            if not self.data.homes:
                self.cat_list.addItem(T(
                    "هنوز هیچ روت (پوشه‌ی اصلی) ثبت نشده — اول از «⚙ تنظیمات» پوشه‌ها را اضافه کن."))
                self.q_title.setText("")
                for box in self.survey_boxes.values():
                    box.setEnabled(False)
            else:
                for box in self.survey_boxes.values():
                    box.setEnabled(True)
                for h in self.data.homes:
                    where = " · ".join(
                        f"{k} · {self._kind_label(d.kind)}"
                        for k, d in sorted(h.drives.items()))
                    head = disp_cat(h.category)
                    if h.titles:
                        head += "  ·  " + T("{0} عنوان").format(fa(h.titles))
                    self.cat_list.addItem(f"{head}\n{where}")
                    self._cat_of_rows.append(h.category)
            self._fill_drives()
        finally:
            self._loading = False
        if self._cat_of_rows:
            self.cat_list.setCurrentRow(0)

    def _fill_drives(self):
        """One row per known drive; the kind cell is a combo so the user can
        answer what the machine could not detect (re-plugged externals)."""
        kinds = self.survey.disk_kinds()
        self.drive_tbl.setRowCount(max(1, len(self.data.drives)))
        for i, (key, d) in enumerate(sorted(self.data.drives.items())):
            self.drive_tbl.setItem(i, 0, QTableWidgetItem(key))
            if d.free_known:
                self.drive_tbl.setItem(i, 2, QTableWidgetItem(
                    fa(relocation.fmt_gb(d.free))))
                self.drive_tbl.setItem(i, 3, QTableWidgetItem(
                    fa(relocation.fmt_gb(d.total))))
            else:
                self.drive_tbl.setItem(i, 2, QTableWidgetItem(T("نامشخص")))
                self.drive_tbl.setItem(i, 3, QTableWidgetItem(T("نامشخص")))
            box = NoWheelComboBox()
            box.addItem(T("خودکار (تشخیص برنامه)"), "")
            box.addItem(T("SSD"), "ssd")
            box.addItem(T("هارد مکانیکی"), "hdd")
            self._loading = True
            try:
                cur = str(kinds.get(key, "") or "")
                idx = box.findData(cur)
                box.setCurrentIndex(idx if idx >= 0 else 0)
            finally:
                self._loading = False
            box.currentIndexChanged.connect(
                lambda _i=0, _k=key, _b=box: self._set_kind(_k, _b))
            self.drive_tbl.setCellWidget(i, 1, box)
        if not self.data.drives:
            for c in range(4):                       # no known roots yet — one quiet dash row
                self.drive_tbl.setItem(0, c, QTableWidgetItem(T("—")))

    def _on_cat_pick(self, row: int):
        """Load the saved answers of the picked category into the combos."""
        if not (0 <= row < len(self._cat_of_rows)):
            self.q_title.setText("")
            return
        cat = self._cat_of_rows[row]
        self.q_title.setText(T("پرسش‌نامه‌ی «{0}»").format(disp_cat(cat)))
        self._loading = True
        try:
            saved = self.survey.survey().get(cat) or {}
            a = dict(relocation.SURVEY_DEFAULT)
            a.update(saved)
            for key, box in self.survey_boxes.items():
                idx = box.findData(a.get(key))
                box.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self._loading = False

    # ------------------------------------------------------------ actions
    def _save_answers(self, *_a):
        """Auto-persist the four answers of the selected category on change."""
        if self._loading:
            return
        row = self.cat_list.currentRow()
        if not (0 <= row < len(self._cat_of_rows)):
            return
        cat = self._cat_of_rows[row]
        answers = {key: box.currentData()
                   for key, box in self.survey_boxes.items()}
        try:
            self.survey.set_survey_cat(cat, answers)
        except Exception as _exc_dbg:
            dbg_log(f"_save_answers failed: {type(_exc_dbg).__name__}")

    def _set_kind(self, key: str, box):
        """Persist the user's disk-kind answer, then refresh the view."""
        if self._loading:
            return
        try:
            self.survey.set_disk_kind(key, str(box.currentData() or ""))
        except Exception as _exc_dbg:
            dbg_log(f"_set_kind failed: {type(_exc_dbg).__name__}")
            return
        self._load()

    def _show_suggestions(self):
        """Recompute suggestions from the current answers and render them.

        Read-only by design: the engine consumes the store and the drive
        table and returns text — nothing is written to any file."""
        try:
            data = relocation.advisor_data(
                self.store, self.survey.disk_kinds())
            sugs = relocation.make_suggestions(
                data, self.survey.survey())
        except Exception as _exc_dbg:
            dbg_log(f"_show_suggestions failed: {type(_exc_dbg).__name__}")
            sugs = []
        self._render_results(sugs)

    def _render_results(self, sugs):
        """(Re)build the results list — sugs=None shows the placeholder."""
        host = QWidget()
        v = QVBoxLayout(host)
        v.setContentsMargins(4, 4, 4, 4)
        v.setSpacing(6)
        if sugs is None:
            lbl = QLabel(T(
                "دکمه‌ی «نمایش پیشنهادها» را بزن — اینجا هر پیشنهاد با دلیلش نوشته می‌شود."))
            lbl.setObjectName("MutedLabel")
            lbl.setWordWrap(True)
            v.addWidget(lbl)
        elif not sugs:
            lbl = QLabel(T(
                "چیزی برای پیشنهاد پیدا نشد — اول از «⚙ تنظیمات» چند روت اضافه کن."))
            lbl.setObjectName("MutedLabel")
            lbl.setWordWrap(True)
            v.addWidget(lbl)
        else:
            for s in sugs:
                icon = _LEVEL_ICON.get(s.level, "•")
                try:
                    text = fa(T(s.reason).format(*s.params))
                except Exception:
                    text = fa(T(s.reason))
                lbl = QLabel(f"{icon}  {text}")
                lbl.setWordWrap(True)
                if s.level in (relocation.S_OK, relocation.S_INFO):
                    lbl.setObjectName("MutedLabel")
                if s.target:
                    lbl.setToolTip(s.target)
                v.addWidget(lbl)
        v.addStretch(1)
        old = self.results.takeWidget()
        if old is not None:
            old.deleteLater()
        self.results.setWidget(host)
