import sys

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import Qt, Signal, QRect, QPoint
    from PySide6.QtGui import QPainter, QColor, QPen, QBrush, QFont, QCursor
    from PySide6.QtWidgets import QWidget, QApplication
except ImportError:
    from PyQt6 import QtCore, QtGui, QtWidgets
    from PyQt6.QtCore import Qt, QRect, QPoint
    from PyQt6.QtCore import pyqtSignal as Signal
    from PyQt6.QtGui import QPainter, QColor, QPen, QBrush, QFont, QCursor
    from PyQt6.QtWidgets import QWidget, QApplication


class ScreenSnipOverlay(QWidget):
    """
    Full-screen semi-transparent overlay that lets the user drag-select
    the Go board anywhere on the screen with pixel precision.
    """
    snip_completed = Signal(int, int, int, int) # x, y, w, h
    snip_cancelled = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.CrossCursor)

        self.start_pos = None
        self.current_pos = None
        self.is_dragging = False

    def start_snip(self):
        screens = QApplication.screens()
        if screens:
            combined = QRect()
            for s in screens:
                combined = combined.united(s.geometry())
            self.setGeometry(combined)
        else:
            self.setGeometry(0, 0, 1920, 1080)

        self.start_pos = None
        self.current_pos = None
        self.is_dragging = False
        self.show()
        self.activateWindow()

    def mousePressEvent(self, event: QtGui.QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start_pos = event.globalPosition().toPoint()
            self.current_pos = self.start_pos
            self.is_dragging = True
            self.update()
        elif event.button() == Qt.MouseButton.RightButton:
            self.cancel_snip()

    def mouseMoveEvent(self, event: QtGui.QMouseEvent):
        if self.is_dragging:
            self.current_pos = event.globalPosition().toPoint()
            self.update()

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton and self.is_dragging:
            self.is_dragging = False
            if self.start_pos and self.current_pos:
                rect = QRect(self.start_pos, self.current_pos).normalized()
                if rect.width() >= 60 and rect.height() >= 60:
                    self.hide()
                    self.snip_completed.emit(rect.x(), rect.y(), rect.width(), rect.height())
                    return
            self.cancel_snip()

    def keyPressEvent(self, event: QtGui.QKeyEvent):
        if event.key() == Qt.Key.Key_Escape:
            self.cancel_snip()

    def cancel_snip(self):
        self.hide()
        self.snip_cancelled.emit()

    def paintEvent(self, event: QtGui.QPaintEvent):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # 1. Darken the entire screen
        painter.fillRect(self.rect(), QColor(0, 0, 0, 110))

        # 2. Draw selection cutout if dragging
        if self.start_pos and self.current_pos:
            local_start = self.mapFromGlobal(self.start_pos)
            local_curr = self.mapFromGlobal(self.current_pos)
            sel_rect = QRect(local_start, local_curr).normalized()

            # Clear inside cutout so the screen beneath is crisp
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            painter.fillRect(sel_rect, Qt.GlobalColor.transparent)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

            # Draw glowing cyan border around selection
            pen = QPen(QColor(0, 210, 255), 2.5)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(sel_rect)

            # 19x19 grid preview lines inside cutout
            grid_pen = QPen(QColor(0, 255, 128, 140), 1)
            painter.setPen(grid_pen)
            xs = [sel_rect.left() + i * sel_rect.width() / 18.0 for i in range(19)]
            ys = [sel_rect.top() + i * sel_rect.height() / 18.0 for i in range(19)]
            for x in xs:
                painter.drawLine(int(round(x)), sel_rect.top(), int(round(x)), sel_rect.bottom())
            for y in ys:
                painter.drawLine(sel_rect.left(), int(round(y)), sel_rect.right(), int(round(y)))

            # Dimension tag & ratio badge
            w, h = sel_rect.width(), sel_rect.height()
            ratio = h / w if w > 0 else 1.0
            tag_text = f"宽: {w} × 高: {h} (长宽比 1:{ratio:.2f})"

            painter.setFont(QFont("Microsoft YaHei", 9, QFont.Weight.Bold))
            tag_rect = QRect(sel_rect.left(), max(0, sel_rect.top() - 28), 240, 24)
            painter.fillRect(tag_rect, QColor(20, 24, 36, 230))
            painter.setPen(QColor(0, 210, 255))
            painter.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, tag_text)
        else:
            # Prompt guide
            painter.setFont(QFont("Microsoft YaHei", 14, QFont.Weight.Bold))
            painter.setPen(QColor(255, 255, 255))
            txt = "🎯 请按住鼠标左键拖拽框选棋盘区域 (Esc 或右键取消)"
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, txt)
