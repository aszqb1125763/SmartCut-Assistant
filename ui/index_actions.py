"""主窗口的素材编辑与字幕操作。"""
import os
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

def quick_sub(self, kind="srt"):
    """底栏直接导出字幕，省得进对话框。"""
    from .cards import export_dir_for
    import subtitles as sd
    if not (self.data or {}).get("segments"):
        QMessageBox.information(
            self, "还没有字幕",
            "这份素材还没有逐句时间轴。先分析一次素材，字幕就会生成。")
        return
    name = (self.data.get("name") or "字幕").replace("/", "_")
    out_dir = export_dir_for(self.data.get("source", ""))
    if kind == "ass":
        default = os.path.join(out_dir, name + ".ass")
        flt = "ASS 字幕 (*.ass)"
    else:
        default = os.path.join(out_dir, name + ".srt")
        flt = "SRT 字幕 (*.srt)"
    path, _f = QFileDialog.getSaveFileName(self, "导出字幕", default, flt)
    if not path:
        return
    try:
        if kind == "ass":
            _p, n = sd.write_ass(self.data, path, sd.load_style())
        else:
            _p, n = sd.write_srt(self.data, path, sd.load_style())
        self.status.ok("已导出 %s：%d 句" % (kind.upper(), n))
    except Exception as exc:  # noqa: BLE001
        QMessageBox.warning(self, "导出失败", str(exc))

def open_drop_list(self):
    """打开当前索引的"手动丢弃清单"，并把疑似重录候选写在注释里。"""
    import os as _os
    idx = getattr(self, "index_dir", None) or getattr(self, "cur_index", None)
    if not idx or not _os.path.isdir(idx):
        QMessageBox.information(self, "先打开索引", "先分析或打开一份索引，再来标重录。")
        return
    path = _os.path.join(idx, "手动丢弃.txt")
    lines = ["# 手动丢弃清单：一行一个区间，剪辑时直接剪掉",
             "# 写法： 40-57        或   00:40-00:57",
             "# 空行和 # 开头会被忽略",
             ""]
    try:
        import retakes
        import autocut as _ac
        data = _ac.load_index(idx)
        pairs = retakes.find_retakes(data)
        if pairs:
            lines.append("# ↓ 机器找的疑似重录（自己判断留哪段；不要的行删掉 # 才能生效）")
            for x in pairs[:12]:
                lines.append("# %.1f-%.1f  或  %.1f-%.1f   （%s）"
                             % (x["a_start"], x["a_end"], x["b_start"],
                                x["b_end"], x.get("why", "")))
            lines.append("")
    except (OSError, ValueError, KeyError) as exc:
        self.status.info("未能生成重录建议", str(exc))
    try:
        try:
            with open(path, "x", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
        except FileExistsError:
            pass  # 保留已有清单。
        _os.startfile(path)                      # noqa: S606
        self.status.ok("清单：%s（一行一个区间，例如 40-57；保存后重新剪辑即生效）"
                            % path)
    except Exception as exc:  # noqa: BLE001
        QMessageBox.warning(self, "打不开", "%s\n%s" % (path, exc))


def edit_cards(window, cid=None):
    import state_store
    import tagger
    if not window.index_dir or not window.data.get("cards"):
        window.status.info("先打开一份带卡片的索引")
        return
    path = os.path.join(window.index_dir, "index.json")
    try:
        current, rev = state_store.read(path, required=True, revision=True)
        cards = current["cards"]
        if cid is None:
            message = "重新生成了 %d 张卡片的标题和分类" % tagger.apply_to_cards(cards)
        else:
            card = next((c for i, c in enumerate(cards)
                         if str(c.get("id", i)) == str(cid)), None)
            if card is None:
                return
            value, ok = QInputDialog.getMultiLineText(window, "修改卡片台词", "台词：", card.get("text", ""))
            if not ok:
                return
            card["text"] = value.strip()
            info = tagger.describe(card["text"], card.get("start", 0), card.get("end", 0),
                                   card.get("tags") or [], bool(card.get("highlight")))
            card.update(title=info["title"], cats=info["cats"])
            message = "卡片台词和标题已保存"
        state_store.replace(path, current, expected=rev)
        window.load_index_dir(window.index_dir)
        window.status.ok(message)
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        QMessageBox.warning(window, "索引未保存", str(exc))


def drag_card(window, cid):
    from PySide6.QtCore import QMimeData, Qt, QUrl
    from PySide6.QtGui import QDrag
    from PySide6.QtWidgets import QApplication
    import export
    if window._background_work_running():
        window.status.info("请等当前任务结束后再拖出卡片")
        return
    card = next((c for c in window.cards_all if str(c["id"]) == str(cid)), None)
    if card is None or not os.path.isfile(window.src):
        window.status.info("请先打开源文件")
        return
    directory = os.path.join(window._configured_out_dir("out_single"), "拖出")
    selected, _ = window._preview_audio_request(window.src)
    ordinal = (selected or [window.data.get("audio_stream_used", 0)])[0]
    if isinstance(ordinal, dict):
        ordinal = ordinal.get("ordinal", 0)
    if isinstance(ordinal, (list, tuple)):
        ordinal = next(iter(ordinal), 0)
    try:
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            files = export.export_single(window.src, [card], directory, audio_stream=int(ordinal or 0))
        finally:
            QApplication.restoreOverrideCursor()
        if not files or not os.path.isfile(files[0]):
            raise OSError("未生成拖出文件")
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(files[0])])
        drag = QDrag(window)
        drag.setMimeData(mime)
        drag.exec(Qt.CopyAction)
    except (OSError, ValueError, RuntimeError) as exc:
        QMessageBox.warning(window, "无法拖出卡片", str(exc))
