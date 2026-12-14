import sys
import ctypes
import numpy as np

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import Qt, QPoint, QPointF, QRect, QRectF, Signal
    from PySide6.QtGui import QPainter, QColor, QPen, QBrush, QFont, QCursor
    from PySide6.QtWidgets import QWidget
except ImportError:
    from PyQt6 import QtCore, QtGui, QtWidgets
    from PyQt6.QtCore import Qt, QPoint, QPointF, QRect, QRectF
    from PyQt6.QtCore import pyqtSignal as Signal
    from PyQt6.QtGui import QPainter, QColor, QPen, QBrush, QFont, QCursor
    from PyQt6.QtWidgets import QWidget

from app.detector import BoardDetector


class BoardOverlayWindow(QWidget):
    """
    High-Performance Transparent Go Board Overlay.
    - Pure transparent interior: 100% click-through by default.
    - Top 24px Drag Bar: Dedicated, uncluttered header for moving the frame.
    - Expanded view capture: ensures boundary/corner stones are captured in full.
    - Unified Crimson Red Winrate Gradient:
        * Color depth & opacity directly maps to winrate.
        * Equal winrate moves get identical color and depth.
        * Crisp white winrate percentage inside each candidate ring.
        * Golden star halo on the #1 recommendation.
    """
    geometry_changed = Signal(int, int, int, int)
    window_closed = Signal()

    BORDER_MARGIN = 6
    EDGE_NONE = 0
    EDGE_LEFT = 1
    EDGE_RIGHT = 2
    EDGE_TOP = 3
    EDGE_BOTTOM = 4
    EDGE_TOP_LEFT = 5
    EDGE_TOP_RIGHT = 6
    EDGE_BOTTOM_LEFT = 7
    EDGE_BOTTOM_RIGHT = 8
    DRAG_MOVE = 9

    def __init__(self, x=200, y=150, w=540, h=564):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

        self.header_h = 24
        self.setGeometry(x, y, w, h)

        # Margins (left, top, right, bottom)
        self.margins = (0.0, 0.0, 0.0, 0.0)
        self.show_calibration_grid = False

        # AI moves & winrate
        self.ai_moves = []
        self.ai_winrate = 0.5
        self.ai_score_lead = 0.0
        self.ai_player = "B"
        self.preview_pv = []

        # Turn status
        self.turn_status_text = "🟢 轮到我方下棋"
        self.is_my_turn = True
        self.ko_forbidden_point = None

        # Click-through: ALWAYS ON BY DEFAULT
        self.click_through = True
        self._is_resizing = False
        self.active_drag = self.EDGE_NONE
        self.drag_start_pos = QPoint()
        self.drag_start_geo = QRect()

        self._detector_helper = BoardDetector()

    def set_ko_forbidden_point(self, pt):
        self.ko_forbidden_point = pt
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self._ensure_display_affinity()
        if self.click_through:
            self.set_click_through(True)

    def _ensure_display_affinity(self):
        """
        Excludes this window from all screen captures via Windows DWM API.
        The overlay and its borders/rings remain 100% visible to the user,
        but are completely invisible to screen grabs, eliminating occlusion and pixel pollution.
        """
        if sys.platform == "win32":
            try:
                hwnd = int(self.winId())
                WDA_EXCLUDEFROMCAPTURE = 0x00000011
                ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
            except Exception as e:
                print(f"[BoardOverlay] Error setting SetWindowDisplayAffinity: {e}")

    def set_turn_status(self, text: str, is_my_turn: bool):
        self.turn_status_text = text
        self.is_my_turn = is_my_turn
        self.update()

    def set_click_through(self, enable: bool):
        """Enables or disables 100% click-through on Windows via WS_EX_TRANSPARENT."""
        self.click_through = enable
        if sys.platform == "win32":
            try:
                hwnd = int(self.winId())
                GWL_EXSTYLE = -20
                WS_EX_TRANSPARENT = 0x00000020
                style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                if enable:
                    ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_TRANSPARENT)
                else:
                    ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style & ~WS_EX_TRANSPARENT)
                # Keep topmost permanent even across repeated third-party clicks
                HWND_TOPMOST = -1
                SWP_NOMOVE = 0x0002
                SWP_NOSIZE = 0x0001
                SWP_NOACTIVATE = 0x0010
                ctypes.windll.user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            except Exception as e:
                print(f"[BoardOverlay] Error setting WS_EX_TRANSPARENT: {e}")
        self.update()

    def get_board_capture_params(self, expand_ratio=0.8):
        """
        Expands the capture area outward so corner and edge stones are completely visible.
        Clamps to screen bounds to avoid capture clipping or distortion.
        Returns:
            (cap_x, cap_y, cap_w, cap_h): Screen rect to capture
            (pad_left, pad_top): Pixel offset inside screenshot to intersection (0, 0)
            (board_w, board_h): Physical width and height of 19x19 grid
        """
        board_w = self.width()
        board_h = self.height() - self.header_h
        cell_w = board_w / 18.0
        cell_h = board_h / 18.0

        pad_x = int(round(cell_w * expand_ratio))
        pad_y = int(round(cell_h * expand_ratio))

        g_pos = self.mapToGlobal(QPoint(0, self.header_h))
        bx, by = g_pos.x(), g_pos.y()

        app = QtWidgets.QApplication.instance()
        screen = self.screen() if hasattr(self, "screen") and self.screen() else (app.primaryScreen() if app else None)
        s_geo = screen.geometry() if screen else QRect(0, 0, 3840, 2160)

        cap_x = max(s_geo.left(), bx - pad_x)
        cap_y = max(s_geo.top(), by - pad_y)
        actual_pad_left = max(0, bx - cap_x)
        actual_pad_top = max(0, by - cap_y)

        cap_right = min(s_geo.right() + 1, bx + board_w + pad_x)
        cap_bottom = min(s_geo.bottom() + 1, by + board_h + pad_y)

        cap_w = max(18, cap_right - cap_x)
        cap_h = max(18, cap_bottom - cap_y)

        return (cap_x, cap_y, cap_w, cap_h), (actual_pad_left, actual_pad_top), (board_w, board_h)

    def get_board_capture_rect(self):
        """Returns logical screen rect of active Go board area (excluding top drag bar)."""
        g_pos = self.mapToGlobal(QPoint(0, self.header_h))
        return (g_pos.x(), g_pos.y(), self.width(), self.height() - self.header_h)

    def set_margins(self, m_top, m_bottom, m_left, m_right):
        self.margins = (m_top, m_bottom, m_left, m_right)
        self.update()

    def get_screen_coords_for_intersection(self, row: int, col: int) -> tuple:
        """Returns the absolute screen coordinates (x, y) for Go board intersection (row, col)."""
        w = self.width()
        board_h = self.height() - self.header_h
        m_top, m_bottom, m_left, m_right = self.margins
        grid_pts = self._detector_helper.get_grid_coords(w, board_h, m_top, m_bottom, m_left, m_right)
        rel_x = grid_pts[0, col, 0]
        rel_y = grid_pts[row, 0, 1] + self.header_h
        g_pt = self.mapToGlobal(QPoint(int(round(rel_x)), int(round(rel_y))))
        return (g_pt.x(), g_pt.y())

    def set_ai_analysis(self, data):
        if not data:
            self.ai_moves = []
            self.preview_pv = []
            self.update()
            return

        self.ai_moves = data.get("moves", [])
        self.ai_winrate = data.get("winrate", 0.5)
        self.ai_score_lead = data.get("score_lead", 0.0)
        self.ai_player = data.get("current_player", "B")
        self.preview_pv = []
        self.update()

    def set_preview_variation(self, pv_list):
        self.preview_pv = []
        curr_p = self.ai_player
        step = 1
        for mv in pv_list[:8]:
            coord = BoardDetector.gtp_to_coord(mv)
            if coord:
                self.preview_pv.append((curr_p, coord[0], coord[1], step))
                step += 1
                curr_p = "W" if curr_p == "B" else "B"
        self.update()

    def _hit_test(self, pt: QPoint):
        """Hit test strictly separating top drag bar from borders and board interior."""
        x, y = pt.x(), pt.y()
        w, h = self.width(), self.height()
        m = self.BORDER_MARGIN

        # 1. Top bar: dedicated drag area
        if y < self.header_h:
            if x < m:
                return self.EDGE_TOP_LEFT
            if x > w - m:
                return self.EDGE_TOP_RIGHT
            return self.DRAG_MOVE

        # 2. Corners
        if x < m and y > h - m:
            return self.EDGE_BOTTOM_LEFT
        if x > w - m and y > h - m:
            return self.EDGE_BOTTOM_RIGHT

        # 3. Outer border edges
        if x < m:
            return self.EDGE_LEFT
        if x > w - m:
            return self.EDGE_RIGHT
        if y > h - m:
            return self.EDGE_BOTTOM

        # 4. Interior of Go board: NEVER DRAG! Keep neutral to avoid accidental moves!
        return self.EDGE_NONE

    def _update_cursor(self, hit):
        cursors = {
            self.EDGE_TOP_LEFT: Qt.CursorShape.SizeFDiagCursor,
            self.EDGE_BOTTOM_RIGHT: Qt.CursorShape.SizeFDiagCursor,
            self.EDGE_TOP_RIGHT: Qt.CursorShape.SizeBDiagCursor,
            self.EDGE_BOTTOM_LEFT: Qt.CursorShape.SizeBDiagCursor,
            self.EDGE_LEFT: Qt.CursorShape.SizeHorCursor,
            self.EDGE_RIGHT: Qt.CursorShape.SizeHorCursor,
            self.EDGE_BOTTOM: Qt.CursorShape.SizeVerCursor,
            self.DRAG_MOVE: Qt.CursorShape.SizeAllCursor,
            self.EDGE_NONE: Qt.CursorShape.ArrowCursor,
        }
        self.setCursor(QCursor(cursors.get(hit, Qt.CursorShape.ArrowCursor)))

    def mousePressEvent(self, event: QtGui.QMouseEvent):
        if self.click_through:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            pt = event.position().toPoint()
            self.active_drag = self._hit_test(pt)
            self.drag_start_pos = event.globalPosition().toPoint()
            self.drag_start_geo = self.geometry()
            if self.active_drag not in (self.EDGE_NONE, self.DRAG_MOVE):
                self._is_resizing = True
                self.update()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent):
        if self.click_through:
            return
        pt = event.position().toPoint()
        if self.active_drag == self.EDGE_NONE:
            self._update_cursor(self._hit_test(pt))
        else:
            diff = event.globalPosition().toPoint() - self.drag_start_pos
            orig = self.drag_start_geo
            nx, ny, nw, nh = orig.x(), orig.y(), orig.width(), orig.height()

            if self.active_drag == self.DRAG_MOVE:
                self.move(orig.x() + diff.x(), orig.y() + diff.y())
                self.geometry_changed.emit(self.x(), self.y(), self.width(), self.height())
                return

            # Horizontal stretching
            if self.active_drag in (self.EDGE_RIGHT, self.EDGE_TOP_RIGHT, self.EDGE_BOTTOM_RIGHT):
                nw = max(150, min(3200, orig.width() + diff.x()))
            elif self.active_drag in (self.EDGE_LEFT, self.EDGE_TOP_LEFT, self.EDGE_BOTTOM_LEFT):
                nw = max(150, min(3200, orig.width() - diff.x()))
                nx = orig.x() + orig.width() - nw

            # Vertical stretching (Fully supports Top-Left and Top-Right corners!)
            if self.active_drag in (self.EDGE_BOTTOM, self.EDGE_BOTTOM_LEFT, self.EDGE_BOTTOM_RIGHT):
                nh = max(150 + self.header_h, min(3200, orig.height() + diff.y()))
            elif self.active_drag in (self.EDGE_TOP, self.EDGE_TOP_LEFT, self.EDGE_TOP_RIGHT):
                nh = max(150 + self.header_h, min(3200, orig.height() - diff.y()))
                ny = orig.y() + orig.height() - nh

            self.setGeometry(nx, ny, nw, nh)
            self.geometry_changed.emit(nx, ny, nw, nh)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent):
        self._is_resizing = False
        self.active_drag = self.EDGE_NONE
        self.unsetCursor()
        self.geometry_changed.emit(self.x(), self.y(), self.width(), self.height())
        self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event: QtGui.QPaintEvent):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        w = self.width()
        h = self.height()
        board_h = h - self.header_h

        # 1. Top Drag Bar (横栏)
        header_rect = QRect(0, 0, w, self.header_h)
        if self.click_through:
            bg_hdr = QColor(14, 28, 20, 220) if self.is_my_turn else QColor(32, 26, 16, 220)
            fg_hdr = QColor(82, 196, 26) if self.is_my_turn else QColor(250, 173, 20)
            if self.is_my_turn:
                lead_str = f"+{self.ai_score_lead:.1f}目" if self.ai_score_lead >= 0 else f"{self.ai_score_lead:.1f}目"
                txt_hdr = f"我方回合  ·  胜率 {self.ai_winrate:.1%} ({lead_str})"
            else:
                txt_hdr = "对方思考中..."
        else:
            bg_hdr = QColor(18, 24, 36, 235)
            fg_hdr = QColor(0, 210, 255)
            txt_hdr = "✥ 调整中: 拖动顶栏移位 / 拖角缩放  [完成]"

        painter.fillRect(header_rect, bg_hdr)
        painter.setPen(fg_hdr)
        painter.setFont(QFont("Microsoft YaHei", 8, QFont.Weight.Bold))
        painter.drawText(header_rect.adjusted(8, 0, -8, 0),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt_hdr)

        # Drag grip handle dots in center of top bar
        painter.setPen(QColor(fg_hdr.red(), fg_hdr.green(), fg_hdr.blue(), 120))
        cx = w // 2
        cy = self.header_h // 2
        for ox in [-12, -6, 0, 6, 12]:
            painter.drawPoint(cx + ox, cy - 2)
            painter.drawPoint(cx + ox, cy + 2)

        # 2. Board Outer Border
        border_color = QColor(82, 196, 26, 170) if self.click_through else QColor(0, 210, 255, 220)
        border_width = 1.5 if self.click_through else 2.5
        painter.setPen(QPen(border_color, border_width))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(1, self.header_h, w - 2, board_h - 2)

        # 3. In adjust mode: draw bottom corner brackets
        if not self.click_through:
            c_len = 18
            painter.setPen(QPen(QColor(255, 255, 255, 230), 3))
            painter.drawLine(1, h - 1, c_len, h - 1)
            painter.drawLine(1, h - 1, 1, h - 1 - c_len)
            painter.drawLine(w - 1, h - 1, w - 1 - c_len, h - 1)
            painter.drawLine(w - 1, h - 1, w - 1, h - 1 - c_len)

        # 4. Calculate 19x19 Grid Points (offset by header_h)
        m_top, m_bottom, m_left, m_right = self.margins
        grid_pts = self._detector_helper.get_grid_coords(w, board_h, m_top, m_bottom, m_left, m_right)

        xs = grid_pts[0, :, 0]
        ys = grid_pts[:, 0, 1] + self.header_h

        cell_w = (xs[-1] - xs[0]) / 18.0
        cell_h = (ys[-1] - ys[0]) / 18.0
        cell_size = (cell_w + cell_h) / 2.0
        min_cell_dim = min(cell_w, cell_h)

        # 5. Calibration Grid (Green Lines + Star Points)
        if self.show_calibration_grid:
            grid_pen = QPen(QColor(0, 255, 128, 200), 1.2)
            painter.setPen(grid_pen)
            for i in range(19):
                painter.drawLine(QPointF(xs[i], ys[0]), QPointF(xs[i], ys[-1]))
                painter.drawLine(QPointF(xs[0], ys[i]), QPointF(xs[-1], ys[i]))

            painter.setBrush(QBrush(QColor(0, 255, 128)))
            painter.setPen(Qt.PenStyle.NoPen)
            for r in [3, 9, 15]:
                for c in [3, 9, 15]:
                    painter.drawEllipse(QPointF(xs[c], ys[r]), 3.5, 3.5)

        # 6. AI Candidate Moves (Only paint when not actively resizing)
        if not self._is_resizing and self.ai_moves:
            self._paint_ai_moves(painter, xs, ys, cell_size, min_cell_dim)

        # 6.5 Paint Ko Forbidden Point (打劫本手禁提)
        if not self._is_resizing and self.ko_forbidden_point is not None:
            self._paint_ko_forbidden(painter, xs, ys, cell_size)

        # 7. Variation Sequence (PV)
        if self.preview_pv:
            self._paint_variation(painter, xs, ys, cell_size)

    def _paint_ko_forbidden(self, painter, xs, ys, cell_size):
        r, c = self.ko_forbidden_point
        if not (0 <= r < 19 and 0 <= c < 19):
            return
        px, py = xs[c], ys[r]
        rad = max(8.0, cell_size * 0.40)

        # 1. Red warning circle with diagonal prohibition slash
        painter.setBrush(QBrush(QColor(230, 20, 20, 60)))
        painter.setPen(QPen(QColor(255, 40, 40, 240), 2.2))
        painter.drawEllipse(QPointF(px, py), rad, rad)
        d = rad * 0.707
        painter.drawLine(QPointF(px - d, py - d), QPointF(px + d, py + d))

        # 2. "🚫 禁提" badge tag
        pill_w = max(42.0, cell_size * 1.1)
        pill_h = 16.0
        pill_rect = QRectF(px - pill_w / 2, py + rad + 1, pill_w, pill_h)
        painter.setBrush(QBrush(QColor(20, 0, 0, 225)))
        painter.setPen(QPen(QColor(255, 60, 60, 230), 1.2))
        painter.drawRoundedRect(pill_rect, 3.0, 3.0)

        f = QFont("Microsoft YaHei", max(7, int(cell_size * 0.22)), QFont.Weight.Bold)
        painter.setFont(f)
        painter.setPen(QColor(255, 80, 80))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, "🚫 禁提寻劫")

    def _paint_pass_notice(self, painter, xs, ys, cell_size, move_info):
        """Paints prominent notice when AI suggests Pass (停一手/终局)."""
        cx, cy = xs[9], ys[9]
        bw = max(260.0, cell_size * 5.2)
        bh = max(64.0, cell_size * 1.35)

        rect = QRectF(cx - bw / 2, cy - bh / 2, bw, bh)
        painter.setBrush(QBrush(QColor(15, 22, 32, 240)))
        painter.setPen(QPen(QColor(255, 215, 0, 245), 2.2))
        painter.drawRoundedRect(rect, 8.0, 8.0)

        wr = move_info.get("winrate", self.ai_winrate)
        lead = move_info.get("score_lead", self.ai_score_lead)
        lead_str = f"+{lead:.1f}目" if lead >= 0 else f"{lead:.1f}目"

        f_title = QFont("Microsoft YaHei", max(9, int(cell_size * 0.28)), QFont.Weight.Bold)
        painter.setFont(f_title)
        painter.setPen(QColor(255, 215, 0))
        rect_t = QRectF(rect.x(), rect.y() + 6, rect.width(), bh * 0.48)
        painter.drawText(rect_t, Qt.AlignmentFlag.AlignCenter, "🏁 AI建议: 停一手 (PASS) / 终局")

        f_sub = QFont("Microsoft YaHei", max(8, int(cell_size * 0.21)))
        painter.setFont(f_sub)
        painter.setPen(QColor(220, 235, 255))
        rect_b = QRectF(rect.x(), rect.y() + bh * 0.50, rect.width(), bh * 0.44)
        painter.drawText(rect_b, Qt.AlignmentFlag.AlignCenter, f"胜率 {wr:.1%} | 形势: {lead_str} (局面大局已定)")

    def _paint_ai_moves(self, painter, xs, ys, cell_size, min_cell_dim=None):
        """
        Distinct Multi-Choice Visual Presentation (一选 🥇, 二选 🥈, 三选 🥉):
        - Clear 1, 2, 3 rank numbers for instant recognition.
        - High-contrast winrate percentage.
        - Floating pill badge showing score lead.
        - Distinct gold, silver, bronze haloes.
        - Adapts to rectangular and near-square boards via min_cell_dim.
        """
        if min_cell_dim is None:
            min_cell_dim = cell_size
        cand_radius = max(8.0, min_cell_dim * 0.41)

        halo_colors = [
            QColor(255, 215, 0, 245),   # 1: Gold
            QColor(220, 235, 245, 235), # 2: Silver / Ice White
            QColor(245, 175, 55, 230),  # 3: Bronze / Amber
            QColor(160, 160, 180, 180), # 4: Gray
            QColor(140, 140, 160, 160)  # 5: Gray
        ]

        # If top recommendation is PASS, prominently paint the endgame / pass notice
        if self.ai_moves and str(self.ai_moves[0].get("move", "")).lower() == "pass":
            self._paint_pass_notice(painter, xs, ys, cell_size, self.ai_moves[0])

        for idx, m in enumerate(self.ai_moves[:5]):
            mv_str = str(m.get("move", ""))
            if mv_str.lower() == "pass":
                continue
            coord = BoardDetector.gtp_to_coord(mv_str)
            if not coord:
                continue
            r, c = coord
            px, py = xs[c], ys[r]

            winrate = m.get("winrate", 0.5)
            wr_pct = int(round(winrate * 100))
            score_lead = m.get("score_lead", 0.0)

            rank_num = idx + 1
            halo_col = halo_colors[min(idx, len(halo_colors) - 1)]

            # Core color gradient mapped to winrate
            wr_c = max(0.0, min(1.0, winrate))
            alpha = int(90 + 155 * (wr_c ** 1.1))
            r_val = int(245 - 30 * wr_c)
            g_val = int(110 * (1.0 - wr_c))
            b_val = int(110 * (1.0 - wr_c))

            fill_color = QColor(r_val, g_val, b_val, alpha)
            border_color = QColor(max(0, r_val - 40), 0, 0, 230)

            # 1. Main Disc
            painter.setBrush(QBrush(fill_color))
            painter.setPen(QPen(border_color, 1.8))
            painter.drawEllipse(QPointF(px, py), cand_radius, cand_radius)

            # 2. Outer Halo (Gold for #1, Silver for #2, Bronze for #3)
            ring_extra = 3.5 if idx == 0 else (2.5 if idx == 1 else 1.8)
            ring_width = 2.4 if idx == 0 else (1.8 if idx == 1 else 1.5)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(halo_col, ring_width))
            painter.drawEllipse(QPointF(px, py), cand_radius + ring_extra, cand_radius + ring_extra)

            # 3. Text inside disc: Top = Rank (#1, #2, #3), Bottom = Winrate (92%)
            f_rank = QFont("Arial", max(8, int(cell_size * 0.28)), QFont.Weight.Bold)
            f_wr = QFont("Arial", max(7, int(cell_size * 0.24)), QFont.Weight.Bold)

            h_half = cand_radius * 0.85
            rect_top = QRectF(px - cand_radius, py - h_half - 1, cand_radius * 2, h_half)
            rect_bot = QRectF(px - cand_radius, py + 1, cand_radius * 2, h_half)

            # Rank label (1, 2, 3)
            painter.setFont(f_rank)
            painter.setPen(QColor(10, 10, 10, 220))
            painter.drawText(rect_top.translated(1, 1), Qt.AlignmentFlag.AlignCenter, f"#{rank_num}")
            painter.setPen(halo_col if idx < 3 else QColor(255, 255, 255))
            painter.drawText(rect_top, Qt.AlignmentFlag.AlignCenter, f"#{rank_num}")

            # Winrate label (89%)
            painter.setFont(f_wr)
            painter.setPen(QColor(10, 10, 10, 220))
            painter.drawText(rect_bot.translated(1, 1), Qt.AlignmentFlag.AlignCenter, f"{wr_pct}%")
            painter.setPen(QColor(255, 255, 255, 255))
            painter.drawText(rect_bot, Qt.AlignmentFlag.AlignCenter, f"{wr_pct}%")

            # 4. Floating Pill Badge underneath: Lead / Dragon Slaying / HumanSL indication
            tag = m.get("tag", "")
            hp = m.get("human_policy", 0.0)

            f_lead = QFont("Microsoft YaHei", max(6, int(cell_size * 0.20)), QFont.Weight.Bold)
            painter.setFont(f_lead)

            if tag and hp >= 0.04:
                lead_str = f"{tag} {hp*100:.0f}%"
                pill_col = QColor(82, 196, 26) if idx == 0 else QColor(220, 235, 245)
            elif score_lead >= 20.0:
                lead_str = f"+{score_lead:.0f}目 屠龙"
                pill_col = QColor(255, 80, 80)
            elif score_lead >= 0:
                lead_str = f"+{score_lead:.1f}目"
                pill_col = QColor(255, 215, 0) if idx == 0 else QColor(220, 220, 220)
            else:
                lead_str = f"{score_lead:.1f}目"
                pill_col = QColor(180, 180, 180)

            pill_w = max(40.0, min_cell_dim * 1.10)
            pill_h = max(11.0, min_cell_dim * 0.28)
            pill_y = py + cand_radius + ring_extra + 1
            pill_rect = QRectF(px - pill_w / 2, pill_y, pill_w, pill_h)

            painter.setBrush(QBrush(QColor(12, 12, 18, 225)))
            painter.setPen(QPen(halo_col, 1.0))
            painter.drawRoundedRect(pill_rect, 3.0, 3.0)

            painter.setPen(pill_col)
            painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, lead_str)

    def _paint_variation(self, painter, xs, ys, cell_size):
        for player, r, c, step in self.preview_pv:
            px, py = xs[c], ys[r]
            is_black = (player == "B")
            stone_r = cell_size * 0.42

            bg = QColor(20, 20, 20, 220) if is_black else QColor(245, 245, 245, 230)
            fg = QColor(255, 255, 255) if is_black else QColor(20, 20, 20)

            painter.setBrush(QBrush(bg))
            painter.setPen(QPen(fg, 1.5))
            painter.drawEllipse(QPointF(px, py), stone_r, stone_r)

            painter.setPen(fg)
            painter.setFont(QFont("Arial", max(8, int(cell_size * 0.36)), QFont.Weight.Bold))
            painter.drawText(QRectF(px - cell_size/2, py - cell_size/2, cell_size, cell_size),
                             Qt.AlignmentFlag.AlignCenter, str(step))

    def closeEvent(self, event):
        self.window_closed.emit()
        event.accept()
