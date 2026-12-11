# -*- coding: utf-8 -*-

# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Mohammad Jafari

"""Relocation advisor dialog (stage 1 — read-only, graphical plan).

Renders the whole-library relocation PLAN the advisor computes:

  · a top "📊 suggested plan" panel — colored counters, the free space
    still missing ("about X more is needed on drive Y") and the plan
    grouped by target drive: one bar per involved drive drawn as it will
    look AFTER the plan (the gold segment = the categories that land
    there) plus one plain line per move ("category X lands here"),
  · per category a colored verdict chip, a source→target drive flow row,
    the reasons and the four questions — every answer change re-plans
    live.

All the actual reasoning lives in advisor.py; this module is only the Qt
skin around it. No file operation happens here — the "open folder" buttons
only show the folders in the system file manager; the user does the real
move and then registers the new location.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout,
    QLabel, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

import advisor as adv
import qss
from i18n import T, disp_cat, fix_en_singular
from scanner import fa, human_size
from ui.widgets import open_path

_KIND_CHIP = {"ok": "AdvChipOk", "move": "AdvChipMove",
              "warn": "AdvChipWarn", "nospace": "AdvChipNospace"}
_MAX_SOURCE_BARS = 4      # keep the report readable for spread categories
_GOLD = "#e2b648"         # the "this category sits here" segment


class _NoWheelCombo(QComboBox):
    """Combo that ignores the wheel — scrolling the dialog must not flip answers."""

    def wheelEvent(self, e):
        e.ignore()


class _DriveBar(QWidget):
    """Themed usage bar for one drive: the filled part is used space, the
    rest is free; a gold segment marks where this category sits now
    (source) or will sit after the move (target). Painting follows the
    layout direction, so it fills from the right in the Persian RTL UI."""

    def __init__(self, colors, parent=None):
        super().__init__(parent)
        self._c = colors
        self._used = 0.0          # fraction of the drive already used
        self._mark = 0.0          # fraction taken by this category (schematic)
        self._label = ""
        self._mark_in_used = False  # True: gold sits inside the used part
        self.drive_key = ""
        self.setFixedHeight(22)
        self.setMinimumWidth(140)

    def set_data(self, key, total, free, mark=0, label="", mark_in_used=False):
        total = max(int(total or 0), 1)
        self.drive_key = str(key or "")
        self._used = min(max((total - max(int(free or 0), 0)) / total, 0.0), 1.0)
        if mark_in_used:
            # the category is part of the used space on this drive
            self._mark = min(max(int(mark or 0) / total, 0.0), self._used)
        else:
            # the category will land in the free space after the move
            self._mark = min(max(int(mark or 0) / total, 0.0), 1.0 - self._used)
        self._mark_in_used = bool(mark_in_used)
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
            start = self._used - self._mark if self._mark_in_used else self._used
            p.save()
            p.setClipRect(seg(start, self._mark))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(_GOLD))
            p.drawRoundedRect(r, 9, 9)
            p.restore()
        if self._label:
            p.setPen(QColor(c.get("muted", "#93a1b5")))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self._label)


class AdvisorDialog(QDialog):
    """Read-only relocation advisor.

    Layout per category: the current map (root, drive + kind, titles, size),
    the graphical verdict (chip, drive flow, reasons) and the four
    questions — every answer change re-plans the whole library live. The
    drive-space picture lives once, in the plan panel up top. Answers are
    saved into the config so the advisor remembers them.
    """

    def __init__(self, store, items, parent=None):
        super().__init__(parent)
        self.store = store
        self.items = list(items or [])
        self._rows: dict = {}       # category -> widgets + CatRow list
        self._drives: dict = {}     # drive key -> DriveInfo (refreshed in rebuild)
        self._summary = None        # the top "overall report" group box
        self._summary_lay = None
        try:
            self._colors = qss.THEMES.get(store.theme(), qss.THEMES["dark"])
        except Exception:
            self._colors = qss.THEMES["dark"]

        self.setWindowTitle(T("🧭 مشاور جابه‌جایی"))
        self.setMinimumSize(780, 540)
        self.resize(860, 660)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        intro = QLabel(T(
            "این پنجره فقط می‌خواند و پیشنهاد می‌دهد — هیچ فایلی جابه‌جا یا حذف "
            "نمی‌شود. اگر پیشنهاد داد، خودت پوشه را جابه‌جا می‌کنی و بعد با "
            "«📍 مکان تازه را ثبت کن» مسیرِ تازه را معرفی می‌کنی؛ وضعیت تماشا و "
            "اطلاعاتِ عنوان‌ها حفظ می‌شود. «برنامه‌ی پیشنهادی» همه‌ی دسته‌ها را "
            "با هم می‌چیند — می‌گوید هر دسته کجا بهتر است و اگر جا نشود، چند "
            "فضای خالیِ بیشتر لازم است."))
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
        self.btn_refresh = QPushButton(T("🔄 بررسی و تحلیل دوباره"))
        self.btn_refresh.setObjectName("FlatBtn")
        self.btn_refresh.setToolTip(T(
            "درایوها، فضای خالی و نوع دیسک‌ها را دوباره می‌خواند و تحلیل را "
            "از نو می‌سازد"))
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
        """Fresh map + groups + graphical verdicts. Cheap: sizes come from
        the scanned library, drives are one disk_usage call per unique
        drive, and the analysis itself is pure math on cached data."""
        while self._vbox.count():
            item = self._vbox.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._rows = {}
        self._summary = None
        self._summary_lay = None

        roots = self.store.roots() or []
        if not roots:
            empty = QLabel(T("هنوز مسیری ثبت نشده — از «⚙ تنظیمات» یک مسیر اضافه کن."))
            empty.setWordWrap(True)
            self._vbox.addWidget(empty)
            self._vbox.addStretch(1)
            return

        # the suggested-plan panel — filled by _apply after every change
        self._summary = QGroupBox(T("📊 برنامه‌ی پیشنهادی"))
        self._summary_lay = QVBoxLayout(self._summary)
        self._summary_lay.setContentsMargins(10, 6, 10, 10)
        self._summary_lay.setSpacing(6)
        self._vbox.addWidget(self._summary)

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

        # graphical verdict: colored chip + drive flow + reasons
        chip = QLabel()
        chip.setWordWrap(False)
        v.addWidget(chip)
        flow_host = QWidget()
        flow = QHBoxLayout(flow_host)
        flow.setContentsMargins(0, 0, 0, 0)
        flow.setSpacing(8)
        flow_host.setVisible(False)
        v.addWidget(flow_host)
        reason = QLabel()
        reason.setWordWrap(True)
        v.addWidget(reason)
        btn_target = QPushButton(T("📂 باز کردن مقصد پیشنهادی"))
        btn_target.setObjectName("FlatBtn")
        btn_target.setVisible(False)
        btn_target.clicked.connect(lambda _c=False, c=cat: self._open_target(c))
        v.addWidget(btn_target)
        entry.update({"chip": chip, "flow_host": flow_host, "flow": flow,
                      "reason": reason, "btn_target": btn_target})

        # the four questions in a 2x2 grid (below the verdict)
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

    def _chip_text(self, key, info) -> str:
        """One drive chip: "Drive X: (SSD)" — kind appended when known."""
        if info is None or not key:
            return adv.drive_label(key)
        kind = {"ssd": "SSD",
                "hdd": T("دیسک مکانیکی (HDD)")}.get(info.kind, T("نوع نامشخص"))
        return T("{0} ({1})").format(adv.drive_label(key), kind)

    def _apply(self, *_a):
        """Collect answers -> save them -> plan -> draw the graphical
        verdicts + the suggested plan. Pure math on the cached map, so it
        can run on every combo change."""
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
        advices, report = adv.plan(rows, self._drives, profiles)
        for a in advices:
            entry = self._rows.get(a.category)
            if entry is None:
                continue
            self._render_verdict(entry, a)
        self._set_summary(advices, report)

    def _render_verdict(self, entry, a):
        """One category's graphical verdict: chip color, source→target flow
        row, reasons and the open-target button. The drive-space picture
        lives once, in the plan panel up top."""
        chip = entry["chip"]
        chip.setText(a.chip)
        chip.setObjectName(_KIND_CHIP.get(a.kind, "AdvChipWarn"))
        st = chip.style()
        st.unpolish(chip)
        st.polish(chip)

        flow = entry["flow"]
        while flow.count():
            it = flow.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()

        crows = entry["rows"]
        is_move = a.kind == "move"
        by_drive: dict = {}
        for r in crows:
            if r.drive:
                by_drive[r.drive] = by_drive.get(r.drive, 0) + r.size

        if is_move:
            # short source chips: the drive kind is already shown in the map
            # rows above — with 4 sources the long names would push the
            # arrow and the target chip out of the row
            for k in list(by_drive)[:_MAX_SOURCE_BARS]:
                src = QLabel(adv.drive_label(k))
                src.setObjectName("AdvDriveChip")
                src.setToolTip(self._chip_text(k, self._drives.get(k)))
                flow.addWidget(src)
            arrow = QLabel(T("←"))
            arrow.setObjectName("AdvArrow")
            flow.addWidget(arrow)
            tgt = QLabel(self._chip_text(a.target, self._drives.get(a.target)))
            tgt.setObjectName("AdvDriveChip")
            flow.addWidget(tgt)
            flow.addStretch(1)
        entry["flow_host"].setVisible(is_move)

        entry["reason"].setText("\n".join(a.reasons))
        entry["target"] = a.target if is_move else ""
        entry["btn_target"].setVisible(bool(entry["target"]))

    def _set_summary(self, advices, report):
        """The suggested plan: colored counters, the free space still
        missing ("about X more is needed on drive Y") and the plan itself
        grouped by target drive — one bar per involved drive drawn as it
        looks AFTER the plan (gold = the categories landing there) and one
        plain line per move ("category X lands here")."""
        lay = self._summary_lay
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
        n_move = sum(1 for a in advices if a.kind == "move")
        n_ok = sum(1 for a in advices if a.kind == "ok")
        n_warn = len(advices) - n_move - n_ok
        stats = QWidget()
        h = QHBoxLayout(stats)
        h.setContentsMargins(2, 0, 2, 0)
        h.setSpacing(14)
        for name, txt in (
                ("AdvStatMove",
                 T("⟶ {0} دسته آماده‌ی جابه‌جایی").format(fa(n_move))),
                ("AdvStatOk",
                 T("✓ {0} دسته سر جای درست").format(fa(n_ok))),
                ("AdvStatWarn",
                 T("⚠ {0} دسته نیازمند تصمیم تو").format(fa(n_warn)))):
            lbl = QLabel(fix_en_singular(txt))
            lbl.setObjectName(name)
            h.addWidget(lbl)
        h.addStretch(1)
        lay.addWidget(stats)

        if report.deficit > 0:
            miss = QLabel(T("⚠ برای جا شدنِ همه‌ی دسته‌ها حدود {0} فضای خالیِ "
                            "بیشتر لازم است.")
                          .format(human_size(report.deficit)))
            miss.setWordWrap(True)
            miss.setObjectName("AdvStatWarn")
            lay.addWidget(miss)
            for key in sorted(report.deficit_by_drive):
                line = QLabel(T("· روی {0} حدود {1} فضای خالیِ بیشتر لازم است.")
                              .format(adv.drive_label(key),
                                      human_size(report.deficit_by_drive[key])))
                line.setWordWrap(True)
                lay.addWidget(line)

        sizes: dict = {}
        for entry in self._rows.values():
            for r in entry["rows"]:
                sizes[r.category] = sizes.get(r.category, 0) + r.size
        moves = [a for a in advices if a.kind == "move"]
        for key in sorted(set(report.incoming) | set(report.freed)):
            info = self._drives.get(key)
            inc = report.incoming.get(key, 0)
            frd = report.freed.get(key, 0)
            cur = info.free if info is not None else 0
            total = info.total if info is not None else 0
            after = max(cur + frd - inc, 0)
            head = QWidget()
            hh = QHBoxLayout(head)
            hh.setContentsMargins(2, 2, 2, 0)
            hh.setSpacing(8)
            name = QLabel("🎯 " + self._chip_text(key, info))
            name.setObjectName("AdvReportLine")
            hh.addWidget(name, 1)
            if total:
                stat = QLabel(T("خالی: {0} — پس از طرح: {1}")
                              .format(human_size(cur), human_size(after)))
                hh.addWidget(stat)
            lay.addWidget(head)
            if total:
                bar = _DriveBar(self._colors)
                bar.set_data(key, total, after, inc, mark_in_used=True)
                if inc:
                    bar.setToolTip(T("حجمِ دسته‌هایی که به این درایو می‌آیند: {0}")
                                   .format(human_size(inc)))
                lay.addWidget(bar)
            for a in sorted((m for m in moves if m.target == key),
                            key=lambda m: -sizes.get(m.category, 0)):
                line = QLabel("⟶ " + T("دسته «{0}» ({1}) اینجا جای می‌گیرد.")
                              .format(disp_cat(a.category),
                                      human_size(sizes.get(a.category, 0))))
                line.setObjectName("AdvReportLine")
                line.setWordWrap(True)
                line.setToolTip(T("حجمِ این دسته: {0}")
                                .format(human_size(sizes.get(a.category, 0))))
                lay.addWidget(line)
            if not inc and frd:
                line = QLabel(T("با اجرای طرح حدود {0} از این درایو آزاد می‌شود.")
                              .format(human_size(frd)))
                line.setWordWrap(True)
                lay.addWidget(line)
        if not n_move:
            good = bool(advices) and n_warn == 0
            lbl = QLabel(T("همه‌ی دسته‌ها سر جای درست خودشان هستند ✓") if good
                         else T("هنوز جابه‌جایی روشنی پیشنهاد نشد — پاسخ‌های "
                                "هر دسته را مرور کن."))
            lbl.setWordWrap(True)
            lbl.setObjectName("AdvStatOk" if good else "AdvStatWarn")
            lay.addWidget(lbl)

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
