import sys
import numpy as np

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import Qt, Signal, QRectF, QPointF
    from PySide6.QtGui import (QPainter, QColor, QPen, QBrush, QFont,
                               QRadialGradient, QLinearGradient, QPolygonF)
    from PySide6.QtWidgets import QWidget
except ImportError:
    from PyQt6 import QtCore, QtGui, QtWidgets
    from PyQt6.QtCore import Qt
    from PyQt6.QtCore import pyqtSignal as Signal
    from PyQt6.QtCore import QRectF, QPointF
    from PyQt6.QtGui import (QPainter, QColor, QPen, QBrush, QFont,
                               QRadialGradient, QLinearGradient, QPolygonF)
    from PyQt6.QtWidgets import QWidget

from .detector import BoardDetector


class BoardWidget(QWidget):
    """
    High-DPI custom-drawn 19x19 Go Board with AI candidate moves, winrate heatmap,
    last-move marker, variation sequence preview, and manual stone correction.
    """
    board_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(420, 420)
        self.setMouseTracking(True)

        # 19x19 board state: 0 = Empty, 1 = Black, 2 = White
        self.board_state = np.zeros((19, 19), dtype=np.int32)
        self.last_move = None # (row, col)

        # AI analysis results
        self.ai_moves = []   # list of candidate move dicts
        self.ai_winrate = 0.5
        self.ai_score_lead = 0.0
        self.ai_player = "B"

        # Variation preview
        self.preview_pv = [] # list of (color, row, col, step_num)
        self.hovered_cell = None

    def set_board_state(self, state, last_move=None):
        self.board_state = np.copy(state)
        if last_move is not None:
            self.last_move = last_move
        self.preview_pv = []
        self.update()

    def set_ai_analysis(self, analysis_data):
        if not analysis_data:
            self.ai_moves = []
            self.ai_winrate = 0.5
            self.ai_score_lead = 0.0
            self.update()
            return

        self.ai_moves = analysis_data.get("moves", [])
        self.ai_winrate = analysis_data.get("winrate", 0.5)
        self.ai_score_lead = analysis_data.get("score_lead", 0.0)
        self.ai_player = analysis_data.get("current_player", "B")
        self.preview_pv = []
        self.update()

    def set_preview_variation(self, pv_list):
        """
        pv_list: list of move strings e.g. ["Q16", "D4", "R10", ...]
        Calculates alternating stones starting from current player.
        """
        self.preview_pv = []
        curr_p = self.ai_player
        step = 1
        for mv in pv_list[:12]:
            coord = BoardDetector.gtp_to_coord(mv)
            if coord:
                r, c = coord
                self.preview_pv.append((curr_p, r, c, step))
                curr_p = "W" if curr_p == "B" else "B"
                step += 1
        self.update()

    def clear_preview_variation(self):
        self.preview_pv = []
        self.update()

    def get_geometry_info(self):
        w = self.width()
        h = self.height()
        size = min(w, h)
        offset_x = (w - size) / 2.0
        offset_y = (h - size) / 2.0

        margin = size * 0.065
        inner_size = size - 2 * margin
        cell_size = inner_size / 18.0
        return offset_x, offset_y, size, margin, cell_size

    def coord_to_pixel(self, r, c):
        offset_x, offset_y, size, margin, cell_size = self.get_geometry_info()
        px = offset_x + margin + c * cell_size
        py = offset_y + margin + r * cell_size
        return px, py

    def pixel_to_coord(self, px, py):
        offset_x, offset_y, size, margin, cell_size = self.get_geometry_info()
        c = round((px - (offset_x + margin)) / cell_size)
        r = round((py - (offset_y + margin)) / cell_size)
        if 0 <= r < 19 and 0 <= c < 19:
            return int(r), int(c)
        return None

    def mousePressEvent(self, event: QtGui.QMouseEvent):
        coord = self.pixel_to_coord(event.position().x(), event.position().y())
        if coord:
            r, c = coord
            if event.button() == Qt.MouseButton.LeftButton:
                # Cycle: Empty -> Black -> White -> Empty
                self.board_state[r, c] = (self.board_state[r, c] + 1) % 3
                self.board_changed.emit()
                self.update()
            elif event.button() == Qt.MouseButton.RightButton:
                # Clear to Empty
                self.board_state[r, c] = 0
                self.board_changed.emit()
                self.update()

    def mouseMoveEvent(self, event: QtGui.QMouseEvent):
        coord = self.pixel_to_coord(event.position().x(), event.position().y())
        if coord != self.hovered_cell:
            self.hovered_cell = coord
            # If hovering over an AI candidate move, preview its PV
            if coord:
                r, c = coord
                hovered_gtp = BoardDetector.coord_to_gtp(r, c)
                matched_move = next((m for m in self.ai_moves if m.get("move") == hovered_gtp), None)
                if matched_move and matched_move.get("pv"):
                    self.set_preview_variation(matched_move.get("pv"))
                elif self.preview_pv:
                    self.clear_preview_variation()
            elif self.preview_pv:
                self.clear_preview_variation()
            self.update()

    def leaveEvent(self, event):
        self.hovered_cell = None
        if self.preview_pv:
            self.clear_preview_variation()
        self.update()

    def paintEvent(self, event: QtGui.QPaintEvent):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        offset_x, offset_y, size, margin, cell_size = self.get_geometry_info()

        # 1. Draw Board Background (Warm natural wood)
        board_rect = QRectF(offset_x, offset_y, size, size)
        wood_grad = QLinearGradient(board_rect.topLeft(), board_rect.bottomRight())
        wood_grad.setColorAt(0.0, QColor(228, 185, 114))
        wood_grad.setColorAt(1.0, QColor(212, 166, 95))
        painter.fillRect(board_rect, wood_grad)

        # Board Border
        painter.setPen(QPen(QColor(90, 55, 20), 2.5))
        painter.drawRect(board_rect)

        # 2. Draw 19x19 Grid Lines
        line_pen = QPen(QColor(60, 40, 15), 1.2)
        painter.setPen(line_pen)

        for i in range(19):
            x = offset_x + margin + i * cell_size
            y1 = offset_y + margin
            y2 = offset_y + margin + 18 * cell_size
            painter.drawLine(QPointF(x, y1), QPointF(x, y2))

            y = offset_y + margin + i * cell_size
            x1 = offset_x + margin
            x2 = offset_x + margin + 18 * cell_size
            painter.drawLine(QPointF(x1, y), QPointF(x2, y))

        # 3. Draw Star Points (星位与天元)
        star_indices = [3, 9, 15]
        painter.setBrush(QBrush(QColor(50, 30, 10)))
        painter.setPen(Qt.PenStyle.NoPen)
        star_radius = max(2.5, cell_size * 0.1)
        for r in star_indices:
            for c in star_indices:
                px, py = self.coord_to_pixel(r, c)
                painter.drawEllipse(QPointF(px, py), star_radius, star_radius)

        # 4. Draw Coordinates (A-T, 1-19)
        coord_font = QFont("Arial", max(7, int(cell_size * 0.3)), QFont.Weight.Bold)
        painter.setFont(coord_font)
        painter.setPen(QColor(95, 65, 30))
        cols = "ABCDEFGHJKLMNOPQRST"

        for i in range(19):
            px, py = self.coord_to_pixel(0, i)
            # Top letters
            painter.drawText(QRectF(px - cell_size/2, offset_y + 2, cell_size, margin - 4),
                             Qt.AlignmentFlag.AlignCenter, cols[i])
            # Bottom letters
            painter.drawText(QRectF(px - cell_size/2, offset_y + size - margin + 2, cell_size, margin - 4),
                             Qt.AlignmentFlag.AlignCenter, cols[i])

            px, py = self.coord_to_pixel(i, 0)
            row_label = str(19 - i)
            # Left numbers
            painter.drawText(QRectF(offset_x + 2, py - cell_size/2, margin - 4, cell_size),
                             Qt.AlignmentFlag.AlignCenter, row_label)
            # Right numbers
            painter.drawText(QRectF(offset_x + size - margin + 2, py - cell_size/2, margin - 4, cell_size),
                             Qt.AlignmentFlag.AlignCenter, row_label)

        # 5. Draw Existing Stones
        stone_radius = cell_size * 0.46
        for r in range(19):
            for c in range(19):
                val = self.board_state[r, c]
                if val != 0:
                    px, py = self.coord_to_pixel(r, c)
                    self._draw_stone(painter, px, py, stone_radius, is_black=(val == 1))

        # 6. Draw Last Move Indicator
        if self.last_move:
            lr, lc = self.last_move
            if 0 <= lr < 19 and 0 <= lc < 19:
                px, py = self.coord_to_pixel(lr, lc)
                is_black = (self.board_state[lr, lc] == 1)
                ring_color = QColor(255, 60, 60) if is_black else QColor(220, 20, 20)
                painter.setPen(QPen(ring_color, 2.5))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QPointF(px, py), stone_radius * 0.5, stone_radius * 0.5)

        # 7. Draw AI Candidate Moves
        self._draw_ai_candidates(painter, cell_size, stone_radius)

        # 8. Draw Variation Sequence (PV)
        if self.preview_pv:
            self._draw_variation_pv(painter, cell_size, stone_radius)

    def _draw_stone(self, painter, px, py, radius, is_black=True, alpha=255):
        center = QPointF(px, py)
        light_offset = QPointF(px - radius * 0.3, py - radius * 0.3)
        grad = QRadialGradient(light_offset, radius * 1.3)

        if is_black:
            grad.setColorAt(0.0, QColor(75, 75, 75, alpha))
            grad.setColorAt(0.7, QColor(25, 25, 25, alpha))
            grad.setColorAt(1.0, QColor(5, 5, 5, alpha))
            border_color = QColor(10, 10, 10, alpha)
        else:
            grad.setColorAt(0.0, QColor(255, 255, 255, alpha))
            grad.setColorAt(0.8, QColor(230, 230, 232, alpha))
            grad.setColorAt(1.0, QColor(190, 190, 195, alpha))
            border_color = QColor(140, 140, 140, alpha)

        painter.setBrush(QBrush(grad))
        painter.setPen(QPen(border_color, 1))
        painter.drawEllipse(center, radius, radius)

    def _draw_ai_candidates(self, painter, cell_size, stone_radius):
        if not self.ai_moves:
            return

        # Candidate move color scheme
        # Rank 1: Vibrant Blue, Rank 2: Emerald Green, Rank 3: Warm Orange, Others: Purple/Cyan
        rank_colors = [
            QColor(24, 144, 255, 230),  # #1 Best move
            QColor(82, 196, 26, 220),   # #2
            QColor(250, 140, 22, 220),  # #3
            QColor(114, 46, 209, 210),  # #4
            QColor(19, 194, 194, 210),  # #5
        ]

        top_moves = self.ai_moves[:5]
        for idx, m in enumerate(top_moves):
            coord = BoardDetector.gtp_to_coord(m.get("move"))
            if not coord:
                continue
            r, c = coord
            # Don't draw if already occupied
            if self.board_state[r, c] != 0:
                continue

            px, py = self.coord_to_pixel(r, c)
            color = rank_colors[min(idx, len(rank_colors) - 1)]

            # Draw glowing candidate circle
            painter.setBrush(QBrush(color))
            painter.setPen(QPen(Qt.GlobalColor.white, 2))
            cand_radius = stone_radius * 0.95
            painter.drawEllipse(QPointF(px, py), cand_radius, cand_radius)

            # Draw Rank & Winrate badge text
            winrate = m.get("winrate", 0.0)
            score_lead = m.get("score_lead", 0.0)
            score_str = f"{score_lead:+.1f}" if abs(score_lead) >= 0.1 else "0"

            painter.setPen(Qt.GlobalColor.white)
            if idx == 0:
                # Move #1 displays detailed winrate and score
                f1 = QFont("Arial", max(8, int(cell_size * 0.28)), QFont.Weight.Bold)
                painter.setFont(f1)
                text_rect = QRectF(px - cell_size, py - cell_size * 0.45, cell_size * 2, cell_size * 0.45)
                painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, f"#{idx+1} {winrate:.1%}")

                f2 = QFont("Arial", max(7, int(cell_size * 0.24)), QFont.Weight.Bold)
                painter.setFont(f2)
                text_rect2 = QRectF(px - cell_size, py, cell_size * 2, cell_size * 0.42)
                painter.drawText(text_rect2, Qt.AlignmentFlag.AlignCenter, f"{score_str}目")
            else:
                # Move #2~5 displays rank and winrate
                f = QFont("Arial", max(8, int(cell_size * 0.3)), QFont.Weight.Bold)
                painter.setFont(f)
                text_rect = QRectF(px - cell_size, py - cell_size * 0.45, cell_size * 2, cell_size * 0.45)
                painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, f"#{idx+1}")

                f_wr = QFont("Arial", max(7, int(cell_size * 0.24)))
                painter.setFont(f_wr)
                text_rect_wr = QRectF(px - cell_size, py + 1, cell_size * 2, cell_size * 0.4)
                painter.drawText(text_rect_wr, Qt.AlignmentFlag.AlignCenter, f"{winrate:.0%}")

    def _draw_variation_pv(self, painter, cell_size, stone_radius):
        """Draws sequence of variation moves on the board."""
        for player, r, c, step in self.preview_pv:
            px, py = self.coord_to_pixel(r, c)
            is_black = (player == "B")

            # Semi-transparent stone
            self._draw_stone(painter, px, py, stone_radius * 0.9, is_black=is_black, alpha=200)

            # Step number
            painter.setPen(Qt.GlobalColor.white if is_black else Qt.GlobalColor.black)
            f = QFont("Arial", max(8, int(cell_size * 0.38)), QFont.Weight.Bold)
            painter.setFont(f)
            rect = QRectF(px - cell_size/2, py - cell_size/2, cell_size, cell_size)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(step))
