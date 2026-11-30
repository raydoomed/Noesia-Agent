"""可折叠的一段：一行抬头 + 藏在它下面的若干段。

一条过程行——「思考中」、「读取 config.py」——永远是同一副样子：一行暗色小字，
点一下才展开底下的内容。Qt 的文档流里没有「折叠」这种东西，但段落能单独隐藏
（`QTextBlock.setVisible(False)`，实测 106px 的正文藏起来后只剩 8px 的抬头），
于是抬头占一段、正文是紧接着的若干段，点抬头就切换那些段的可见性。

**正文块自己带标记**（`QTextBlockUserData`），不靠字符位置记账。位置账在插入文本、改抬头、
别的折叠段插进来之后一定会漂：抬头从「思考中」换成「思考了 3s」、工具跑完补一段结果，
后面所有位置整体平移，按旧位置去藏就会藏到别人头上（表现为「折叠着却露着一段正文」）。
块标记跟着块走，插入多少内容都不会错位，所以本模块只管标记、不管位置。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import PySide6.QtCore as QtCore
import PySide6.QtGui as QtGui
import PySide6.QtWidgets as QtWidgets

from app import markdown_render
from app.tool_scroll import ToolScroll

CARET_OPEN = "▾"
CARET_CLOSED = "▸"


def head_text(label: str, open_: bool) -> str:
    """抬头那一行的原文：箭头 + 标签（箭头跟着开合翻）。"""
    return f"{CARET_OPEN if open_ else CARET_CLOSED} {label}"


FOLD_INDENT = 12
"""折叠块每往里套一层，头顶和正文再往右让这么多（跟引用的层级同一个刻度）。"""


class _BodyMark(QtGui.QTextBlockUserData):
    """「这一块是某个折叠段的正文」——块自己记着属于谁，不依赖字符位置。

    `uid` 是这一块自己的编号：卡片要**原地改某一行**（子代理的活动行）时得先找回那一块，
    按 uid 找比按 Python 对象身份找稳（Qt 把 userData 交回来时可能换了层壳）。
    """

    def __init__(self, key: int, uid: int = 0) -> None:
        super().__init__()
        self.key = key
        self.uid = uid


def _inherit_clean(fmt: QtGui.QTextBlockFormat) -> QtGui.QTextBlockFormat:
    """新块只继承字号行距，不继承对齐、左右缩进和行高。

    用户那条是右对齐带左缩进的，工具行、思考段跟着借来的格式就会一起跑到右边去；
    长内容那块空位是固定行高，后面的块继承过去就变成一块凭空高出来的空白。
    """
    fmt.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeft)
    fmt.setLeftMargin(0)
    fmt.setRightMargin(0)
    fmt.setTopMargin(0)
    fmt.setBottomMargin(0)
    fmt.setLineHeight(100, QtGui.QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
    return fmt


def _flip_visible(block: QtGui.QTextBlock, want: bool) -> bool:
    """可见性真变了才动块：没变就不碰，省掉一次重排版。返回是否变过。"""
    if block.isVisible() == want:
        return False
    block.setVisible(want)
    return True


def _widen(low: int, high: int, block: QtGui.QTextBlock) -> tuple[int, int]:
    """把这一块并进要重排的字符区间（`low < 0` 表示还没开张）。"""
    start = block.position()
    end = start + block.length()
    return (start if low < 0 else min(low, start)), (end if high < 0 else max(high, end))


@dataclass
class Fold:
    key: int
    kind: str
    label: str
    open: bool
    parent: int = 0
    indent: int = 0
    accent: str = ""
    accent_span: tuple[int, int] = (0, 0)
    head_block: QtGui.QTextBlock | None = field(default=None, repr=False)
    has_body: bool = False
    foldable: bool = True
    pinned: bool = False
    glyph: QtGui.QTextImageFormat | None = field(default=None, repr=False)
    scroll: QtWidgets.QWidget | None = field(default=None, repr=False)
    slot: QtGui.QTextBlock | None = field(default=None, repr=False)
    chunks: list[tuple[str, QtGui.QColor | None, QtGui.QColor | None]] = field(default_factory=list, repr=False)
    drawn: int = 0
    needs_fit: bool = False


class Folds:
    """文档里的折叠段登记表。一个文档一个实例，`reset()` 跟着清空会话走。"""

    def __init__(
        self,
        doc: QtGui.QTextDocument,
        head_format: QtGui.QTextCharFormat,
        body_format: QtGui.QTextCharFormat,
        *,
        gap: int = 5,
        host: QtWidgets.QWidget | None = None,
    ) -> None:
        self._doc = doc
        doc.setUndoRedoEnabled(False)
        self._phase = 0.0
        """扫光当前的相位：`retitle` 每秒重插一次抬头，重插时要接着这个相位，不能从 0 重来。"""
        self._head_format = head_format
        self._body_format = body_format
        self._gap = gap
        self._host = host
        self._items: dict[int, Fold] = {}
        self._seq = 0
        self._uid = 0
        self._fit_anchor = -1
        self._grown = 0.0


    def get(self, key: int) -> Fold | None:
        return self._items.get(key)

    def all(self) -> list[Fold]:
        return list(self._items.values())

    def reset(self) -> None:
        """会话清空：文档已经没了，标记跟着作废，长内容控件一并收掉。"""
        self._phase = 0.0
        for fold in self._items.values():
            if fold.scroll is not None:
                fold.scroll.setParent(None)
                fold.scroll.deleteLater()
                fold.scroll = None
        self._items.clear()

    def drop_invalid(self) -> None:
        """文档被截断后，把已经不在文档里的段丢出登记表。

        删掉的那些块会变成 `isValid() == False`；不丢的话 `all()` 还把它们算作「屏幕上有东西」，
        `has_transcript()` 就永远为真（换会话时判断要不要重铺历史全靠它）。
        """
        for key in [
            key
            for key, fold in self._items.items()
            if fold.head_block is None or not fold.head_block.isValid()
        ]:
            fold = self._items.pop(key, None)
            if fold is not None and fold.scroll is not None:
                fold.scroll.setParent(None)
                fold.scroll.deleteLater()
                fold.scroll = None

    def depth_of(self, fold: Fold) -> int:
        """这一层套了几层：外层数决定往右缩几格。"""
        depth = 0
        parent = fold.parent
        while parent and depth < 64:
            upper = self._items.get(parent)
            if upper is None:
                break
            depth += 1
            parent = upper.parent
        return depth

    def indented_left(self, fold: Fold) -> int:
        """这一层该有的左缩进：每多套一层加一格。"""
        return self.depth_of(fold) * FOLD_INDENT

    def _dress(self, fold: Fold, block: QtGui.QTextBlock) -> _BodyMark:
        """新来的一块正文：登记归属、按「自己+外层都展开」显隐、再往里让出嵌套的缩进。"""
        mark = block.userData()
        if not isinstance(mark, _BodyMark) or mark.key != fold.key:
            mark = self._mark(fold)
            block.setUserData(mark)
        block.setVisible(self._effective_open(fold))
        if fold.indent:
            fmt = block.blockFormat()
            fmt.setLeftMargin(fmt.leftMargin() + fold.indent)
            QtGui.QTextCursor(block).setBlockFormat(fmt)
        return mark

    def _reindent(self, fold: Fold) -> None:
        """把这一层的抬头和正文挪到该有的缩进：只补差额，重复调用不会越缩越远。"""
        want = self.indented_left(fold)
        delta = want - fold.indent
        if not delta:
            return
        fold.indent = want
        targets = list(self.body_blocks(fold))
        head = fold.head_block
        if head is not None and head.isValid():
            targets.insert(0, head)
        for block in targets:
            fmt = block.blockFormat()
            fmt.setLeftMargin(fmt.leftMargin() + delta)
            QtGui.QTextCursor(block).setBlockFormat(fmt)

    def owns(self, pos: int) -> bool:
        """这个位置是不是落在某个折叠段的正文里（抬头不算）。"""
        return isinstance(self._doc.findBlock(pos).userData(), _BodyMark)

    def body_blocks(self, fold: Fold) -> list[QtGui.QTextBlock]:
        """这个折叠段的所有正文块（按文档顺序）。"""
        out: list[QtGui.QTextBlock] = []
        block = self._doc.begin()
        while block.isValid():
            mark = block.userData()
            if isinstance(mark, _BodyMark) and mark.key == fold.key:
                out.append(block)
            block = block.next()
        return out


    def set_glyph(self, fold: Fold, glyph) -> None:
        """换掉抬头前面那颗图标，抬头其余内容原样重贴。"""
        fold.glyph = glyph
        self.retitle(fold, fold.label)

    @staticmethod
    def _head_text(fold: Fold, label: str) -> str:
        return head_text(label, fold.open) if fold.foldable else label

    def new(self, kind: str, label: str, *, open_: bool = False, glyph=None, accent: str = "",
            foldable: bool = True, after: QtGui.QTextBlock | None = None) -> Fold:
        if after is not None and after.isValid():
            cursor = QtGui.QTextCursor(after)
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.EndOfBlock)
        else:
            cursor = self._end_cursor()
        self._start_block(cursor, margin=self._gap)
        head_pos = cursor.position()
        self._seq += 1
        fold = Fold(key=self._seq, kind=kind, label=label, open=bool(open_), accent=accent,
                    foldable=bool(foldable))
        if glyph is not None:
            fold.glyph = glyph
            cursor.insertImage(glyph)
            cursor.insertText(" ")
        fold.accent_span = self._insert_head(cursor, fold, self._head_text(fold, label))
        fold.head_block = self._doc.findBlock(head_pos)
        head_format = fold.head_block.blockFormat()
        head_format.setLineHeight(18, QtGui.QTextBlockFormat.LineHeightTypes.FixedHeight.value)
        QtGui.QTextCursor(fold.head_block).setBlockFormat(head_format)
        self._items[fold.key] = fold
        return fold

    def _body_cursor(self, fold: Fold) -> QtGui.QTextCursor:
        """给这个折叠段新开一段正文，光标落在新段里。

        必须接在**这张卡自己的**正文尾部，不能写死成「文档末尾」：引擎并发调两把工具时，
        先回来的那张的输出会被排到后一张下面——收起 A 时消失的却是 B 下面那一行。
        """
        after = self._tail_block(fold)
        if after is None or not after.isValid():
            cursor = self._end_cursor()
            self._start_block(cursor, margin=0)
            return cursor
        cursor = QtGui.QTextCursor(self._doc)
        cursor.setPosition(after.position() + after.length() - 1)
        cursor.insertBlock()
        block_format = _inherit_clean(cursor.blockFormat())
        block_format.setTopMargin(0)
        block_format.setBottomMargin(6)
        cursor.setBlockFormat(block_format)
        return cursor

    def append(self, fold: Fold, text: str, *, body_format: QtGui.QTextCharFormat | None = None) -> None:
        """往折叠段下面加一段（折叠着加进去的段落一样是藏着的）。

        工具输出走另一条路：它可能几百行，铺进正文会把整屏顶穿，所以只留一块
        等高的空位，字放进独立控件里自己滚（`_append_scroll`）。
        """
        if not text:
            return
        if fold.kind == "tool" and self._host is not None:
            self._append_scroll(fold, text)
            return
        cursor = self._body_cursor(fold)
        start = cursor.position()
        cursor.insertText(text, body_format or self._body_format)
        end = cursor.position()
        fold.has_body = True
        block = self._doc.findBlock(start)
        while block.isValid() and block.position() <= end:
            self._dress(fold, block)
            block = block.next()
        self._doc.markContentsDirty(start, end - start + 1)

    def append_marked(
        self,
        fold: Fold,
        text: str,
        *,
        body_format: QtGui.QTextCharFormat | None = None,
        runs: list[tuple[str, QtGui.QTextCharFormat]] | None = None,
    ) -> _BodyMark | None:
        """加一段正文，并把它那一块的标记交回去（卡片要原地改这一行）。

        `runs` 是「同一行里好几种颜色」：给了它就按这对 (文字, 格式) 依次拼，`text` 只用来量长度。
        """
        return self._insert_block(
            fold, text, after=self._tail_block(fold), body_format=body_format, runs=runs
        )

    def insert_after(
        self, fold: Fold, mark: _BodyMark, text: str, *, body_format: QtGui.QTextCharFormat | None = None
    ) -> _BodyMark | None:
        """插在某一正文块**后面**：子代理的活动行必须紧跟它自己的目标行，不能排到别的行后面去。"""
        return self._insert_block(fold, text, after=self._block_of(mark), body_format=body_format)

    def set_mark_text(
        self, mark: _BodyMark, text: str, *, body_format: QtGui.QTextCharFormat | None = None
    ) -> None:
        """把某一正文块的字**原地换掉**（块还在原处，卡片不长高、顺序不变）。"""
        block = self._block_of(mark)
        if block is None:
            return
        cursor = QtGui.QTextCursor(block)
        cursor.setPosition(block.position())
        cursor.setPosition(block.position() + block.length() - 1, QtGui.QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(text, body_format or self._body_format)
        self._doc.markContentsDirty(block.position(), block.length())

    def _append_scroll(self, fold: Fold, text: str) -> None:
        """长内容不进文档流：正文里留一块等高的空位，字交给独立控件自己滚。"""
        for line in text.split("\n"):
            fold.chunks.append((line, None, None))
        self._refresh_scroll(fold)

    def _append_scroll_runs(
        self, fold: Fold, rows: list[list[tuple[str, QtGui.QTextCharFormat]]]
    ) -> None:
        """同上，但每行自带颜色（diff、ANSI 输出）。"""
        for row in rows:
            text = "".join(piece for piece, _fmt in row)
            color = None
            bg = None
            for piece, fmt in row:
                if not piece.strip():
                    continue
                if color is None and fmt.foreground().style() != QtCore.Qt.BrushStyle.NoBrush:
                    color = fmt.foreground().color()
                if bg is None and fmt.background().style() != QtCore.Qt.BrushStyle.NoBrush:
                    bg = fmt.background().color()
            fold.chunks.append((text, color, bg))
        self._refresh_scroll(fold)

    def _refresh_scroll(self, fold: Fold) -> None:
        scroll = fold.scroll
        if not isinstance(scroll, ToolScroll):
            if scroll is not None:
                scroll.setParent(None)
                scroll.deleteLater()
            scroll = ToolScroll(self._host)
            fold.scroll = scroll
            scroll.set_rows(fold.chunks)
            fold.drawn = len(fold.chunks)
        elif len(fold.chunks) > fold.drawn:
            scroll.add_rows(fold.chunks[fold.drawn :])
            fold.drawn = len(fold.chunks)
        scroll.setVisible(self._effective_open(fold))
        fold.has_body = True
        self._sync_slot(fold)

    def attach_widget(self, fold: Fold, widget: QtWidgets.QWidget) -> None:
        """正文换成自己的控件（提问卡片这种自有版式的）：留一块等高空位，几何交给 ChatView 摆。

        控件得跟 `ToolScroll` 一样有 `fit(width) -> 高度`。
        """
        fold.scroll = widget
        fold.has_body = True
        self._sync_slot(fold)

    def relayout(self, window: tuple[int, int] | None = None) -> None:
        """窗口宽度变了：滚动的那些按新宽度重新量高度，正文里留的空位跟着改。

        给了 `window` 就只量屏上的（判据见 `_on_screen`）：几百个工具框每个都要重排一遍，
        窗口每动一格全来一次，拉伸就卡在这上面。没量的记下 `needs_fit`，滚到时补。
        """
        self._begin_fit(window)
        for fold in self._items.values():
            if fold.scroll is None:
                continue
            # 屏上的才量：几百张卡每动一格全量一遍就卡在拉伸上。没量到的记下 `needs_fit`，
            # 滚进来时由 `fit_window` 补。
            # 判「在屏上」用空位那块矩形，不用字符区间：空位只有一行字却占几百像素，
            # 区间会把屏上的卡判成屏下（见 `ChatView._relayout_tools`）。
            if window is not None and not self._on_screen(fold):
                fold.needs_fit = True
                continue
            fold.needs_fit = False
            self._sync_slot(fold)
        self._end_fit()

    def _on_screen(self, fold: Fold) -> bool:
        slot = fold.slot
        view = self._view()
        if slot is None or not slot.isValid() or view is None:
            return False
        rect = self._doc.documentLayout().blockBoundingRect(slot)
        reserve = float(slot.blockFormat().lineHeight())
        if reserve > rect.height():
            rect.setHeight(reserve)
        rect.translate(0, -view.verticalScrollBar().value())
        return rect.height() > 0 and rect.bottom() > 0 and rect.top() < view.viewport().height()

    def in_window(self, fold: Fold, window: tuple[int, int]) -> bool:
        slot = fold.slot
        if slot is None or not slot.isValid():
            return False
        return window[0] <= slot.position() <= window[1]

    def fit_window(self, window: tuple[int, int]) -> None:
        """滚进来才发现宽度变过的那些，就地量一次。"""
        self._begin_fit(window)
        for fold in self._items.values():
            if fold.scroll is None or not fold.needs_fit:
                continue
            if not self.in_window(fold, window):
                continue
            fold.needs_fit = False
            self._sync_slot(fold)
        self._end_fit()

    def _begin_fit(self, window: tuple[int, int] | None = None) -> None:
        """开始补量：记下视口顶那一块的字符位，量出来的高矮差按它分「眼里这段之前/之后」。

        判位置用字符位，不用 `blockBoundingRect`：这里正要改的块还没排过版，量出来是空矩形，
        拿它比就把「屏下的卡」也当成「视口顶以上」，滚一下反而被补着多滚一段。
        """
        view = self._view()
        self._fit_anchor = -1
        if window is not None:
            self._fit_anchor = window[0]
        elif isinstance(view, QtWidgets.QTextEdit):
            self._fit_anchor = view.cursorForPosition(QtCore.QPoint(1, 1)).position()
        self._grown = 0.0

    def _end_fit(self) -> None:
        """补量完一次把滚动值补回去：视口顶以上长高多少就往下挪多少，一次改完补一次。

        不补的话，滚过去才量到的卡会突然从 166px 长到 224px，视口里的字成段往下跳。
        补的过程本身会触发一次滚动，那时已经没有待量的了，差值是 0。
        """
        view = self._view()
        grown = self._grown
        self._fit_anchor = -1
        self._grown = 0.0
        if view is None or not grown:
            return
        bar = view.verticalScrollBar()
        bar.setValue(int(round(bar.value() + grown)))

    def _count_growth(self, block: QtGui.QTextBlock, height: float) -> None:
        """这一格的高矮变多少记进本轮的账里；只算视口顶那块和它之前（那才让眼前的字跳）。"""
        if self._fit_anchor < 0:
            return
        if block.position() > self._fit_anchor:
            return
        fmt = block.blockFormat()
        if fmt.lineHeightType() == QtGui.QTextBlockFormat.LineHeightTypes.FixedHeight.value:
            # 空位那格是固定行高：它上一轮的像素高就记在格式里，差值才是这次真长出来的。
            previous = float(fmt.lineHeight())
        else:
            # 其余是百分比行高（`100` 表示「按字体来」），拿它当像素会算出假的基准。
            previous = float(QtGui.QFontMetrics(block.document().defaultFont()).lineSpacing())
        self._grown += height - previous

    def _view(self) -> QtWidgets.QAbstractScrollArea | None:
        """装着这份文档的那个滚动区：补滚动值得落在它上面（`_host` 只是它的视口）。"""
        widget = self._host.parentWidget() if self._host is not None else None
        while widget is not None and not isinstance(widget, QtWidgets.QAbstractScrollArea):
            widget = widget.parentWidget()
        return widget

    def _sync_slot(self, fold: Fold) -> None:
        """让正文里那块空位和控件一样高——版面按空位算，滚到它时才对得上。"""
        width = int(self._doc.pageSize().width()) - 2 * int(self._doc.documentMargin())
        scroll = fold.scroll
        if scroll is None:
            return
        fit: Callable[[int], float] | None = getattr(scroll, "fit", None)
        if fit is None:
            return
        before = fold.slot
        prev = float(before.blockFormat().lineHeight()) if before is not None and before.isValid() else 0.0
        if width <= 1:
            # 面板还没上屏（切会话时正文宽是 0）：这会儿量，控件会被钉成 1px 宽、
            # 空位按一列字的高度撑到上限，看着就是一块空白。空位照样建出来（不留高度），
            # 只是先不量——不建的话 `in_window` 找不到它，滚进来也补不上。
            # 已经量过的那张别打回 0：宽度这一拍不可用，不等于这张卡该消失。
            fold.needs_fit = True
            height = prev if prev > 0 else 0.0
        else:
            height = float(fit(width))
        block = fold.slot
        if block is None or not block.isValid():
            created = True
            cursor = self._body_cursor(fold)
            start = cursor.position()
            cursor.insertText("\u200b", self._body_format)
            block = self._doc.findBlock(start)
        else:
            created = False
        cursor = QtGui.QTextCursor(block)
        fmt = _inherit_clean(block.blockFormat())
        fmt.setTopMargin(6)
        fmt.setBottomMargin(0)
        fmt.setLineHeight(height, QtGui.QTextBlockFormat.LineHeightTypes.FixedHeight.value)
        self._count_growth(block, height)
        cursor.setBlockFormat(fmt)
        block = self._doc.findBlock(cursor.block().position())
        was_visible = block.isVisible()
        self._dress(fold, block)
        fold.slot = block
        if created or abs(height - prev) > 0.01 or block.isVisible() != was_visible:
            self._doc.markContentsDirty(block.position(), block.length())

    def _mark(self, fold: Fold) -> _BodyMark:
        self._uid += 1
        return _BodyMark(fold.key, self._uid)

    def _block_of(self, mark: _BodyMark) -> QtGui.QTextBlock | None:
        block = self._doc.begin()
        while block.isValid():
            data = block.userData()
            if isinstance(data, _BodyMark) and data.uid == mark.uid:
                return block
            block = block.next()
        return None

    def _subtree_keys(self, fold: Fold) -> set[int]:
        """这一层连同它下面所有层的 key。"""
        keys = {fold.key}
        pending = [fold.key]
        while pending:
            key = pending.pop()
            for child in self._items.values():
                if child.parent == key and child.key not in keys:
                    keys.add(child.key)
                    pending.append(child.key)
        return keys

    def _tail_block(self, fold: Fold) -> QtGui.QTextBlock | None:
        """这一层现有正文的最后一块，里层套着的整段也算在后面。

        外面那层接着写正文时不能插进里层抬头和它的正文中间——那会读成「里层的正文
        变成了外面的」，收起里层时外面的字跟着一起消失。
        """
        keys = self._subtree_keys(fold)
        tail: QtGui.QTextBlock | None = None
        block = self._doc.begin()
        while block.isValid():
            mark = block.userData()
            if isinstance(mark, _BodyMark) and mark.key in keys:
                tail = block
            block = block.next()
        if tail is not None:
            return tail
        head = fold.head_block
        return head if head is not None and head.isValid() else self._find_head(fold)

    def _insert_block(
        self,
        fold: Fold,
        text: str,
        *,
        after: QtGui.QTextBlock | None,
        body_format: QtGui.QTextCharFormat | None = None,
        runs: list[tuple[str, QtGui.QTextCharFormat]] | None = None,
    ) -> _BodyMark | None:
        if not text and not runs:
            return None
        cursor = QtGui.QTextCursor(self._doc)
        if after is None:
            cursor = self._end_cursor()
            self._start_block(cursor, margin=0)
        else:
            cursor.setPosition(after.position() + after.length() - 1)
            cursor.insertBlock()
            block_format = _inherit_clean(cursor.blockFormat())
            block_format.setTopMargin(0)
            cursor.setBlockFormat(block_format)
        start = cursor.position()
        if runs:
            for piece, fmt in runs:
                if piece:
                    cursor.insertText(piece, fmt or body_format or self._body_format)
        else:
            cursor.insertText(text, body_format or self._body_format)
        end = cursor.position()
        fold.has_body = True
        first: _BodyMark | None = None
        block = self._doc.findBlock(start)
        while block.isValid() and block.position() <= end:
            first = first or self._dress(fold, block)
            block = block.next()
        self._doc.markContentsDirty(start, end - start + 1)
        return first

    def append_runs(
        self,
        fold: Fold,
        rows: list[list[tuple[str, QtGui.QTextCharFormat]]],
        *,
        panel: QtGui.QColor | None = None,
    ) -> None:
        """按行插一段「多彩正文」：每行是若干 (文字, 字符格式)。

        ANSI 输出和 diff 都是「一行里好几种颜色」，`append()` 只能整段一种格式，所以另开一条。
        折叠标记的规则与 `append()` 完全一样：文本里每一段都要打标记。
        `panel` 给的是整块底色（代码块用）：按块格式铺满整行，不用字符底色——字符底色只盖住字宽，
        再叠一层就成了一条深浅不一的「残影」。
        """
        if not rows:
            return
        if fold.kind == "tool" and self._host is not None:
            has_image = any(
                isinstance(fmt, QtGui.QTextImageFormat)
                and not fmt.name().startswith("noesia-icon://")
                for row in rows
                for _text, fmt in row
            )
            if not has_image:
                self._append_scroll_runs(fold, rows)
                return
        cursor = self._body_cursor(fold)
        start = cursor.position()
        for index, row in enumerate(rows):
            if index:
                self._start_block(cursor, margin=0)
            if panel is not None:
                block_format = cursor.blockFormat()
                block_format.setBackground(panel)
                block_format.setLeftMargin(12)
                block_format.setRightMargin(12)
                block_format.setTopMargin(4 if index == 0 else 0)
                block_format.setBottomMargin(4 if index == len(rows) - 1 else 0)
                cursor.setBlockFormat(block_format)
            for text, fmt in row:
                if isinstance(fmt, QtGui.QTextImageFormat):
                    cursor.insertImage(fmt)
                elif text:
                    cursor.insertText(text, fmt)
        end = cursor.position()
        fold.has_body = True
        block = self._doc.findBlock(start)
        while block.isValid() and block.position() <= end:
            self._dress(fold, block)
            block = block.next()
        self._doc.markContentsDirty(start, end - start + 1)


    def toggle(self, key: int) -> bool | None:
        fold = self._items.get(key)
        if fold is None or not fold.foldable:
            return None
        self.set_open(fold, not fold.open)
        self.retitle(fold, fold.label)
        return fold.open

    def set_open(self, fold: Fold, open_: bool) -> None:
        fold.open = bool(open_)
        if fold.open and fold.needs_fit:
            # 还没按当前宽度量过（切会话时面板没上屏、或者一直没滚到它）：点开的这一刻量一次，
            # 不然空位没高度、框也就没地方摆，点了像没反应，得滚一下才出来。
            fold.needs_fit = False
            self._sync_slot(fold)
        self.sync_visibility()

    def _parents_open(self, fold: Fold) -> bool:
        """外层每一层都展开着吗（自己的开合不算）。"""
        seen: set[int] = set()
        current = self._items.get(fold.parent) if fold.parent else None
        while current is not None:
            if not current.open:
                return False
            if current.key in seen:
                return False
            seen.add(current.key)
            current = self._items.get(current.parent) if current.parent else None
        return True

    def _effective_open(self, fold: Fold) -> bool:
        """自己展开、并且每一层外层都展开，里面的内容才看得见。"""
        return fold.open and self._parents_open(fold)

    def sync_visibility(self) -> None:
        """按「自己 + 所有外层都展开」重算每个折叠段的可见性。

        抬头的可见性只看外层：里层套着时，外层一收起，里层的抬头也得跟着消失。

        文档整篇只走一遍、按块自带归属键分桶：`body_blocks()` 那种「每个折叠段扫一遍全篇」
        是 folds × blocks（2000 块 / 150 段实测 238ms，4000 / 300 到 916ms）。真变了的块才改，
        重排版范围也只标这一段，不再整篇 `markContentsDirty`。
        """
        bodies: dict[int, list[QtGui.QTextBlock]] = {}
        block = self._doc.begin()
        while block.isValid():
            mark = block.userData()
            if isinstance(mark, _BodyMark):
                bodies.setdefault(mark.key, []).append(block)
            block = block.next()
        low = high = -1
        for fold in self._items.values():
            head = fold.head_block
            if head is not None and head.isValid():
                if _flip_visible(head, self._parents_open(fold)):
                    low, high = _widen(low, high, head)
            want = self._effective_open(fold)
            if fold.has_body:
                for body in bodies.get(fold.key, ()):
                    if _flip_visible(body, want):
                        low, high = _widen(low, high, body)
            if fold.scroll is not None:
                fold.scroll.setVisible(want)
        if low >= 0:
            self._doc.markContentsDirty(low, high - low)

    def adopt(self, fold: Fold, parent: Fold | None) -> None:
        """这层套在哪一层下面：外层一收起，里层整段跟着消失，抬头和正文也往里缩一层。"""
        fold.parent = parent.key if parent is not None else 0
        self.sync_visibility()
        for key in self._subtree_keys(fold):
            inner = self._items.get(key)
            if inner is not None:
                self._reindent(inner)

    def append_html(
        self,
        fold: Fold,
        markup: str,
        *,
        block_format: QtGui.QTextBlockFormat | None = None,
        char_format: QtGui.QTextCharFormat | None = None,
    ) -> None:
        """往折叠段下面贴一段富文本（表格、公式图、引用都在里面）。"""
        if not markup.strip():
            return
        after = self._tail_block(fold)
        if after is None or not after.isValid():
            cursor = self._end_cursor()
            self._start_block(cursor, margin=0)
        else:
            cursor = QtGui.QTextCursor(self._doc)
            cursor.setPosition(after.position() + after.length() - 1)
            cursor.insertBlock()
        fmt = _inherit_clean(cursor.blockFormat())
        fmt.setTopMargin(0)
        fmt.setBottomMargin(6)
        if block_format is not None:
            fmt.setLeftMargin(block_format.leftMargin())
            fmt.setRightMargin(block_format.rightMargin())
        cursor.setBlockFormat(fmt)
        start = cursor.position()
        cursor.insertHtml(markup)
        leading = markdown_render.leading_block_style(markup)
        if leading is not None:
            first = self._doc.findBlock(start)
            if first.isValid() and first.textList() is None:
                left, background = leading
                first_format = first.blockFormat()
                first_format.setLeftMargin(left)
                first_format.setTopMargin(0)
                first_format.setBottomMargin(0)
                first_format.setBackground(QtGui.QColor(background))
                QtGui.QTextCursor(first).setBlockFormat(first_format)
        end = cursor.position()
        fold.has_body = True
        block = self._doc.findBlock(start)
        while block.isValid() and block.position() <= end:
            self._dress(fold, block)
            block = block.next()
        self._doc.markContentsDirty(start, end - start + 1)

    def retitle(self, fold: Fold, label: str) -> None:
        """换抬头文字（「思考中」→「思考了 3s」）。

        只改抬头那一块：正文由块标记自己带着走，这里不用补偿任何位置。

        删旧插新包进同一个编辑块：不包的话「删光」那一瞬文档只剩一行，滚动上限
        跟着塌一次，贴底的视口值被夹到瞬时最大值上，等内容插回、上限涨回去时
        Qt 只发 rangeChanged 不发 valueChanged，就再也回不到真底。
        """
        block = fold.head_block
        if block is None or not block.isValid():
            block = self._find_head(fold)
        if block is None or not block.isValid():
            return
        pos = block.position()
        cursor = QtGui.QTextCursor(self._doc)
        cursor.beginEditBlock()
        cursor.setPosition(pos)
        cursor.setPosition(pos + block.length() - 1, QtGui.QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        if fold.glyph is not None:
            cursor.insertImage(fold.glyph)
            cursor.insertText(" ")
        fold.accent_span = self._insert_head(cursor, fold, self._head_text(fold, label))
        cursor.endEditBlock()
        fold.label = label
        fold.head_block = self._doc.findBlock(pos)


    def _find_head(self, fold: Fold) -> QtGui.QTextBlock | None:
        """抬头块丢了（例如整份文档重建过）就按锚点找回来。"""
        needle = f"#fold:{fold.key}"
        block = self._doc.begin()
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                fmt = it.fragment().charFormat()
                if fmt.isAnchor() and fmt.anchorHref() == needle:
                    return block
                it += 1
            block = block.next()
        return None

    def _head_link(self, fold: Fold) -> QtGui.QTextCharFormat:
        fmt = QtGui.QTextCharFormat(self._head_format)
        fmt.setAnchor(True)
        fmt.setAnchorHref(f"#fold:{fold.key}")
        return fmt

    def _insert_head(self, cursor: QtGui.QTextCursor, fold: Fold, text: str) -> tuple[int, int]:
        """插抬头那一行，把 `fold.accent` 那段单独拿出来点亮；返回它在这一行里的位置和长度。

        找不到那段（收尾之后抬头换成「已运行 2.3s」这种）就整行一个格式，(0, 0) 表示没有扫光。
        三段都用同一份链接格式，所以点动词也能折叠。
        """
        base = self._head_link(fold)
        hit = text.find(fold.accent) if fold.accent else -1
        if hit < 0:
            cursor.insertText(text, base)
            return (0, 0)
        start = cursor.position() - cursor.block().position()
        if hit:
            cursor.insertText(text[:hit], base)
        cursor.insertText(fold.accent, self._accent_link(fold, self._phase))
        rest = text[hit + len(fold.accent) :]
        if rest:
            cursor.insertText(rest, base)
        return (start + hit, len(fold.accent))

    def _accent_link(self, fold: Fold, phase: float) -> QtGui.QTextCharFormat:
        fmt = self._head_link(fold)
        fmt.setForeground(self._accent_brush(phase))
        return fmt

    def _accent_brush(self, phase: float) -> QtGui.QBrush:
        """抬头的扫光：底色到高光的渐变，亮点按 `phase` 从词头扫到词尾。

        `ObjectBoundingMode` 让渐变落在**这一段字**的包围盒上，不用管光标位置。
        高光不能只是"提亮 RGB"：抬头基色本身是浅色半透明（`SCAFFOLD_IDLE` 是
        236/230/239 带 110 的 alpha），再往白推根本看不出。alpha 没满就把 alpha 拉满
        （深底上等于字变实、变亮），alpha 已满说明是浅底深字，改用加深。
        """
        base = self._head_format.foreground().color()
        if not base.isValid():
            base = QtGui.QColor("#8a8a8a")
        hot = QtGui.QColor(base)
        if hot.alpha() < 255:
            hot.setAlpha(255)
            hot = hot.lighter(120)
        else:
            hot = hot.darker(200)
        grad = QtGui.QLinearGradient(0, 0, 1, 0)
        grad.setCoordinateMode(QtGui.QGradient.CoordinateMode.ObjectBoundingMode)
        grad.setColorAt(0.0, base)
        grad.setColorAt(1.0, base)
        peak = 0.05 + (phase % 1.0) * 0.9
        grad.setColorAt(max(0.02, peak - 0.18), hot)
        grad.setColorAt(min(0.98, peak + 0.18), hot)
        return QtGui.QBrush(grad)

    def shimmer(self, fold: Fold, phase: float) -> None:
        """推进一帧扫光：只改抬头里那一段的底色，别的字符不碰。"""
        start, length = fold.accent_span
        self._phase = phase
        block = fold.head_block
        if not length or block is None or not block.isValid():
            return
        cursor = QtGui.QTextCursor(self._doc)
        cursor.setPosition(block.position() + start)
        cursor.setPosition(block.position() + start + length, QtGui.QTextCursor.MoveMode.KeepAnchor)
        cursor.setCharFormat(self._accent_link(fold, phase))

    def _end_cursor(self) -> QtGui.QTextCursor:
        cursor = QtGui.QTextCursor(self._doc)
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        return cursor

    def _start_block(self, cursor: QtGui.QTextCursor, *, margin: int) -> None:
        if not self._doc.isEmpty():
            cursor.insertBlock()
        block_format = _inherit_clean(cursor.blockFormat())
        block_format.setTopMargin(margin)
        cursor.setBlockFormat(block_format)
