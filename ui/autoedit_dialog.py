# -*- coding: utf-8 -*-
"""自主剪辑 · 正式时间轴岗位工作流入口。

界面只做三件事：选文件 → 看它跑 → 看成片；autoedit.py 会统一路由到
中立分析、编剧、模型剪辑师、边界、导演、渲染和最终门禁。

"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from uuid import uuid4

from PySide6.QtCore import QProcess, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QVBoxLayout,
)

from . import theme as ui_theme
from memory_config import app_home

BASE = app_home()
DATA = os.path.join(BASE, "data")
LOGS = os.path.join(BASE, "logs")
C = ui_theme.C
STAGES = 6


class AutoEditDialog(QDialog):
    """一个对话框一条任务，使用与主按钮相同的正式工作流。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("自主剪辑 · 正式时间轴流程")
        self.setMinimumSize(900, 640)
        self.path = ""
        self.proc = None
        self.result_path = ""
        self.log_path = ""
        self.log_pos = 0
        self.out_path = ""
        self.plan_path = ""
        self._build()

        self.timer = QTimer(self)
        self.timer.setInterval(400)
        self.timer.timeout.connect(self._poll)

    # -- 界面 ---------------------------------------------------------------
    def _build(self):
        self.setStyleSheet(
            "QDialog { background: %s; }"
            "QPlainTextEdit { background: %s; border: 1px solid %s;"
            " border-radius: 4px; padding: 6px; font-family: Consolas,"
            " 'Microsoft YaHei UI'; font-size: 12px; }"
            % (C["bg"], C["panel2"], C["border"]))

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        title = QLabel("自主剪辑")
        title.setStyleSheet(
            "font-size: 15px; font-weight: 600; color: %s;" % C["text"])
        root.addWidget(title)

        hint = QLabel("流程：中立分析 → 编剧 → 时间轴模型剪辑师 → 边界精修 → "
                      "导演视听复审/返工 → 渲染 → 最终门禁。")
        hint.setStyleSheet("color: %s; font-size: 12px;" % C["text2"])
        hint.setWordWrap(True)
        root.addWidget(hint)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.btn_pick = QPushButton("选择视频…")
        self.btn_pick.clicked.connect(self._pick)
        bar.addWidget(self.btn_pick)

        self.lbl_file = QLabel("未选择")
        self.lbl_file.setStyleSheet("color: %s;" % C["text3"])
        self.lbl_file.setMinimumWidth(260)
        bar.addWidget(self.lbl_file, 1)

        bar.addWidget(QLabel("音轨"))
        self.cmb_track = QComboBox()
        self.cmb_track.addItem("沿用设置", None)
        for ordinal in range(6):
            self.cmb_track.addItem("音轨 %d" % (ordinal + 1), ordinal)
        self.cmb_track.setMinimumWidth(80)
        bar.addWidget(self.cmb_track)

        bar.addWidget(QLabel("目标秒数"))
        self.ed_target = QLineEdit()
        self.ed_target.setPlaceholderText("留空=尽量紧凑")
        self.ed_target.setFixedWidth(120)
        bar.addWidget(self.ed_target)

        self.btn_run = QPushButton("▶ 开始剪")
        self.btn_run.setStyleSheet(
            "QPushButton { background: %s; color: #10202e; font-weight: 600;"
            " border: none; padding: 6px 16px; border-radius: 4px; }"
            "QPushButton:hover { background: %s; }"
            "QPushButton:disabled { background: %s; color: %s; }"
            % (C["accent"], C["accent_hover"], C["card"], C["text3"]))
        self.btn_run.clicked.connect(self._start)
        bar.addWidget(self.btn_run)

        self.btn_cancel = QPushButton("停止")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel)
        bar.addWidget(self.btn_cancel)
        root.addLayout(bar)

        options = QHBoxLayout()
        from .cards import load_settings
        cfg = load_settings()
        self.burn = QCheckBox("烧录字幕")
        self.music = QCheckBox("配 BGM")
        self.loud = QCheckBox("响度均衡")
        for widget, key, default in ((self.burn, "burn_subs", False),
                                     (self.music, "bgm", True),
                                     (self.loud, "loudness_norm", True)):
            widget.setChecked(str(cfg.get(key, default)).lower() in ("1", "true"))
            options.addWidget(widget)
        self.output = QLineEdit(str(cfg.get("out_autocut", "")))
        self.output.setPlaceholderText("输出目录（可留空）")
        options.addWidget(self.output, 1)
        root.addLayout(options)

        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setMaximumBlockCount(4000)
        root.addWidget(self.text, 1)

        foot = QHBoxLayout()
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(True)
        foot.addWidget(self.bar, 1)

        self.lbl_status = QLabel("待命")
        self.lbl_status.setStyleSheet("color: %s;" % C["text2"])
        foot.addWidget(self.lbl_status)

        self.btn_plan = QPushButton("查看剪辑计划")
        self.btn_plan.setEnabled(False)
        self.btn_plan.clicked.connect(self._show_plan)
        foot.addWidget(self.btn_plan)

        self.btn_open = QPushButton("打开成片")
        self.btn_open.setEnabled(False)
        self.btn_open.clicked.connect(self._open_out)
        foot.addWidget(self.btn_open)
        root.addLayout(foot)

        self.text.appendPlainText(
            "该入口与主界面共用正式岗位流程；所有删除都绑定时间轴事件 ID。\n"
            "首次素材分析会建立共享媒体缓存，后续岗位按窗口复用。")

    # -- 选择 ---------------------------------------------------------------
    def _pick(self):
        start = os.path.dirname(self.path) if self.path else BASE
        path, _f = QFileDialog.getOpenFileName(
            self, "选一个视频", start,
            "视频 (*.mp4 *.mkv *.mov *.avi *.flv *.ts);;所有文件 (*.*)")
        if not path:
            return
        self.path = path
        self.lbl_file.setText(os.path.basename(path))
        self.lbl_file.setToolTip(path)
        self.text.appendPlainText("\n已选：%s" % path)

    # -- 跑 -----------------------------------------------------------------
    def _command(self):
        """开发目录用 .venv 的 python；打包版用 exe 自己 + --run-script。"""
        script = os.path.join(BASE, "autoedit.py")
        venv = os.path.join(BASE, ".venv", "Scripts", "python.exe")
        if os.path.isfile(venv):
            prog, args = venv, [script]
        elif "python" in os.path.basename(sys.executable).lower():
            prog, args = sys.executable, [script]
        else:
            prog, args = sys.executable, ["--run-script", script]
        args.append(self.path)
        track = self.cmb_track.currentData()
        if track is not None:
            args += ["--track", str(track)]
        target = self.ed_target.text().strip()
        if target:
            args += ["--target", target]
        for widget, flag in ((self.burn, "--burn-subs"), (self.music, "--bgm"), (self.loud, "--loud")):
            if widget.isChecked():
                args.append(flag)
        if self.output.text().strip():
            args += ["--outdir", self.output.text().strip()]
        args += ["--log", self.log_path, "--result", self.result_path]
        return prog, args

    def _start(self):
        if not self.path:
            QMessageBox.information(self, "先选视频", "先点「选择视频…」。")
            return
        if self.proc is not None and self.proc.state() != QProcess.NotRunning:
            return
        os.makedirs(DATA, exist_ok=True)
        os.makedirs(LOGS, exist_ok=True)
        job_id = uuid4().hex
        self.log_path = os.path.join(LOGS, "autoedit_%s.log" % job_id)
        self.log_pos = 0
        self.result_path = os.path.join(DATA, "jobs", job_id + ".json")
        self.out_path = ""
        self.plan_path = ""
        self.btn_plan.setEnabled(False)
        self.text.clear()
        self.bar.setValue(0)
        self.btn_open.setEnabled(False)
        prog, args = self._command()
        self.text.appendPlainText("执行：%s %s\n" % (os.path.basename(prog),
                                                    " ".join(args)))
        self.proc = QProcess(self)
        self.proc.setWorkingDirectory(BASE)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._drain)
        self.proc.finished.connect(self._done)
        self.proc.errorOccurred.connect(self._error)
        self.proc.start(prog, args)
        self.btn_run.setEnabled(False)
        self.btn_pick.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.lbl_status.setText("正在剪…")
        self.timer.start()

    def _drain(self):
        """日志走文件；这里只把管道读空，避免子进程被写满卡住。"""
        if self.proc is not None:
            self.proc.readAllStandardOutput()

    def _poll(self):
        if not self.log_path or not os.path.isfile(self.log_path):
            return
        try:
            with open(self.log_path, "r", encoding="utf-8",
                      errors="replace") as handle:
                handle.seek(self.log_pos)
                chunk = handle.read()
                self.log_pos = handle.tell()
        except OSError:
            return
        if not chunk:
            return
        self.text.appendPlainText(chunk.rstrip("\n"))
        self.text.verticalScrollBar().setValue(
            self.text.verticalScrollBar().maximum())
        match = re.findall(r"\[(\d)/%d\]" % STAGES, chunk)
        if match:
            stage = int(match[-1])
            self.bar.setValue(int((stage - 1) / STAGES * 100))
            self.lbl_status.setText("第 %d/%d 步" % (stage, STAGES))

    def _error(self, _err):
        self.timer.stop()
        self.lbl_status.setText("启动失败")
        self._reset_buttons()
        if self.proc is not None:
            self.text.appendPlainText("\n[启动失败] %s" % self.proc.errorString())

    def _done(self, code, _status):
        self.timer.stop()
        self._poll()
        self._reset_buttons()
        if code == 0:
            result = self.result_path
            try:
                with open(result, encoding="utf-8") as handle:
                    data = json.load(handle)
                self.out_path = str(data.get("out") or "")
            except (OSError, ValueError):
                self.out_path = ""
            if os.path.isfile(self.out_path) and os.path.getsize(self.out_path):
                self.bar.setValue(100)
                result = data.get("result") or {}
                problems = [str(item) for key in ("delivery_warnings", "director_degraded", "render_degraded")
                            for item in (result.get(key) or [])]
                self.lbl_status.setText("已出片，有待处理项" if problems else "完成")
                for problem in problems:
                    self.text.appendPlainText(problem)
                self.plan_path = result.get("plan_path") or ""
                self.btn_plan.setEnabled(bool(self.plan_path))
                self.text.appendPlainText("\n成片：%s" % self.out_path)
                self.btn_open.setEnabled(os.path.isfile(self.out_path))
            else:
                self.lbl_status.setText("未交付")
                self.text.appendPlainText("\n未找到本次任务的有效成片。请查看任务日志。")
        else:
            self.lbl_status.setText("失败（退出码 %s）" % code)
            self.text.appendPlainText("\n剪辑失败，退出码 %s。日志：%s"
                                      % (code, self.log_path))

    def _reset_buttons(self):
        self.btn_run.setEnabled(True)
        self.btn_pick.setEnabled(True)
        self.btn_cancel.setEnabled(False)

    def _cancel(self):
        if self.proc is None or self.proc.state() == QProcess.NotRunning:
            return
        pid = int(self.proc.processId() or 0)
        self.text.appendPlainText("\n[停止] 已请求终止")
        try:
            if pid:
                # /T 连 ffmpeg 子进程一起收，否则会留下半条编码
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                               capture_output=True,
                               creationflags=getattr(subprocess,
                                                     "CREATE_NO_WINDOW", 0))
            else:
                self.proc.kill()
        except Exception:  # noqa: BLE001
            self.proc.kill()

    def _open_out(self):
        if self.out_path and os.path.isfile(self.out_path):
            os.startfile(self.out_path)      # noqa: S606

    def _show_plan(self):
        try:
            with open(self.plan_path, encoding="utf-8") as handle:
                plan = json.load(handle)["plan"]
            spans = plan["final_render_spans"]
            decision = (plan.get("evidence") or {}).get("model_editor") or {}
            lines = ["最终保留 %d 段，合计 %.1f 秒。" %
                     (len(spans), sum(end - start for start, end in spans))]
            if decision.get("reason"):
                lines.append("剪辑师理由：" + str(decision["reason"]))
            lines.extend("%d. %.2f – %.2f 秒" % (i, start, end)
                         for i, (start, end) in enumerate(spans, 1))
        except (OSError, ValueError, TypeError, KeyError) as exc:
            QMessageBox.warning(self, "计划无法读取", str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("剪辑计划 · 源素材时间")
        dialog.resize(640, 460)
        layout = QVBoxLayout(dialog)
        detail = QPlainTextEdit()
        detail.setReadOnly(True)
        detail.setPlainText("\n".join(lines))
        layout.addWidget(detail)
        dialog.exec()

    # -- 关窗口 -------------------------------------------------------------
    def closeEvent(self, event):
        if self.proc is not None and self.proc.state() != QProcess.NotRunning:
            box = QMessageBox(self)
            box.setWindowTitle("还在剪")
            box.setText("剪辑还在跑。要停下来并关窗口吗？")
            yes = box.addButton("停下来关闭", QMessageBox.AcceptRole)
            box.addButton("继续跑", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is yes:
                self._cancel()
            else:
                event.ignore()
                return
        self.timer.stop()
        super().closeEvent(event)


if __name__ == "__main__":
    from app_main import main
    raise SystemExit(main())
