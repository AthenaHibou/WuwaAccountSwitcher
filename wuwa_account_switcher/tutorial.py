from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

_ACCENT = "#007eaa"


@dataclass(frozen=True)
class TourStep:
    target: QWidget
    tab: QWidget
    title: str
    instructions: str


class TutorialOverlay(QWidget):
    dismissed = Signal(bool)

    def __init__(
        self, workspace: QWidget, tabs: QTabWidget, steps: tuple[TourStep, ...]
    ):
        super().__init__(workspace)
        self.tabs = tabs
        self.steps = steps
        self.index = 0
        self.highlight = QRectF()
        self.original_tab = tabs.currentWidget()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

        self.bubble = QFrame(self)
        self.bubble.setObjectName("tutorialBubble")
        self.bubble.setStyleSheet("""
            QFrame#tutorialBubble {
                background: #ffffff; border: 2px solid #007eaa; border-radius: 15px;
            }
            QLabel { background: transparent; color: #222631; }
            QLabel#tutorialCount { color: #116380; font-weight: 600; }
            QLabel#tutorialTitle { font-size: 19px; font-weight: 700; }
        """)
        card = QVBoxLayout(self.bubble)
        card.setContentsMargins(18, 17, 18, 17)
        card.setSpacing(11)

        self.progress = QLabel()
        self.progress.setObjectName("tutorialCount")
        self.title = QLabel()
        self.title.setObjectName("tutorialTitle")
        self.body = QLabel()
        for label in (self.title, self.body):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
        card.addWidget(self.progress)
        card.addWidget(self.title)
        card.addWidget(self.body)
        self.hide_on_startup = QCheckBox("下次启动不再自动显示")
        card.addWidget(self.hide_on_startup)

        nav = QHBoxLayout()
        self.skip = QPushButton("跳过")
        self.skip.clicked.connect(self.finish)
        nav.addWidget(self.skip)
        nav.addStretch()
        self.previous = QPushButton("上一步")
        self.previous.clicked.connect(self.back)
        nav.addWidget(self.previous)
        self.next_button = QPushButton("下一步")
        self.next_button.setObjectName("primary")
        self.next_button.clicked.connect(self.forward)
        nav.addWidget(self.next_button)
        card.addLayout(nav)

        for key, action in (
            ("Esc", self.finish),
            ("Left", self.back),
            ("Right", self.forward),
        ):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(action)
        workspace.installEventFilter(self)
        self.hide()

    def start(self, hidden: bool):
        if self.isVisible():
            return
        self.original_tab = self.tabs.currentWidget()
        self.index = 0
        self.hide_on_startup.setChecked(hidden)
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self._show_step()

    def _show_step(self):
        step = self.steps[self.index]
        self.tabs.setCurrentWidget(step.tab)
        if step.tab.layout() is not None:
            step.tab.layout().activate()
        self.progress.setText(f"使用教程  ·  {self.index + 1} / {len(self.steps)}")
        self.title.setText(step.title)
        self.body.setText(step.instructions)
        self.previous.setEnabled(self.index > 0)
        self.next_button.setText(
            "开始使用" if self.index == len(self.steps) - 1 else "下一步"
        )
        self.next_button.setFocus()
        self._place_bubble()

    def _place_bubble(self):
        target = self.steps[self.index].target
        point = target.mapTo(self.parentWidget(), QPoint(0, 0))
        self.highlight = QRectF(
            point.x(), point.y(), target.width(), target.height()
        ).adjusted(-5, -5, 5, 5)
        margin, gap = 16, 14
        width = min(430, self.width() - 2 * margin)
        self.bubble.setFixedWidth(width)
        layout = self.bubble.layout()
        height = max(layout.totalHeightForWidth(width), self.bubble.sizeHint().height())
        x = round(self.highlight.center().x() - width / 2)
        bottom = round(self.highlight.bottom()) + gap
        top = round(self.highlight.top()) - gap - height
        y = bottom if bottom + height + margin <= self.height() else top
        x = max(margin, min(x, self.width() - width - margin))
        y = max(margin, min(y, self.height() - height - margin))
        self.bubble.setGeometry(x, y, width, height)
        self.update()

    def forward(self):
        if self.index == len(self.steps) - 1:
            self.finish()
        else:
            self.index += 1
            self._show_step()

    def back(self):
        if self.index > 0:
            self.index -= 1
            self._show_step()

    def finish(self):
        if self.isVisible():
            self.hide()
            self.tabs.setCurrentWidget(self.original_tab)
            self.dismissed.emit(self.hide_on_startup.isChecked())

    def focusNextPrevChild(self, next_: bool) -> bool:
        buttons = [self.hide_on_startup, self.skip, self.previous, self.next_button]
        available = [widget for widget in buttons if widget.isEnabled()]
        current = self.window().focusWidget()
        offset = 1 if next_ else -1
        index = (
            available.index(current) if current in available else (-1 if next_ else 0)
        )
        available[(index + offset) % len(available)].setFocus()
        return True

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self.setGeometry(watched.rect())
            if self.isVisible():
                self._place_bubble()
        return super().eventFilter(watched, event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shade = QPainterPath()
        shade.setFillRule(Qt.FillRule.OddEvenFill)
        shade.addRect(QRectF(self.rect()))
        shade.addRoundedRect(self.highlight, 10, 10)
        painter.fillPath(shade, QColor(21, 33, 43, 145))
        painter.setPen(QPen(QColor(_ACCENT), 2))
        painter.drawRoundedRect(self.highlight, 10, 10)

        card = self.bubble.geometry()
        if card.top() > self.highlight.bottom():
            edge, direction = card.top() + 1, -1
        elif card.bottom() < self.highlight.top():
            edge, direction = card.bottom() - 1, 1
        else:
            return
        x = max(
            card.left() + 23, min(round(self.highlight.center().x()), card.right() - 23)
        )
        pointer = QPainterPath()
        pointer.moveTo(x - 9, edge)
        pointer.lineTo(x, edge + direction * 10)
        pointer.lineTo(x + 9, edge)
        painter.fillPath(pointer, QColor("white"))
        painter.drawPath(pointer)
