"""输入框正上方那一叠状态：引擎提示、还在跑的后台进程、正在生成的工具调用。

照 status-stack 的规矩：没有内容时整块藏着、不占高度；提示按 key 管，来新的换字
不叠加，`notification.clear` 能撤掉对应那条；后台进程收成一张可展开的卡，标题带个数。
"""

from __future__ import annotations

import time

import PySide6.QtCore as QtCore
import PySide6.QtWidgets as QtWidgets

#: 结束态。这些行在界面上只用来「播报一次跑完了」，不该在下次打开界面时重播。
_DEAD_STATUS = frozenset({"exited", "killed", "lost", "failed", "failed_start", "already_exited"})

_LEVELS = {
    "success": "statusdone",
    "done": "statusdone",
    "ok": "statusdone",
    "error": "statusfailed",
    "failed": "statusfailed",
    "warning": "statusfailed",
    "warn": "statusfailed",
    "note": "statuswarn",
    "busy": "statusbusy",
    "running": "statusbusy",
}

CONFIRM_TTL_MS = 6000

_LINGER_OK_MS = 4000
_LINGER_BAD_MS = 12000


class StatusStack(QtWidgets.QFrame):
    """提示 / 正在调用 / 后台进程，三样都挂在输入框正上方这一条上。"""

    kill_requested = QtCore.Signal(str)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("statusrow")
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Maximum)
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._note = QtWidgets.QScrollArea(self)
        self._note.setWidgetResizable(True)
        self._note.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self._note.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._note.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._note.setStyleSheet(
            "QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }"
            "QScrollBar:vertical { width: 6px; background: transparent; margin: 4px 1px 4px 0; }"
            "QScrollBar::handle:vertical { background: rgba(150,162,186,0.35); min-height: 18px; border-radius: 3px; }"
            "QScrollBar::handle:vertical:hover { background: rgba(150,162,186,0.60); }"
            "QScrollBar:horizontal { height: 6px; background: transparent; margin: 0 4px 1px 4px; }"
            "QScrollBar::handle:horizontal { background: rgba(150,162,186,0.35); min-width: 18px; border-radius: 3px; }"
            "QScrollBar::handle:horizontal:hover { background: rgba(150,162,186,0.60); }"
            "QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; background: none; border: none; }"
            "QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }"
            "QScrollBar::up-arrow, QScrollBar::down-arrow,"
            "QScrollBar::left-arrow, QScrollBar::right-arrow { width: 0; height: 0; background: none; }"
        )
        inner = QtWidgets.QWidget(self._note)
        inner.setStyleSheet("background: transparent;")
        self._note.setWidget(inner)
        outer.addWidget(self._note)
        self._box = QtWidgets.QVBoxLayout(inner)
        self._box.setContentsMargins(8, 4, 8, 4)
        self._box.setSpacing(2)

        self._rows: dict[str, QtWidgets.QWidget] = {}
        self._timers: dict[str, QtCore.QTimer] = {}
        self._activity: QtWidgets.QWidget | None = None
        self._bg: QtWidgets.QWidget | None = None
        self._bg_head: QtWidgets.QToolButton | None = None
        self._bg_body: QtWidgets.QWidget | None = None
        self._bg_box: QtWidgets.QVBoxLayout | None = None
        self._bg_rows: dict[str, QtWidgets.QWidget] = {}
        self._bg_linger: dict[str, QtCore.QTimer] = {}
        self._bg_done: set[str] = set()
        # 这次界面起来的时间点：比它还早结束的后台任务属于「上一回」，不再重播（见 _stale_finished）。
        self._boot_epoch = time.time()
        # 聊天窗给这格的内缩（面板边距 + 本控件边框）。窗口没布局之前自己的 width() 是构造默认值，
        # 这里先用首次布局后实测的 42 顶着，layouts 一跑就按实测值校准。
        self._pad = 42
        self.hide()


    def show_notice(self, key: str, text: str, *, ttl_ms: int = 0, level: str = "") -> None:
        text = (text or "").strip()
        if not text:
            self.clear_notice(key)
            return
        row = self._rows.get(key)
        if row is None:
            row = QtWidgets.QWidget(self)
            line = QtWidgets.QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(0)
            label = QtWidgets.QLabel(row)
            label.setWordWrap(True)
            line.addWidget(label, 1)
            self._rows[key] = row
            self._box.addWidget(row)
        label = row.findChild(QtWidgets.QLabel)
        if label is None:
            return
        label.setObjectName(_LEVELS.get((level or "").strip().lower(), "statusnote"))
        label.setText(text)
        label.style().unpolish(label)
        label.style().polish(label)
        row.show()
        timer = self._timers.get(key)
        if timer is None:
            timer = QtCore.QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda k=key: self.clear_notice(k))
            self._timers[key] = timer
        timer.stop()
        if ttl_ms and ttl_ms > 0:
            timer.start(int(ttl_ms))
        self._sync()

    def clear_notice(self, key: str) -> None:
        row = self._rows.pop(key, None)
        timer = self._timers.pop(key, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()
        if row is not None:
            self._box.removeWidget(row)
            row.hide()
            row.deleteLater()
        self._sync()


    def set_activity(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            if self._activity is not None:
                self._box.removeWidget(self._activity)
                self._activity.hide()
                self._activity.deleteLater()
                self._activity = None
            self._sync()
            return
        activity = self._activity
        if activity is None:
            activity = QtWidgets.QWidget(self)
            line = QtWidgets.QHBoxLayout(activity)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(0)
            label = QtWidgets.QLabel(activity)
            label.setObjectName("statusbusy")
            label.setWordWrap(True)
            line.addWidget(label, 1)
            self._box.addWidget(activity)
            self._activity = activity
        caption = activity.findChild(QtWidgets.QLabel)
        if caption is None:
            return
        caption.setText(text)
        activity.show()
        self._sync()


    def _stale_finished(self, row: dict) -> bool:
        """这一行是不是「上一回界面里就跑完了」的，该丢掉不画。

        引擎那张表会一直留着最近结束的条目（它内存里的 `_finished`），App 重开时一起报上来。
        结束时间比这次启动还早的，属于上一回的播报——重画出来就是一条假的「后台运行 1 个进程」，
        而且引擎现在能跨 App 重启活着，这条记录不会自己随风散掉。
        """
        status = str(row.get("status") or "").strip().lower()
        if status not in _DEAD_STATUS:
            return False
        try:
            exited_at = float(row.get("exited_at") or 0.0)
        except (TypeError, ValueError):
            return False
        return 0.0 < exited_at < self._boot_epoch

    def set_processes(self, rows: list) -> None:
        rows = [
            row for row in rows or []
            if isinstance(row, dict)
            and str(row.get("session_id") or "") not in self._bg_done
            and not self._stale_finished(row)
        ]
        if not rows:
            self._drop_bg()
            self._sync()
            return
        if self._bg is None:
            self._build_bg()
        if self._bg_box is None or self._bg_head is None or self._bg is None:
            return
        while self._bg_box.count():
            item = self._bg_box.takeAt(0)
            if item is None:
                break
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self._bg_rows.clear()
        for row in rows:
            session_id = str(row.get("session_id") or "")
            widget = self._bg_row(row)
            self._bg_box.addWidget(widget)
            # 隐着的控件不计入布局的尺寸提示：不 show 就按 0 高算，卡片停在上一轮的高度，
            # 行与行压在同一处（收起再展开才正常，因为那次激活重排了）。
            widget.show()
            if not session_id:
                continue
            self._bg_rows[session_id] = widget
        for key in [key for key in self._bg_linger if key not in self._bg_rows]:
            self._bg_linger.pop(key).deleteLater()
        self._bg_head.setText(
            "%s %d 个后台任务" % ("▾" if self._bg_head.isChecked() else "▸", len(rows))
        )
        self._bg.show()
        self._sync()

    def _build_bg(self) -> None:
        self._bg = QtWidgets.QFrame(self)
        self._bg.setObjectName("statusgroup")
        card = QtWidgets.QVBoxLayout(self._bg)
        card.setContentsMargins(4, 2, 4, 2)
        card.setSpacing(1)
        self._bg_head = QtWidgets.QToolButton(self._bg)
        self._bg_head.setCheckable(True)
        self._bg_head.setChecked(False)
        self._bg_head.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self._bg_head.toggled.connect(self._toggle_bg)
        card.addWidget(self._bg_head, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        self._bg_body = QtWidgets.QWidget(self._bg)
        self._bg_box = QtWidgets.QVBoxLayout(self._bg_body)
        self._bg_box.setContentsMargins(0, 0, 0, 0)
        self._bg_box.setSpacing(1)
        self._bg_body.hide()
        card.addWidget(self._bg_body)
        self._box.addWidget(self._bg)

    def _bg_row(self, row: dict) -> QtWidgets.QWidget:
        session_id = str(row.get("session_id") or "")
        running = str(row.get("status") or "") not in _DEAD_STATUS
        exit_code = row.get("exit_code")
        holder = QtWidgets.QWidget(self._bg_body)
        holder.setProperty("proc_status", "running" if running else "exited")
        line = QtWidgets.QHBoxLayout(holder)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(4)
        glyph = QtWidgets.QLabel("◐" if running else "●", holder)
        if running:
            glyph.setObjectName("statusbusy")
        else:
            glyph.setObjectName("statusdone" if exit_code in (0, None) else "statusfailed")
        line.addWidget(glyph)
        label = QtWidgets.QLabel(holder)
        label.setObjectName("statusnote")
        text = self._bg_text(row)
        label.setText(label.fontMetrics().elidedText(text, QtCore.Qt.TextElideMode.ElideRight, 520))
        label.setToolTip(text)
        line.addWidget(label, 1)
        button = QtWidgets.QToolButton(holder)
        button.setText("停止" if running else "✕")
        button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _checked=False, sid=session_id: self._dismiss(sid))
        line.addWidget(button)
        if not running:
            self._arm_linger(session_id, exit_code)
        return holder

    @staticmethod
    def _bg_text(row: dict) -> str:
        command = " ".join(str(row.get("command") or "").split())
        if str(row.get("status") or "") not in _DEAD_STATUS:
            return command
        code = row.get("exit_code")
        text = "%s · 退出 %s" % (command, "?" if code is None else code)
        tail = [part.strip() for part in str(row.get("output_preview") or "").splitlines() if part.strip()]
        return text + (" · " + tail[-1] if tail else "")

    def _arm_linger(self, session_id: str, exit_code) -> None:
        if session_id in self._bg_linger or session_id in self._bg_done:
            return
        timer = QtCore.QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda sid=session_id: self._dismiss(sid))
        timer.start(_LINGER_OK_MS if exit_code in (0, None) else _LINGER_BAD_MS)
        self._bg_linger[session_id] = timer

    def _dismiss(self, session_id: str) -> None:
        """这一行不要了：跑着的通知引擎停掉，跑完的（和点过的）记下来，别让轮询画回来。"""
        row = self._bg_rows.get(session_id)
        if row is None:
            return
        if str(row.property("proc_status") or "") != "exited":
            self.kill_requested.emit(session_id)
            return
        self._bg_done.add(session_id)
        timer = self._bg_linger.pop(session_id, None)
        if timer is not None:
            timer.deleteLater()
        self._remove_bg_row(session_id)

    def _remove_bg_row(self, session_id: str) -> None:
        row = self._bg_rows.pop(session_id, None)
        if self._bg_box is None or self._bg_head is None:
            return
        if row is not None:
            self._bg_box.removeWidget(row)
            row.hide()
            row.deleteLater()
        if not self._bg_rows:
            self._drop_bg()
        else:
            self._bg_head.setText(
                "%s %d 个后台任务" % ("▾" if self._bg_head.isChecked() else "▸", len(self._bg_rows))
            )
        self._sync()

    def _drop_bg(self) -> None:
        for timer in self._bg_linger.values():
            timer.deleteLater()
        self._bg_linger.clear()
        self._bg_rows.clear()
        if self._bg is not None:
            self._box.removeWidget(self._bg)
            self._bg.hide()
            self._bg.deleteLater()
        self._bg = None
        self._bg_head = None
        self._bg_body = None
        self._bg_box = None

    def _toggle_bg(self, opened: bool) -> None:
        if self._bg_head is None:
            return
        if self._bg_body is not None:
            self._bg_body.setVisible(opened)
        text = self._bg_head.text()
        if text.startswith(("▸", "▾")):
            self._bg_head.setText(("▾" if opened else "▸") + text[1:])
        self._sync()


    def clear_all(self) -> None:
        """换会话：提示和进程行都属于上一场，不能带过去。"""
        for key in list(self._rows):
            self.clear_notice(key)
        self.set_activity("")
        self._bg_done.clear()
        self._drop_bg()
        self._sync()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt
        """宽度变了要重算高度：换行数随宽度变，算一次就冻住的话，
        窄了文字被切（高度不够）、宽了留一大块空白（高度还是按窄窗口算的）。"""
        super().resizeEvent(event)
        self._sync()

    def _content_width(self) -> int:
        """提示文字的可用宽度。

        窗口还没布局时 `self.width()` 还是构造默认的 100，按它折行会多算好几行、算成一条高框；
        这时拿聊天窗宽度减内缩来算，算出来和布局落地后一致，打开时就不会先高后矮跳一下。
        """
        own = self.width()
        window = self.window()
        if own >= 120 or window is None:
            if window is not None and own >= 120:
                self._pad = max(0, window.width() - own)
            return max(60, own - 16)
        return max(60, window.width() - self._pad - 16)

    def _sync(self) -> None:
        shown = bool(self._rows) or self._activity is not None or self._bg is not None
        self.setVisible(shown)
        if not shown:
            return
        inner = self._note.widget()
        if inner is None:
            return
        width = self._content_width()
        need = 8
        for row in self._rows.values():
            label = row.findChild(QtWidgets.QLabel)
            if label is None:
                continue
            need += max(label.heightForWidth(width), label.fontMetrics().height()) + 2
        spacing = self._box.spacing()
        for extra in (self._bg, self._activity):
            if extra is not None and extra.isVisible():
                need += extra.sizeHint().height() + spacing
        window = self.window()
        # 窗口还没显示（或最小化）时 height() 是 0：这时候按 0 算会把上限压成 0，
        # 状态条被固定成 24px 一条缝。拿不到高度就按 400 兜着，等真显示出来再算。
        cap = int(window.height() * 0.45) if window is not None and window.height() > 0 else 400
        height = max(24, min(need, cap))
        inner.setMinimumHeight(need)
        self._note.setFixedHeight(height)
        # 这一格的外层高度也在这里定：父布局要等下一次激活才重排，中间那一下只有内层变了、
        # 外层还是旧高度（实测 205px 的空框）。同一步定死，亮出来就是终值。
        margins = self.contentsMargins()
        self.setFixedHeight(height + margins.top() + margins.bottom())

