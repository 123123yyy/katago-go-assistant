import sys
import numpy as np

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import Qt, QRect, QRectF, QPointF
    from PySide6.QtGui import QPainter, QColor, QPen, QBrush, QFont
    from PySide6.QtWidgets import QWidget
except ImportError:
    from PyQt6 import QtCore, QtGui, QtWidgets
    from PyQt6.QtCore import Qt, QRect, QRectF, QPointF
    from PyQt6.QtGui import QPainter, QColor, QPen, QBrush, QFont
    from PyQt6.QtWidgets import QWidget

from .detector import BoardDetector


class ScreenOverlayWindow(QWidget):
    """
    Frameless, transparent, always-on-top window overlay directly on top of the user's
    actual Go board on screen, showing AI recommendations and winrates.
    """
    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.board_rect = None # (x, y, w, h)
        self.margins = (0.0, 0.0, 0.0, 0.0) # top, bottom, left, right
        self.ai_moves = []
        self.winrate = 0.5
        self.score_lead = 0.0
        self.current_player = "B"
        self.is_click_through = False

    def update_geometry_and_margins(self, x, y, w, h, m_top=0.0, m_bottom=0.0, m_left=0.0, m_right=0.0):
        self.board_rect = (x, y, w, h)
        self.margins = (m_top, m_bottom, m_left, m_right)
        self.setGeometry(int(x), int(y), int(w), int(h))
        self.update()

    def set_click_through(self, enable=True):
        self.is_click_through = enable
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, enable)
        self.setWindowFlag(Qt.WindowType.WindowTransparentForInput, enable)
        if self.isVisible():
            self.show()

    def set_ai_analysis(self, analysis_data):
        if not analysis_data:
            self.ai_moves = []
            self.winrate = 0.5
            self.score_lead = 0.0
            self.update()
            return

        self.ai_moves = analysis_data.get("moves", [])
        self.winrate = analysis_data.get("winrate", 0.5)
        self.score_lead = analysis_data.get("score_lead", 0.0)
        self.current_player = analysis_data.get("current_player", "B")
        self.update()

    def clear_analysis(self):
        self.ai_moves = []
        self.update()

    def paintEvent(self, event: QtGui.QPaintEvent):
        if not self.board_rect or not self.ai_moves:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        w = self.width()
        h = self.height()
        m_top, m_bottom, m_left, m_right = self.margins

        # Calculate 19x19 grid coordinates within this overlay window
        x_start = w * m_left
        x_end = w * (1.0 - m_right)
        y_start = h * m_top
        y_end = h * (1.0 - m_bottom)

        xs = np.linspace(x_start, x_end, 19)
        ys = np.linspace(y_start, y_end, 19)
        cell_size = ((x_end - x_start) / 18.0 + (y_end - y_start) / 18.0) / 2.0
        cand_radius = max(8.0, cell_size * 0.42)

        # Draw AI candidate markers
        rank_colors = [
            QColor(0, 160, 255, 230),  # #1 Cyan/Blue
            QColor(46, 204, 113, 220), # #2 Green
            QColor(243, 156, 18, 220), # #3 Orange
            QColor(155, 89, 182, 200), # #4 Purple
            QColor(231, 76, 60, 200),  # #5 Red
        ]

        top_moves = self.ai_moves[:4]
        for idx, m in enumerate(top_moves):
            coord = BoardDetector.gtp_to_coord(m.get("move"))
            if not coord:
                continue
            r, c = coord
            px = xs[c]
            py = ys[r]
            color = rank_colors[min(idx, len(rank_colors) - 1)]

            # Outer ring
            painter.setPen(QPen(Qt.GlobalColor.white, 2.5))
            painter.setBrush(QBrush(color))
            painter.drawEllipse(QPointF(px, py), cand_radius, cand_radius)

            # Text badge
            winrate = m.get("winrate", 0.0)
            score_lead = m.get("score_lead", 0.0)
            score_str = f"{score_lead:+.1f}" if abs(score_lead) >= 0.1 else "0"

            painter.setPen(Qt.GlobalColor.white)
            if idx == 0:
                f1 = QFont("Arial", max(8, int(cell_size * 0.28)), QFont.Weight.Bold)
                painter.setFont(f1)
                painter.drawText(QRectF(px - cell_size, py - cell_size * 0.45, cell_size * 2, cell_size * 0.45),
                                 Qt.AlignmentFlag.AlignCenter, f"{winrate:.1%}")
                f2 = QFont("Arial", max(7, int(cell_size * 0.24)), QFont.Weight.Bold)
                painter.setFont(f2)
                painter.drawText(QRectF(px - cell_size, py, cell_size * 2, cell_size * 0.42),
                                 Qt.AlignmentFlag.AlignCenter, f"{score_str}目")
            else:
                f = QFont("Arial", max(8, int(cell_size * 0.3)), QFont.Weight.Bold)
                painter.setFont(f)
                painter.drawText(QRectF(px - cell_size, py - cell_size * 0.45, cell_size * 2, cell_size * 0.45),
                                 Qt.AlignmentFlag.AlignCenter, f"#{idx+1}")
                f_wr = QFont("Arial", max(7, int(cell_size * 0.24)))
                painter.setFont(f_wr)
                painter.drawText(QRectF(px - cell_size, py + 1, cell_size * 2, cell_size * 0.4),
                                 Qt.AlignmentFlag.AlignCenter, f"{winrate:.0%}")

        # Top HUD Status Pill
        hud_w = min(320, w - 20)
        hud_h = 28
        hud_rect = QRectF((w - hud_w) / 2.0, 6, hud_w, hud_h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(20, 20, 30, 220)))
        painter.drawRoundedRect(hud_rect, 14, 14)

        # Status text in HUD
        best_mv = top_moves[0].get("move", "-") if top_moves else "-"
        hud_text = f"KataGo 推荐: {best_mv} | 胜率: {self.winrate:.1%} ({self.score_lead:+.1f}目)"
        painter.setPen(QColor(0, 220, 255))
        painter.setFont(QFont("Microsoft YaHei", 9, QFont.Weight.Bold))
        painter.drawText(hud_rect, Qt.AlignmentFlag.AlignCenter, hud_text)
