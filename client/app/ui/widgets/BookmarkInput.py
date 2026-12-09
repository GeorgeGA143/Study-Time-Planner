from PyQt6.QtCore import QMimeData, Qt
from PyQt6.QtGui import QKeyEvent, QResizeEvent
from PyQt6.QtWidgets import QTextEdit


class BookmarkInput(QTextEdit):
    def __init__(
        self,
        parent_obj,
        param: str,
        text: str | None = "",
        name: str | None = None,
        width: tuple[int, int] | None = None,
        strict: bool = False,
    ):
        super().__init__()

        text = (text or "").replace("\n", " ").replace("\r", "")

        self.init_text = text
        self.parent_obj = parent_obj
        self.param = param
        self.max_lines = 2
        # FIX: иначе длинный стартовый текст откатывался к ""
        self._last_valid_text = text
        self._last_emitted = text
        self._is_updating = False
        self.width_range = width
        self.strict = strict

        self.setPlaceholderText("Введите информацию..")
        self.setAcceptRichText(False)

        if name is not None:
            self.setObjectName(name)
        if width is not None:
            self.setMinimumWidth(width[0])
            self.setMaximumWidth(width[1])

        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.document().setDocumentMargin(0)
        self.setViewportMargins(4, 4, 4, 4)

        self.textChanged.connect(self._on_text_changed)
        self.setPlainText(text)

    def _apply_alignment(self):
        self.setAlignment(
            Qt.AlignmentFlag.AlignCenter
            if self.strict
            else Qt.AlignmentFlag.AlignLeft
        )

    def _get_horizontal_padding(self) -> int:
        m = self.viewportMargins()
        return (self.frameWidth() * 2) + m.left() + m.right() + 6

    def _get_exact_height(self, doc_height: float) -> int:
        m = self.viewportMargins()
        return round(doc_height) + (self.frameWidth() * 2) + m.top() + m.bottom()

    def _get_lines_info(self) -> tuple[int, float]:
        doc_height = self.document().size().height()
        line_height = doc_height - (self.document().documentMargin() * 2)
        if line_height <= 0:
            line_height = float(self.fontMetrics().height())
        spacing = self.fontMetrics().lineSpacing()
        return max(1, round(line_height / spacing)), line_height

    def _update_dynamic_width(self, text: str):
        if self.width_range is None or not self.strict:
            return
        min_w, max_w = self.width_range
        target = text if text else self.placeholderText()
        desired = (
            self.fontMetrics().horizontalAdvance(target)
            + self._get_horizontal_padding() + 4
        )
        clamped = max(min_w, min(desired, max_w))
        if self.width() != clamped:
            self.setFixedWidth(clamped)

    def _on_text_changed(self):
        if self._is_updating:
            return
        self._is_updating = True
        try:
            current = self.toPlainText()

            if "\n" in current or "\r" in current:
                cleaned = current.replace("\r", "").replace("\n", " ")
                pos = self.textCursor().position()
                self.setPlainText(cleaned)
                cursor = self.textCursor()
                cursor.setPosition(min(pos, len(cleaned)))
                self.setTextCursor(cursor)
                current = cleaned

            self._update_dynamic_width(current)
            self._apply_alignment()

            lines, line_height = self._get_lines_info()
            if lines <= self.max_lines:
                self.setFixedHeight(self._get_exact_height(line_height))
                self._last_valid_text = current
            else:
                pos = self.textCursor().position()
                self.setPlainText(self._last_valid_text)
                self._update_dynamic_width(self._last_valid_text)
                self._apply_alignment()
                cursor = self.textCursor()
                cursor.setPosition(
                    min(max(0, pos - 1), len(self._last_valid_text))
                )
                self.setTextCursor(cursor)
        finally:
            self._is_updating = False

    def keyPressEvent(self, e: QKeyEvent | None) -> None:
        if e and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            e.ignore()
            return
        super().keyPressEvent(e)

    def insertFromMimeData(self, source: QMimeData | None) -> None:
        if source and source.hasText():
            self.insertPlainText(
                source.text().replace("\r", "").replace("\n", " ")
            )
        else:
            super().insertFromMimeData(source)

    def resizeEvent(self, a0: QResizeEvent | None) -> None:
        super().resizeEvent(a0)
        if not self._is_updating:
            lines, line_height = self._get_lines_info()
            if lines <= self.max_lines:
                self.setFixedHeight(self._get_exact_height(line_height))

    def wheelEvent(self, e) -> None:
        e.ignore()

    def focusOutEvent(self, e) -> None:
        text = self.toPlainText()
        signal = getattr(self.parent_obj, "fieldChange", None)
        # FIX: эмитим только при реальном изменении
        if signal is not None and text != self._last_emitted:
            self._last_emitted = text
            signal.emit(self.param, text)
        super().focusOutEvent(e)

    def replace(self, text: str | None):
        text = text or ""
        self.init_text = text
        self._last_valid_text = text
        self._last_emitted = text
        self.setPlainText(text)