# -*- coding: utf-8 -*-
"""正式主窗口共用的字幕、训练、模型及片段预览组件。"""

from __future__ import annotations

import os
import sys
import time
import atexit

from PySide6.QtCore import QThread, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QFileDialog,
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QInputDialog, QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QSlider, QVBoxLayout, QWidget,
)

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget
    HAS_QT_MEDIA = True
except ImportError:          # 没有 Qt 多媒体时退回系统播放器
    HAS_QT_MEDIA = False

import export as exporter
import index as indexer
import state_store
from product_info import PRODUCT_ID, PRODUCT_NAME, VERSION, credits_html


def __getattr__(name):
    # 老脚本仍可从这里导入设置窗口；只在需要时加载正式实现。
    if name == "SettingsDialog":
        from .settings import SettingsDialogV2
        return SettingsDialogV2
    raise AttributeError(name)


def fmt(t: float) -> str:
    t = max(0.0, t)
    m, s = int(t // 60), t % 60
    return f"{m:02d}:{s:04.1f}"


_FAULT_LOG = None


def _close_faulthandler():
    global _FAULT_LOG
    try:
        import faulthandler
        if faulthandler.is_enabled():
            faulthandler.disable()
    except Exception:  # noqa: BLE001
        pass
    if _FAULT_LOG is not None:
        try:
            _FAULT_LOG.close()
        except Exception:  # noqa: BLE001
            pass
        _FAULT_LOG = None


def _install_faulthandler():
    """装一个致命错误钩子：C 层崩（0xc0000005）时把 Python 栈写进文件。

    崩溃日志里只有 'python314.dll 0xc0000005' 这种信息，看不出是哪一行。
    faulthandler 能在进程死前把当前调用栈写出来，这是唯一能定位的手段。
    """
    try:
        import faulthandler
        logs = os.path.join(indexer.BASE_DIR, "logs")
        os.makedirs(logs, exist_ok=True)
        global _FAULT_LOG
        _FAULT_LOG = open(os.path.join(logs, "fatal.log"), "a", buffering=1,
                          encoding="utf-8")
        faulthandler.enable(file=_FAULT_LOG, all_threads=True)
        atexit.register(_close_faulthandler)
    except Exception:  # noqa: BLE001
        pass


_install_faulthandler()


def _install_crash_log():
    """把未捕获异常写进 logs\\crash_日期.log，pythonw 下也能事后查。

    pythonw 没有控制台，崩了什么都留不下，只能靠这个。
    """
    import traceback
    logs = os.path.join(indexer.BASE_DIR, "logs")
    try:
        os.makedirs(logs, exist_ok=True)
    except OSError:
        return

    def hook(exc_type, exc, tb):
        try:
            p = os.path.join(logs, "crash_%s.log" % time.strftime("%Y%m%d"))
            with open(p, "a", encoding="utf-8") as fh:
                fh.write("\n===== %s =====\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
                traceback.print_exception(exc_type, exc, tb, file=fh)
        except Exception:  # noqa: BLE001
            pass
        try:
            sys.__excepthook__(exc_type, exc, tb)
        except Exception:  # noqa: BLE001
            pass

    sys.excepthook = hook


_install_crash_log()


def export_dir_for(src: str) -> str:
    stem = os.path.splitext(os.path.basename(src))[0] or "素材"
    return os.path.join(indexer.work_root(), "导出", stem)


# --------------------------------------------------------------------------
# 设置：各类导出分别指定输出文件夹
# --------------------------------------------------------------------------
SETTINGS_PATH = os.path.join(indexer.BASE_DIR, "conf", "settings.json")

# 留空 = 用默认目录（工作目录\导出\<素材名>）
DEFAULT_SETTINGS = {
    "out_single": "",
    "out_merge": "",
    "out_autocut": "",
    # 输出保留哪些音轨（音轨序号，从 1 起，逗号分隔）。空 = 自动去掉静音轨。
    "autocut_tracks": "",
    # 训练产物（转写缓存/中间文件）放哪。留空 = 工具目录\cache_learn
    "train_dir": "",
    # 单个卡片（片段）最长多少秒，± 是允许的浮动；重新分析后生效
    "card_max": "45",
    "card_tol": "6",
    # 是否生成卡片缩略图。一句一张卡时有两千多张，机械盘上要 9 分钟；
    # 挑片主要看台词，需要看图时双击卡片会立刻抓那一帧。
    "thumbs": "0",
    # 用户只设置精确内容保留比例；cut_level 是自动派生的旧链路兼容字段。
    "cut_level": "medium",
    "keep_ratio": 0.75,
    # 剪辑专项：gameplay=游戏实况；general=通用兼容
    "edit_mode": "gameplay",
    # 1 = 跳过导演读片，直接用索引里已有的剧本/导演结果
    "skip_director": "0",
    # 1 = 出片时把字幕烧进画面；0 = 只生成 _字幕.srt/.ass 放在成片旁边
    "burn_subs": "0",
    # 1 = 自动查重复录制（同一段说了两遍只留更完整的一版）
    "dedupe": "1",
    # 1 = 自动配 BGM（曲库在 conf/bgm.json 里配）
    "bgm": "1",
    # 智能剪辑语言/决策模型。默认保持完全本地；API Key 只持久化，
    # 不进入状态文案、普通日志或错误摘要。
    "llm_provider": "local",
    "llm_api_base_url": "",
    "llm_api_key": "",
    "llm_api_model": "",
    "llm_api_timeout": 120,
}

def load_settings() -> dict:
    return state_store.Settings(state_store.read(SETTINGS_PATH), DEFAULT_SETTINGS)


def save_settings(cfg: dict) -> bool:
    if isinstance(cfg, state_store.Settings):
        cfg.save(SETTINGS_PATH)
    else:
        state_store.patch(SETTINGS_PATH, cfg)
    return True


def resolve_out_dir(kind: str, src: str) -> str:
    """算出这次导出该用哪个目录。

    支持占位符，方便一次设好全系列通用：
        {素材名}  → 素材文件名（不含扩展名）
        {源目录}  → 素材所在目录
    例：D:\\成片\\{素材名}  或  {源目录}\\导出
    """
    stem = os.path.splitext(os.path.basename(src))[0] or "素材"
    srcdir = os.path.dirname(os.path.abspath(src)) if src else ""
    raw = (load_settings().get(kind) or "").strip()
    if not raw:
        return export_dir_for(src)
    for a, b in (("{素材名}", stem), ("{name}", stem),
                 ("{源目录}", srcdir), ("{src_dir}", srcdir)):
        raw = raw.replace(a, b)
    return os.path.expandvars(raw)


class BurnWorker(QThread):
    """烧录字幕（要重新编码，慢）。"""
    status = Signal(str)
    ok = Signal(str)
    err = Signal(str)

    def __init__(self, data: dict, style: dict, out_path: str):
        super().__init__()
        self.data, self.style, self.out_path = data, style, out_path

    def run(self):
        try:
            import subtitles as sd
            idx_dir = self.data.get("index_dir") or ""
            ass = os.path.join(idx_dir, "_字幕.ass") if idx_dir else self.out_path + ".ass"
            sd.write_ass(self.data, ass, self.style)
            self.status.emit("字幕文件已生成，开始烧录（要几分钟）…")
            sd.burn(self.data.get("source"), ass, self.out_path,
                    on_log=self.status.emit)
            self.ok.emit(self.out_path)
        except Exception as exc:  # noqa: BLE001
            self.err.emit("%s: %s" % (type(exc).__name__, exc))


class TrainWorker(QThread):
    """跑 learn.py，把输出实时贴到界面。"""
    status = Signal(str)
    ok = Signal(str)
    err = Signal(str)

    def __init__(self, pairs: list, train_dir: str = ""):
        super().__init__()
        self.pairs = pairs
        self.train_dir = train_dir

    def run(self):
        try:
            import subprocess as _sp
            script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "learn.py")
            cmd = ([sys.executable, "--run-script", script]
                   if getattr(sys, "frozen", False)
                   else [sys.executable, "-X", "utf8", script])
            try:
                import winproc as _wp
                cmd = _wp.script_cmd(script)   # 打包版会换成 exe --run-script，不开新窗口
            except Exception:
                # 打包版的 sys.executable 是 GUI 主程序，绝不能裸接 .py，
                # 否则后台任务会再次创建一个同名空壳窗口。
                pass
            if self.train_dir:
                cmd += ["--dir", self.train_dir]
            for raw, fin in self.pairs:
                cmd += ["--pair", raw, fin]
            proc = _sp.Popen(cmd, stdout=_sp.PIPE, stderr=_sp.STDOUT, text=True,
                             encoding="utf-8", errors="replace",
                             creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0))
            for line in proc.stdout:
                line = line.rstrip()
                if line:
                    self.status.emit(line)
            if proc.wait() == 0:
                self.ok.emit("训练完成")
            else:
                self.err.emit("训练进程退出码 %d" % proc.returncode)
        except Exception as exc:  # noqa: BLE001
            self.err.emit("%s: %s" % (type(exc).__name__, exc))


class _SafeCloseDialog(QDialog):
    """关窗口前先停掉自己的后台线程，避免线程还在跑、窗口关不掉。"""

    def _own_worker(self):
        return getattr(self, "worker", None)

    def _halt(self):
        w = self._own_worker()
        if w is not None and hasattr(w, "isRunning") and w.isRunning():
            try:
                if hasattr(w, "terminate"):
                    w.terminate()
                w.wait(1500)
            except Exception:  # noqa: BLE001
                pass

    def _check_local_llm(self):
        """自检本地模型服务；缺了就在状态栏说明后果（返回缺失原因，空串=正常）。"""
        import llm_config
        from memory_config import app_home
        if llm_config.api_settings().get("enabled"):
            return ""
        base = app_home()
        exe = os.path.join(base, "bin", "llama", "llama-server.exe")
        llm_dir = os.path.join(base, "models", "llm")
        models = []
        try:
            models = [f for f in os.listdir(llm_dir) if f.lower().endswith(".gguf")]
        except OSError:
            models = []
        reason = ""
        if not os.path.isfile(exe):
            reason = "缺 bin\\llama\\llama-server.exe（%s）" % exe
        elif not models:
            reason = "缺 models\\llm\\*.gguf"
        if reason:
            self.status.setText(
                "⚠ 本地模型不可用：%s → 语义分析/剧本会跳过，剪辑只用兜底打分"
                "（用安装器补装，或把别处的 bin\\llama 和 models\\llm 拷过来）" % reason)
            try:
                import time as _t
                d = os.path.join(base, "logs")
                os.makedirs(d, exist_ok=True)
                with open(os.path.join(d, "ui_errors.log"), "a", encoding="utf-8") as fh:
                    fh.write("\n[%s] 本地模型自检失败：%s\n"
                             % (_t.strftime("%Y-%m-%d %H:%M:%S"), reason))
            except OSError:
                pass
        return reason
    def closeEvent(self, event):
        self._halt()
        super().closeEvent(event)

    def reject(self):
        self._halt()
        super().reject()

    def accept(self):
        self._halt()
        super().accept()


SUBTITLE_PRESETS = {
    "经典白字黑边": {"color": "#FFFFFF", "outline": 3, "outline_color": "#101010",
                "shadow": 2, "shadow_color": "#000000", "align": 2,
                "margin_v": 46, "max_chars": 18, "max_lines": 2, "size": 54},
    "醒目黄字": {"color": "#FFD84A", "outline": 4, "outline_color": "#20180B",
              "shadow": 2, "shadow_color": "#000000", "align": 2,
              "margin_v": 56, "max_chars": 14, "max_lines": 2, "size": 62},
    "大字压屏": {"color": "#FFFFFF", "outline": 5, "outline_color": "#000000",
              "shadow": 0, "shadow_color": "#000000", "align": 2,
              "margin_v": 90, "max_chars": 11, "max_lines": 2, "size": 78},
    "小字低调": {"color": "#E6EDF5", "outline": 2, "outline_color": "#0A0A0A",
              "shadow": 1, "shadow_color": "#000000", "align": 2,
              "margin_v": 30, "max_chars": 22, "max_lines": 2, "size": 42},
    "居中无描边": {"color": "#FFFFFF", "outline": 0, "outline_color": "#000000",
               "shadow": 3, "shadow_color": "#000000", "align": 5,
               "margin_v": 0, "max_chars": 16, "max_lines": 2, "size": 56},
}


class SubtitlePreview(QWidget):
    """1080p 模拟画布：按真实像素排字幕，所见即实际渲染位置。

    以前是按控件大小随手缩放，看着差不多但对不上真实位置
    （比如底部距离 46px，在预览里可能是 30 也可能 60）。
    现在固定 1920×1080 逻辑坐标，等比缩放到控件里，位置误差为 0。
    """

    CANVAS_W, CANVAS_H = 1920, 1080

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(280)
        self.setStyleSheet("background:#0a0d11;border:1px solid #26313d;"
                           "border-radius:6px;")
        self.style_conf = {}
        self.sample = "这是一句示例台词，用来看看字幕有多大、在哪、清不清楚。"

    def update_style(self, st, sample=None):
        self.style_conf = dict(st or {})
        if sample:
            self.sample = sample
        self.update()

    def _canvas_rect(self):
        """在控件里取一个居中的 16:9 区域（留边，保证比例正确）。"""
        w, h = self.width() - 24, self.height() - 40
        if w <= 0 or h <= 0:
            return 0, 0, 0, 0
        if w / 16.0 < h / 9.0:
            cw = w
            ch = w * 9 // 16
        else:
            ch = h
            cw = h * 16 // 9
        cx = (self.width() - cw) // 2
        cy = (self.height() - ch) // 2 + 8
        return cx, cy, cw, ch

    def paintEvent(self, _ev):
        from PySide6.QtGui import (QPainter, QColor, QFont, QPainterPath,
                                   QPen, QLinearGradient)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cx, cy, cw, ch = self._canvas_rect()
        if cw <= 0:
            p.end()
            return
        k = cw / float(self.CANVAS_W)      # 逻辑像素 → 屏幕像素

        # 假画面：上深下浅，白字和描边都看得清
        bg = QLinearGradient(cx, cy, cx, cy + ch)
        bg.setColorAt(0.0, QColor("#1b2430"))
        bg.setColorAt(0.55, QColor("#25303a"))
        bg.setColorAt(1.0, QColor("#33402e"))
        p.fillRect(cx, cy, cw, ch, bg)

        # 安全区参考线（中间 90%）
        p.setPen(QPen(QColor(66, 120, 170, 110),
                      1, Qt.DashLine))
        m = int(self.CANVAS_W * 0.05 * k)
        p.drawRect(cx + m, cy + m, cw - 2 * m, ch - 2 * m)

        st = self.style_conf or {}
        size = max(8, int(float(st.get("size", 54)) * k))
        f = QFont(st.get("font") or "", size)
        f.setBold(True)
        p.setFont(f)
        fm = p.fontMetrics()

        mc = max(4, int(st.get("max_chars", 18)))
        max_lines = max(1, int(st.get("max_lines", 2)))
        txt = self.sample[: mc * max_lines]
        lines = [txt[i:i + mc] for i in range(0, len(txt), mc)][:max_lines]

        lh = fm.height() + max(2, int(6 * k))
        block_h = lh * len(lines)
        align = int(st.get("align", 2))
        mv = int(float(st.get("margin_v", 46)) * k)

        if align == 5:                       # 居中
            top = cy + (ch - block_h) // 2
        elif align == 8:                     # 顶部
            top = cy + mv
        else:                                # 底部（ASS alignment 2）
            top = cy + ch - mv - block_h

        fill = QColor(st.get("color", "#FFFFFF"))
        ocolor = QColor(st.get("outline_color", "#101010"))
        owidth = max(0, int(float(st.get("outline", 3)) * k))

        for i, ln in enumerate(lines):
            tw = fm.horizontalAdvance(ln)
            x = cx + (cw - tw) // 2
            y = top + fm.ascent() + i * lh
            path = QPainterPath()
            path.addText(x, y, f, ln)
            if owidth > 0:
                pen = QPen(ocolor)
                pen.setWidth(owidth * 2)
                pen.setJoinStyle(Qt.RoundJoin)
                p.setPen(pen)
                p.setBrush(ocolor)
                p.drawPath(path)
            p.setPen(Qt.NoPen)
            p.setBrush(fill)
            p.drawPath(path)

        # 标注：告诉玩家这是 1080p、距边多少像素
        p.setPen(QColor("#7f8b99"))
        p.setFont(QFont("", max(9, int(12 * self.height() / 400.0))))
        pos_name = {5: "垂直居中", 8: "顶部"}.get(align, "底部")
        tip = "1920×1080 模拟 · %s · 距边 %d px · 字号 %d" % (
            pos_name, int(float(st.get("margin_v", 46))), int(float(st.get("size", 54))))
        p.drawText(cx, cy - 6 if cy > 18 else cy + ch + 16, tip)
        p.end()


class SubtitleDialog(_SafeCloseDialog):
    """字幕：导出 SRT，或按固定样式烧进画面。"""

    def __init__(self, parent, data):
        super().__init__(parent)
        self.data = data
        self.setWindowTitle("字幕")
        self.setMinimumWidth(680)
        import subtitles as sd
        st = sd.load_style()

        root = QVBoxLayout(self)
        tip = QLabel("导出 SRT 给平台用；烧录字幕会把字直接压进画面（要重新编码）。")
        tip.setObjectName("muted")
        root.addWidget(tip)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.addWidget(QLabel("样式"), 0, 0)
        self.preset = QComboBox()
        self._reload_styles()
        self.preset.currentIndexChanged.connect(self._apply_preset)
        grid.addWidget(self.preset, 0, 1, 1, 2)
        _btns = QHBoxLayout()
        _b_save = QPushButton("保存为…")
        _b_save.setFixedHeight(24)
        _b_save.clicked.connect(self._save_style)
        _b_del = QPushButton("删除")
        _b_del.setFixedHeight(24)
        _b_del.clicked.connect(self._delete_style)
        _btns.addWidget(_b_save)
        _btns.addWidget(_b_del)
        grid.addLayout(_btns, 0, 3)

        grid.addWidget(QLabel("字体"), 1, 0)
        self.font = QComboBox()
        cur = st.get("font", "")
        for _f in sd.list_fonts(detail=True):
            # 下拉显示中文名，值是 ASS 要用的家族名；
            # 没有中文字形的明确标出来，免得选了以后满屏方块
            _lab = _f["label"] if _f["cjk"] else _f["label"] + "（不含中文字形）"
            self.font.addItem(_lab, _f["family"])
        _i = -1
        if cur:
            _i = self.font.findData(cur)
            if _i < 0:
                _i = self.font.findText(cur)
        if _i < 0:
            # 这台电脑没装原来的字体（换机器、拷样式文件都会遇到）：
            # 用本机现挑的默认字体，而不是落到列表第一个
            _d = sd.default_font()
            _i = self.font.findData(_d) if _d else -1
            if cur:
                self._font_note = "这台电脑没装字体「%s」，先用「%s」代替" % (
                    cur, _d or "默认")
        if _i >= 0:
            self.font.setCurrentIndex(_i)
        grid.addWidget(self.font, 1, 1, 1, 3)

        grid.addWidget(QLabel("字号"), 2, 0)
        self.size = QLineEdit(str(st.get("size", 54)))
        self.size.setFixedWidth(80)
        grid.addWidget(self.size, 2, 1)
        grid.addWidget(QLabel("每行字数"), 2, 2)
        self.mc = QLineEdit(str(st.get("max_chars", 18)))
        self.mc.setFixedWidth(80)
        grid.addWidget(self.mc, 2, 3)

        grid.addWidget(QLabel("字色"), 3, 0)
        self.color_btn = QPushButton()
        self.color_btn.setFixedSize(80, 24)
        self.color_btn.clicked.connect(lambda: self._pick_color("color"))
        grid.addWidget(self.color_btn, 3, 1)
        grid.addWidget(QLabel("描边"), 3, 2)
        self.outline = QLineEdit(str(st.get("outline", 3)))
        self.outline.setFixedWidth(80)
        grid.addWidget(self.outline, 3, 3)

        grid.addWidget(QLabel("位置"), 4, 0)
        self.pos = QComboBox()
        self.pos.addItem("底部", 2)
        self.pos.addItem("居中", 5)
        self.pos.addItem("顶部", 8)
        _idx = self.pos.findData(int(st.get("align", 2)))
        if _idx >= 0:
            self.pos.setCurrentIndex(_idx)
        self.pos.currentIndexChanged.connect(self._refresh_preview)
        grid.addWidget(self.pos, 4, 1)
        grid.addWidget(QLabel("最多行数"), 4, 2)
        self.maxlines = QLineEdit(str(st.get("max_lines", 2)))
        self.maxlines.setFixedWidth(80)
        grid.addWidget(self.maxlines, 4, 3)
        root.addLayout(grid)

        self.preview = SubtitlePreview()
        root.addWidget(self.preview, 1)

        for _w in (self.size, self.mc, self.outline, self.maxlines):
            _w.textChanged.connect(self._refresh_preview)
        self.font.currentIndexChanged.connect(self._refresh_preview)

        self._refresh_preview()

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFixedHeight(110)
        if getattr(self, "_font_note", ""):
            self.log.appendPlainText(self._font_note)
        root.addWidget(self.log)

        self._has_data = bool((self.data or {}).get("segments"))
        btns = QHBoxLayout()
        b_srt = QPushButton("导出 SRT…")
        b_srt.clicked.connect(self.export_srt)
        b_ass = QPushButton("导出 ASS…")
        b_ass.clicked.connect(self.export_ass)
        b_burn = QPushButton("烧录字幕…")
        b_burn.setObjectName("primary")
        b_burn.clicked.connect(self.burn)
        b_close = QPushButton("关闭")
        b_close.clicked.connect(self.accept)
        btns.addWidget(b_srt)
        btns.addWidget(b_ass)
        btns.addWidget(b_burn)
        if not self._has_data:
            for _b in (b_srt, b_ass, b_burn):
                _b.setEnabled(False)
            self.log.appendPlainText(
                "还没打开素材：现在可以调样式并「保存为…」，导出要等打开素材后才行。")
        btns.addStretch(1)
        btns.addWidget(b_close)
        root.addLayout(btns)

    def _sample_text(self):
        """预览用真实台词，比示例句更有参考价值。"""
        try:
            segs = (self.data or {}).get("segments") or []
            for it in segs[3:8]:
                t = str(it[2]).strip()
                if len(t) >= 8:
                    return t
        except Exception:  # noqa: BLE001
            pass
        return None

    def _reload_styles(self, keep=None):
        import subtitles as sd
        cur = keep or (self.preset.currentData() if self.preset.count() else None)
        self.preset.blockSignals(True)
        self.preset.clear()
        self.preset.addItem("（自定义）", None)
        for _n in sd.load_styles():
            self.preset.addItem(_n, _n)
        if cur:
            i = self.preset.findData(cur)
            if i >= 0:
                self.preset.setCurrentIndex(i)
        self.preset.blockSignals(False)

    def _save_style(self):
        import subtitles as sd
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "保存样式", "给这个样式起个名字：")
        if not ok or not name.strip():
            return
        st = self._style()
        if sd.save_named(name, st):
            self._reload_styles(keep=name.strip())
            self.log.appendPlainText("样式已保存：%s" % name.strip())
        else:
            self.log.appendPlainText("保存失败")

    def _delete_style(self):
        import subtitles as sd
        name = self.preset.currentData()
        if not name:
            return
        if sd.delete_named(name):
            self._reload_styles(keep=None)
            self.log.appendPlainText("已删除样式：%s" % name)
        else:
            self.log.appendPlainText("内置样式不能删")

    def _apply_preset(self, _i=0):
        name = self.preset.currentData()
        if not name:
            return
        import subtitles as sd
        p = sd.load_styles().get(name)
        if not p:
            return
        self.size.setText(str(p["size"]))
        self.mc.setText(str(p["max_chars"]))
        self.outline.setText(str(p["outline"]))
        self.maxlines.setText(str(p["max_lines"]))
        i = self.pos.findData(p["align"])
        if i >= 0:
            self.pos.setCurrentIndex(i)
        self._color = p["color"]
        self._paint_color_btn()
        self._refresh_preview()

    def _pick_color(self, key):
        from PySide6.QtWidgets import QColorDialog
        cur = getattr(self, "_color", self._style().get("color", "#FFFFFF"))
        c = QColorDialog.getColor(QColor(cur), self, "选字幕颜色")
        if c.isValid():
            self._color = c.name().upper()
            self._paint_color_btn()
            self._refresh_preview()

    def _paint_color_btn(self):
        c = getattr(self, "_color", "#FFFFFF")
        self.color_btn.setText(c)
        self.color_btn.setStyleSheet(
            "background:%s;color:%s;border:1px solid #3a4655;border-radius:4px;"
            % (c, "#101010" if c.upper() > "#888888" else "#FFFFFF"))

    def _refresh_preview(self, *_a):
        st = self._style()
        self.preview.update_style(st, self._sample_text())

    def _style(self):
        import subtitles as sd
        st = sd.load_style()
        st["font"] = self.font.currentData() or self.font.currentText()
        try:
            st["size"] = int(self.size.text())
        except ValueError:
            pass
        try:
            st["max_chars"] = int(self.mc.text())
        except ValueError:
            pass
        try:
            st["outline"] = int(self.outline.text())
        except ValueError:
            pass
        try:
            st["max_lines"] = int(self.maxlines.text())
        except ValueError:
            pass
        st["align"] = int(self.pos.currentData() or 2)
        if getattr(self, "_color", None):
            st["color"] = self._color
        sd.save_style(st)
        return st

    def export_ass(self):
        """单独导出 ASS：带完整样式，PR/剪映/originals 都能直接导入。"""
        import subtitles as sd
        segs = self._segments()
        if not segs:
            self.log.appendPlainText("没有逐句时间轴，先重新分析素材。")
            return
        default = os.path.join(export_dir_for(self.data.get("source", "")),
                               (self.data.get("name") or "字幕") + ".ass")
        path, _f = QFileDialog.getSaveFileName(self, "导出 ASS", default,
                                               "ASS 字幕 (*.ass)")
        if not path:
            return
        try:
            _p, n = sd.write_ass(self.data, path, self._style())
            self.log.appendPlainText("已导出 ASS：%s（%d 句）" % (_p, n))
        except Exception as exc:  # noqa: BLE001
            self.log.appendPlainText("导出失败：%s" % exc)

    def export_srt(self):
        import subtitles as sd
        stem = os.path.splitext(os.path.basename(self.data.get("source") or "字幕"))[0]
        p, _n = QFileDialog.getSaveFileName(self, "保存字幕", stem + ".srt",
                                            "字幕 (*.srt)")
        if not p:
            return
        try:
            path, n = sd.write_srt(self.data, p, self._style())
            self.log.appendPlainText("已导出 %s（%d 条）" % (path, n))
        except Exception as exc:  # noqa: BLE001
            self.log.appendPlainText("失败：%s" % exc)

    def burn(self):
        stem = os.path.splitext(os.path.basename(self.data.get("source") or "视频"))[0]
        p, _n = QFileDialog.getSaveFileName(self, "保存带字幕的视频",
                                            stem + "_字幕.mp4", "视频 (*.mp4)")
        if not p:
            return
        st = self._style()
        self.worker = BurnWorker(self.data, st, p)
        self.worker.status.connect(self.log.appendPlainText)
        self.worker.ok.connect(lambda x: self.log.appendPlainText("完成：%s" % x))
        self.worker.err.connect(lambda e: self.log.appendPlainText("失败：%s" % e))
        self.worker.start()
        self.log.appendPlainText("开始烧录…")


class DropList(QListWidget):
    """能拖文件进来的列表。拖文件夹会把它里面的视频都加进来。"""

    VEXT = (".mp4", ".mkv", ".mov", ".flv", ".ts")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setAlternatingRowColors(False)   # 深色主题下隔行变色会冒白带
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.ElideMiddle)
        self.setWordWrap(False)

    def paths(self):
        return [self.item(i).data(Qt.UserRole) for i in range(self.count())]

    def add_paths(self, paths):
        have = set(self.paths())
        _ = have
        added = 0
        for p in paths:
            files = []
            if os.path.isdir(p):
                for dp, _d, fs in os.walk(p):
                    for f in fs:
                        if f.lower().endswith(self.VEXT):
                            files.append(os.path.join(dp, f))
            elif p.lower().endswith(self.VEXT):
                files = [p]
            for f in files:
                if f in have:
                    continue
                it = QListWidgetItem("%s    （%s）"
                                     % (os.path.basename(f),
                                        os.path.basename(os.path.dirname(f))))
                it.setData(Qt.UserRole, f)
                it.setToolTip(f)
                self.addItem(it)
                have.add(f)
                added += 1
        return added

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            n = self.add_paths(paths)
            event.acceptProposedAction()
            parent = self.window()
            if hasattr(parent, "refresh_pairs"):
                parent.refresh_pairs()
            return
        super().dropEvent(event)


class TrainDialog(_SafeCloseDialog):
    """左边原素材、右边成品，按行配对；两边都支持拖拽。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("训练：教它你的剪辑口味")
        self.setMinimumSize(900, 620)
        self.worker = None

        root = QVBoxLayout(self)
        tip = QLabel("把文件拖进左右两边即可。**按行配对**：左 1 配右 1，左 2 配右 2。"
                     "拖文件夹会自动找出里面的视频。至少 3 组才有参考价值。")
        tip.setObjectName("muted")
        tip.setWordWrap(True)
        root.addWidget(tip)

        cols = QHBoxLayout()
        self.left = self._column(cols, "原素材（录播）", "原始录播")
        line = QFrame()
        line.setFrameShape(QFrame.VLine)
        line.setStyleSheet("color:#26313d;")
        cols.addWidget(line)
        self.right = self._column(cols, "剪辑成品", "剪好的成品")
        root.addLayout(cols)

        self.pair_label = QLabel("还没有配对")
        self.pair_label.setObjectName("muted")
        root.addWidget(self.pair_label)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFixedHeight(150)
        root.addWidget(self.log)

        foot = QHBoxLayout()
        self.btn_stop = QPushButton("停止")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop)
        self.btn_go = QPushButton("开始训练")
        self.btn_go.setObjectName("primary")
        self.btn_go.clicked.connect(self.start)
        b_close = QPushButton("关闭")
        b_close.clicked.connect(self.accept)
        foot.addWidget(self.btn_stop)
        foot.addStretch(1)
        foot.addWidget(b_close)
        foot.addWidget(self.btn_go)
        try:
            from . import theme as _th
            _p4, _b4 = _th.band("输出", "", mark="④")
            _b4.addLayout(foot)
            root.addWidget(_p4)
        except Exception:
            root.addLayout(foot)

    def _column(self, parent_layout, title, kind):
        is_left = kind == "原始录播"
        accent = "#7fc8ff" if is_left else "#8fd694"
        tag = "L" if is_left else "R"

        frame = QFrame()
        frame.setObjectName("col%d" % 0)
        frame.setStyleSheet(
            "QFrame#colBox{border:1px solid %s;border-radius:8px;background:#10161d;}"
            % accent)
        frame.setObjectName("colBox")
        box = QVBoxLayout(frame)
        box.setContentsMargins(10, 8, 10, 8)
        box.setSpacing(6)

        head = QLabel("● %s（0）" % title)
        head.setStyleSheet("color:%s;font-weight:700;font-size:13px;" % accent)
        box.addWidget(head)

        hint = QLabel("把文件或文件夹拖到这里" if is_left
                      else "把你剪好的成品拖到这里")
        hint.setAlignment(Qt.AlignCenter)
        hint.setStyleSheet("color:#6b7787;border:1px dashed %s;"
                           "border-radius:6px;padding:26px 8px;" % accent)
        box.addWidget(hint)
        hint.hide()

        lst = DropList()
        lst.setMinimumHeight(250)
        lst.setStyleSheet(
            "QListWidget{background:#0b0f14;border:1px solid #26313d;border-radius:6px;}"
            "QListWidget::item{padding:7px 8px;border-bottom:1px solid #161d25;}"
            "QListWidget::item:selected{background:#1d3a55;color:#ffffff;}")
        box.addWidget(lst, 1)

        row = QHBoxLayout()
        b_add = QPushButton("添加…")
        b_add.clicked.connect(lambda _=False: self._add(lst, kind))
        b_del = QPushButton("移除")
        b_del.clicked.connect(lambda _=False: self._remove(lst))
        b_clr = QPushButton("清空")
        b_clr.clicked.connect(lambda _=False: self._clear(lst))
        for b in (b_add, b_del, b_clr):
            b.setFixedHeight(26)
            row.addWidget(b)
        row.addStretch(1)
        box.addLayout(row)

        frame.setMinimumWidth(360)
        parent_layout.addWidget(frame, 1)
        lst._head = head
        lst._hint = hint
        lst._title = title
        return lst

    # ---------- 列表操作 ----------
    def _add(self, lst, kind):
        files, _f = QFileDialog.getOpenFileNames(self, "选择%s" % kind, "",
                                                 "视频 (*.mp4 *.mkv *.mov *.flv)")
        if not files:
            return
        n = lst.add_paths(files)
        self.log.appendPlainText("已添加 %d 个%s" % (n, kind))
        self.refresh_pairs()

    def _remove(self, lst):
        for it in lst.selectedItems():
            lst.takeItem(lst.row(it))
        self.refresh_pairs()

    def _clear(self, lst):
        lst.clear()
        self.refresh_pairs()

    def refresh_pairs(self):
        nl, nr = self.left.count(), self.right.count()
        for lst, n in ((self.left, nl), (self.right, nr)):
            if hasattr(lst, "_head"):
                lst._head.setText("● %s（%d）" % (lst._title, n))
            if hasattr(lst, "_hint"):
                lst._hint.setVisible(n == 0)
        n = min(nl, nr)
        if nl == 0 and nr == 0:
            self.pair_label.setText("还没有配对")
        elif nl != nr:
            self.pair_label.setText("左 %d 个 / 右 %d 个 —— 数量不一致，"
                                    "只按前 %d 组配对（请补齐或删掉多余的）"
                                    % (nl, nr, n))
        else:
            self.pair_label.setText("已配对 %d 组，可以开始训练" % n)
        self.btn_go.setEnabled(n > 0)

    # ---------- 训练 ----------
    def start(self):
        pairs = list(zip(self.left.paths(), self.right.paths()))
        if not pairs:
            QMessageBox.information(self, "还没有配对", "左右两边各放至少一个文件。")
            return
        if len(pairs) < 3:
            self.log.appendPlainText("提示：只有 %d 组，学到的东西有限（建议 3 组以上）" % len(pairs))
        self.btn_go.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.log.appendPlainText("开始训练：%d 组，转写+对齐+拟合，可能要几分钟…" % len(pairs))
        _td = load_settings().get("train_dir", "")
        self.worker = TrainWorker(pairs, train_dir=_td)
        self.worker.status.connect(self.log.appendPlainText)
        self.worker.ok.connect(self._on_trained)
        self.worker.err.connect(self._on_train_err)
        self.worker.start()

    def _on_trained(self, msg):
        self.btn_go.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.log.appendPlainText(msg)
        self.log.appendPlainText("模型已更新，下次智能剪辑会用它判断。")

    def _on_train_err(self, err):
        self.btn_go.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.log.appendPlainText("失败：%s" % err)

    def _stop(self):
        self._halt()
        self.log.appendPlainText("已停止训练")
        self.btn_go.setEnabled(True)
        self.btn_stop.setEnabled(False)


class ModelDownloadWorker(QThread):
    """后台下载模型档位，带进度。"""

    progress = Signal(int, int)      # 已下 MB, 总 MB
    ok = Signal(str)
    err = Signal(str)

    def __init__(self, tier):
        super().__init__()
        self.tier = tier
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        try:
            import llm_models as models
            p = models.download(
                self.tier,
                on_progress=lambda a, b: self.progress.emit(int(a), int(b)),
                should_stop=lambda: self._stop)
            self.ok.emit(p)
        except Exception as exc:  # noqa: BLE001
            self.err.emit("%s: %s" % (type(exc).__name__, exc))


class ModelDialog(_SafeCloseDialog):
    """模型档位：看有哪些、下没下、用哪个。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("本地模型档位")
        self.setMinimumWidth(680)
        self.worker = None

        root = QVBoxLayout(self)
        tip = QLabel(self._gpu_line() + "\n这些模型都在本机跑，不联网、不上传素材。"
                     "档位越高判断越准，但占显存和硬盘。")
        tip.setObjectName("muted")
        tip.setWordWrap(True)
        root.addWidget(tip)

        self.list = QListWidget()
        self.list.setMinimumHeight(150)
        root.addWidget(self.list, 1)

        self.bar = LiveBar()
        root.addWidget(self.bar)
        self.status = QLabel("")
        self.status.setObjectName("muted")
        root.addWidget(self.status)

        foot = QHBoxLayout()
        self.btn_dl = QPushButton("下载")
        self.btn_dl.clicked.connect(self._download)
        self.btn_use = QPushButton("使用这个")
        self.btn_use.setObjectName("primary")
        self.btn_use.clicked.connect(self._use)
        self.btn_del = QPushButton("删除")
        self.btn_del.clicked.connect(self._delete)
        b_close = QPushButton("关闭")
        b_close.clicked.connect(self.accept)
        foot.addWidget(self.btn_del)
        foot.addStretch(1)
        foot.addWidget(b_close)
        foot.addWidget(self.btn_dl)
        foot.addWidget(self.btn_use)
        root.addLayout(foot)

        self._refresh()

    def _gpu_line(self):
        """显示显卡和显存，玩家好判断自己能扛哪个档位。"""
        try:
            import subprocess
            exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                               "System32", "nvidia-smi.exe")
            p = subprocess.run([exe, "--query-gpu=name,memory.total",
                                "--format=csv,noheader"],
                               capture_output=True, text=True, errors="replace",
                               timeout=6,
                               creationflags=0x08000000)
            line = (p.stdout or "").strip().splitlines()[0]
            name, mem = [x.strip() for x in line.split(",")]
            gb = float(mem.split()[0]) / 1024.0
            return ("你的显卡：%s · 共 %.1f GB 显存"
                    "（只需安装一个模型，所有本地岗位统一使用）" % (name, gb))
        except Exception:  # noqa: BLE001
            return "没读到显卡信息，下载前先看下面各档位的显存需求"

    def _refresh(self):
        import llm_models as models
        import llm_config
        cfg = llm_config.load()
        cur = llm_config.active_tier(cfg)
        for _c in models.CATALOG:
            models.repair(_c["tier"])      # 把没下完却占了正式文件名的降级
        self.list.clear()
        for c in models.CATALOG:
            have = models.downloaded(c["tier"])
            if have:
                st = "已下载 %.1f GB" % models.size_gb(c["tier"])
            else:
                part = models.path_of(c["tier"]) + ".part"
                if os.path.isfile(part):
                    _g = os.path.getsize(part) / (1024 ** 3)
                    _pct = (_g / c["size"] * 100) if c["size"] else 0
                    st = "下载未完成 %.1f / %.1f GB（%.0f%%）——点下载接着下" % (
                        _g, c["size"], _pct)
                else:
                    st = "未下载（约 %.1f GB）" % c["size"]
            # ★ 只标“已下载且正在用”的档位，没下完的不算
            _sel = c["tier"] == cur
            mark = "★" if (_sel and have) else ("·" if _sel else " ")
            _vr = c.get("vram", 0)
            _sp = c.get("speed", "")
            _ms = "实测" if c.get("measured") else "估算"
            perf = "显存约 %.1f GB%s · %s" % (_vr, ("（" + _ms + "）") if _sp else "", _sp)
            it = QListWidgetItem("%s %s    %s\n      占用：%s\n      %s"
                                 % (mark, c["name"], st, perf, c["note"]))
            it.setData(Qt.UserRole, c["tier"])
            self.list.addItem(it)

    def _tier(self):
        it = self.list.currentItem() or (
            self.list.item(0) if self.list.count() else None)
        return it.data(Qt.UserRole) if it else None

    def _download(self):
        import llm_models as models
        tier = self._tier()
        if not tier:
            return
        if models.downloaded(tier):
            self.status.setText("这个档位已经下载好了")
            return
        models.repair(tier)
        self.btn_dl.setEnabled(False)
        self.bar.start(marquee=False)
        self.worker = ModelDownloadWorker(tier)
        self.worker.progress.connect(self._on_prog)
        self.worker.ok.connect(self._on_ok)
        self.worker.err.connect(self._on_err)
        self.worker.start()

    def _on_prog(self, a, b):
        if b > 0:
            self.bar.setValue(int(a * 1000 / b))
        self.status.setText("下载中：%d MB / %d MB" % (a, b))

    def _on_ok(self, _path):
        self.bar.stop(finished=True)
        self.btn_dl.setEnabled(True)
        self.status.setText("下载完成，可以点「使用这个」")
        self._refresh()

    def _on_err(self, msg):
        self.bar.stop()
        self.btn_dl.setEnabled(True)
        self.status.setText("下载失败：%s" % msg[:120])

    def _use(self):
        import llm_models as models
        import llm_config
        tier = self._tier()
        if not tier:
            return
        if not models.downloaded(tier):
            QMessageBox.information(self, "还没下载", "先下载这个档位再用。")
            return
        llm_config.select_model(tier, models.info(tier)["file"])
        self._refresh()
        self.status.setText(
            "已切换：字幕、分析、编剧、剪辑和导演全流程统一使用 %s"
            % models.info(tier)["name"])

    def _delete(self):
        import llm_models as models
        tier = self._tier()
        if not tier or not models.downloaded(tier):
            return
        if QMessageBox.question(self, "删除模型",
                                "删掉这个档位的模型文件？下次要用得重新下载。") != QMessageBox.Yes:
            return
        models.delete(tier)
        self._refresh()
        self.status.setText("已删除")


class LiveBar(QProgressBar):
    """会动的进度条：工作时有流动光带 + 呼吸感，停下就静止。

    原来只有一条静止的蓝条，看不出程序到底在不在动，尤其卡在某个阶段时
    很像死机。这里在有任务时叠一条滚动的亮带，进度未知（marquee）时来回扫。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setRange(0, 1000)
        self.setTextVisible(False)
        self.setFixedHeight(10)
        self._phase = 0.0
        self._active = False
        self._marquee = False
        self._done = False
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)
        self.setStyleSheet("QProgressBar{border:none;background:#1b232c;"
                           "border-radius:5px;}")

    def start(self, marquee: bool = False):
        self._active = True
        self._marquee = marquee
        self._done = False
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def stop(self, finished: bool = False):
        self._active = False
        self._timer.stop()
        self._done = finished
        if finished:
            self.setValue(1000)
        self.update()

    def setValue(self, v):
        """进度按 2% 一档显示。

        精确到 0.1% 没有意义，反而让人盯着数字怀疑卡住了；
        按 2% 走，误差 ±1% 之内，符合"大概到哪了"的预期。
        """
        try:
            v = int(v)
        except (TypeError, ValueError):
            return
        if v < 1000:
            v = (v // 20) * 20
        super().setValue(v)

    def _tick(self):
        self._phase = (self._phase + 0.035) % 1.0
        self.update()

    def paintEvent(self, _ev):
        try:
            self._paint()
        except Exception:  # noqa: BLE001
            # 进度条画不出来事小，崩溃事大
            pass

    def _paint(self):
        from PySide6.QtGui import QPainter, QColor, QLinearGradient
        if self.width() <= 0 or self.height() <= 0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        r = h / 2.0
        # 轨道
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#1b232c"))
        p.drawRoundedRect(0, 0, w, h, r, r)

        if self._marquee and self._active:
            # 进度未知：一段亮带来回扫
            band = int(w * 0.28)
            pos = int((w + band) * ((self._phase * 2) % 1.0)) - band
            grad = QLinearGradient(pos, 0, pos + band, 0)
            grad.setColorAt(0.0, QColor(47, 124, 246, 0))
            grad.setColorAt(0.5, QColor(90, 170, 255, 230))
            grad.setColorAt(1.0, QColor(47, 124, 246, 0))
            p.setBrush(grad)
            p.drawRoundedRect(pos, 0, band, h, r, r)
        else:
            frac = self.value() / 1000.0
            if frac > 0:
                fw = max(h, int(w * frac))
                color = QColor("#3ecf8e") if self._done else QColor("#2f7cf6")
                p.setBrush(color)
                p.drawRoundedRect(0, 0, fw, h, r, r)
                if self._active:
                    # 工作时有亮带在已填充部分上滚
                    band = int(fw * 0.35) or 1
                    pos = int((fw + band) * self._phase) - band
                    grad = QLinearGradient(pos, 0, pos + band, 0)
                    grad.setColorAt(0.0, QColor(255, 255, 255, 0))
                    grad.setColorAt(0.5, QColor(255, 255, 255, 90))
                    grad.setColorAt(1.0, QColor(255, 255, 255, 0))
                    p.setBrush(grad)
                    p.drawRoundedRect(max(0, pos), 0,
                                      min(band, fw - max(0, pos)), h, r, r)
        p.end()


class ProofreadWorker(QThread):
    """字幕纠错：直接调 proofread.py，把它的输出实时贴到界面上。"""
    status = Signal(str)
    ok = Signal(str)
    err = Signal(str)

    def __init__(self, index_dir: str):
        super().__init__()
        self.index_dir = index_dir

    def run(self):
        try:
            import subprocess as _sp
            script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                  "proofread.py")
            try:
                import winproc as _wp
                _cmd = _wp.script_cmd(script, [self.index_dir])
            except Exception:
                _cmd = ([sys.executable, "--run-script", script, self.index_dir]
                        if getattr(sys, "frozen", False)
                        else [sys.executable, "-X", "utf8", script,
                              self.index_dir])
            proc = _sp.Popen(_cmd,
                             stdout=_sp.PIPE, stderr=_sp.STDOUT, text=True,
                             encoding="utf-8", errors="replace",
                             creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0))
            for line in proc.stdout:
                line = line.rstrip()
                if line:
                    self.status.emit(line)
            rc = proc.wait()
            if rc == 0:
                self.ok.emit(self.index_dir)
            else:
                self.err.emit("纠错进程退出码 %d" % rc)
        except Exception as exc:  # noqa: BLE001
            self.err.emit("%s: %s" % (type(exc).__name__, exc))


class PreviewDialog(QDialog):
    """
    预览一段内容。

    两种用法：
      传 card      —— 先把这一小段切出来（秒切），再播放
      传 play_file —— 直接播放磁盘上已有的文件（比如刚导出的片段）
    """

    def __init__(self, src: str = "", card: dict | None = None,
                 audio_stream: int = 0, parent=None, play_file: str | None = None,
                 audio_streams=None, audio_selection_explicit: bool = False):
        super().__init__(parent)
        self.src = src
        self.card = card or {}
        self.audio_stream = audio_stream
        self.audio_streams = audio_streams
        self.audio_selection_explicit = bool(audio_selection_explicit)
        self.play_file = play_file
        self.clip = ""
        self._own_clip = play_file is None
        self.player = None
        self._dragging = False

        title = (f"预览 · {os.path.basename(play_file)}" if play_file
                 else f"预览 · {self.card.get('id', '')}")
        self.setWindowTitle(title)
        self.resize(900, 580)
        self._build()
        self._prepare()

    def _build(self):
        lay = QVBoxLayout(self)

        if self.play_file:
            head_text = os.path.basename(self.play_file)
        else:
            text = (self.card.get("text") or "（这段没有台词）").strip()
            head_text = (f"{fmt(self.card.get('start', 0))} – {fmt(self.card.get('end', 0))}"
                         f"　{text[:70]}")
        head = QLabel(head_text)
        head.setWordWrap(True)
        lay.addWidget(head)

        if HAS_QT_MEDIA:
            self.video = QVideoWidget(self)
            self.video.setMinimumHeight(340)
            lay.addWidget(self.video, 1)
        else:
            self.video = QLabel("这个环境没有 Qt 多媒体组件，请用下面的按钮打开。", self)
            self.video.setAlignment(Qt.AlignCenter)
            lay.addWidget(self.video, 1)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.sliderPressed.connect(lambda: setattr(self, "_dragging", True))
        self.slider.sliderReleased.connect(self._seek_to_slider)
        lay.addWidget(self.slider)

        bar = QHBoxLayout()
        self.btn_play = QPushButton("暂停")
        self.btn_play.clicked.connect(self.toggle)
        self.btn_replay = QPushButton("重播")
        self.btn_replay.clicked.connect(self.replay)
        self.btn_sys = QPushButton("用系统播放器打开")
        self.btn_sys.clicked.connect(self.open_system)
        bar.addWidget(self.btn_play)
        bar.addWidget(self.btn_replay)
        bar.addStretch(1)
        bar.addWidget(self.btn_sys)
        lay.addLayout(bar)

        self.tip = QLabel("空格 = 播放/暂停，ESC = 关闭")
        self.tip.setObjectName("muted")
        lay.addWidget(self.tip)

    def _prepare(self):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            if self.play_file:
                if not os.path.isfile(self.play_file):
                    raise FileNotFoundError(self.play_file)
                self.clip = self.play_file
            else:
                tmpdir = os.path.join(indexer.temp_root(), "cards_preview")
                os.makedirs(tmpdir, exist_ok=True)
                # 每次用新文件名：上一次的播放器可能还占着旧文件，复用会撞锁
                stamp = int(time.time() * 1000)
                out = os.path.join(
                    tmpdir, f"{self.card['id']}_{int(self.card['start'])}_{stamp}.mp4")
                used_tracks = exporter._cut_preview(
                    self.src, float(self.card["start"]),
                    max(0.3, float(self.card["end"]) - float(self.card["start"])),
                    out, audio_streams=self.audio_streams,
                    fallback_audio_stream=self.audio_stream,
                )
                if len(used_tracks) > 1:
                    scope = "所选" if self.audio_selection_explicit else "全部"
                    self.tip.setText("正在同时播放%s %d 条音轨" %
                                     (scope, len(used_tracks)))
                elif len(used_tracks) == 1 and self.audio_selection_explicit:
                    self.tip.setText("正在播放所选音轨 %d" % (used_tracks[0] + 1))
                elif not used_tracks:
                    self.tip.setText("这段素材没有音轨，将无声播放")
                self.clip = out
        except Exception as exc:  # noqa: BLE001
            self.clip = ""
            self.tip.setText(f"切不出预览片段：{exc}")
        finally:
            QApplication.restoreOverrideCursor()

        if HAS_QT_MEDIA and self.clip:
            self.audio_out = QAudioOutput(self)
            self.audio_out.setVolume(0.9)
            self.player = QMediaPlayer(self)
            self.player.setAudioOutput(self.audio_out)
            self.player.setVideoOutput(self.video)
            self.player.setSource(QUrl.fromLocalFile(self.clip))
            self.player.errorOccurred.connect(self._on_media_error)
            self.player.positionChanged.connect(self._on_position)
            self.player.durationChanged.connect(lambda d: self.slider.setRange(0, 1000))
            self.player.playbackStateChanged.connect(self._on_state)
            # 等预览对话框进入事件循环再开播，避免部分 Qt 后端停在 LoadedMedia。
            QTimer.singleShot(0, self.player.play)

    # ---- 播放控制 ----
    def toggle(self):
        if not self.player:
            return
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def replay(self):
        if self.player:
            self.player.setPosition(0)
            self.player.play()

    def _seek_to_slider(self):
        self._dragging = False
        if self.player and self.player.duration() > 0:
            self.player.setPosition(int(self.player.duration() * self.slider.value() / 1000))

    def _on_position(self, pos):
        if self._dragging:
            return
        d = self.player.duration() if self.player else 0
        if d > 0:
            self.slider.setValue(int(pos * 1000 / d))

    def _on_state(self, state):
        if state == QMediaPlayer.PlayingState:
            self.btn_play.setText("暂停")
        elif state == QMediaPlayer.PausedState:
            self.btn_play.setText("播放")
        else:
            self.btn_play.setText("重播")

    def _on_media_error(self, _err, msg):
        self.tip.setText(f"内置播放器打不开这个文件（{msg}），点「用系统播放器打开」")

    def _remove_later(self, path, tries: int = 6):
        """播放器释放文件句柄要一点时间，删不掉就隔一会儿重试。"""
        def attempt(left):
            try:
                os.remove(path)
            except OSError:
                if left > 0:
                    QTimer.singleShot(300, lambda: attempt(left - 1))
        attempt(tries)
    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Space:
            self.toggle()
            return
        if event.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def open_system(self):
        if self.clip and os.path.isfile(self.clip):
            os.startfile(self.clip)  # noqa: S606

    def closeEvent(self, event):
        if self.player:
            self.player.stop()
            self.player.setSource(QUrl())      # 释放文件句柄
        if self._own_clip and self.clip:
            self._remove_later(self.clip)      # 预览用的临时片段，用完就删
        super().closeEvent(event)


def show_about(self):
    """关于：软件名、版本、路径、依赖——像正经软件那样。"""
    try:
        import os
        from PySide6.QtGui import QPixmap
        from PySide6.QtWidgets import (QDialog, QLabel, QPushButton,
                                       QVBoxLayout, QHBoxLayout)
        dlg = QDialog(self)
        dlg.setWindowTitle("关于 " + PRODUCT_NAME)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(8)

        top = QHBoxLayout()
        icon = os.path.join(_app_home(), "assets", "icon.png")
        if os.path.isfile(icon):
            lab = QLabel()
            lab.setPixmap(QPixmap(icon).scaled(56, 56))
            top.addWidget(lab)
        col = QVBoxLayout()
        name = QLabel(PRODUCT_NAME)
        name.setStyleSheet("font-size:16px;font-weight:600;")
        col.addWidget(name)
        sub = QLabel("版本 %s · 本地处理，可选 API 模型" % VERSION)
        sub.setStyleSheet("color:#9a9a9a;")
        col.addWidget(sub)
        top.addLayout(col)
        top.addStretch(1)
        lay.addLayout(top)

        info = QLabel("安装目录：%s\n模型：llama.cpp + Qwen3-4B/8B/14B\n"
                      "识别：faster-whisper large-v3\n"
                      "编码：NVENC / libx264" % _app_home())
        info.setStyleSheet("color:#8a8a8a;font-size:11px;")
        lay.addWidget(info)

        credits = QLabel(credits_html())
        credits.setTextFormat(Qt.RichText)
        credits.setOpenExternalLinks(True)
        credits.setWordWrap(True)
        credits.setStyleSheet("color:#9a9a9a;font-size:11px;")
        lay.addWidget(credits)

        row = QHBoxLayout()
        row.addStretch(1)
        b_dir = QPushButton("打开安装目录")
        b_dir.clicked.connect(lambda: (os.startfile(_app_home())
                                       if os.name == "nt" else None))
        b_ok = QPushButton("好")
        b_ok.setObjectName("primary")
        b_ok.clicked.connect(dlg.accept)
        row.addWidget(b_dir)
        row.addWidget(b_ok)
        lay.addLayout(row)
        dlg.exec()
    except Exception as exc:  # noqa: BLE001
        QMessageBox.information(self, PRODUCT_NAME,
                                "版本 %s\n%s" % (VERSION, exc))


def _app_home() -> str:
    """安装目录（打包启动器会传 SMARTCUT_HOME）。"""
    from memory_config import app_home
    return app_home()


def _set_app_identity(app):
    """图标 + 任务栏标识 + 应用名：让它看起来像一个正经软件。"""
    import os
    try:
        from PySide6.QtGui import QIcon
        home = _app_home()
        for name in ("icon.ico", "icon.png"):
            p = os.path.join(home, "assets", name)
            if os.path.isfile(p):
                app.setWindowIcon(QIcon(p))
                break
    except Exception:
        pass
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                PRODUCT_ID)
    except Exception:
        pass
    for attr in ("setApplicationName", "setApplicationDisplayName"):
        try:
            getattr(app, attr)(PRODUCT_NAME)
        except Exception:
            pass
    try:
        app.setOrganizationName("子枫")
    except Exception:
        pass


def _splash(app):
    """启动闪屏：自己画一张图（图标在左、字在右），不再让文字压在图标上。"""
    try:
        import os
        from PySide6.QtCore import Qt, QRect
        from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
        from PySide6.QtWidgets import QSplashScreen

        W, H = 460, 176
        pix = QPixmap(W, H)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, True)
        # 圆角深色底 + 描边
        p.setBrush(QColor("#1f1f1f"))
        p.setPen(QColor("#3a3a3a"))
        p.drawRoundedRect(0, 0, W - 1, H - 1, 10, 10)

        # 图标（左侧，留内边距）
        icon_path = os.path.join(_app_home(), "assets", "icon.png")
        if os.path.isfile(icon_path):
            ic = QPixmap(icon_path).scaled(104, 104, Qt.KeepAspectRatio,
                                           Qt.SmoothTransformation)
            p.drawPixmap(28, (H - ic.height()) // 2, ic)

        # 文字（右侧）
        p.setPen(QColor("#f0f0f0"))
        f1 = QFont("Microsoft YaHei UI", 15)
        f1.setBold(True)
        p.setFont(f1)
        p.drawText(QRect(152, 44, W - 170, 30), Qt.AlignLeft | Qt.AlignVCenter,
                   "智能剪辑助手")
        p.setPen(QColor("#9a9a9a"))
        f2 = QFont("Microsoft YaHei UI", 9)
        p.setFont(f2)
        p.drawText(QRect(152, 76, W - 170, 24), Qt.AlignLeft | Qt.AlignVCenter,
                   "本地运行 · 不上传任何素材")
        p.setPen(QColor("#6f9fd0"))
        p.drawText(QRect(152, 104, W - 170, 22), Qt.AlignLeft | Qt.AlignVCenter,
                   "正在加载素材与索引…")
        # 底部细进度条（装饰，表示在启动）
        p.setBrush(QColor("#4a90d9"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(28, H - 22, 150, 3, 1.5, 1.5)
        p.setBrush(QColor("#2e2e2e"))
        p.drawRoundedRect(178, H - 22, W - 206, 3, 1.5, 1.5)
        p.end()

        sp = QSplashScreen(pix, Qt.WindowStaysOnTopHint)
        sp.show()
        app.processEvents()
        return sp
    except Exception:
        return None


_MUTEX_HANDLES = []


def _activate_existing_window() -> bool:
    """尽量把已经运行的主窗口恢复并切到前台。"""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        found = []
        enum_proc = ctypes.WINFUNCTYPE(
            wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        @enum_proc
        def visit(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            title = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, title, length + 1)
            if title.value.strip().startswith("智能剪辑助手"):
                found.append(hwnd)
                return False
            return True

        user32.EnumWindows(visit, 0)
        if not found:
            return False
        hwnd = found[0]
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        if not user32.SetForegroundWindow(hwnd):
            user32.FlashWindow(hwnd, True)
        return True
    except Exception:  # noqa: BLE001
        return False


def _spawn_guard(mutex_name="Local\\SmartCutGUIKitRunning", activate=True) -> bool:
    """保证 GUI 单实例；后台脚本在 app_main 中会先分流，不走这里。"""
    if os.name != "nt":
        return True
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL,
                                          wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        h = kernel32.CreateMutexW(None, False, mutex_name)
        if not h:
            return True
        already = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
        if not already:
            _MUTEX_HANDLES.append(h)   # 活到进程退出，别让句柄被回收
            return True
        kernel32.CloseHandle(h)
        if activate:
            _activate_existing_window()
        try:
            logs = os.path.join(indexer.BASE_DIR, "logs")
            os.makedirs(logs, exist_ok=True)
            with open(os.path.join(logs, "spawn_guard.log"), "a", encoding="utf-8") as fh:
                fh.write("[%s] 拦下第二个 GUI 实例 argv=%r\n"
                         % (time.strftime("%H:%M:%S"), sys.argv))
        except OSError:
            pass
        return False
    except Exception:  # noqa: BLE001
        return True


def main():
    from app_main import main as start
    return start()


if __name__ == "__main__":
    raise SystemExit(main())
