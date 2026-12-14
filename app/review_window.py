import sys
import os
import math
from typing import List, Tuple, Dict, Optional, Any
import numpy as np

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import Qt, Signal, Slot, QPoint, QRectF, QPointF
    from PySide6.QtGui import (QPainter, QColor, QPen, QBrush, QFont,
                               QRadialGradient, QLinearGradient, QCursor, QPolygonF)
    from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
                                   QLabel, QTabWidget, QProgressBar,
                                   QTableWidget, QTableWidgetItem, QHeaderView,
                                   QFileDialog, QComboBox, QRadioButton, QButtonGroup,
                                   QFrame, QSlider, QCheckBox, QMessageBox, QSplitter)
except ImportError:
    from PyQt6 import QtCore, QtGui, QtWidgets
    from PyQt6.QtCore import Qt
    from PyQt6.QtCore import pyqtSignal as Signal
    from PyQt6.QtCore import pyqtSlot as Slot
    from PyQt6.QtCore import QPoint, QRectF, QPointF
    from PyQt6.QtGui import (QPainter, QColor, QPen, QBrush, QFont,
                             QRadialGradient, QLinearGradient, QCursor, QPolygonF)
    from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
                                 QLabel, QTabWidget, QProgressBar,
                                 QTableWidget, QTableWidgetItem, QHeaderView,
                                 QFileDialog, QComboBox, QRadioButton, QButtonGroup,
                                 QFrame, QSlider, QCheckBox, QMessageBox, QSplitter)

from app.sgf_repertoire import gtp_to_coord, coord_to_gtp
from app.ai_reviewer import (parse_sgf_moves_and_meta, replay_board_states,
                             GameReviewWorker, export_annotated_sgf)


# ==============================================================================
# 1. High-Fidelity Go Board with Zhangqi Candidate Overlay & Trial Moves
# ==============================================================================
class ReviewBoardWidget(QWidget):
    """
    19x19 Go Board for the AI Review Workbench:
    - Warm wooden board gradient & star points
    - Clear coordinate labels (A-T omitting I, 1-19)
    - Full stone capture simulation
    - Move numbering toggle (123 手数)
    - Last move red circular badge (e.g. 196) matching Zhangqi.com
    - AI candidate markers: Green crown 👑 for #1, Orange/Yellow circles for others
    - PV Variation ghost stone preview
    - Interactive trial move mode (试下)
    """
    move_played_in_trial = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(460, 460)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)

        self.board_state = np.zeros((19, 19), dtype=np.int32)
        self.all_moves: List[Tuple[str, str]] = []  # [( 'B', 'Q16' ), ...]
        self.current_turn = 0                       # 0 means empty board, 1 means after move 1
        self.last_move: Optional[Tuple[int, int]] = None
        self.candidates: List[dict] = []            # KataGo candidate moveInfos
        self.preview_pv: List[str] = []             # Variation GTP coordinates
        self.show_candidates = True
        self.show_numbers = False
        self.trial_mode = False
        self.trial_moves: List[Tuple[str, str]] = []  # Trial moves placed by user
        self.trial_color = "B"                      # Alternates in trial mode

        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_game_data(self, moves: List[Tuple[str, str]], state: np.ndarray, turn: int):
        self.all_moves = moves
        self.board_state = np.copy(state)
        self.current_turn = turn
        if 1 <= turn <= len(moves):
            p, mv = moves[turn - 1]
            self.last_move = gtp_to_coord(mv) if mv.lower() != "pass" else None
            self.trial_color = "W" if p == "B" else "B"
        else:
            self.last_move = None
            self.trial_color = "B"
        self.trial_moves.clear()
        self.update()

    def set_candidates(self, candidates: List[dict], preview_pv: Optional[List[str]] = None):
        self.candidates = candidates or []
        self.preview_pv = preview_pv or []
        self.update()

    def set_preview_pv(self, pv: List[str]):
        self.preview_pv = pv or []
        self.update()

    def toggle_show_candidates(self, show: bool):
        self.show_candidates = show
        self.update()

    def toggle_show_numbers(self, show: bool):
        self.show_numbers = show
        self.update()

    def set_trial_mode(self, enabled: bool):
        self.trial_mode = enabled
        if not enabled:
            self.trial_moves.clear()
        self.update()

    def clear_trial_moves(self):
        self.trial_moves.clear()
        self.update()

    def get_geometry_info(self):
        w = self.width()
        h = self.height()
        board_size = min(w, h) - 24
        board_size = max(board_size, 380)
        offset_x = (w - board_size) / 2
        offset_y = (h - board_size) / 2
        cell_size = board_size / 20.0
        start_x = offset_x + cell_size
        start_y = offset_y + cell_size
        return start_x, start_y, cell_size, board_size, offset_x, offset_y

    def coord_to_pixel(self, r: int, c: int):
        start_x, start_y, cell_size, _, _, _ = self.get_geometry_info()
        return start_x + c * cell_size, start_y + r * cell_size

    def pixel_to_coord(self, px: float, py: float) -> Optional[Tuple[int, int]]:
        start_x, start_y, cell_size, _, _, _ = self.get_geometry_info()
        c = round((px - start_x) / cell_size)
        r = round((py - start_y) / cell_size)
        if 0 <= r < 19 and 0 <= c < 19:
            return r, c
        return None

    def mousePressEvent(self, event: QtGui.QMouseEvent):
        if self.trial_mode and event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            rc = self.pixel_to_coord(pos.x(), pos.y())
            if rc:
                r, c = rc
                if self.board_state[r, c] == 0:
                    gtp = coord_to_gtp(r, c)
                    self.trial_moves.append((self.trial_color, gtp))
                    # Apply to local board state with capture rules
                    val = 1 if self.trial_color == "B" else 2
                    self.board_state[r, c] = val
                    self._check_captures(r, c, val)
                    self.trial_color = "W" if self.trial_color == "B" else "B"
                    self.move_played_in_trial.emit(gtp)
                    self.update()

    def _check_captures(self, r: int, c: int, val: int):
        opp = 2 if val == 1 else 1
        for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
            nr, nc = r + dr, c + dc
            if 0 <= nr < 19 and 0 <= nc < 19 and self.board_state[nr, nc] == opp:
                if self._count_libs(nr, nc, opp) == 0:
                    self._remove_group(nr, nc, opp)

    def _count_libs(self, r: int, c: int, col: int) -> int:
        visited = set()
        queue = [(r, c)]
        visited.add((r, c))
        libs = set()
        while queue:
            cr, cc = queue.pop(0)
            for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                nr, nc = cr + dr, cc + dc
                if 0 <= nr < 19 and 0 <= nc < 19:
                    if self.board_state[nr, nc] == 0:
                        libs.add((nr, nc))
                    elif self.board_state[nr, nc] == col and (nr, nc) not in visited:
                        visited.add((nr, nc))
                        queue.append((nr, nc))
        return len(libs)

    def _remove_group(self, r: int, c: int, col: int):
        queue = [(r, c)]
        self.board_state[r, c] = 0
        while queue:
            cr, cc = queue.pop(0)
            for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                nr, nc = cr + dr, cc + dc
                if 0 <= nr < 19 and 0 <= nc < 19 and self.board_state[nr, nc] == col:
                    self.board_state[nr, nc] = 0
                    queue.append((nr, nc))

    def paintEvent(self, event: QtGui.QPaintEvent):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        start_x, start_y, cell_size, board_size, offset_x, offset_y = self.get_geometry_info()

        # 1. Warm Wooden Board Background with subtle gradient
        board_rect = QRectF(offset_x, offset_y, board_size, board_size)
        grad = QLinearGradient(offset_x, offset_y, offset_x + board_size, offset_y + board_size)
        grad.setColorAt(0.0, QColor("#e8b87d"))
        grad.setColorAt(0.5, QColor("#dfa96a"))
        grad.setColorAt(1.0, QColor("#cf9653"))
        painter.fillRect(board_rect, grad)

        # Wooden Board Outer Border
        painter.setPen(QPen(QColor("#7d5526"), 2.0))
        painter.drawRect(board_rect)

        # 2. Coordinates
        letters = "ABCDEFGHJKLMNOPQRST"
        font_coord = QFont("Segoe UI", max(8, int(cell_size * 0.32)), QFont.Weight.Bold)
        painter.setFont(font_coord)
        painter.setPen(QColor("#5c3e1b"))

        for i in range(19):
            px, py = self.coord_to_pixel(0, i)
            # Top letters
            painter.drawText(QRectF(px - cell_size/2, offset_y + 2, cell_size, cell_size * 0.7),
                             Qt.AlignmentFlag.AlignCenter, letters[i])
            # Bottom letters
            painter.drawText(QRectF(px - cell_size/2, offset_y + board_size - cell_size * 0.7 - 2, cell_size, cell_size * 0.7),
                             Qt.AlignmentFlag.AlignCenter, letters[i])

            _, py_row = self.coord_to_pixel(i, 0)
            # Left numbers
            painter.drawText(QRectF(offset_x + 2, py_row - cell_size/2, cell_size * 0.7, cell_size),
                             Qt.AlignmentFlag.AlignCenter, str(19 - i))
            # Right numbers
            painter.drawText(QRectF(offset_x + board_size - cell_size * 0.7 - 2, py_row - cell_size/2, cell_size * 0.7, cell_size),
                             Qt.AlignmentFlag.AlignCenter, str(19 - i))

        # 3. Grid Lines
        line_pen = QPen(QColor("#4a3216"), 1.0)
        painter.setPen(line_pen)
        for i in range(19):
            x1, y1 = self.coord_to_pixel(i, 0)
            x2, y2 = self.coord_to_pixel(i, 18)
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

            x3, y3 = self.coord_to_pixel(0, i)
            x4, y4 = self.coord_to_pixel(18, i)
            painter.drawLine(QPointF(x3, y3), QPointF(x4, y4))

        # 4. Star Points (Hoshi)
        star_points = [
            (3, 3), (3, 9), (3, 15),
            (9, 3), (9, 9), (9, 15),
            (15, 3), (15, 9), (15, 15)
        ]
        painter.setBrush(QBrush(QColor("#4a3216")))
        painter.setPen(Qt.PenStyle.NoPen)
        star_radius = max(2.5, cell_size * 0.08)
        for r, c in star_points:
            px, py = self.coord_to_pixel(r, c)
            painter.drawEllipse(QPointF(px, py), star_radius, star_radius)

        # 5. Build Move Number Lookup for Played Stones
        move_num_map = {}
        for idx in range(min(self.current_turn, len(self.all_moves))):
            _, mv = self.all_moves[idx]
            if mv.lower() != "pass":
                rc = gtp_to_coord(mv)
                if rc:
                    move_num_map[rc] = idx + 1

        stone_radius = cell_size * 0.46

        # 6. Draw Stones
        for r in range(19):
            for c in range(19):
                val = self.board_state[r, c]
                if val == 0:
                    continue

                px, py = self.coord_to_pixel(r, c)
                center = QPointF(px, py)

                if val == 1:  # Black Stone
                    b_grad = QRadialGradient(px - stone_radius * 0.35, py - stone_radius * 0.35, stone_radius * 1.3)
                    b_grad.setColorAt(0.0, QColor("#434343"))
                    b_grad.setColorAt(0.7, QColor("#181818"))
                    b_grad.setColorAt(1.0, QColor("#080808"))
                    painter.setBrush(QBrush(b_grad))
                    painter.setPen(QPen(QColor("#000000"), 0.8))
                    painter.drawEllipse(center, stone_radius, stone_radius)
                elif val == 2:  # White Stone
                    w_grad = QRadialGradient(px - stone_radius * 0.35, py - stone_radius * 0.35, stone_radius * 1.3)
                    w_grad.setColorAt(0.0, QColor("#ffffff"))
                    w_grad.setColorAt(0.85, QColor("#e2e2e2"))
                    w_grad.setColorAt(1.0, QColor("#c0c0c0"))
                    painter.setBrush(QBrush(w_grad))
                    painter.setPen(QPen(QColor("#8c8c8c"), 0.8))
                    painter.drawEllipse(center, stone_radius, stone_radius)

                # Show move numbers if enabled
                if self.show_numbers and (r, c) in move_num_map:
                    mn = move_num_map[(r, c)]
                    # Don't draw regular number if it's the last move (last move gets prominent badge)
                    if (r, c) != self.last_move:
                        painter.setFont(QFont("Segoe UI", max(7, int(cell_size * 0.36)), QFont.Weight.Bold))
                        txt_color = QColor("#ffffff") if val == 1 else QColor("#111111")
                        painter.setPen(txt_color)
                        painter.drawText(QRectF(px - stone_radius, py - stone_radius, stone_radius * 2, stone_radius * 2),
                                         Qt.AlignmentFlag.AlignCenter, str(mn))

        # 7. Last Move Red Halo / Circular Badge matching Zhangqi (e.g. 196)
        if self.last_move and self.current_turn > 0:
            lr, lc = self.last_move
            if self.board_state[lr, lc] != 0:
                lpx, lpy = self.coord_to_pixel(lr, lc)
                l_center = QPointF(lpx, lpy)

                badge_radius = stone_radius * 0.72
                painter.setBrush(QBrush(QColor("#ff4d4f")))
                painter.setPen(QPen(QColor("#ffffff"), 1.8))
                painter.drawEllipse(l_center, badge_radius, badge_radius)

                painter.setFont(QFont("Segoe UI", max(8, int(cell_size * 0.36)), QFont.Weight.Bold))
                painter.setPen(QColor("#ffffff"))
                painter.drawText(QRectF(lpx - badge_radius, lpy - badge_radius, badge_radius * 2, badge_radius * 2),
                                 Qt.AlignmentFlag.AlignCenter, str(self.current_turn))

        # 8. Draw Trial Moves (in Trial mode)
        if self.trial_moves:
            for idx, (tc, tmv) in enumerate(self.trial_moves):
                trc = gtp_to_coord(tmv)
                if trc:
                    r, c = trc
                    px, py = self.coord_to_pixel(r, c)
                    painter.setFont(QFont("Segoe UI", max(8, int(cell_size * 0.40)), QFont.Weight.Bold))
                    painter.setPen(QColor("#00e5ff"))
                    label = chr(ord('A') + idx) if idx < 26 else str(idx + 1)
                    painter.drawText(QRectF(px - stone_radius, py - stone_radius, stone_radius * 2, stone_radius * 2),
                                     Qt.AlignmentFlag.AlignCenter, label)

        # 9. Draw AI Candidate Markers (👑 for #1, Yellow circles for others)
        if self.show_candidates and self.candidates and not self.trial_moves:
            for rank_idx, cand in enumerate(self.candidates[:5]):
                c_mv = cand.get("move", "")
                if not c_mv or c_mv.lower() == "pass":
                    continue
                c_rc = gtp_to_coord(c_mv)
                if not c_rc:
                    continue
                cr, cc = c_rc
                # Don't draw candidate on occupied intersection unless captured
                if self.board_state[cr, cc] != 0:
                    continue

                cpx, cpy = self.coord_to_pixel(cr, cc)
                c_center = QPointF(cpx, cpy)
                c_radius = stone_radius * 0.85

                if rank_idx == 0:
                    # Rank 1: Distinct Green circle with Crown 👑
                    painter.setBrush(QBrush(QColor(82, 196, 26, 230)))
                    painter.setPen(QPen(QColor("#237804"), 1.5))
                    painter.drawEllipse(c_center, c_radius, c_radius)

                    # Draw Crown 👑
                    painter.setFont(QFont("Segoe UI Emoji", max(9, int(cell_size * 0.48)), QFont.Weight.Bold))
                    painter.setPen(QColor("#ffffff"))
                    painter.drawText(QRectF(cpx - c_radius, cpy - c_radius, c_radius * 2, c_radius * 2),
                                     Qt.AlignmentFlag.AlignCenter, "👑")
                else:
                    # Rank 2~5: Warm Yellow/Orange circles matching Zhangqi
                    c_color = QColor(250, 173, 20, 220) if rank_idx == 1 else QColor(245, 140, 30, 220)
                    painter.setBrush(QBrush(c_color))
                    painter.setPen(QPen(QColor("#ad6800"), 1.2))
                    painter.drawEllipse(c_center, c_radius * 0.9, c_radius * 0.9)

                    # Show Candidate Order
                    painter.setFont(QFont("Segoe UI", max(8, int(cell_size * 0.38)), QFont.Weight.Bold))
                    painter.setPen(QColor("#ffffff"))
                    painter.drawText(QRectF(cpx - c_radius, cpy - c_radius, c_radius * 2, c_radius * 2),
                                     Qt.AlignmentFlag.AlignCenter, str(rank_idx + 1))

        # 10. PV Variation Ghost Stones Preview
        if self.preview_pv:
            cur_p = self.trial_color
            for pv_idx, pv_mv in enumerate(self.preview_pv[:8]):
                if pv_mv.lower() == "pass":
                    continue
                pv_rc = gtp_to_coord(pv_mv)
                if not pv_rc:
                    continue
                pr, pc = pv_rc
                ppx, ppy = self.coord_to_pixel(pr, pc)
                p_center = QPointF(ppx, ppy)

                pv_color = QColor(0, 0, 0, 180) if cur_p == "B" else QColor(255, 255, 255, 210)
                pv_pen = QColor("#00e5ff")
                painter.setBrush(QBrush(pv_color))
                painter.setPen(QPen(pv_pen, 1.5, Qt.PenStyle.DashLine))
                painter.drawEllipse(p_center, stone_radius * 0.88, stone_radius * 0.88)

                painter.setFont(QFont("Segoe UI", max(8, int(cell_size * 0.38)), QFont.Weight.Bold))
                painter.setPen(QColor("#00e5ff"))
                painter.drawText(QRectF(ppx - stone_radius, ppy - stone_radius, stone_radius * 2, stone_radius * 2),
                                 Qt.AlignmentFlag.AlignCenter, str(pv_idx + 1))
                cur_p = "W" if cur_p == "B" else "B"


# ==============================================================================
# 2. Interactive Charts & Custom Visualizers Matching Zhangqi.com 5 Tabs
# ==============================================================================

class WinrateScoreGraphWidget(QWidget):
    """
    Tab 3: Dual Curve Winrate & Score Lead Graph matching Zhangqi Image 3:
    - Red line: Black Winrate (0% ~ 100%)
    - Green line: Black Score Lead (目数)
    - Interactive hover & click cursor to jump directly to any turn
    """
    turn_selected = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(170)
        self.winrates: List[float] = []
        self.scores: List[float] = []
        self.current_turn = 0
        self.hover_turn = -1
        self.setMouseTracking(True)

    def set_data(self, winrates: List[float], scores: List[float], current_turn: int = 0):
        self.winrates = winrates or []
        self.scores = scores or []
        self.current_turn = current_turn
        self.update()

    def set_current_turn(self, turn: int):
        self.current_turn = turn
        self.update()

    def mousePressEvent(self, event: QtGui.QMouseEvent):
        if not self.winrates:
            return
        t = self._pixel_to_turn(event.position().x())
        if t is not None:
            self.turn_selected.emit(t)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent):
        if not self.winrates:
            return
        t = self._pixel_to_turn(event.position().x())
        if t != self.hover_turn:
            self.hover_turn = t
            self.update()

    def leaveEvent(self, event):
        self.hover_turn = -1
        self.update()

    def _pixel_to_turn(self, px: float) -> Optional[int]:
        total = len(self.winrates)
        if total <= 1:
            return None
        margin_l, margin_r = 38.0, 38.0
        w = self.width() - margin_l - margin_r
        if w <= 0:
            return None
        ratio = max(0.0, min(1.0, (px - margin_l) / w))
        t = int(round(ratio * (total - 1))) + 1
        return max(1, min(total, t))

    def paintEvent(self, event: QtGui.QPaintEvent):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()

        # Dark Background
        painter.fillRect(0, 0, w, h, QColor("#181a1f"))

        if not self.winrates or len(self.winrates) < 2:
            painter.setPen(QColor("#718096"))
            painter.setFont(QFont("Segoe UI", 11))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "暂无对局胜率走势数据 (请点击右上角「开始分析」)")
            return

        margin_l, margin_r = 38.0, 38.0
        margin_t, margin_b = 26.0, 24.0
        plot_w = w - margin_l - margin_r
        plot_h = h - margin_t - margin_b
        total = len(self.winrates)

        # 1. Legend Row
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        painter.setPen(QColor("#ff4d4f"))
        painter.drawText(int(margin_l), 16, "黑胜率 ──")
        painter.setPen(QColor("#52c41a"))
        painter.drawText(int(margin_l + 70), 16, "黑领先目 ──")

        # 2. Grid & Axis Labels
        painter.setPen(QPen(QColor("#262a36"), 1.0, Qt.PenStyle.DashLine))
        # 50% Winrate / 0 Score lead center line
        mid_y = margin_t + plot_h / 2.0
        painter.drawLine(QPointF(margin_l, mid_y), QPointF(w - margin_r, mid_y))
        # Top 100% / Bottom 0% lines
        painter.drawLine(QPointF(margin_l, margin_t), QPointF(w - margin_r, margin_t))
        painter.drawLine(QPointF(margin_l, margin_t + plot_h), QPointF(w - margin_r, margin_t + plot_h))

        painter.setFont(QFont("Segoe UI", 8))
        painter.setPen(QColor("#ff4d4f"))
        painter.drawText(QRectF(2, margin_t - 6, margin_l - 4, 14), Qt.AlignmentFlag.AlignRight, "100")
        painter.drawText(QRectF(2, mid_y - 7, margin_l - 4, 14), Qt.AlignmentFlag.AlignRight, "50")
        painter.drawText(QRectF(2, margin_t + plot_h - 8, margin_l - 4, 14), Qt.AlignmentFlag.AlignRight, "0")

        painter.setPen(QColor("#52c41a"))
        painter.drawText(QRectF(w - margin_r + 4, margin_t - 6, margin_r - 4, 14), Qt.AlignmentFlag.AlignLeft, "+100")
        painter.drawText(QRectF(w - margin_r + 4, mid_y - 7, margin_r - 4, 14), Qt.AlignmentFlag.AlignLeft, "0")
        painter.drawText(QRectF(w - margin_r + 4, margin_t + plot_h - 8, margin_r - 4, 14), Qt.AlignmentFlag.AlignLeft, "-100")

        # X-Axis Turn ticks
        painter.setPen(QColor("#718096"))
        step = max(30, (total // 6 // 10) * 10) if total > 60 else 30
        for t in range(0, total, step):
            rx = margin_l + (t / (total - 1)) * plot_w
            painter.drawText(QRectF(rx - 15, h - 18, 30, 14), Qt.AlignmentFlag.AlignCenter, str(t))
        # Last turn tick
        painter.drawText(QRectF(w - margin_r - 18, h - 18, 36, 14), Qt.AlignmentFlag.AlignCenter, str(total))

        # 3. Draw Curves (clean continuous lines without brush fills)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        # Red Winrate Curve (0.0 to 1.0, strictly Black's winrate)
        wr_points = []
        for i, wr in enumerate(self.winrates):
            x = margin_l + (i / (total - 1)) * plot_w
            y = margin_t + (1.0 - max(0.0, min(1.0, wr))) * plot_h
            wr_points.append(QPointF(x, y))

        painter.setPen(QPen(QColor("#ff4d4f"), 1.8))
        painter.drawPolyline(QPolygonF(wr_points))

        # Green Score Lead Curve (Scale: -50 to +50目 mapped to plot_h)
        sc_points = []
        for i, sc in enumerate(self.scores):
            x = margin_l + (i / (total - 1)) * plot_w
            norm_sc = max(-50.0, min(50.0, sc)) / 100.0  # -0.5 to +0.5
            y = mid_y - norm_sc * plot_h
            sc_points.append(QPointF(x, y))

        painter.setPen(QPen(QColor("#52c41a"), 1.5))
        painter.drawPolyline(QPolygonF(sc_points))

        # 4. Current Turn Marker
        if 1 <= self.current_turn <= total:
            cur_idx = self.current_turn - 1
            cx = margin_l + (cur_idx / (total - 1)) * plot_w
            painter.setPen(QPen(QColor("#00e5ff"), 1.5, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(cx, margin_t), QPointF(cx, margin_t + plot_h))

            # Dot on curve
            cy_wr = wr_points[cur_idx].y()
            painter.setBrush(QBrush(QColor("#ff4d4f")))
            painter.setPen(QPen(QColor("#ffffff"), 1.2))
            painter.drawEllipse(QPointF(cx, cy_wr), 3.5, 3.5)

        # 5. Hover Tooltip
        if 1 <= self.hover_turn <= total:
            h_idx = self.hover_turn - 1
            hx = margin_l + (h_idx / (total - 1)) * plot_w
            painter.setPen(QPen(QColor("#ffffff"), 0.8, Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(hx, margin_t), QPointF(hx, margin_t + plot_h))

            wr_val = self.winrates[h_idx] * 100.0
            sc_val = self.scores[h_idx]
            tip = f"第{self.hover_turn}手: 黑胜率 {wr_val:.1f}% | 领先 {sc_val:+.1f}目"
            painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            tw = painter.fontMetrics().horizontalAdvance(tip) + 12
            tip_x = max(margin_l, min(w - margin_r - tw, hx - tw / 2))
            painter.fillRect(QRectF(tip_x, margin_t + 2, tw, 20), QColor("#1e222d"))
            painter.setPen(QColor("#00e5ff"))
            painter.drawRect(QRectF(tip_x, margin_t + 2, tw, 20))
            painter.setPen(QColor("#ffffff"))
            painter.drawText(QRectF(tip_x, margin_t + 2, tw, 20), Qt.AlignmentFlag.AlignCenter, tip)


class MatchRateTimelineWidget(QWidget):
    """
    Tab 2: Match Rate Timeline & Anti-Detection Indicator:
    - Left side: Explicit player names and colors (● 黑方: name, ○ 白方: name)
    - Upper Lane: Black matches (Red blocks for Top1/Good moves)
    - Middle Banner: Conspicuous AI interval alert naming the exact player & turns
    - Lower Lane: White matches (Cyan/Blue blocks)
    - Right Stats: Explicit AI suspicion status badges (✓ 人类正常 vs ⚠️ 疑似AI)
    - Bottom strip: Clear diagnostic conclusion summary
    """
    turn_selected = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(185)
        self.turns: List[dict] = []
        self.ai_interval: dict = {}
        self.meta: dict = {}
        self.current_turn = 0
        self.setMouseTracking(True)

    def set_data(self, turns: List[dict], ai_interval: dict, current_turn: int = 0, meta: Optional[dict] = None):
        self.turns = turns or []
        self.ai_interval = ai_interval or {}
        self.meta = meta or {}
        self.current_turn = current_turn
        self.update()

    def set_current_turn(self, turn: int):
        self.current_turn = turn
        self.update()

    def mousePressEvent(self, event: QtGui.QMouseEvent):
        if not self.turns:
            return
        px = event.position().x()
        margin_l = 105.0
        margin_r = 135.0
        w = self.width() - margin_l - margin_r
        if w > 0:
            ratio = max(0.0, min(1.0, (px - margin_l) / w))
            t = int(round(ratio * (len(self.turns) - 1))) + 1
            self.turn_selected.emit(t)

    def paintEvent(self, event: QtGui.QPaintEvent):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()

        painter.fillRect(0, 0, w, h, QColor("#181a1f"))

        if not self.turns:
            painter.setPen(QColor("#718096"))
            painter.setFont(QFont("Segoe UI", 11))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "暂无吻合度数据")
            return

        margin_l = 100.0  # Room for left player labels
        margin_r = 145.0  # Room for right statistics & badges
        plot_w = w - margin_l - margin_r
        total = len(self.turns)

        pb = self.meta.get("black_player", "黑方")
        pw = self.meta.get("white_player", "白方")

        b_is_ai = self.ai_interval.get("black_is_ai", False)
        w_is_ai = self.ai_interval.get("white_is_ai", False)

        # Lanes Layout:
        b_lane_y = 18.0
        b_lane_h = 28.0
        mid_y = 54.0
        mid_h = 26.0
        w_lane_y = 88.0
        w_lane_h = 28.0

        # 1. Left Labels: Clearly identifies who is Black and who is White
        painter.setFont(QFont("Microsoft YaHei", 9, QFont.Weight.Bold))
        painter.setPen(QColor("#ff7875"))
        painter.drawText(QRectF(8, b_lane_y - 2, 90, 16), Qt.AlignmentFlag.AlignLeft, "● 黑方")
        painter.setFont(QFont("Microsoft YaHei", 8))
        painter.setPen(QColor("#80d4ff"))
        pb_display = painter.fontMetrics().elidedText(pb, Qt.TextElideMode.ElideRight, 90)
        painter.drawText(QRectF(8, b_lane_y + 14, 90, 14), Qt.AlignmentFlag.AlignLeft, pb_display)

        painter.setFont(QFont("Microsoft YaHei", 9, QFont.Weight.Bold))
        painter.setPen(QColor("#40a9ff"))
        painter.drawText(QRectF(8, w_lane_y - 2, 90, 16), Qt.AlignmentFlag.AlignLeft, "○ 白方")
        painter.setFont(QFont("Microsoft YaHei", 8))
        painter.setPen(QColor("#ffd666"))
        pw_display = painter.fontMetrics().elidedText(pw, Qt.TextElideMode.ElideRight, 90)
        painter.drawText(QRectF(8, w_lane_y + 14, 90, 14), Qt.AlignmentFlag.AlignLeft, pw_display)

        # 2. Draw Lane Backgrounds
        painter.fillRect(QRectF(margin_l, b_lane_y, plot_w, b_lane_h), QColor("#22252e"))
        painter.fillRect(QRectF(margin_l, w_lane_y, plot_w, w_lane_h), QColor("#22252e"))

        # Highlight suspected player's lane with subtle border
        if b_is_ai:
            painter.setPen(QPen(QColor("#ff4d4f"), 1.2))
            painter.drawRect(QRectF(margin_l, b_lane_y, plot_w, b_lane_h))
        if w_is_ai:
            painter.setPen(QPen(QColor("#faad14"), 1.2))
            painter.drawRect(QRectF(margin_l, w_lane_y, plot_w, w_lane_h))

        # 3. Draw Match Blocks
        block_w = max(2.5, plot_w / total)
        for i, t in enumerate(self.turns):
            bx = margin_l + (i / total) * plot_w
            is_match = t.get("is_top1", False) or t.get("score_loss", 9.9) <= 0.8
            p = t.get("player", "B")

            if p == "B":
                if is_match:
                    painter.fillRect(QRectF(bx, b_lane_y + 4, block_w - 0.5, b_lane_h - 8), QColor("#ff4d4f"))
            else:
                if is_match:
                    painter.fillRect(QRectF(bx, w_lane_y + 4, block_w - 0.5, w_lane_h - 8), QColor("#1890ff"))

        # 4. Middle AI Interval Status Banner (Unambiguously names suspected player)
        banner_rect = QRectF(margin_l, mid_y, w - margin_l - 10, mid_h)
        is_ai_detected = self.ai_interval.get("detected", False)

        if not is_ai_detected:
            # Clean dark green banner: "全盘未检测到疑似AI区间"
            painter.fillRect(banner_rect, QColor("#16231c"))
            painter.setPen(QPen(QColor("#274935"), 1.2))
            painter.drawRect(banner_rect)
            painter.setFont(QFont("Microsoft YaHei", 8, QFont.Weight.Bold))
            painter.setPen(QColor("#52c41a"))
            painter.drawText(banner_rect, Qt.AlignmentFlag.AlignCenter, "✓ 没有检测到疑似AI的区间 (双方表现自然)")
        else:
            # Highlighted amber alert banner explicitly naming who is suspected
            painter.fillRect(banner_rect, QColor("#382811"))
            painter.setPen(QPen(QColor("#d48806"), 1.5))
            painter.drawRect(banner_rect)
            painter.setFont(QFont("Microsoft YaHei", 8, QFont.Weight.Bold))
            painter.setPen(QColor("#faad14"))
            msg = self.ai_interval.get("msg", "⚠️ 检测到疑似AI区间")
            painter.drawText(banner_rect, Qt.AlignmentFlag.AlignCenter, msg)

            # Draw highlight strip under the suspected turns
            s_t = self.ai_interval.get("start", 1) - 1
            e_t = self.ai_interval.get("end", total) - 1
            hx1 = margin_l + (s_t / total) * plot_w
            hx2 = margin_l + (e_t / total) * plot_w
            susp_p = self.ai_interval.get("player", "W")
            target_lane_y = b_lane_y if susp_p == "B" else w_lane_y
            painter.fillRect(QRectF(hx1, target_lane_y + w_lane_h - 4, max(12.0, hx2 - hx1), 4), QColor("#faad14"))

        # 5. Right Statistics & Distinct Suspicion Badges
        stat_x = w - margin_r + 6.0

        b_top1 = sum(1 for t in self.turns if t["player"] == "B" and t.get("is_top1"))
        b_good = sum(1 for t in self.turns if t["player"] == "B" and t.get("score_loss", 9.9) <= 1.0)
        b_cnt = max(1, sum(1 for t in self.turns if t["player"] == "B"))
        b_top1_pct = b_top1 / b_cnt * 100
        b_good_pct = b_good / b_cnt * 100

        w_top1 = sum(1 for t in self.turns if t["player"] == "W" and t.get("is_top1"))
        w_good = sum(1 for t in self.turns if t["player"] == "W" and t.get("score_loss", 9.9) <= 1.0)
        w_cnt = max(1, sum(1 for t in self.turns if t["player"] == "W"))
        w_top1_pct = w_top1 / w_cnt * 100
        w_good_pct = w_good / w_cnt * 100

        painter.setFont(QFont("Microsoft YaHei", 8))
        painter.setPen(QColor("#cbd5e0"))
        painter.drawText(int(stat_x), int(b_lane_y + 11), f"一选 {b_top1_pct:.1f}%")
        painter.drawText(int(stat_x), int(b_lane_y + 24), f"好手 {b_good_pct:.1f}%")

        # Black Badge
        b_badge_rect = QRectF(stat_x + 68, b_lane_y + 4, 64, 20)
        if b_is_ai:
            painter.fillRect(b_badge_rect, QColor("#491b1f"))
            painter.setPen(QPen(QColor("#ff4d4f"), 1.0))
            painter.drawRect(b_badge_rect)
            painter.setFont(QFont("Microsoft YaHei", 8, QFont.Weight.Bold))
            painter.setPen(QColor("#ff4d4f"))
            painter.drawText(b_badge_rect, Qt.AlignmentFlag.AlignCenter, "⚠️ 疑似AI")
        else:
            painter.fillRect(b_badge_rect, QColor("#16231c"))
            painter.setPen(QPen(QColor("#274935"), 1.0))
            painter.drawRect(b_badge_rect)
            painter.setFont(QFont("Microsoft YaHei", 8))
            painter.setPen(QColor("#52c41a"))
            painter.drawText(b_badge_rect, Qt.AlignmentFlag.AlignCenter, "✓ 正常")

        # White Stats & Badge
        painter.setFont(QFont("Microsoft YaHei", 8))
        painter.setPen(QColor("#cbd5e0"))
        painter.drawText(int(stat_x), int(w_lane_y + 11), f"一选 {w_top1_pct:.1f}%")
        painter.drawText(int(stat_x), int(w_lane_y + 24), f"好手 {w_good_pct:.1f}%")

        w_badge_rect = QRectF(stat_x + 68, w_lane_y + 4, 64, 20)
        if w_is_ai:
            painter.fillRect(w_badge_rect, QColor("#432b0d"))
            painter.setPen(QPen(QColor("#faad14"), 1.2))
            painter.drawRect(w_badge_rect)
            painter.setFont(QFont("Microsoft YaHei", 8, QFont.Weight.Bold))
            painter.setPen(QColor("#faad14"))
            painter.drawText(w_badge_rect, Qt.AlignmentFlag.AlignCenter, "⚠️ 疑似AI")
        else:
            painter.fillRect(w_badge_rect, QColor("#16231c"))
            painter.setPen(QPen(QColor("#274935"), 1.0))
            painter.drawRect(w_badge_rect)
            painter.setFont(QFont("Microsoft YaHei", 8))
            painter.setPen(QColor("#52c41a"))
            painter.drawText(w_badge_rect, Qt.AlignmentFlag.AlignCenter, "✓ 正常")

        # 6. X Axis Ticks (1, 31, 61, 91, 121, 151, 181, ...)
        painter.setFont(QFont("Microsoft YaHei", 8))
        painter.setPen(QColor("#718096"))
        step = 30
        for t in range(0, total, step):
            tx = margin_l + (t / total) * plot_w
            lbl = "1" if t == 0 else str(t + 1)
            painter.drawText(QRectF(tx - 15, 122, 30, 14), Qt.AlignmentFlag.AlignCenter, lbl)
        painter.drawText(QRectF(margin_l + plot_w - 20, 122, 30, 14), Qt.AlignmentFlag.AlignCenter, str(total))

        # 7. Bottom Diagnostic Verdict Summary (Crystal clear distinction)
        verdict = self.ai_interval.get("verdict", "")
        if verdict:
            verdict_color = QColor("#faad14") if is_ai_detected else QColor("#52c41a")
            painter.setFont(QFont("Microsoft YaHei", 8, QFont.Weight.Bold))
            painter.setPen(verdict_color)
            painter.drawText(QRectF(10, 138, w - 20, 42), Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft, verdict)

        # 8. Current Turn Tracking Line
        if 1 <= self.current_turn <= total:
            cx = margin_l + ((self.current_turn - 1) / total) * plot_w
            painter.setPen(QPen(QColor("#00e5ff"), 1.8))
            painter.drawLine(QPointF(cx, 16), QPointF(cx, 120))


class BlunderTimelineWidget(QWidget):
    """
    Tab 4: Blunder & Mistake Timeline:
    - Stage filters: 全盘 / 布局 / 中盘 / 官子
    - Player filters: 双方 / 黑方 / 白方
    - Drop-Pin markers at mistake turns (Orange for 欠佳/不好, Red for 恶手)
    - White pointer arrow to current selected blunder
    """
    turn_selected = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(150)
        self.turns: List[dict] = []
        self.stage_filter = "全盘"
        self.player_filter = "双方"
        self.exclude_severe = False
        self.current_turn = 0
        self.blunder_turns: List[dict] = []

    def set_data(self, turns: List[dict], current_turn: int = 0):
        self.turns = turns or []
        self.current_turn = current_turn
        self._recompute_blunders()
        self.update()

    def set_filters(self, stage: str, player: str, exclude_severe: bool = False):
        self.stage_filter = stage
        self.player_filter = player
        self.exclude_severe = exclude_severe
        self._recompute_blunders()
        self.update()

    def set_current_turn(self, turn: int):
        self.current_turn = turn
        self.update()

    def _recompute_blunders(self):
        filtered = []
        for t in self.turns:
            turn_num = t["turn"]
            p = t["player"]
            loss = t.get("score_loss", 0.0)

            # Stage filter
            if self.stage_filter == "布局" and turn_num > 50:
                continue
            elif self.stage_filter == "中盘" and not (50 < turn_num <= 150):
                continue
            elif self.stage_filter == "官子" and turn_num <= 150:
                continue

            # Player filter
            if self.player_filter == "黑方" and p != "B":
                continue
            elif self.player_filter == "白方" and p != "W":
                continue

            # Blunder threshold
            if loss >= 1.5:
                if self.exclude_severe and loss >= 6.0:
                    continue
                filtered.append(t)

        self.blunder_turns = filtered

    def mousePressEvent(self, event: QtGui.QMouseEvent):
        if not self.blunder_turns:
            return
        px = event.position().x()
        # Find closest blunder pin
        closest = None
        min_dist = 9999.0
        for b in self.blunder_turns:
            bx = self._turn_to_x(b["turn"])
            dist = abs(px - bx)
            if dist < min_dist:
                min_dist = dist
                closest = b
        if closest and min_dist <= 22.0:
            self.turn_selected.emit(closest["turn"])

    def _turn_to_x(self, turn: int) -> float:
        margin_l, margin_r = 30.0, 30.0
        plot_w = self.width() - margin_l - margin_r
        total = max(1, len(self.turns))
        return margin_l + ((turn - 1) / (total - 1)) * plot_w if total > 1 else margin_l

    def paintEvent(self, event: QtGui.QPaintEvent):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()

        painter.fillRect(0, 0, w, h, QColor("#181a1f"))

        if not self.turns:
            painter.setPen(QColor("#718096"))
            painter.setFont(QFont("Segoe UI", 11))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "暂无问题手记录")
            return

        margin_l, margin_r = 30.0, 30.0
        plot_w = w - margin_l - margin_r
        axis_y = h - 34.0

        # Timeline horizontal axis line
        painter.setPen(QPen(QColor("#363b47"), 2.0))
        painter.drawLine(QPointF(margin_l, axis_y), QPointF(w - margin_r, axis_y))

        # Draw Blunder Pins
        for b in self.blunder_turns:
            bx = self._turn_to_x(b["turn"])
            loss = b.get("score_loss", 0.0)

            # Pin Color: Red for 恶手 (>= 3.5), Orange for 欠佳/不好
            pin_color = QColor("#ff4d4f") if loss >= 3.5 else QColor("#fa8c16")

            # Pin stem
            painter.setPen(QPen(pin_color, 1.5))
            painter.drawLine(QPointF(bx, axis_y), QPointF(bx, axis_y - 20))

            # Pin head (circle)
            painter.setBrush(QBrush(pin_color))
            painter.drawEllipse(QPointF(bx, axis_y - 24), 5.5, 5.5)

            # Turn label below axis
            painter.setFont(QFont("Segoe UI", 8))
            painter.setPen(QColor("#a0aec0"))
            painter.drawText(QRectF(bx - 14, axis_y + 4, 28, 14), Qt.AlignmentFlag.AlignCenter, str(b["turn"]))

            # If current turn matches this blunder, draw white arrow indicator
            if b["turn"] == self.current_turn:
                painter.setPen(QPen(QColor("#ffffff"), 2.0))
                painter.drawLine(QPointF(bx, axis_y - 48), QPointF(bx, axis_y - 32))
                # Arrow head
                arrow = QPolygonF([QPointF(bx - 4, axis_y - 36), QPointF(bx + 4, axis_y - 36), QPointF(bx, axis_y - 30)])
                painter.setBrush(QBrush(QColor("#ffffff")))
                painter.drawPolygon(arrow)


class PerformanceDistributionWidget(QWidget):
    """
    Tab 5: Performance Distribution Histogram matching Zhangqi Image 5:
    - 6 columns: 最佳, 好手, 一般, 欠佳, 不好, 恶手
    - Dual vertical bars comparing Black vs White
    - Count and percentage displayed below each column
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(160)
        self.stage_stats: dict = {}
        self.active_stage = "全盘"

    def set_data(self, stage_stats: dict, active_stage: str = "全盘"):
        self.stage_stats = stage_stats or {}
        self.active_stage = active_stage
        self.update()

    def paintEvent(self, event: QtGui.QPaintEvent):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()

        painter.fillRect(0, 0, w, h, QColor("#181a1f"))

        stg_data = self.stage_stats.get(self.active_stage, {})
        b_dist = stg_data.get("black_dist", {})
        w_dist = stg_data.get("white_dist", {})

        grades = [
            ("最佳", QColor("#1b4d2e"), QColor("#52c41a")),
            ("好手", QColor("#2b643a"), QColor("#73d13d")),
            ("一般", QColor("#5b661d"), QColor("#bae637")),
            ("欠佳", QColor("#876800"), QColor("#faad14")),
            ("不好", QColor("#994200"), QColor("#fa8c16")),
            ("恶手", QColor("#821419"), QColor("#ff4d4f")),
        ]

        col_w = (w - 30.0) / 6.0
        bar_area_h = h - 68.0

        # Find max count for scaling
        max_c = 1
        for g, _, _ in grades:
            max_c = max(max_c, b_dist.get(g, {}).get("count", 0), w_dist.get(g, {}).get("count", 0))

        for idx, (g_name, badge_bg, bar_color) in enumerate(grades):
            cx = 15.0 + idx * col_w

            # 1. Grade Badge
            badge_rect = QRectF(cx + 4, 10, col_w - 8, 20)
            painter.fillRect(badge_rect, badge_bg)
            painter.setPen(QPen(bar_color, 1.0))
            painter.drawRect(badge_rect)
            painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            painter.setPen(QColor("#ffffff"))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, g_name)

            # 2. Histogram Bars (Black bar left, White bar right)
            b_cnt = b_dist.get(g_name, {}).get("count", 0)
            w_cnt = w_dist.get(g_name, {}).get("count", 0)
            b_pct = b_dist.get(g_name, {}).get("pct", 0.0)
            w_pct = w_dist.get(g_name, {}).get("pct", 0.0)

            sub_w = (col_w - 16.0) / 2.0
            b_h = (b_cnt / max_c) * bar_area_h if max_c > 0 else 0
            w_h = (w_cnt / max_c) * bar_area_h if max_c > 0 else 0

            # Black bar (Dark Charcoal)
            painter.fillRect(QRectF(cx + 6, 34 + (bar_area_h - b_h), sub_w, b_h), QColor("#383d47"))
            # White bar (Crisp Light Grey)
            painter.fillRect(QRectF(cx + 6 + sub_w + 2, 34 + (bar_area_h - w_h), sub_w, w_h), QColor("#e2e8f0"))

            # 3. Text Labels Below: Counts and Percentages
            painter.setFont(QFont("Segoe UI", 8))
            painter.setPen(QColor("#cbd5e0"))
            painter.drawText(QRectF(cx + 4, h - 30, col_w - 8, 14), Qt.AlignmentFlag.AlignCenter, f"{b_cnt}   {w_cnt}")
            painter.setPen(QColor("#8c9ba5"))
            painter.drawText(QRectF(cx + 4, h - 16, col_w - 8, 14), Qt.AlignmentFlag.AlignCenter, f"{int(b_pct)}%  {int(w_pct)}%")


# ==============================================================================
# 3. Main Review Workbench Window (Standalone Post-Game Analytical System)
# ==============================================================================

class ReviewWindow(QWidget):
    """
    Dedicated KataGo AI Review Workbench:
    - Completely decoupled from in-game tools (框选/局势/刷新)
    - Left side: 19x19 Go board with move numbering, current move halo, AI candidate markers, PV variations
    - Right Top: Match header info + 推荐选点 table (位置, 人类偏好, 计算量, 胜率, 领先目)
    - Right Bottom: 全局分析 container with 5 tabs:
        1. 【测评】: 棋力 (e.g. 1.6段 / 半神AI), 平均口差 APL, 吻合度 (一选/好手 %), 难度 %
        2. 【吻合度】: Move match bar chart, AI match blocks, 疑似AI区间 detection banner
        3. 【胜率走势】: Dual line graph for Black winrate (Red) and Black score lead (Green)
        4. 【问题手】: Mistake pins timeline with filters (全盘/布局/中盘/官子, 双方/黑方/白方)
        5. 【发挥水准】: 6-grade histogram (最佳/好手/一般/欠佳/不好/恶手)
    - Bottom Toolbar: 试下, 停手, 123手数, 清空棋盘, 收藏, 导出SGF, 下载PDF, Step navigation, Slider
    """
    def __init__(self, katago_config: Optional[dict] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("KataGo AI 对局复盘分析")
        self.resize(1180, 740)
        self.setMinimumSize(1020, 660)

        self.katago_config = katago_config or {
            "engine_path": "",
            "model_path": "",
            "config_path": "",
            "rules": "chinese",
            "komi": 7.5
        }

        self.game_moves: List[Tuple[str, str]] = []
        self.game_meta: Dict[str, str] = {}
        self.board_states: List[np.ndarray] = [np.zeros((19, 19), dtype=np.int32)]
        self.current_turn: int = 0
        self.review_report: Optional[dict] = None
        self.review_worker: Optional[GameReviewWorker] = None

        self._init_ui()
        self._apply_style()

    def set_katago_config(self, config: dict):
        self.katago_config.update(config)

    def load_live_game(self, moves: List[str]):
        """Load moves from live game (e.g. ['Q16', 'D4', ...])."""
        self.game_moves = []
        cur_p = "B"
        for mv in moves:
            self.game_moves.append((cur_p, mv))
            cur_p = "W" if cur_p == "B" else "B"

        self.game_meta = {
            "black_player": "实战对局 (黑方)",
            "white_player": "实战对局 (白方)",
            "result": "进行中",
            "date": ""
        }
        self.board_states = replay_board_states(self.game_moves)
        self.current_turn = len(self.game_moves)
        self._update_match_header()
        self._update_board_position()

    def _init_ui(self):
        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(10, 10, 10, 10)
        root_layout.setSpacing(10)

        # ----------------------------------------------------------------------
        # LEFT PANE: Board & Bottom Playback Controls
        # ----------------------------------------------------------------------
        v_left = QVBoxLayout()
        v_left.setSpacing(6)

        # 1. 19x19 Review Board
        self.board_widget = ReviewBoardWidget(self)
        v_left.addWidget(self.board_widget, stretch=1)

        # 2. Bottom Action Toolbar matching Zhangqi
        h_toolbar = QHBoxLayout()
        h_toolbar.setSpacing(4)

        self.btn_trial = QPushButton("试下")
        self.btn_trial.setCheckable(True)
        self.btn_trial.setFixedHeight(26)
        self.btn_trial.toggled.connect(self._on_trial_toggled)
        h_toolbar.addWidget(self.btn_trial)

        self.btn_pass = QPushButton("停手")
        self.btn_pass.setFixedHeight(26)
        self.btn_pass.clicked.connect(self._on_pass_clicked)
        h_toolbar.addWidget(self.btn_pass)

        self.btn_numbers = QPushButton("123 手数")
        self.btn_numbers.setCheckable(True)
        self.btn_numbers.setFixedHeight(26)
        self.btn_numbers.toggled.connect(self.board_widget.toggle_show_numbers)
        h_toolbar.addWidget(self.btn_numbers)

        self.btn_clear = QPushButton("清空棋盘")
        self.btn_clear.setFixedHeight(26)
        self.btn_clear.clicked.connect(self._on_clear_clicked)
        h_toolbar.addWidget(self.btn_clear)

        self.btn_fav = QPushButton("收藏")
        self.btn_fav.setFixedHeight(26)
        h_toolbar.addWidget(self.btn_fav)

        self.btn_export_sgf = QPushButton("导出sgf")
        self.btn_export_sgf.setFixedHeight(26)
        self.btn_export_sgf.clicked.connect(self._on_export_sgf_clicked)
        h_toolbar.addWidget(self.btn_export_sgf)

        self.btn_export_pdf = QPushButton("下载pdf")
        self.btn_export_pdf.setFixedHeight(26)
        self.btn_export_pdf.clicked.connect(self._on_download_report_clicked)
        h_toolbar.addWidget(self.btn_export_pdf)

        v_left.addLayout(h_toolbar)

        # 3. Navigation Controls & Move Slider
        h_nav = QHBoxLayout()
        h_nav.setSpacing(4)

        btn_first = QPushButton("|<<")
        btn_first.setFixedSize(32, 26)
        btn_first.clicked.connect(self._jump_first)
        h_nav.addWidget(btn_first)

        btn_prev10 = QPushButton("<<")
        btn_prev10.setFixedSize(32, 26)
        btn_prev10.clicked.connect(lambda: self._step_turn(-10))
        h_nav.addWidget(btn_prev10)

        btn_prev = QPushButton("<")
        btn_prev.setFixedSize(32, 26)
        btn_prev.clicked.connect(lambda: self._step_turn(-1))
        h_nav.addWidget(btn_prev)

        btn_next = QPushButton(">")
        btn_next.setFixedSize(32, 26)
        btn_next.clicked.connect(lambda: self._step_turn(1))
        h_nav.addWidget(btn_next)

        btn_next10 = QPushButton(">>")
        btn_next10.setFixedSize(32, 26)
        btn_next10.clicked.connect(lambda: self._step_turn(10))
        h_nav.addWidget(btn_next10)

        btn_last = QPushButton(">>|")
        btn_last.setFixedSize(32, 26)
        btn_last.clicked.connect(self._jump_last)
        h_nav.addWidget(btn_last)

        self.slider_turn = QSlider(Qt.Orientation.Horizontal)
        self.slider_turn.setRange(0, 0)
        self.slider_turn.setValue(0)
        self.slider_turn.valueChanged.connect(self._on_slider_changed)
        h_nav.addWidget(self.slider_turn, stretch=1)

        self.lbl_turn_counter = QLabel("第 0/0 手")
        self.lbl_turn_counter.setStyleSheet("font-weight: bold; color: #cbd5e0; font-size: 11px;")
        h_nav.addWidget(self.lbl_turn_counter)

        v_left.addLayout(h_nav)

        root_layout.addLayout(v_left, stretch=5)

        # ----------------------------------------------------------------------
        # RIGHT PANE: Analysis Panels (Top: Recommendations, Bottom: 5-Tab Global Analysis)
        # ----------------------------------------------------------------------
        v_right = QVBoxLayout()
        v_right.setSpacing(8)

        # 1. Match Header & Start Analysis Bar
        card_header = QFrame()
        card_header.setObjectName("CardFrame")
        v_hdr = QVBoxLayout(card_header)
        v_hdr.setContentsMargins(10, 8, 10, 8)
        v_hdr.setSpacing(4)

        h_title = QHBoxLayout()
        lbl_ai_title = QLabel("AI分析")
        lbl_ai_title.setStyleSheet("font-weight: 900; font-size: 14px; color: #00e5ff;")
        h_title.addWidget(lbl_ai_title)

        lbl_tut = QLabel("<a href='#' style='color: #40a9ff; font-size: 11px;'>查看视频教程 ></a>")
        lbl_tut.setTextFormat(Qt.TextFormat.RichText)
        h_title.addWidget(lbl_tut)

        h_title.addStretch()

        self.btn_open_sgf = QPushButton("打开棋谱")
        self.btn_open_sgf.setFixedHeight(24)
        self.btn_open_sgf.clicked.connect(self._on_open_sgf_clicked)
        h_title.addWidget(self.btn_open_sgf)

        self.btn_load_live = QPushButton("实战对局")
        self.btn_load_live.setFixedHeight(24)
        self.btn_load_live.clicked.connect(self._on_load_live_clicked)
        h_title.addWidget(self.btn_load_live)

        self.btn_start = QPushButton("开始分析")
        self.btn_start.setFixedHeight(24)
        self.btn_start.setObjectName("BtnStartAnalysis")
        self.btn_start.clicked.connect(self._on_start_analysis_clicked)
        h_title.addWidget(self.btn_start)

        self.btn_cancel = QPushButton("停止")
        self.btn_cancel.setFixedHeight(24)
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._on_cancel_analysis_clicked)
        h_title.addWidget(self.btn_cancel)

        v_hdr.addLayout(h_title)

        self.lbl_game_info = QLabel("○ 白方 vs ● 黑方 | 胜负未定")
        self.lbl_game_info.setStyleSheet("color: #ffffff; font-weight: bold; font-size: 11px;")
        v_hdr.addWidget(self.lbl_game_info)

        self.lbl_rule_info = QLabel("规则: 中国规则，分先，黑贴3又3/4子   算力: KataGo 本地深度计算")
        self.lbl_rule_info.setStyleSheet("color: #8c9ba5; font-size: 10px;")
        v_hdr.addWidget(self.lbl_rule_info)

        self.progress_review = QProgressBar()
        self.progress_review.setFixedHeight(8)
        self.progress_review.setVisible(False)
        v_hdr.addWidget(self.progress_review)

        self.lbl_status = QLabel("就绪")
        self.lbl_status.setStyleSheet("color: #52c41a; font-size: 10px;")
        v_hdr.addWidget(self.lbl_status)

        v_right.addWidget(card_header)

        # 2. 推荐选点 Table (Recommended Moves)
        card_recs = QFrame()
        card_recs.setObjectName("CardFrame")
        v_recs = QVBoxLayout(card_recs)
        v_recs.setContentsMargins(10, 8, 10, 8)
        v_recs.setSpacing(4)

        h_rec_hdr = QHBoxLayout()
        self.lbl_rec_title = QLabel("推荐选点")
        self.lbl_rec_title.setStyleSheet("font-weight: bold; font-size: 12px; color: #e2e8f0;")
        h_rec_hdr.addWidget(self.lbl_rec_title)

        self.lbl_rec_visits = QLabel("计算量: 0")
        self.lbl_rec_visits.setStyleSheet("color: #8c9ba5; font-size: 10px;")
        h_rec_hdr.addWidget(self.lbl_rec_visits)

        h_rec_hdr.addStretch()

        self.chk_hide_recs = QCheckBox("不在棋盘上显示推荐选点")
        self.chk_hide_recs.setStyleSheet("color: #8c9ba5; font-size: 10px;")
        self.chk_hide_recs.toggled.connect(lambda chk: self.board_widget.toggle_show_candidates(not chk))
        h_rec_hdr.addWidget(self.chk_hide_recs)

        v_recs.addLayout(h_rec_hdr)

        self.table_candidates = QTableWidget(0, 5)
        self.table_candidates.setHorizontalHeaderLabels(["位置", "人类偏好 ⓘ", "计算量", "胜率", "领先 (目)"])
        self.table_candidates.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table_candidates.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_candidates.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table_candidates.setFixedHeight(120)
        self.table_candidates.itemClicked.connect(self._on_candidate_table_clicked)
        v_recs.addWidget(self.table_candidates)

        v_right.addWidget(card_recs)

        # 3. 全局分析 Container (5 Tabs matching Zhangqi)
        card_analysis = QFrame()
        card_analysis.setObjectName("CardFrame")
        v_ana = QVBoxLayout(card_analysis)
        v_ana.setContentsMargins(10, 8, 10, 8)
        v_ana.setSpacing(4)

        h_ana_hdr = QHBoxLayout()
        lbl_ana_title = QLabel("全局分析")
        lbl_ana_title.setStyleSheet("font-weight: bold; font-size: 12px; color: #00e5ff;")
        h_ana_hdr.addWidget(lbl_ana_title)

        self.lbl_ana_depth = QLabel("深度: 深度复盘 (800/步) ⓘ")
        self.lbl_ana_depth.setStyleSheet("color: #8c9ba5; font-size: 10px;")
        h_ana_hdr.addWidget(self.lbl_ana_depth)

        h_ana_hdr.addStretch()
        self.lbl_ana_total_visits = QLabel("总计算量: 0")
        self.lbl_ana_total_visits.setStyleSheet("color: #52c41a; font-size: 10px; font-weight: bold;")
        h_ana_hdr.addWidget(self.lbl_ana_total_visits)
        v_ana.addLayout(h_ana_hdr)

        self.tabs_global = QTabWidget()
        self.tabs_global.setObjectName("GlobalAnalysisTabs")

        # Tab 1: 【测评】
        self.tab_eval = self._create_eval_tab()
        self.tabs_global.addTab(self.tab_eval, "测评")

        # Tab 2: 【吻合度】
        self.tab_match = MatchRateTimelineWidget()
        self.tab_match.turn_selected.connect(self._jump_to_turn)
        self.tabs_global.addTab(self.tab_match, "吻合度 ⓘ")

        # Tab 3: 【胜率走势】
        self.tab_winrate = WinrateScoreGraphWidget()
        self.tab_winrate.turn_selected.connect(self._jump_to_turn)
        self.tabs_global.addTab(self.tab_winrate, "胜率走势")

        # Tab 4: 【问题手】
        self.tab_blunders = self._create_blunder_tab()
        self.tabs_global.addTab(self.tab_blunders, "问题手")

        # Tab 5: 【发挥水准】
        self.tab_perf = self._create_perf_tab()
        self.tabs_global.addTab(self.tab_perf, "发挥水准")

        v_ana.addWidget(self.tabs_global, stretch=1)
        v_right.addWidget(card_analysis, stretch=1)

        root_layout.addLayout(v_right, stretch=5)

    # --------------------------------------------------------------------------
    # Sub-tabs Construction
    # --------------------------------------------------------------------------
    def _create_eval_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # Stage filter row
        h_stg = QHBoxLayout()
        h_stg.setSpacing(4)
        self.eval_btn_group = QButtonGroup(widget)
        for i, stg_name in enumerate(["全盘", "布局", "中盘", "官子"]):
            btn = QPushButton(stg_name)
            btn.setCheckable(True)
            btn.setFixedHeight(22)
            if i == 0:
                btn.setChecked(True)
            self.eval_btn_group.addButton(btn, i)
            h_stg.addWidget(btn)
        h_stg.addStretch()
        self.eval_btn_group.buttonClicked.connect(self._on_eval_stage_changed)
        layout.addLayout(h_stg)

        # Evaluation Table
        self.table_eval = QTableWidget(2, 5)
        self.table_eval.setHorizontalHeaderLabels(["棋手", "棋力 ⓘ", "平均目差 ⓘ", "吻合度 ⓘ", "难度 ⓘ"])
        self.table_eval.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table_eval.setColumnWidth(0, 138)
        self.table_eval.setColumnWidth(1, 108)
        self.table_eval.setColumnWidth(2, 62)
        self.table_eval.setColumnWidth(3, 140)
        self.table_eval.setColumnWidth(4, 45)
        self.table_eval.horizontalHeader().setStretchLastSection(True)
        self.table_eval.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_eval.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table_eval.setFixedHeight(85)
        layout.addWidget(self.table_eval)

        self.lbl_eval_verdict = QLabel("等待深度分析...")
        self.lbl_eval_verdict.setStyleSheet("color: #00e5ff; font-size: 11px; font-weight: bold; padding: 4px 8px; background-color: #1a2230; border: 1px solid #2d384e; border-radius: 4px;")
        self.lbl_eval_verdict.setWordWrap(True)
        layout.addWidget(self.lbl_eval_verdict)

        lbl_note = QLabel("注: 以上数值均基于深度搜索后计算得出，计算量越大数值越准确")
        lbl_note.setStyleSheet("color: #718096; font-size: 10px; font-style: italic;")
        layout.addWidget(lbl_note)
        layout.addStretch()
        return widget

    def _create_blunder_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        h_filter = QHBoxLayout()
        h_filter.setSpacing(4)

        # Stage filter
        self.blunder_stage_group = QButtonGroup(widget)
        for i, s in enumerate(["全盘", "布局", "中盘", "官子"]):
            btn = QPushButton(s)
            btn.setCheckable(True)
            btn.setFixedHeight(22)
            if i == 0:
                btn.setChecked(True)
            self.blunder_stage_group.addButton(btn, i)
            h_filter.addWidget(btn)

        h_filter.addSpacing(10)

        # Player filter
        self.blunder_player_group = QButtonGroup(widget)
        for i, p in enumerate(["双方", "黑方", "白方"]):
            btn = QPushButton(p)
            btn.setCheckable(True)
            btn.setFixedHeight(22)
            if i == 0:
                btn.setChecked(True)
            self.blunder_player_group.addButton(btn, i)
            h_filter.addWidget(btn)

        h_filter.addStretch()

        self.chk_exclude_severe = QCheckBox("不包含严重恶手")
        self.chk_exclude_severe.setStyleSheet("color: #8c9ba5; font-size: 10px;")
        self.chk_exclude_severe.toggled.connect(self._on_blunder_filter_changed)
        h_filter.addWidget(self.chk_exclude_severe)

        self.blunder_stage_group.buttonClicked.connect(self._on_blunder_filter_changed)
        self.blunder_player_group.buttonClicked.connect(self._on_blunder_filter_changed)

        layout.addLayout(h_filter)

        self.timeline_blunder = BlunderTimelineWidget()
        self.timeline_blunder.turn_selected.connect(self._jump_to_turn)
        layout.addWidget(self.timeline_blunder, stretch=1)

        return widget

    def _create_perf_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # Stage filter row
        h_stg = QHBoxLayout()
        h_stg.setSpacing(4)
        self.perf_stage_group = QButtonGroup(widget)
        for i, s in enumerate(["全盘", "布局", "中盘", "官子"]):
            btn = QPushButton(s)
            btn.setCheckable(True)
            btn.setFixedHeight(22)
            if i == 0:
                btn.setChecked(True)
            self.perf_stage_group.addButton(btn, i)
            h_stg.addWidget(btn)
        h_stg.addStretch()
        self.perf_stage_group.buttonClicked.connect(self._on_perf_stage_changed)
        layout.addLayout(h_stg)

        self.widget_perf = PerformanceDistributionWidget()
        layout.addWidget(self.widget_perf, stretch=1)
        return widget

    # --------------------------------------------------------------------------
    # Stylesheet
    # --------------------------------------------------------------------------
    def _apply_style(self):
        self.setStyleSheet("""
            QWidget {
                background-color: #141720;
                color: #e2e8f0;
                font-family: 'Segoe UI', 'Microsoft YaHei', sans-serif;
            }
            #CardFrame {
                background-color: #1e222d;
                border: 1px solid #2d323f;
                border-radius: 6px;
            }
            QPushButton {
                background-color: #242938;
                color: #cbd5e0;
                border: 1px solid #363d52;
                border-radius: 4px;
                font-size: 11px;
                padding: 2px 8px;
            }
            QPushButton:hover {
                background-color: #31384d;
                color: #ffffff;
                border-color: #4c5673;
            }
            QPushButton:checked {
                background-color: #163d59;
                color: #00e5ff;
                border: 1px solid #00a8cc;
                font-weight: bold;
            }
            #BtnStartAnalysis {
                background-color: #1e4d2b;
                color: #52c41a;
                border: 1px solid #52c41a;
                font-weight: bold;
            }
            #BtnStartAnalysis:hover {
                background-color: #2b6e3d;
                color: #ffffff;
            }
            QTabWidget::pane {
                border: 1px solid #2d323f;
                background-color: #181a1f;
                border-radius: 4px;
            }
            QTabBar::tab {
                background-color: #202430;
                color: #8c9ba5;
                border: 1px solid #2d323f;
                padding: 4px 14px;
                margin-right: 2px;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
                font-weight: bold;
                font-size: 11px;
            }
            QTabBar::tab:selected {
                background-color: #181a1f;
                color: #00e5ff;
                border-bottom: 1px solid #181a1f;
            }
            QTableWidget {
                background-color: #161822;
                color: #e2e8f0;
                gridline-color: #23283a;
                border: 1px solid #282e42;
                border-radius: 3px;
                font-size: 11px;
            }
            QTableWidget::item:selected {
                background-color: #1f3653;
                color: #00e5ff;
            }
            QHeaderView::section {
                background-color: #1e2230;
                color: #8c9ba5;
                padding: 3px;
                font-size: 10px;
                border: none;
                font-weight: bold;
            }
            QSlider::groove:horizontal {
                height: 4px;
                background: #2d323f;
                border-radius: 2px;
            }
            QSlider::sub-page:horizontal {
                background: #00e5ff;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #ffffff;
                border: 1px solid #00a8cc;
                width: 12px;
                margin-top: -4px;
                margin-bottom: -4px;
                border-radius: 6px;
            }
            QProgressBar {
                background-color: #1e222d;
                border: none;
                border-radius: 4px;
                text-align: center;
            }
            QProgressBar::chunk {
                background-color: #52c41a;
                border-radius: 4px;
            }
        """)

    # --------------------------------------------------------------------------
    # Event Handlers & Navigation
    # --------------------------------------------------------------------------
    def keyPressEvent(self, event: QtGui.QKeyEvent):
        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_A):
            self._step_turn(-1)
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_D):
            self._step_turn(1)
        elif key == Qt.Key.Key_Up:
            self._step_turn(-10)
        elif key == Qt.Key.Key_Down:
            self._step_turn(10)
        elif key == Qt.Key.Key_Home:
            self._jump_first()
        elif key == Qt.Key.Key_End:
            self._jump_last()
        elif key == Qt.Key.Key_Space:
            self.btn_trial.setChecked(not self.btn_trial.isChecked())
        else:
            super().keyPressEvent(event)

    def _step_turn(self, delta: int):
        new_turn = max(0, min(len(self.game_moves), self.current_turn + delta))
        self._jump_to_turn(new_turn)

    def _jump_first(self):
        self._jump_to_turn(0)

    def _jump_last(self):
        self._jump_to_turn(len(self.game_moves))

    def _jump_to_turn(self, turn: int):
        self.current_turn = max(0, min(len(self.game_moves), turn))
        self.slider_turn.blockSignals(True)
        self.slider_turn.setValue(self.current_turn)
        self.slider_turn.blockSignals(False)
        self._update_board_position()

    def _on_slider_changed(self, val: int):
        self.current_turn = val
        self._update_board_position()

    def _update_board_position(self):
        total = len(self.game_moves)
        self.slider_turn.setRange(0, total)
        self.lbl_turn_counter.setText(f"第 {self.current_turn}/{total} 手")

        st = self.board_states[self.current_turn] if self.current_turn < len(self.board_states) else self.board_states[-1]
        self.board_widget.set_game_data(self.game_moves, st, self.current_turn)

        # Update candidate moves for the current turn if review report exists
        if self.review_report and 1 <= self.current_turn <= len(self.review_report.get("turns", [])):
            turn_data = self.review_report["turns"][self.current_turn - 1]
            cands = turn_data.get("move_infos", [])
            self.board_widget.set_candidates(cands)
            self._populate_candidates_table(cands)
        else:
            self.board_widget.set_candidates([])
            self.table_candidates.setRowCount(0)
            self.lbl_rec_visits.setText("计算量: 0")

        # Synchronize child widgets cursor
        self.tab_match.set_current_turn(self.current_turn)
        self.tab_winrate.set_current_turn(self.current_turn)
        self.timeline_blunder.set_current_turn(self.current_turn)

    def _populate_candidates_table(self, cands: List[dict]):
        self.table_candidates.setRowCount(min(5, len(cands)))
        tot_visits = sum(c.get("visits", 0) for c in cands)
        self.lbl_rec_visits.setText(f"计算量: {tot_visits}")

        for row, c in enumerate(cands[:5]):
            mv = c.get("move", "")
            prior = c.get("prior", 0.0)
            visits = c.get("visits", 0)
            wr = c.get("winrate", 0.5) * 100.0
            lead = c.get("scoreLead", 0.0)

            # Format visits: e.g. 3.9k
            v_str = f"{visits/1000:.1f}k" if visits >= 1000 else str(visits)

            item_pos = QTableWidgetItem(f"🔘 {mv}" if row == 0 else f"⚪ {mv}")
            item_pos.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if row == 0:
                item_pos.setForeground(QColor("#52c41a"))

            item_prior = QTableWidgetItem(f"{int(prior * 100)}%")
            item_prior.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            item_v = QTableWidgetItem(v_str)
            item_v.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            item_wr = QTableWidgetItem(f"{wr:.1f}%")
            item_wr.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            item_wr.setForeground(QColor("#52c41a") if wr >= 50 else QColor("#ff4d4f"))

            item_lead = QTableWidgetItem(f"{lead:+.1f}")
            item_lead.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            self.table_candidates.setItem(row, 0, item_pos)
            self.table_candidates.setItem(row, 1, item_prior)
            self.table_candidates.setItem(row, 2, item_v)
            self.table_candidates.setItem(row, 3, item_wr)
            self.table_candidates.setItem(row, 4, item_lead)

    def _on_candidate_table_clicked(self, item: QTableWidgetItem):
        row = item.row()
        if self.review_report and 1 <= self.current_turn <= len(self.review_report.get("turns", [])):
            turn_data = self.review_report["turns"][self.current_turn - 1]
            cands = turn_data.get("move_infos", [])
            if 0 <= row < len(cands):
                pv = cands[row].get("pv", [])
                self.board_widget.set_preview_pv(pv)

    def _on_trial_toggled(self, checked: bool):
        self.board_widget.set_trial_mode(checked)
        self.btn_trial.setText("退出试下" if checked else "试下")

    def _on_pass_clicked(self):
        if self.btn_trial.isChecked():
            # Pass move in trial
            self.board_widget.trial_color = "W" if self.board_widget.trial_color == "B" else "B"
            self.lbl_status.setText(f"试下停一手，轮到 {'黑方' if self.board_widget.trial_color == 'B' else '白方'}")

    def _on_clear_clicked(self):
        self.board_widget.clear_trial_moves()
        self._jump_first()

    def _on_export_sgf_clicked(self):
        if not self.review_report:
            QMessageBox.information(self, "提示", "请先开始分析并生成复盘报告后再导出 SGF。")
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出带评注的 SGF 棋谱", "KataGo_Game_Review.sgf", "SGF 棋谱 (*.sgf)")
        if path:
            if export_annotated_sgf(self.review_report, path):
                QMessageBox.information(self, "成功", f"SGF 复盘棋谱已成功导出至:\n{path}")
            else:
                QMessageBox.warning(self, "失败", "导出 SGF 失败，请检查文件写入权限。")

    def _on_download_report_clicked(self):
        if not self.review_report:
            QMessageBox.information(self, "提示", "请先分析对局后再导出报告。")
            return
        path, _ = QFileDialog.getSaveFileName(self, "保存复盘报告摘要", "KataGo_Review_Report.txt", "文本文件 (*.txt)")
        if path:
            try:
                rep = self.review_report
                lines = [
                    "=======================================================",
                    "            KataGo AI 对局复盘综合诊断报告             ",
                    "=======================================================",
                    f"黑方: {rep['meta'].get('black_player', '黑方')}  | 预估棋力: {rep.get('black_rank')}",
                    f"白方: {rep['meta'].get('white_player', '白方')}  | 预估棋力: {rep.get('white_rank')}",
                    f"总手数: {rep.get('total_moves')} 手",
                    "-------------------------------------------------------",
                    "【综合技术指标】",
                    f"● 黑方 平均口差(APL): {rep.get('black_apl')}目 | AI一选吻合: {rep.get('black_top1_pct')}% | 好手率: {rep.get('black_good_pct')}%",
                    f"○ 白方 平均口差(APL): {rep.get('white_apl')}目 | AI一选吻合: {rep.get('white_top1_pct')}% | 好手率: {rep.get('white_good_pct')}%",
                    f"防作弊检测: {rep.get('ai_interval', {}).get('msg', '正常')}",
                    "======================================================="
                ]
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                QMessageBox.information(self, "成功", f"复盘报告摘要已保存至:\n{path}")
            except Exception as e:
                QMessageBox.warning(self, "失败", f"保存报告失败: {e}")

    # --------------------------------------------------------------------------
    # SGF & Live Game Loading
    # --------------------------------------------------------------------------
    def _on_open_sgf_clicked(self):
        path, _ = QFileDialog.getOpenFileName(self, "打开 SGF 棋谱", "", "SGF 棋谱 (*.sgf);;所有文件 (*.*)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            meta, moves = parse_sgf_moves_and_meta(content)
            if not moves:
                QMessageBox.warning(self, "警告", "选中的 SGF 文件未能解析到有效着法。")
                return
            self.game_moves = moves
            self.game_meta = meta
            self.board_states = replay_board_states(moves)
            self.current_turn = len(moves)
            self._update_match_header()
            self._update_board_position()
            self.lbl_status.setText(f"已载入 SGF: {os.path.basename(path)} (共 {len(moves)} 手)")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"读取 SGF 失败: {e}")

    def _on_load_live_clicked(self):
        if not self.game_moves:
            self.lbl_status.setText("当前暂无实战对局记录")
            return
        self.board_states = replay_board_states(self.game_moves)
        self.current_turn = len(self.game_moves)
        self._update_match_header()
        self._update_board_position()
        self.lbl_status.setText(f"已同步当前实战对局 (共 {len(self.game_moves)} 手)")

    def _update_match_header(self):
        pb = self.game_meta.get("black_player", "黑方")
        pw = self.game_meta.get("white_player", "白方")
        res = self.game_meta.get("result", "未知")
        self.lbl_game_info.setText(f"● {pb} vs ○ {pw} | {res}")

    # --------------------------------------------------------------------------
    # AI Engine Review Execution
    # --------------------------------------------------------------------------
    def _on_start_analysis_clicked(self):
        if not self.game_moves:
            QMessageBox.information(self, "提示", "请先打开 SGF 棋谱或载入实战对局后再开始分析。")
            return

        self.btn_start.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.progress_review.setVisible(True)
        self.progress_review.setRange(0, len(self.game_moves))
        self.progress_review.setValue(0)
        self.lbl_status.setText("正在启动 KataGo 深度复盘引擎...")

        self.review_worker = GameReviewWorker(
            engine_path=self.katago_config.get("engine_path", ""),
            model_path=self.katago_config.get("model_path", ""),
            config_path=self.katago_config.get("config_path", ""),
            moves=self.game_moves,
            meta=self.game_meta,
            visits=800,
            rules=self.katago_config.get("rules", "chinese"),
            komi=self.katago_config.get("komi", 7.5),
            parent=self
        )
        self.review_worker.progress.connect(self._on_worker_progress)
        self.review_worker.finished.connect(self._on_worker_finished)
        self.review_worker.error.connect(self._on_worker_error)
        self.review_worker.start()

    def _on_cancel_analysis_clicked(self):
        if self.review_worker:
            self.review_worker.cancel()
        self.btn_start.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.lbl_status.setText("复盘分析已由用户手动中止。")

    def _on_worker_progress(self, curr: int, total: int, text: str):
        self.progress_review.setValue(curr)
        self.lbl_status.setText(text)

    def _on_worker_error(self, err_msg: str):
        self.btn_start.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.lbl_status.setText(f"分析出错: {err_msg}")
        QMessageBox.warning(self, "分析提示", err_msg)

    def _on_worker_finished(self, report: dict):
        self.review_report = report
        self.btn_start.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.progress_review.setVisible(False)
        self.lbl_status.setText("✓ 全局深度复盘分析已完成！")

        tot_moves = report.get("total_moves", 0)
        self.lbl_ana_total_visits.setText(f"总计算量: {tot_moves * 800}")

        # 1. Update Tab 1 【测评】
        self._populate_eval_table("全盘")

        # 2. Update Tab 2 【吻合度】
        self.tab_match.set_data(report.get("turns", []), report.get("ai_interval", {}), self.current_turn, meta=report.get("meta", {}))

        # 3. Update Tab 3 【胜率走势】
        self.tab_winrate.set_data(report.get("winrate_history", []), report.get("score_history", []), self.current_turn)

        # 4. Update Tab 4 【问题手】
        self.timeline_blunder.set_data(report.get("turns", []), self.current_turn)

        # 5. Update Tab 5 【发挥水准】
        self.widget_perf.set_data(report.get("stage_stats", {}), "全盘")

        # Refresh candidate view for current turn
        self._update_board_position()

    # --------------------------------------------------------------------------
    # Sub-tab Filters & Population
    # --------------------------------------------------------------------------
    def _on_eval_stage_changed(self, btn):
        self._populate_eval_table(btn.text())

    def _populate_eval_table(self, stage: str):
        if not self.review_report:
            return
        stg_data = self.review_report.get("stage_stats", {}).get(stage, {})
        pb = self.game_meta.get("black_player", "黑方")
        pw = self.game_meta.get("white_player", "白方")

        ai_int = self.review_report.get("ai_interval", {})
        b_is_ai = ai_int.get("black_is_ai", False)
        w_is_ai = ai_int.get("white_is_ai", False)

        b_rank = self.review_report.get("black_rank", "1.6段 ±0.46")
        w_rank = self.review_report.get("white_rank", "半神/AI (12) ±0.46")

        b_apl = stg_data.get("black_apl", self.review_report.get("black_apl", 2.7))
        w_apl = stg_data.get("white_apl", self.review_report.get("white_apl", 1.78))

        b_top1 = stg_data.get("black_top1_pct", self.review_report.get("black_top1_pct", 29.6))
        w_top1 = stg_data.get("white_top1_pct", self.review_report.get("white_top1_pct", 70.4))
        b_good = self.review_report.get("black_good_pct", 50.0)
        w_good = self.review_report.get("white_good_pct", 89.8)

        b_diff = self.review_report.get("black_difficulty", 39.9)
        w_diff = self.review_report.get("white_difficulty", 27.1)

        b_tag = " [⚠️疑似AI]" if b_is_ai else " [人类正常]"
        w_tag = " [⚠️疑似AI]" if w_is_ai else " [人类正常]"

        # Populate Black Row
        item_b_name = QTableWidgetItem(f"● {pb}{b_tag}")
        if b_is_ai:
            item_b_name.setForeground(QColor("#ff4d4f"))
        else:
            item_b_name.setForeground(QColor("#52c41a"))
        self.table_eval.setItem(0, 0, item_b_name)
        self.table_eval.setItem(0, 1, QTableWidgetItem(str(b_rank)))
        self.table_eval.setItem(0, 2, QTableWidgetItem(f"{b_apl}目"))
        self.table_eval.setItem(0, 3, QTableWidgetItem(f"{b_top1}%(一选) / {b_good}%(好手)"))
        self.table_eval.setItem(0, 4, QTableWidgetItem(f"{b_diff}%"))

        # Populate White Row
        item_w_name = QTableWidgetItem(f"○ {pw}{w_tag}")
        if w_is_ai:
            item_w_name.setForeground(QColor("#faad14"))
        else:
            item_w_name.setForeground(QColor("#52c41a"))
        self.table_eval.setItem(1, 0, item_w_name)

        item_w_rank = QTableWidgetItem(str(w_rank))
        if "半神" in str(w_rank) or "AI" in str(w_rank) or w_is_ai:
            item_w_rank.setForeground(QColor("#faad14"))
        self.table_eval.setItem(1, 1, item_w_rank)
        self.table_eval.setItem(1, 2, QTableWidgetItem(f"{w_apl}目"))
        self.table_eval.setItem(1, 3, QTableWidgetItem(f"{w_top1}%(一选) / {w_good}%(好手)"))
        self.table_eval.setItem(1, 4, QTableWidgetItem(f"{w_diff}%"))

        # Update Verdict Banner in Tab 1
        verdict = ai_int.get("verdict", "")
        if verdict:
            self.lbl_eval_verdict.setText(verdict)
            self.lbl_eval_verdict.setStyleSheet(
                "color: #faad14; font-size: 11px; font-weight: bold; padding: 4px 8px; background-color: #2b2010; border: 1px solid #faad14; border-radius: 4px;"
                if ai_int.get("detected") else
                "color: #52c41a; font-size: 11px; font-weight: bold; padding: 4px 8px; background-color: #16231c; border: 1px solid #274935; border-radius: 4px;"
            )

    def _on_blunder_filter_changed(self):
        stg = self.blunder_stage_group.checkedButton().text()
        player = self.blunder_player_group.checkedButton().text()
        exc = self.chk_exclude_severe.isChecked()
        self.timeline_blunder.set_filters(stg, player, exc)

    def _on_perf_stage_changed(self, btn):
        if self.review_report:
            self.widget_perf.set_data(self.review_report.get("stage_stats", {}), btn.text())
