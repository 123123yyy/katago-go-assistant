import sys
import os
from typing import List, Tuple, Dict, Optional, Any
import numpy as np

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import Qt, Signal, Slot, QPoint, QRectF, QPointF
    from PySide6.QtGui import (QPainter, QColor, QPen, QBrush, QFont,
                               QRadialGradient, QLinearGradient, QCursor)
    from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
                                   QLabel, QDialog, QTabWidget, QProgressBar,
                                   QTableWidget, QTableWidgetItem, QHeaderView,
                                   QFileDialog, QComboBox, QRadioButton, QButtonGroup, QFrame)
except ImportError:
    from PyQt6 import QtCore, QtGui, QtWidgets
    from PyQt6.QtCore import Qt
    from PyQt6.QtCore import pyqtSignal as Signal
    from PyQt6.QtCore import pyqtSlot as Slot
    from PyQt6.QtCore import QPoint, QRectF, QPointF
    from PyQt6.QtGui import (QPainter, QColor, QPen, QBrush, QFont,
                               QRadialGradient, QLinearGradient, QCursor)
    from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
                                   QLabel, QDialog, QTabWidget, QProgressBar,
                                   QTableWidget, QTableWidgetItem, QHeaderView,
                                   QFileDialog, QComboBox, QRadioButton, QButtonGroup, QFrame)

from app.board_widget import BoardWidget
from app.detector import BoardDetector
from app.sgf_repertoire import gtp_to_coord
from app.ai_reviewer import parse_sgf_moves_and_meta, GameReviewWorker


def calculate_forbidden_suicide_points(board: np.ndarray, player_color: int):
    """
    Calculates illegal suicide points for player_color (1=Black, 2=White).
    Under Chinese rules, placing a stone that leaves its group with 0 liberties
    and does not capture any opponent stone is illegal suicide.
    """
    opp_color = 2 if player_color == 1 else 1
    suicides = []

    def neighbors(r, c):
        for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
            nr, nc = r + dr, c + dc
            if 0 <= nr < 19 and 0 <= nc < 19:
                yield nr, nc

    def count_group_liberties(b, start_r, start_c):
        col = b[start_r, start_c]
        if col == 0:
            return 0
        visited = {(start_r, start_c)}
        queue = [(start_r, start_c)]
        liberties = set()
        while queue:
            curr_r, curr_c = queue.pop(0)
            for nr, nc in neighbors(curr_r, curr_c):
                if b[nr, nc] == 0:
                    liberties.add((nr, nc))
                elif b[nr, nc] == col and (nr, nc) not in visited:
                    visited.add((nr, nc))
                    queue.append((nr, nc))
        return len(liberties)

    for r in range(19):
        for c in range(19):
            if board[r, c] != 0:
                continue
            b_temp = np.copy(board)
            b_temp[r, c] = player_color

            # Check if any adjacent opponent group is captured
            captures = False
            for nr, nc in neighbors(r, c):
                if b_temp[nr, nc] == opp_color:
                    if count_group_liberties(b_temp, nr, nc) == 0:
                        captures = True
                        break
            if captures:
                continue

            # Check if self group has any liberties
            if count_group_liberties(b_temp, r, c) == 0:
                suicides.append((r, c))

    return suicides


class InteractiveInspectorBoardWidget(BoardWidget):
    """
    Enhanced BoardWidget specifically for inspector dialog:
    - Draws Ko Forbidden points
    - Draws Suicide / No-liberty points
    - Draws Territory ownership markers & Dead Stone X-ray (死子透视)
    - Allows direct click-to-edit (Left-click: Empty->Black->White->Empty; Right-click: Clear)
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(420, 420)
        self.ko_point = None
        self.suicide_points = []
        self.current_player_color = 1 # 1=Black, 2=White
        self.ownership_data = None    # list of 361 floats (-1.0 to 1.0)
        self.show_situation = False   # Toggle for situation / territory analysis
        self.score_lead = 0.0

    def set_inspector_data(self, state, ko_point=None, last_move=None, player_color=1, ownership=None, score_lead=0.0):
        self.board_state = np.copy(state)
        self.ko_point = ko_point
        self.last_move = last_move
        self.current_player_color = player_color
        self.ownership_data = ownership
        self.score_lead = score_lead
        self._recompute_suicide_points()
        self.update()

    def _recompute_suicide_points(self):
        try:
            self.suicide_points = calculate_forbidden_suicide_points(self.board_state, self.current_player_color)
        except Exception:
            self.suicide_points = []

    def mousePressEvent(self, event: QtGui.QMouseEvent):
        coord = self.pixel_to_coord(event.position().x(), event.position().y())
        if coord:
            r, c = coord
            if event.button() == Qt.MouseButton.LeftButton:
                # Cycle: 0 (Empty) -> 1 (Black) -> 2 (White) -> 0 (Empty)
                self.board_state[r, c] = (self.board_state[r, c] + 1) % 3
                self._recompute_suicide_points()
                self.board_changed.emit()
                self.update()
            elif event.button() == Qt.MouseButton.RightButton:
                # Right click to clear
                self.board_state[r, c] = 0
                self._recompute_suicide_points()
                self.board_changed.emit()
                self.update()

    def paintEvent(self, event: QtGui.QPaintEvent):
        # 1. Base board & stones & candidates
        super().paintEvent(event)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        _, _, _, _, cell_size = self.get_geometry_info()

        # 2. Draw Situation / Territory & Dead Stones (查看局势)
        if self.show_situation and self.ownership_data is not None and len(self.ownership_data) == 361:
            for r in range(19):
                for c in range(19):
                    val = self.ownership_data[r * 19 + c]
                    px, py = self.coord_to_pixel(r, c)
                    stone = self.board_state[r, c]

                    if stone == 0:
                        # Empty intersection -> draw territory ownership marker
                        if val >= 0.25:
                            # Black territory: dark charcoal rounded square
                            conf = min(1.0, (val - 0.25) / 0.75)
                            dim = max(4.0, cell_size * (0.24 + 0.16 * conf))
                            alpha = int(110 + 135 * conf)
                            painter.setBrush(QBrush(QColor(15, 18, 26, alpha)))
                            painter.setPen(QPen(QColor(60, 75, 100, int(alpha * 0.9)), 1.0))
                            painter.drawRoundedRect(QRectF(px - dim/2, py - dim/2, dim, dim), 2.0, 2.0)
                        elif val <= -0.25:
                            # White territory: crisp silver-white rounded square
                            conf = min(1.0, (-val - 0.25) / 0.75)
                            dim = max(4.0, cell_size * (0.24 + 0.16 * conf))
                            alpha = int(120 + 135 * conf)
                            painter.setBrush(QBrush(QColor(245, 248, 255, alpha)))
                            painter.setPen(QPen(QColor(180, 200, 225, int(alpha * 0.9)), 1.0))
                            painter.drawRoundedRect(QRectF(px - dim/2, py - dim/2, dim, dim), 2.0, 2.0)
                    else:
                        # Stone present -> Dead stone X-ray (死子透视)
                        is_dead = (stone == 1 and val <= -0.40) or (stone == 2 and val >= 0.40)
                        if is_dead:
                            s_rad = max(4.0, cell_size * 0.40)
                            # Crimson transparent shroud
                            painter.setBrush(QBrush(QColor(235, 35, 35, 85)))
                            painter.setPen(Qt.PenStyle.NoPen)
                            painter.drawEllipse(QPointF(px, py), s_rad, s_rad)
                            # Crisp dead mark ✕
                            x_len = max(3.5, cell_size * 0.20)
                            painter.setPen(QPen(QColor(255, 65, 65, 245), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                            painter.drawLine(QPointF(px - x_len, py - x_len), QPointF(px + x_len, py + x_len))
                            painter.drawLine(QPointF(px - x_len, py + x_len), QPointF(px + x_len, py - x_len))

        # 3. Draw Suicide / Forbidden Points (禁入点)
        for sr, sc in self.suicide_points:
            if self.board_state[sr, sc] == 0:
                px, py = self.coord_to_pixel(sr, sc)
                rad = max(4.0, cell_size * 0.22)
                painter.setBrush(QBrush(QColor(220, 38, 38, 140)))
                painter.setPen(QPen(QColor(255, 60, 60, 220), 1.2))
                painter.drawRect(QRectF(px - rad, py - rad, rad * 2, rad * 2))
                painter.setPen(QColor(255, 230, 230))
                f_sui = QFont("Microsoft YaHei", max(6, int(cell_size * 0.20)), QFont.Weight.Bold)
                painter.setFont(f_sui)
                painter.drawText(QRectF(px - rad, py - rad, rad * 2, rad * 2),
                                 Qt.AlignmentFlag.AlignCenter, "禁")

        # 4. Draw Ko Forbidden Point (劫争禁提点)
        if self.ko_point:
            kr, kc = self.ko_point
            if 0 <= kr < 19 and 0 <= kc < 19:
                px, py = self.coord_to_pixel(kr, kc)
                rad = max(8.0, cell_size * 0.40)
                # Red cross circle
                painter.setBrush(QBrush(QColor(220, 20, 20, 70)))
                painter.setPen(QPen(QColor(255, 50, 50, 240), 2.0))
                painter.drawEllipse(QPointF(px, py), rad, rad)
                d = rad * 0.707
                painter.drawLine(QPointF(px - d, py - d), QPointF(px + d, py + d))

                # Ko badge
                badge_w = max(38.0, cell_size * 1.0)
                badge_h = 14.0
                badge_rect = QRectF(px - badge_w / 2, py + rad + 1, badge_w, badge_h)
                painter.setBrush(QBrush(QColor(25, 0, 0, 230)))
                painter.setPen(QPen(QColor(255, 60, 60, 230), 1.0))
                painter.drawRoundedRect(badge_rect, 2.0, 2.0)
                painter.setFont(QFont("Microsoft YaHei", max(6, int(cell_size * 0.20)), QFont.Weight.Bold))
                painter.setPen(QColor(255, 90, 90))
                painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, "🚫 禁提")


class BoardInspectorWindow(QWidget):
    """
    Sleek, Modern Board Inspector & AI Review Window:
    - Tab 1: 实时校对与局势 (Live board editing, situation analysis & dead stone x-ray)
    - Tab 2: AI 深度复盘 (SGF game review, Top-1/Top-3 match rates, APL, blunders, drill-down)
    """
    apply_requested = Signal(np.ndarray)
    rescan_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(800, 590)

        self._drag_pos = QPoint()
        self.katago_config = {
            "engine_path": "",
            "model_path": "",
            "config_path": "",
            "rules": "chinese",
            "komi": 7.5
        }
        self.live_moves: List[Tuple[str, str]] = []
        self.review_moves: List[Tuple[str, str]] = []
        self.review_meta: Dict[str, str] = {}
        self.review_report: Optional[dict] = None
        self.review_worker: Optional[GameReviewWorker] = None

        self._init_ui()
        self._apply_style()

    def set_katago_config(self, engine_path: str, model_path: str, config_path: str, rules: str = "chinese", komi: float = 7.5):
        self.katago_config = {
            "engine_path": engine_path,
            "model_path": model_path,
            "config_path": config_path,
            "rules": rules,
            "komi": komi
        }

    def set_current_live_moves(self, gtp_moves: List[str]):
        """Accepts list of GTP moves from active live game (e.g. ['Q16', 'D4', ...])."""
        self.live_moves = []
        cur_p = "B"
        for mv in gtp_moves:
            self.live_moves.append((cur_p, mv))
            cur_p = "W" if cur_p == "B" else "B"

    def show_realtime_tab(self):
        self.tabs.setCurrentIndex(0)

    def show_review_tab(self):
        self.tabs.setCurrentIndex(1)
        if self.live_moves and not self.review_moves:
            self._on_load_live_clicked()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(10, 10, 10, 10)

        # Background Container
        container = QWidget(self)
        container.setObjectName("InspectorContainer")
        v_box = QVBoxLayout(container)
        v_box.setContentsMargins(12, 10, 12, 10)
        v_box.setSpacing(6)

        # 1. Header Bar
        h_bar = QHBoxLayout()
        self.lbl_title = QLabel("KataGo 局势分析与 AI 复盘分析器")
        self.lbl_title.setStyleSheet("font-weight: bold; font-size: 13px; color: #00d2ff;")
        h_bar.addWidget(self.lbl_title)
        h_bar.addStretch()

        btn_close = QPushButton("✕")
        btn_close.setFixedSize(22, 22)
        btn_close.setObjectName("BtnClose")
        btn_close.clicked.connect(self.hide)
        h_bar.addWidget(btn_close)
        v_box.addLayout(h_bar)

        # 2. Main Tabs
        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("InspectorTabs")

        # Tab 1: Real-time Inspection & Situation
        self.tab_realtime = self._create_realtime_tab()
        self.tabs.addTab(self.tab_realtime, "🔍 实时校对与局势")

        # Tab 2: AI Full-Game Review
        self.tab_review = self._create_review_tab()
        self.tabs.addTab(self.tab_review, "📊 AI 深度复盘")

        v_box.addWidget(self.tabs, stretch=1)
        main_layout.addWidget(container)

    def _create_realtime_tab(self) -> QWidget:
        tab = QWidget()
        v = QVBoxLayout(tab)
        v.setContentsMargins(4, 4, 4, 4)
        v.setSpacing(6)

        h_top = QHBoxLayout()
        self.lbl_info = QLabel("⚫ 0  ⚪ 0  |  点击修改黑白，右键清空")
        self.lbl_info.setStyleSheet("color: #a0aec0; font-size: 11px;")
        h_top.addWidget(self.lbl_info)
        h_top.addStretch()

        self.btn_situation = QPushButton("📊 查看局势")
        self.btn_situation.setObjectName("BtnSituation")
        self.btn_situation.setFixedHeight(22)
        self.btn_situation.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_situation.clicked.connect(self._toggle_situation)
        h_top.addWidget(self.btn_situation)
        v.addLayout(h_top)

        # Interactive Board Widget
        self.board_widget = InteractiveInspectorBoardWidget(self)
        self.board_widget.board_changed.connect(self._on_board_edited)
        v.addWidget(self.board_widget, stretch=1)

        # Action Buttons
        h_actions = QHBoxLayout()
        h_actions.setSpacing(8)

        self.btn_rescan = QPushButton("⟲ 重新识别")
        self.btn_rescan.setFixedHeight(28)
        self.btn_rescan.setObjectName("BtnRescan")
        self.btn_rescan.clicked.connect(self.rescan_requested.emit)
        h_actions.addWidget(self.btn_rescan)

        self.btn_apply = QPushButton("✓ 应用并重算")
        self.btn_apply.setFixedHeight(28)
        self.btn_apply.setObjectName("BtnApply")
        self.btn_apply.clicked.connect(self._on_apply_clicked)
        h_actions.addWidget(self.btn_apply)

        v.addLayout(h_actions)
        return tab

    def _create_review_tab(self) -> QWidget:
        tab = QWidget()
        v = QVBoxLayout(tab)
        v.setContentsMargins(4, 4, 4, 4)
        v.setSpacing(5)

        # Top Control Bar
        h_top = QHBoxLayout()
        h_top.setSpacing(6)

        btn_open = QPushButton("📁 打开 SGF...")
        btn_open.setFixedHeight(24)
        btn_open.setStyleSheet("""
            QPushButton {
                background-color: #1a2236;
                color: #63b3ed;
                border: 1px solid #2b4365;
                border-radius: 3px;
                font-weight: bold;
                font-size: 10px;
                padding: 1px 6px;
            }
            QPushButton:hover { background-color: #2b4365; color: #fff; }
        """)
        btn_open.clicked.connect(self._on_open_sgf_clicked)
        h_top.addWidget(btn_open)

        btn_live = QPushButton("⚡ 载入当前对局")
        btn_live.setFixedHeight(24)
        btn_live.setStyleSheet("""
            QPushButton {
                background-color: #1a2c26;
                color: #52c41a;
                border: 1px solid #2b553e;
                border-radius: 3px;
                font-weight: bold;
                font-size: 10px;
                padding: 1px 6px;
            }
            QPushButton:hover { background-color: #226447; color: #fff; }
        """)
        btn_live.clicked.connect(self._on_load_live_clicked)
        h_top.addWidget(btn_live)

        self.lbl_review_info = QLabel("对局: 未载入")
        self.lbl_review_info.setStyleSheet("color: #cbd5e0; font-size: 10px; font-weight: bold;")
        h_top.addWidget(self.lbl_review_info, stretch=1)

        lbl_vis = QLabel("算力:")
        lbl_vis.setStyleSheet("color: #718096; font-size: 10px;")
        h_top.addWidget(lbl_vis)

        self.combo_review_visits = QComboBox()
        self.combo_review_visits.addItems(["80", "150", "300", "500"])
        self.combo_review_visits.setCurrentIndex(1)
        self.combo_review_visits.setFixedWidth(52)
        h_top.addWidget(self.combo_review_visits)

        self.btn_start_review = QPushButton("▶ 开始复盘")
        self.btn_start_review.setFixedHeight(24)
        self.btn_start_review.setStyleSheet("""
            QPushButton {
                background-color: #0050b3;
                color: #ffffff;
                border: 1px solid #40a9ff;
                border-radius: 3px;
                font-weight: bold;
                font-size: 10px;
                padding: 1px 8px;
            }
            QPushButton:hover { background-color: #096dd9; }
        """)
        self.btn_start_review.clicked.connect(self._on_start_review_clicked)
        h_top.addWidget(self.btn_start_review)

        self.btn_cancel_review = QPushButton("⏹ 停止")
        self.btn_cancel_review.setFixedHeight(24)
        self.btn_cancel_review.setEnabled(False)
        self.btn_cancel_review.setStyleSheet("""
            QPushButton {
                background-color: #381a1a;
                color: #ff7875;
                border: 1px solid #632626;
                border-radius: 3px;
                font-size: 10px;
                padding: 1px 6px;
            }
            QPushButton:hover { background-color: #5c2020; }
        """)
        self.btn_cancel_review.clicked.connect(self._on_cancel_review_clicked)
        h_top.addWidget(self.btn_cancel_review)

        v.addLayout(h_top)

        # Progress bar
        self.review_progress = QProgressBar()
        self.review_progress.setFixedHeight(6)
        self.review_progress.setTextVisible(False)
        self.review_progress.setStyleSheet("""
            QProgressBar {
                background-color: #141724;
                border: 1px solid #23283c;
                border-radius: 3px;
            }
            QProgressBar::chunk {
                background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #00bcd4, stop:1 #52c41a);
                border-radius: 2px;
            }
        """)
        self.review_progress.setVisible(False)
        v.addWidget(self.review_progress)

        self.lbl_progress_text = QLabel("")
        self.lbl_progress_text.setStyleSheet("color: #00e5ff; font-size: 9px;")
        self.lbl_progress_text.setVisible(False)
        v.addWidget(self.lbl_progress_text)

        # Dual Pane Layout
        h_body = QHBoxLayout()
        h_body.setSpacing(8)

        # Left Pane: Interactive/Preview Board
        v_left = QVBoxLayout()
        v_left.setSpacing(4)

        self.review_board = BoardWidget(self)
        self.review_board.setMinimumSize(320, 320)
        v_left.addWidget(self.review_board, stretch=1)

        self.lbl_turn_summary = QLabel("点击右侧列表行查看该手局势与推荐变化图")
        self.lbl_turn_summary.setStyleSheet("color: #a0aec0; font-size: 10px; background: #121520; padding: 4px; border-radius: 3px; border: 1px solid #202636;")
        self.lbl_turn_summary.setWordWrap(True)
        v_left.addWidget(self.lbl_turn_summary)

        h_body.addLayout(v_left, stretch=5)

        # Right Pane: Stats & Turns Table
        v_right = QVBoxLayout()
        v_right.setSpacing(4)

        # Stats Cards Box
        card_box = QFrame()
        card_box.setStyleSheet("background-color: #121520; border: 1px solid #202636; border-radius: 4px; padding: 3px;")
        v_card = QVBoxLayout(card_box)
        v_card.setContentsMargins(3, 3, 3, 3)
        v_card.setSpacing(2)

        self.lbl_b_stat = QLabel("⚫ 黑方: 一选吻合度 - | 前三选 - | APL - 目 | 恶手 -")
        self.lbl_b_stat.setStyleSheet("color: #e2e8f0; font-size: 9px; font-weight: bold;")
        v_card.addWidget(self.lbl_b_stat)

        self.lbl_w_stat = QLabel("⚪ 白方: 一选吻合度 - | 前三选 - | APL - 目 | 恶手 -")
        self.lbl_w_stat.setStyleSheet("color: #cbd5e0; font-size: 9px; font-weight: bold;")
        v_card.addWidget(self.lbl_w_stat)
        v_right.addWidget(card_box)

        # Filter Radios
        h_filter = QHBoxLayout()
        h_filter.setSpacing(6)
        self.radio_filter_all = QRadioButton("全部手数")
        self.radio_filter_blunders = QRadioButton("仅看恶手/缓手")
        self.radio_filter_all.setChecked(True)
        self.radio_filter_all.toggled.connect(self._apply_table_filter)
        h_filter.addWidget(self.radio_filter_all)
        h_filter.addWidget(self.radio_filter_blunders)
        h_filter.addStretch()
        v_right.addLayout(h_filter)

        # Table
        self.table_review = QTableWidget(0, 7)
        self.table_review.setHorizontalHeaderLabels(["#", "手", "实战", "AI首选", "吻合", "损目", "评注"])
        self.table_review.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table_review.horizontalHeader().setStretchLastSection(True)
        self.table_review.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_review.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table_review.itemClicked.connect(self._on_review_table_clicked)
        v_right.addWidget(self.table_review, stretch=1)

        h_body.addLayout(v_right, stretch=6)
        v.addLayout(h_body, stretch=1)

        return tab

    def _apply_style(self):
        self.setStyleSheet("""
            #InspectorContainer {
                background-color: #161822;
                border: 1.5px solid #2d3748;
                border-radius: 8px;
            }
            #BtnClose {
                background-color: transparent;
                color: #a0aec0;
                border: none;
                font-size: 13px;
                font-weight: bold;
                border-radius: 3px;
            }
            #BtnClose:hover {
                background-color: #e53e3e;
                color: #ffffff;
            }
            QTabWidget::pane {
                border: 1px solid #23283c;
                background-color: #141724;
                border-radius: 4px;
            }
            QTabBar::tab {
                background-color: #161a29;
                color: #8892b0;
                border: 1px solid #252b3e;
                padding: 4px 12px;
                margin-right: 2px;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
                font-weight: bold;
                font-size: 10px;
            }
            QTabBar::tab:selected {
                background-color: #1c263d;
                color: #00e5ff;
                border: 1px solid #00a8cc;
                border-bottom: none;
            }
            QTabBar::tab:hover {
                color: #ffffff;
            }
            #BtnSituation {
                background-color: #1a2035;
                color: #00d2ff;
                border: 1px solid #2b4570;
                border-radius: 4px;
                font-size: 11px;
                font-weight: bold;
                padding: 2px 8px;
                margin-right: 4px;
            }
            #BtnSituation:hover {
                background-color: #243050;
                border-color: #00d2ff;
                color: #ffffff;
            }
            #BtnSituation[active="true"] {
                background-color: #0050b3;
                border: 1px solid #40a9ff;
                color: #ffffff;
            }
            #BtnRescan {
                background-color: #232738;
                color: #cbd5e0;
                border: 1px solid #4a5568;
                border-radius: 4px;
                font-size: 11px;
                font-weight: bold;
                padding: 4px 10px;
            }
            #BtnRescan:hover {
                background-color: #2d3748;
                color: #ffffff;
            }
            #BtnApply {
                background-color: #1a4a35;
                color: #52c41a;
                border: 1px solid #52c41a;
                border-radius: 4px;
                font-size: 11px;
                font-weight: bold;
                padding: 4px 14px;
            }
            #BtnApply:hover {
                background-color: #226447;
                color: #ffffff;
            }
            QTableWidget {
                background-color: #121520;
                color: #e2e8f0;
                gridline-color: #1f2638;
                border: 1px solid #202636;
                border-radius: 3px;
                font-size: 10px;
            }
            QTableWidget::item:selected {
                background-color: #1b3452;
                color: #00e5ff;
            }
            QHeaderView::section {
                background-color: #181c2b;
                color: #a0aec0;
                padding: 2px;
                font-size: 9px;
                border: none;
                font-weight: bold;
            }
            QRadioButton {
                color: #a0aec0;
                font-size: 10px;
            }
            QRadioButton::indicator:checked {
                background-color: #00e5ff;
                border-radius: 5px;
            }
            QComboBox {
                background-color: #161a29;
                color: #e2e8f0;
                border: 1px solid #28324a;
                border-radius: 3px;
                font-size: 10px;
            }
        """)

    # --------------------------------------------------------------------------
    # Tab 1: Real-time Methods
    # --------------------------------------------------------------------------
    def _toggle_situation(self):
        self.board_widget.show_situation = not self.board_widget.show_situation
        is_active = self.board_widget.show_situation
        self.btn_situation.setProperty("active", "true" if is_active else "false")
        self.btn_situation.setText("📊 退出局势" if is_active else "📊 查看局势")
        self.btn_situation.style().unpolish(self.btn_situation)
        self.btn_situation.style().polish(self.btn_situation)
        self._update_info_label()
        self.board_widget.update()

    def update_board(self, state, ko_point=None, last_move=None, player_color=1, ownership=None, score_lead=0.0):
        self.board_widget.set_inspector_data(state, ko_point, last_move, player_color, ownership, score_lead)
        self._update_info_label()

    def _on_board_edited(self):
        self._update_info_label()

    def _update_info_label(self):
        st = self.board_widget.board_state
        b_cnt = int(np.sum(st == 1))
        w_cnt = int(np.sum(st == 2))
        ko_str = " | 🚫 劫争禁提" if self.board_widget.ko_point else ""

        if not self.board_widget.show_situation:
            self.lbl_info.setText(f"⚫ {b_cnt}   ⚪ {w_cnt} (共 {b_cnt + w_cnt} 子){ko_str}  ·  左键点改，右键清空")
        else:
            own = self.board_widget.ownership_data
            if own is None or len(own) != 361:
                self.lbl_info.setText(f"⚫ {b_cnt}   ⚪ {w_cnt}  |  局势分析中... 等待 KataGo 测算")
            else:
                b_terr = sum(1 for idx in range(361) if st[idx // 19, idx % 19] == 0 and own[idx] >= 0.25)
                w_terr = sum(1 for idx in range(361) if st[idx // 19, idx % 19] == 0 and own[idx] <= -0.25)
                b_dead = sum(1 for idx in range(361) if st[idx // 19, idx % 19] == 1 and own[idx] <= -0.40)
                w_dead = sum(1 for idx in range(361) if st[idx // 19, idx % 19] == 2 and own[idx] >= 0.40)
                dead_info = f" (死黑{b_dead}/死白{w_dead})" if (b_dead > 0 or w_dead > 0) else ""

                lead = self.board_widget.score_lead
                if abs(lead) < 0.5:
                    lead_str = "双方均势"
                elif lead > 0:
                    lead_str = f"黑领跑 +{lead:.1f}目"
                else:
                    lead_str = f"白领跑 +{abs(lead):.1f}目"

                self.lbl_info.setText(f"⚫ 黑地 ~{b_terr}  ⚪ 白地 ~{w_terr}  |  {lead_str}{dead_info}  ·  死子透视")

    def _on_apply_clicked(self):
        modified_state = np.copy(self.board_widget.board_state)
        self.apply_requested.emit(modified_state)

    # --------------------------------------------------------------------------
    # Tab 2: AI Review Methods
    # --------------------------------------------------------------------------
    def _on_open_sgf_clicked(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "选择 SGF 棋谱进行复盘", "", "SGF 棋谱文件 (*.sgf);;所有文件 (*.*)")
        if not file_path:
            return
        try:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                sgf_text = f.read()
            meta, moves = parse_sgf_moves_and_meta(sgf_text)
            if not moves:
                self.lbl_review_info.setText("SGF 文件未解析到有效手数")
                return
            self.review_moves = moves
            self.review_meta = meta
            fn = os.path.basename(file_path)
            self.lbl_review_info.setText(f"已载入: {fn[:16]} ({len(moves)}手)")
            self.lbl_b_stat.setText(f"⚫ 黑方 ({meta.get('black_player', '黑方')}): 待复盘")
            self.lbl_w_stat.setText(f"⚪ 白方 ({meta.get('white_player', '白方')}): 待复盘")
            self.table_review.setRowCount(0)
        except Exception as e:
            self.lbl_review_info.setText(f"读取失败: {e}")

    def _on_load_live_clicked(self):
        if not self.live_moves:
            self.lbl_review_info.setText("当前实战对局暂无有效手数")
            return
        self.review_moves = list(self.live_moves)
        self.review_meta = {"black_player": "实战我方", "white_player": "实战对手"}
        self.lbl_review_info.setText(f"当前实战对局 (共 {len(self.review_moves)} 手)")
        self.lbl_b_stat.setText("⚫ 黑方: 待复盘")
        self.lbl_w_stat.setText("⚪ 白方: 待复盘")
        self.table_review.setRowCount(0)

    def _on_start_review_clicked(self):
        if not self.review_moves:
            self.lbl_review_info.setText("请先打开 SGF 或载入实战对局")
            return

        visits = int(self.combo_review_visits.currentText())
        self.btn_start_review.setEnabled(False)
        self.btn_cancel_review.setEnabled(True)
        self.review_progress.setVisible(True)
        self.review_progress.setRange(0, len(self.review_moves))
        self.review_progress.setValue(0)
        self.lbl_progress_text.setVisible(True)
        self.lbl_progress_text.setText("正在启动复盘分析...")

        self.review_worker = GameReviewWorker(
            engine_path=self.katago_config["engine_path"],
            model_path=self.katago_config["model_path"],
            config_path=self.katago_config["config_path"],
            moves=self.review_moves,
            meta=self.review_meta,
            visits=visits,
            rules=self.katago_config.get("rules", "chinese"),
            komi=self.katago_config.get("komi", 7.5),
            parent=self
        )
        self.review_worker.progress.connect(self._on_review_progress)
        self.review_worker.finished.connect(self._on_review_finished)
        self.review_worker.error.connect(self._on_review_error)
        self.review_worker.start()

    def _on_cancel_review_clicked(self):
        if self.review_worker:
            self.review_worker.cancel()
        self.btn_start_review.setEnabled(True)
        self.btn_cancel_review.setEnabled(False)
        self.lbl_progress_text.setText("复盘已中止")

    def _on_review_progress(self, curr: int, total: int, text: str):
        self.review_progress.setValue(curr)
        self.lbl_progress_text.setText(text)

    def _on_review_error(self, err_msg: str):
        self.btn_start_review.setEnabled(True)
        self.btn_cancel_review.setEnabled(False)
        self.lbl_progress_text.setText(f"复盘出错: {err_msg}")

    def _on_review_finished(self, report: dict):
        self.review_report = report
        self.btn_start_review.setEnabled(True)
        self.btn_cancel_review.setEnabled(False)
        self.review_progress.setVisible(False)
        self.lbl_progress_text.setText("复盘分析完成！")

        meta = report.get("meta", {})
        bp = meta.get("black_player", "黑方")
        wp = meta.get("white_player", "白方")

        self.lbl_b_stat.setText(
            f"⚫ 黑方 ({bp}): 一选 {report['black_top1_pct']}% | "
            f"前三选 {report['black_top3_pct']}% | "
            f"APL {report['black_apl']}目 | 恶手 {len(report['black_blunders'])}手"
        )
        self.lbl_w_stat.setText(
            f"⚪ 白方 ({wp}): 一选 {report['white_top1_pct']}% | "
            f"前三选 {report['white_top3_pct']}% | "
            f"APL {report['white_apl']}目 | 恶手 {len(report['white_blunders'])}手"
        )

        self._populate_review_table()

    def _populate_review_table(self):
        if not self.review_report:
            return

        turns = self.review_report.get("turns", [])
        only_blunders = self.radio_filter_blunders.isChecked()

        display_turns = [t for t in turns if (not only_blunders or t["score_loss"] >= 2.2)]

        self.table_review.setRowCount(len(display_turns))
        for row, t in enumerate(display_turns):
            item_no = QTableWidgetItem(str(t["turn"]))
            item_no.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            item_no.setData(Qt.ItemDataRole.UserRole, t)

            p_str = "黑●" if t["player"] == "B" else "白○"
            item_p = QTableWidgetItem(p_str)
            item_p.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            item_act = QTableWidgetItem(t["actual_move"])
            item_act.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            item_ai = QTableWidgetItem(t["ai_move"])
            item_ai.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            if t["is_top1"]:
                match_str = "✓ 一选"
                match_color = QColor("#52c41a")
            elif t["is_top3"]:
                match_str = "○ 前三"
                match_color = QColor("#1890ff")
            else:
                match_str = "✕ 偏离"
                match_color = QColor("#8c8c8c")

            item_match = QTableWidgetItem(match_str)
            item_match.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            item_match.setForeground(match_color)

            loss_val = t["score_loss"]
            item_loss = QTableWidgetItem(f"-{loss_val:.1f}目" if loss_val > 0.0 else "0.0")
            item_loss.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            # Judgment color
            jdg = t["judgment"]
            item_jdg = QTableWidgetItem(jdg)
            item_jdg.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            if jdg in ("优着", "妙手"):
                item_jdg.setForeground(QColor("#52c41a"))
            elif jdg == "好手":
                item_jdg.setForeground(QColor("#40a9ff"))
            elif jdg == "正常":
                item_jdg.setForeground(QColor("#d9d9d9"))
            elif jdg == "缓手":
                item_jdg.setForeground(QColor("#faad14"))
            elif jdg == "恶手":
                item_jdg.setForeground(QColor("#ff4d4f"))
            else: # 大漏勺
                item_jdg.setForeground(QColor("#ff1744"))

            self.table_review.setItem(row, 0, item_no)
            self.table_review.setItem(row, 1, item_p)
            self.table_review.setItem(row, 2, item_act)
            self.table_review.setItem(row, 3, item_ai)
            self.table_review.setItem(row, 4, item_match)
            self.table_review.setItem(row, 5, item_loss)
            self.table_review.setItem(row, 6, item_jdg)

    def _apply_table_filter(self):
        self._populate_review_table()

    def _on_review_table_clicked(self, item: QTableWidgetItem):
        row = item.row()
        item_no = self.table_review.item(row, 0)
        if not item_no:
            return
        turn_data = item_no.data(Qt.ItemDataRole.UserRole)
        if not turn_data:
            return

        board_after = turn_data.get("board_after")
        if board_after is not None:
            act_rc = gtp_to_coord(turn_data["actual_move"])
            self.review_board.set_board_state(board_after, last_move=act_rc)
            pv = turn_data.get("pv", [])
            if pv:
                self.review_board.set_preview_variation(pv)

        p_name = "黑方" if turn_data["player"] == "B" else "白方"
        wr_pct = turn_data["winrate"] * 100
        loss = turn_data["score_loss"]
        jdg = turn_data["judgment"]
        summary = (
            f"第 {turn_data['turn']} 手 {p_name} 实战落子【{turn_data['actual_move']}】 "
            f"[{jdg} 损{loss:.1f}目]  AI首选: {turn_data['ai_move']} | 当前胜率: {wr_pct:.1f}%"
        )
        self.lbl_turn_summary.setText(summary)

    # Window drag handlers
    def mousePressEvent(self, event: QtGui.QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            if event.position().y() < 40:
                self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent):
        if not self._drag_pos.isNull() and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent):
        self._drag_pos = QPoint()
        super().mouseReleaseEvent(event)

