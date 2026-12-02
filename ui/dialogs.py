# -*- coding: utf-8 -*-
"""桌面音轨设置与随应用分发的本地帮助。"""
from __future__ import annotations

from pathlib import Path

import audio_selection
from memory_config import app_home
import state_store

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QTextBrowser, QVBoxLayout, QWidget,
)

from product_info import PRODUCT_NAME
from .widgets import Panel


def show_help(parent, name):
    """Read bundled Markdown even when Windows has no .md association."""
    path = Path(__file__).resolve().parents[1] / name
    if not path.is_file():
        QMessageBox.warning(parent, "找不到教程", f"安装目录缺少 {name}。请检查源码包是否完整。")
        return
    dialog = QDialog(parent)
    dialog.setWindowTitle(f"{path.stem} · {PRODUCT_NAME}")
    dialog.resize(920, 680)
    layout = QVBoxLayout(dialog)
    reader = QTextBrowser(dialog)
    reader.setOpenExternalLinks(True)
    reader.setSource(QUrl.fromLocalFile(str(path)))
    layout.addWidget(reader)
    controls = QHBoxLayout()
    back = QPushButton("上一页")
    back.setEnabled(False)
    reader.backwardAvailable.connect(back.setEnabled)
    back.clicked.connect(reader.backward)
    controls.addWidget(back)
    controls.addStretch()
    close = QPushButton("关闭")
    close.clicked.connect(dialog.accept)
    controls.addWidget(close)
    layout.addLayout(controls)
    dialog.exec()


class AudioDialog(QDialog):
    """Select source audio tracks globally or for just one queued file."""

    def __init__(self, parent=None, src: str = "", *, item_tracks=None, per_item=False):
        super().__init__(parent)
        self.setWindowTitle("音轨 · " + PRODUCT_NAME)
        self.resize(640, 460)
        self.src = src
        self.levels = []
        self.per_item = per_item
        self.settings_path = Path(app_home(), "conf", "settings.json")
        self.baseline = state_store.read(self.settings_path)
        self.selection = (audio_selection.normalized(item_tracks)
                          or audio_selection.from_settings(self.baseline))
        self._build()
        if src:
            self._probe()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        head = QWidget()
        head.setFixedHeight(40)
        head.setStyleSheet("background:#181818;border-bottom:1px solid #3a3a3a;")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(16, 0, 12, 0)
        t = QLabel("音轨")
        t.setStyleSheet("font-size:14px;font-weight:600;")
        hl.addWidget(t)
        hl.addStretch(1)
        b = QPushButton("✕")
        b.setObjectName("ghost")
        b.setFixedHeight(26)
        b.clicked.connect(self.reject)
        hl.addWidget(b)
        root.addWidget(head)

        body = QVBoxLayout()
        body.setContentsMargins(16, 12, 16, 8)
        body.setSpacing(8)
        self.hint = QLabel("勾选要保留的音轨；多条会混成一条（推荐）")
        self.hint.setStyleSheet("color:#7d7d7d;font-size:11px;")
        body.addWidget(self.hint)

        self.panel = Panel("音轨列表", "电平越大越可能是说话/游戏声", "")
        self.rows = QWidget()
        self.rows_lay = QVBoxLayout(self.rows)
        self.rows_lay.setContentsMargins(0, 0, 0, 0)
        self.rows_lay.setSpacing(6)
        self.panel.add_widget(self.rows)
        body.addWidget(self.panel, 1)
        self.lbl_status = QLabel("")
        self.lbl_status.setStyleSheet("color:#9a9a9a;font-size:11px;")
        body.addWidget(self.lbl_status)
        root.addLayout(body, 1)

        foot = QWidget()
        foot.setFixedHeight(48)
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(16, 8, 16, 8)
        fl.addStretch(1)
        b_cancel = QPushButton("取消")
        b_cancel.setFixedHeight(30)
        b_cancel.clicked.connect(self.reject)
        b_save = QPushButton("保存")
        b_save.setObjectName("primary")
        b_save.setFixedHeight(30)
        b_save.clicked.connect(self._save)
        fl.addWidget(b_cancel)
        fl.addWidget(b_save)
        root.addWidget(foot)

    def _probe(self):
        try:
            import autocut
            self.levels = autocut.probe_track_levels(self.src)
        except Exception as exc:  # noqa: BLE001
            self.lbl_status.setText("读音轨失败：%s" % exc)
            return
        keep = set(self.selection) if self.selection else None
        while self.rows_lay.count():
            it = self.rows_lay.takeAt(0)
            w = it.widget()
            if w:
                w.deleteLater()
        self.boxes = {}
        for lv in self.levels:
            ordv = int(lv.get("ordinal") or 0)
            db = float(lv.get("db") or -180)
            silent = bool(lv.get("silent"))
            cb = QCheckBox("%s   %s   %.0f dB"
                           % (lv.get("label") or ("音轨 %d" % (ordv + 1)),
                              "（几乎没声音）" if silent else "", db))
            cb.setChecked(True if keep is None else ordv in keep)
            self.boxes[ordv] = cb
            self.rows_lay.addWidget(cb)
        self.rows_lay.addStretch(1)
        self.lbl_status.setText("共 %d 条音轨" % len(self.levels))

    def _save(self):
        picks = [k for k, cb in getattr(self, "boxes", {}).items() if cb.isChecked()]
        if not picks:
            self.lbl_status.setText("至少要留一条音轨")
            return
        if not self.per_item:
            try:
                state_store.patch(self.settings_path, {"autocut_tracks": ",".join(
                    str(t + 1) for t in picks)}, baseline=self.baseline)
            except (OSError, ValueError) as exc:
                self.lbl_status.setText("音轨保存失败：%s" % exc)
                return
        self.accept()


def apply_shell(dlg: QDialog, title: str, hint: str = "", size=(860, 620)):
    """给旧对话框套一层新外壳：标题、说明、尺寸。"""
    try:
        dlg.setWindowTitle("%s · %s" % (title, PRODUCT_NAME))
        dlg.resize(*size)
        lay = dlg.layout()
        if lay is None:
            return dlg
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(14, 10, 14, 4)
        bl.setSpacing(2)
        t = QLabel(title)
        t.setStyleSheet("font-size:14px;font-weight:600;")
        bl.addWidget(t)
        if hint:
            h = QLabel(hint)
            h.setStyleSheet("color:#7d7d7d;font-size:11px;")
            bl.addWidget(h)
        lay.insertWidget(0, box)
    except Exception:
        pass
    return dlg
