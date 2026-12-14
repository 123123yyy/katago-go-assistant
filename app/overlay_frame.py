import os
import sys
import numpy as np

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import Qt, QTimer, Signal, Slot, QPoint, QRect, QRectF, QPointF
    from PySide6.QtGui import (QPainter, QColor, QPen, QBrush, QFont, QCursor,
                               QKeySequence, QShortcut, QRadialGradient, QLinearGradient)
    from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
                                   QLabel, QCheckBox, QRadioButton, QComboBox,
                                   QDoubleSpinBox, QGroupBox, QTableWidget,
                                   QTableWidgetItem, QHeaderView, QProgressBar,
                                   QFrame, QApplication, QSizeGrip)
except ImportError:
    from PyQt6 import QtCore, QtGui, QtWidgets
    from PyQt6.QtCore import Qt, QTimer
    from PyQt6.QtCore import pyqtSignal as Signal
    from PyQt6.QtCore import pyqtSlot as Slot
    from PyQt6.QtCore import QPoint, QRect, QRectF, QPointF
    from PyQt6.QtGui import (QPainter, QColor, QPen, QBrush, QFont, QCursor,
                               QKeySequence, QShortcut, QRadialGradient, QLinearGradient)
    from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
                                   QLabel, QCheckBox, QRadioButton, QComboBox,
                                   QDoubleSpinBox, QGroupBox, QTableWidget,
                                   QTableWidgetItem, QHeaderView, QProgressBar,
                                   QFrame, QApplication, QSizeGrip)

from .config_manager import ConfigManager
from .capture import ScreenCapture
from .detector import BoardDetector
from .katago_client import KataGoClient


class OverlayFrameWindow(QWidget):
    """
    All-in-one Integrated Hollow Transparent Framing Window + Docked Right Sidebar.
    The center/left is an open transparent viewport placed directly over the Go board on screen.
    The right side is a docked control & stats panel that never intrudes on the Go board.
    """
    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)

        # 1. Config and tools
        self.cfg = ConfigManager()
        self.capture = ScreenCapture()
        self.detector = BoardDetector(
            black_thresh=self.cfg.get("black_threshold", 80),
            white_thresh=self.cfg.get("white_threshold", 175)
        )

        # 2. KataGo engine client
        self.katago = KataGoClient(
            engine_path=self.cfg.get("engine_path"),
            model_path=self.cfg.get("model_path"),
            config_path=self.cfg.get("config_path")
        )
        self.katago.analysis_ready.connect(self.on_analysis_ready)
        self.katago.engine_status_changed.connect(self.on_engine_status)
        self.katago.engine_error.connect(self.on_engine_error)

        # 3. Geometry & State
        self.sidebar_width = 280
        self.header_height = 28
        saved_rect = self.cfg.get("board_rect")
        if saved_rect and len(saved_rect) == 4:
            self.frame_w = max(360, int(saved_rect[2]))
            self.frame_h = max(360, int(saved_rect[3]))
            pos_x = int(saved_rect[0])
            pos_y = max(30, int(saved_rect[1]) - self.header_height)
        else:
            self.frame_w = 540
            self.frame_h = 540
            pos_x = 200
            pos_y = 150

        self.setGeometry(pos_x, pos_y, self.frame_w + self.sidebar_width, self.frame_h + self.header_height)

        # Interaction flags
        self.show_calibration_grid = False
        self.click_through_enabled = self.cfg.get("overlay_click_through", False)
        self.is_moving_window = False
        self.is_resizing_frame = False
        self.drag_start_mouse = QPoint()
        self.drag_start_win_pos = QPoint()
        self.drag_start_size = (self.frame_w, self.frame_h)

        # Game state
        self.current_board_state = np.zeros((19, 19), dtype=np.int32)
        self.last_analyzed_state = np.zeros((19, 19), dtype=np.int32)
        self.ai_moves = []
        self.ai_winrate = 0.5
        self.ai_score_lead = 0.0
        self.ai_player = "B"
        self.preview_pv = []

        # Auto monitor timer
        self.monitor_timer = QTimer(self)
        self.monitor_timer.timeout.connect(self.on_auto_monitor_tick)

        # Setup UI layout
        self._init_ui()
        self._setup_shortcuts()

        # Start KataGo engine
        QTimer.singleShot(400, self.katago.start)

        if self.cfg.get("auto_analyze", True):
            self.chk_auto.setChecked(True)
            self.monitor_timer.start(self.cfg.get("monitor_interval_ms", 1200))

    def _init_ui(self):
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Left placeholder space for transparent board frame
        self.left_spacer = QWidget(self)
        self.left_spacer.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        main_layout.addWidget(self.left_spacer, 1)

        # Right sidebar container
        self.sidebar = QWidget(self)
        self.sidebar.setFixedWidth(self.sidebar_width)
        self.sidebar.setStyleSheet("""
            QWidget {
                background-color: #1a1a24;
                color: #e0e0e0;
                font-family: 'Segoe UI', 'Microsoft YaHei', sans-serif;
                font-size: 11px;
            }
            QGroupBox {
                border: 1px solid #2e2e40;
                border-radius: 5px;
                margin-top: 10px;
                padding-top: 8px;
                font-weight: bold;
                color: #00d2ff;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 8px;
                padding: 0 3px;
            }
            QPushButton {
                background-color: #2b2b3d;
                border: 1px solid #41415c;
                border-radius: 4px;
                padding: 5px;
                color: #ffffff;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #383852;
                border-color: #00d2ff;
            }
            QPushButton#btn_analyze {
                background-color: #007acc;
                border: 1px solid #0098ff;
                font-size: 12px;
                padding: 7px;
            }
            QPushButton#btn_analyze:hover {
                background-color: #008be6;
            }
            QTableWidget {
                background-color: #13131c;
                gridline-color: #262638;
                border: 1px solid #2e2e40;
                border-radius: 4px;
            }
            QHeaderView::section {
                background-color: #202030;
                color: #888;
                border: none;
                padding: 3px;
            }
            QDoubleSpinBox, QComboBox {
                background-color: #262638;
                border: 1px solid #3d3d57;
                border-radius: 3px;
                color: #fff;
                padding: 2px;
            }
        """)

        sb_layout = QVBoxLayout(self.sidebar)
        sb_layout.setContentsMargins(8, 6, 8, 6)
        sb_layout.setSpacing(6)

        # 1. Sidebar Top Bar (Title + Minimize + Close)
        h_title = QHBoxLayout()
        lbl_app_name = QLabel("KataGo 围棋透视助手")
        lbl_app_name.setStyleSheet("font-weight: bold; font-size: 13px; color: #00d2ff;")
        h_title.addWidget(lbl_app_name)
        h_title.addStretch()

        btn_min = QPushButton("－")
        btn_min.setFixedSize(22, 22)
        btn_min.clicked.connect(self.showMinimized)
        h_title.addWidget(btn_min)

        btn_close = QPushButton("✕")
        btn_close.setFixedSize(22, 22)
        btn_close.setStyleSheet("QPushButton:hover { background-color: #e81123; }")
        btn_close.clicked.connect(self.close)
        h_title.addWidget(btn_close)
        sb_layout.addLayout(h_title)

        # 2. Winrate & Score Lead Section
        grp_eval = QGroupBox("当前胜率评估")
        eval_layout = QVBoxLayout(grp_eval)
        eval_layout.setSpacing(4)

        self.lbl_winrate = QLabel("胜率: 黑 50.0% / 白 50.0%")
        self.lbl_winrate.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_winrate.setStyleSheet("font-weight: bold; font-size: 12px; color: #fff;")
        eval_layout.addWidget(self.lbl_winrate)

        self.pbar_winrate = QProgressBar()
        self.pbar_winrate.setFixedHeight(18)
        self.pbar_winrate.setRange(0, 100)
        self.pbar_winrate.setValue(50)
        self.pbar_winrate.setTextVisible(True)
        self.pbar_winrate.setFormat("黑 50% | 白 50%")
        self.pbar_winrate.setStyleSheet("""
            QProgressBar {
                border: 1px solid #333;
                border-radius: 3px;
                text-align: center;
                background-color: #eaeaea;
                color: #111;
                font-weight: bold;
            }
            QProgressBar::chunk {
                background-color: #2b2b2b;
            }
        """)
        eval_layout.addWidget(self.pbar_winrate)

        self.lbl_score_lead = QLabel("领先目数: 和局 / 均势")
        self.lbl_score_lead.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_score_lead.setStyleSheet("color: #ffa940; font-size: 11px;")
        eval_layout.addWidget(self.lbl_score_lead)
        sb_layout.addWidget(grp_eval)

        # 3. Top Candidate Moves Table
        grp_moves = QGroupBox("AI 推荐走法 (点击查看推演)")
        moves_layout = QVBoxLayout(grp_moves)
        moves_layout.setContentsMargins(4, 8, 4, 4)

        self.table_moves = QTableWidget(0, 4)
        self.table_moves.setHorizontalHeaderLabels(["排名", "坐标", "胜率", "目数"])
        self.table_moves.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table_moves.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_moves.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table_moves.itemClicked.connect(self.on_candidate_clicked)
        self.table_moves.setFixedHeight(115)
        moves_layout.addWidget(self.table_moves)
        sb_layout.addWidget(grp_moves)

        # 4. Action Buttons
        self.btn_analyze = QPushButton("⚡ 立即识别并分析 (Space)")
        self.btn_analyze.setObjectName("btn_analyze")
        self.btn_analyze.clicked.connect(self.do_analyze)
        sb_layout.addWidget(self.btn_analyze)

        # Toggle features
        self.chk_auto = QCheckBox("🔄 开启自动落子监控")
        self.chk_auto.toggled.connect(self.toggle_auto_monitor)
        sb_layout.addWidget(self.chk_auto)

        self.chk_grid = QCheckBox("📐 显示对齐绿线 (校准对局盘)")
        self.chk_grid.toggled.connect(self.toggle_calibration_grid)
        sb_layout.addWidget(self.chk_grid)

        self.chk_click_thru = QCheckBox("🖱 鼠标穿透下棋 (快捷键 F9)")
        self.chk_click_thru.setChecked(self.click_through_enabled)
        self.chk_click_thru.toggled.connect(self.toggle_click_through)
        sb_layout.addWidget(self.chk_click_thru)

        # 5. Settings & Margins
        grp_settings = QGroupBox("规则与边距微调")
        set_layout = QVBoxLayout(grp_settings)
        set_layout.setSpacing(4)

        h_turn = QHBoxLayout()
        h_turn.addWidget(QLabel("我方执色:"))
        self.radio_b = QRadioButton("黑")
        self.radio_w = QRadioButton("白")
        if self.cfg.get("my_color") == "B":
            self.radio_b.setChecked(True)
        else:
            self.radio_w.setChecked(True)
        self.radio_b.toggled.connect(self.on_color_toggled)
        h_turn.addWidget(self.radio_b)
        h_turn.addWidget(self.radio_w)
        h_turn.addStretch()
        set_layout.addLayout(h_turn)

        # Margin adjustments (Shrink edges 0% ~ 20%)
        grid_m = QtWidgets.QGridLayout()
        grid_m.addWidget(QLabel("内缩上%:"), 0, 0)
        self.spin_top = QDoubleSpinBox()
        self.spin_top.setRange(0.0, 20.0)
        self.spin_top.setSingleStep(0.5)
        self.spin_top.setValue(self.cfg.get("margin_top", 0.0) * 100)
        self.spin_top.valueChanged.connect(self.on_margin_changed)
        grid_m.addWidget(self.spin_top, 0, 1)

        grid_m.addWidget(QLabel("内缩下%:"), 0, 2)
        self.spin_bottom = QDoubleSpinBox()
        self.spin_bottom.setRange(0.0, 20.0)
        self.spin_bottom.setSingleStep(0.5)
        self.spin_bottom.setValue(self.cfg.get("margin_bottom", 0.0) * 100)
        self.spin_bottom.valueChanged.connect(self.on_margin_changed)
        grid_m.addWidget(self.spin_bottom, 0, 3)

        grid_m.addWidget(QLabel("内缩左%:"), 1, 0)
        self.spin_left = QDoubleSpinBox()
        self.spin_left.setRange(0.0, 20.0)
        self.spin_left.setSingleStep(0.5)
        self.spin_left.setValue(self.cfg.get("margin_left", 0.0) * 100)
        self.spin_left.valueChanged.connect(self.on_margin_changed)
        grid_m.addWidget(self.spin_left, 1, 1)

        grid_m.addWidget(QLabel("内缩右%:"), 1, 2)
        self.spin_right = QDoubleSpinBox()
        self.spin_right.setRange(0.0, 20.0)
        self.spin_right.setSingleStep(0.5)
        self.spin_right.setValue(self.cfg.get("margin_right", 0.0) * 100)
        self.spin_right.valueChanged.connect(self.on_margin_changed)
        grid_m.addWidget(self.spin_right, 1, 3)
        set_layout.addLayout(grid_m)

        sb_layout.addWidget(grp_settings)

        # Status Label
        self.lbl_status = QLabel("就绪 (RTX 4060 加速)")
        self.lbl_status.setStyleSheet("color: #00d2ff; font-size: 10px;")
        sb_layout.addWidget(self.lbl_status)

        main_layout.addWidget(self.sidebar)

    def _setup_shortcuts(self):
        # F9 toggles click-through
        self.sc_f9 = QShortcut(QKeySequence("F9"), self)
        self.sc_f9.activated.connect(lambda: self.chk_click_thru.setChecked(not self.chk_click_thru.isChecked()))
        # Space triggers analysis
        self.sc_space = QShortcut(QKeySequence(Qt.Key.Key_Space), self)
        self.sc_space.activated.connect(self.do_analyze)

    def get_board_viewport_rect(self):
        """Returns the QRect of the transparent board viewport in window coordinates."""
        return QRect(0, self.header_height, self.frame_w, self.frame_h)

    def get_board_global_rect(self):
        """Returns the QRect of the board viewport in global screen coordinates."""
        top_left = self.mapToGlobal(QPoint(0, self.header_height))
        return QRect(top_left.x(), top_left.y(), self.frame_w, self.frame_h)

    def nativeEvent(self, eventType, message):
        """
        Intercepts Windows WM_NCHITTEST (0x0084).
        If click-through is enabled and mouse is inside the board viewport,
        return HTTRANSPARENT (-1) so clicks go directly to the underlying game!
        """
        if self.click_through_enabled and sys.platform == "win32":
            # MSG struct on Windows: hwnd, message, wParam, lParam, time, pt
            # In PySide6, message is a Shiboken void pointer to MSG
            try:
                import ctypes
                from ctypes import wintypes

                class MSG(ctypes.Structure):
                    _fields_ = [
                        ("hwnd", wintypes.HWND),
                        ("message", wintypes.UINT),
                        ("wParam", wintypes.WPARAM),
                        ("lParam", wintypes.LPARAM),
                        ("time", wintypes.DWORD),
                        ("pt", wintypes.POINT)
                    ]

                msg = MSG.from_address(int(message))
                if msg.message == 0x0084: # WM_NCHITTEST
                    # Screen point from lParam
                    x_pos = ctypes.c_short(msg.lParam & 0xFFFF).value
                    y_pos = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                    local_pt = self.mapFromGlobal(QPoint(x_pos, y_pos))

                    viewport_rect = self.get_board_viewport_rect()
                    # If cursor is inside board viewport (excluding the top drag bar), pass through
                    if viewport_rect.contains(local_pt):
                        # Return HTTRANSPARENT = -1
                        return True, -1
            except Exception:
                pass

        return super().nativeEvent(eventType, message)

    # ---------------- Window Dragging & Resizing ----------------
    def mousePressEvent(self, event: QtGui.QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            pt = event.position().toPoint()
            # Top Drag Bar: QRect(0, 0, self.frame_w, self.header_height)
            header_rect = QRect(0, 0, self.frame_w, self.header_height)
            # Bottom-Right Resize Grip of board viewport:
            grip_rect = QRect(self.frame_w - 22, self.header_height + self.frame_h - 22, 22, 22)

            if grip_rect.contains(pt):
                self.is_resizing_frame = True
                self.drag_start_mouse = event.globalPosition().toPoint()
                self.drag_start_size = (self.frame_w, self.frame_h)
                self.setCursor(QCursor(Qt.CursorShape.SizeFDiagCursor))
            elif header_rect.contains(pt):
                self.is_moving_window = True
                self.drag_start_mouse = event.globalPosition().toPoint()
                self.drag_start_win_pos = self.pos()
                self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent):
        pt = event.position().toPoint()
        grip_rect = QRect(self.frame_w - 22, self.header_height + self.frame_h - 22, 22, 22)

        if self.is_resizing_frame:
            delta = event.globalPosition().toPoint() - self.drag_start_mouse
            # Keep square aspect ratio for Go board
            new_dim = max(260, min(1400, self.drag_start_size[0] + max(delta.x(), delta.y())))
            self.frame_w = new_dim
            self.frame_h = new_dim
            self.resize(self.frame_w + self.sidebar_width, self.frame_h + self.header_height)
            self._save_board_rect()
            self.update()
        elif self.is_moving_window:
            delta = event.globalPosition().toPoint() - self.drag_start_mouse
            self.move(self.drag_start_win_pos + delta)
            self._save_board_rect()
        else:
            if grip_rect.contains(pt):
                self.setCursor(QCursor(Qt.CursorShape.SizeFDiagCursor))
            elif QRect(0, 0, self.frame_w, self.header_height).contains(pt):
                self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))
            else:
                self.unsetCursor()

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent):
        self.is_moving_window = False
        self.is_resizing_frame = False
        self.unsetCursor()
        self._save_board_rect()
        super().mouseReleaseEvent(event)

    def _save_board_rect(self):
        g_rect = self.get_board_global_rect()
        self.cfg.set("board_rect", [g_rect.x(), g_rect.y(), g_rect.width(), g_rect.height()])

    # ---------------- Paint Transparent Board & AI Overlays ----------------
    def paintEvent(self, event: QtGui.QPaintEvent):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        # 1. Paint Top Drag Bar of the Board Viewport
        header_rect = QRect(0, 0, self.frame_w, self.header_height)
        painter.fillRect(header_rect, QColor(25, 25, 38, 235))
        painter.setPen(QColor(0, 210, 255))
        painter.setFont(QFont("Microsoft YaHei", 9, QFont.Weight.Bold))
        painter.drawText(header_rect.adjusted(10, 0, 0, 0),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         "✥ 按住此条拖拽移动棋盘框  |  右下角拖拽缩放")

        # 2. Paint Border of Board Viewport
        vp_rect = self.get_board_viewport_rect()
        border_color = QColor(0, 210, 255, 200) if not self.click_through_enabled else QColor(82, 196, 26, 180)
        pen_border = QPen(border_color, 2)
        painter.setPen(pen_border)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(vp_rect)

        # 3. Paint Resize Grip in Bottom-Right
        grip_x = self.frame_w - 18
        grip_y = self.header_height + self.frame_h - 18
        painter.setPen(QPen(border_color, 2))
        painter.drawLine(grip_x + 12, grip_y + 4, grip_x + 4, grip_y + 12)
        painter.drawLine(grip_x + 14, grip_y + 8, grip_x + 8, grip_y + 14)

        # 4. Calculate 19x19 Grid Coordinates inside Viewport
        m_top = self.spin_top.value() / 100.0
        m_bottom = self.spin_bottom.value() / 100.0
        m_left = self.spin_left.value() / 100.0
        m_right = self.spin_right.value() / 100.0

        grid_pts = self.detector.get_grid_coords(
            self.frame_w, self.frame_h, m_top, m_bottom, m_left, m_right
        )
        cell_size = (self.frame_w * (1.0 - m_left - m_right) + self.frame_h * (1.0 - m_top - m_bottom)) / 36.0

        # 5. Calibration Grid (Green lines)
        if self.show_calibration_grid:
            grid_pen = QPen(QColor(0, 255, 128, 220), 1.2)
            painter.setPen(grid_pen)
            for i in range(19):
                p1 = QPointF(grid_pts[0, i, 0], self.header_height + grid_pts[0, i, 1])
                p2 = QPointF(grid_pts[-1, i, 0], self.header_height + grid_pts[-1, i, 1])
                painter.drawLine(p1, p2)

                p3 = QPointF(grid_pts[i, 0, 0], self.header_height + grid_pts[i, 0, 1])
                p4 = QPointF(grid_pts[i, -1, 0], self.header_height + grid_pts[i, -1, 1])
                painter.drawLine(p3, p4)

            # Star point dots
            painter.setBrush(QBrush(QColor(0, 255, 128)))
            painter.setPen(Qt.PenStyle.NoPen)
            for r in [3, 9, 15]:
                for c in [3, 9, 15]:
                    cx = grid_pts[r, c, 0]
                    cy = self.header_height + grid_pts[r, c, 1]
                    painter.drawEllipse(QPointF(cx, cy), 3, 3)

        # 6. Paint AI Candidate Move Badges Directly on the Board
        if self.ai_moves:
            rank_colors = [
                QColor(24, 144, 255, 240),  # #1 Best move (Vibrant Blue)
                QColor(82, 196, 26, 230),   # #2 (Emerald Green)
                QColor(250, 140, 22, 230),  # #3 (Warm Orange)
                QColor(114, 46, 209, 220),  # #4 (Purple)
            ]
            cand_radius = max(9.0, cell_size * 0.44)

            for idx, m in enumerate(self.ai_moves[:4]):
                coord = BoardDetector.gtp_to_coord(m.get("move"))
                if not coord:
                    continue
                r, c = coord
                px = grid_pts[r, c, 0]
                py = self.header_height + grid_pts[r, c, 1]
                color = rank_colors[min(idx, len(rank_colors) - 1)]

                # Outer Glowing Circle
                painter.setBrush(QBrush(color))
                painter.setPen(QPen(Qt.GlobalColor.white, 2))
                painter.drawEllipse(QPointF(px, py), cand_radius, cand_radius)

                winrate = m.get("winrate", 0.0)
                score_lead = m.get("score_lead", 0.0)
                score_str = f"{score_lead:+.1f}" if abs(score_lead) >= 0.1 else "0"

                painter.setPen(Qt.GlobalColor.white)
                if idx == 0:
                    # Move #1 displays full winrate & score
                    f1 = QFont("Arial", max(8, int(cell_size * 0.28)), QFont.Weight.Bold)
                    painter.setFont(f1)
                    r1 = QRectF(px - cell_size, py - cell_size * 0.46, cell_size * 2, cell_size * 0.45)
                    painter.drawText(r1, Qt.AlignmentFlag.AlignCenter, f"{winrate:.1%}")

                    f2 = QFont("Arial", max(7, int(cell_size * 0.24)), QFont.Weight.Bold)
                    painter.setFont(f2)
                    r2 = QRectF(px - cell_size, py, cell_size * 2, cell_size * 0.42)
                    painter.drawText(r2, Qt.AlignmentFlag.AlignCenter, f"{score_str}目")
                else:
                    # Move #2~4 displays rank and winrate
                    f = QFont("Arial", max(8, int(cell_size * 0.3)), QFont.Weight.Bold)
                    painter.setFont(f)
                    painter.drawText(QRectF(px - cell_size, py - cell_size * 0.45, cell_size * 2, cell_size * 0.45),
                                     Qt.AlignmentFlag.AlignCenter, f"#{idx+1}")

                    f_wr = QFont("Arial", max(7, int(cell_size * 0.24)))
                    painter.setFont(f_wr)
                    painter.drawText(QRectF(px - cell_size, py + 1, cell_size * 2, cell_size * 0.4),
                                     Qt.AlignmentFlag.AlignCenter, f"{winrate:.0%}")

        # 7. Paint Variation Sequence (PV)
        if self.preview_pv:
            for player, r, c, step in self.preview_pv:
                px = grid_pts[r, c, 0]
                py = self.header_height + grid_pts[r, c, 1]
                is_black = (player == "B")

                # Translucent Stone
                stone_r = cell_size * 0.42
                bg_color = QColor(20, 20, 20, 215) if is_black else QColor(245, 245, 245, 225)
                border_c = QColor(255, 255, 255, 200) if is_black else QColor(40, 40, 40, 200)
                painter.setBrush(QBrush(bg_color))
                painter.setPen(QPen(border_c, 1.5))
                painter.drawEllipse(QPointF(px, py), stone_r, stone_r)

                # Step Number
                painter.setPen(Qt.GlobalColor.white if is_black else Qt.GlobalColor.black)
                painter.setFont(QFont("Arial", max(8, int(cell_size * 0.36)), QFont.Weight.Bold))
                painter.drawText(QRectF(px - cell_size/2, py - cell_size/2, cell_size, cell_size),
                                 Qt.AlignmentFlag.AlignCenter, str(step))

    # ---------------- Capture & AI Processing ----------------
    def do_analyze(self):
        """Captures the exact screen region inside the transparent viewport and sends to KataGo."""
        g_rect = self.get_board_global_rect()
        img_rgb = self.capture.grab_rect(g_rect.x(), g_rect.y(), g_rect.width(), g_rect.height())

        if img_rgb is None or img_rgb.size == 0:
            self.lbl_status.setText("截屏失败，请检查屏幕区域")
            return

        m_top = self.spin_top.value() / 100.0
        m_bottom = self.spin_bottom.value() / 100.0
        m_left = self.spin_left.value() / 100.0
        m_right = self.spin_right.value() / 100.0

        board_state, _, _ = self.detector.detect_stones(
            img_rgb, m_top, m_bottom, m_left, m_right
        )
        self.current_board_state = board_state
        self.last_analyzed_state = np.copy(board_state)

        # Submit to KataGo
        initial_stones = self.detector.board_to_initial_stones(board_state)
        # Determine next player
        b_count = np.sum(board_state == 1)
        w_count = np.sum(board_state == 2)
        if b_count == w_count:
            next_p = "B"
        elif b_count == w_count + 1:
            next_p = "W"
        else:
            next_p = "B" if self.radio_b.isChecked() else "W"

        rules = self.cfg.get("rules", "chinese")
        komi = self.cfg.get("komi", 7.5)
        max_visits = self.cfg.get("max_visits", 400)

        self.lbl_status.setText(f"正在分析... (轮到{'黑' if next_p == 'B' else '白'}方)")
        self.katago.query_analysis(
            initial_stones=initial_stones,
            next_player=next_p,
            rules=rules,
            komi=komi,
            max_visits=max_visits
        )

    def on_auto_monitor_tick(self):
        """Checks for board changes periodically."""
        g_rect = self.get_board_global_rect()
        img_rgb = self.capture.grab_rect(g_rect.x(), g_rect.y(), g_rect.width(), g_rect.height())
        if img_rgb is None or img_rgb.size == 0:
            return

        m_top = self.spin_top.value() / 100.0
        m_bottom = self.spin_bottom.value() / 100.0
        m_left = self.spin_left.value() / 100.0
        m_right = self.spin_right.value() / 100.0

        new_state, _, _ = self.detector.detect_stones(img_rgb, m_top, m_bottom, m_left, m_right)
        diff = np.sum(new_state != self.last_analyzed_state)
        if diff > 0:
            self.do_analyze()

    @Slot(dict)
    def on_analysis_ready(self, data):
        self.ai_moves = data.get("moves", [])
        self.ai_winrate = data.get("winrate", 0.5)
        self.ai_score_lead = data.get("score_lead", 0.0)
        self.ai_player = data.get("current_player", "B")
        self.preview_pv = []

        # Convert to Black vs White winrate
        b_wr = self.ai_winrate if self.ai_player == "B" else (1.0 - self.ai_winrate)
        w_wr = 1.0 - b_wr
        self.lbl_winrate.setText(f"胜率: 黑 {b_wr:.1%} / 白 {w_wr:.1%}")
        self.pbar_winrate.setValue(int(round(b_wr * 100)))
        self.pbar_winrate.setFormat(f"黑 {b_wr:.1%} | 白 {w_wr:.1%}")

        score = self.ai_score_lead if self.ai_player == "B" else -self.ai_score_lead
        lead_str = f"黑领先 {score:+.1f}目" if score >= 0 else f"白领先 {-score:.1f}目"
        self.lbl_score_lead.setText(f"形势估算: {lead_str}")

        # Update candidate table
        self.table_moves.setRowCount(0)
        rank_icons = ["🥇 #1", "🥈 #2", "🥉 #3", "#4"]
        for idx, m in enumerate(self.ai_moves[:4]):
            r_idx = self.table_moves.rowCount()
            self.table_moves.insertRow(r_idx)
            icon = rank_icons[idx] if idx < len(rank_icons) else f"#{idx+1}"
            self.table_moves.setItem(r_idx, 0, QTableWidgetItem(icon))
            self.table_moves.setItem(r_idx, 1, QTableWidgetItem(str(m.get("move"))))
            self.table_moves.setItem(r_idx, 2, QTableWidgetItem(f"{m.get('winrate', 0):.1%}"))
            self.table_moves.setItem(r_idx, 3, QTableWidgetItem(f"{m.get('score_lead', 0):+.1f}目"))

        self.lbl_status.setText(f"分析完毕: 推荐 {self.ai_moves[0]['move']}" if self.ai_moves else "分析完毕")
        self.update()

    def on_candidate_clicked(self, item):
        row = item.row()
        if 0 <= row < len(self.ai_moves):
            pv = self.ai_moves[row].get("pv", [])
            self.preview_pv = []
            curr_p = self.ai_player
            step = 1
            for mv in pv[:10]:
                coord = BoardDetector.gtp_to_coord(mv)
                if coord:
                    r, c = coord
                    self.preview_pv.append((curr_p, r, c, step))
                    curr_p = "W" if curr_p == "B" else "B"
                    step += 1
            self.update()

    # ---------------- UI Event Handlers ----------------
    def toggle_calibration_grid(self, checked):
        self.show_calibration_grid = checked
        self.update()

    def toggle_click_through(self, checked):
        self.click_through_enabled = checked
        self.cfg.set("overlay_click_through", checked)
        if checked:
            self.lbl_status.setText("已开启鼠标穿透 (可在游戏棋盘点击下子)")
        else:
            self.lbl_status.setText("已关闭穿透 (可拖拽取景框或缩放)")
        self.update()

    def toggle_auto_monitor(self, checked):
        self.cfg.set("auto_analyze", checked)
        if checked:
            self.monitor_timer.start(self.cfg.get("monitor_interval_ms", 1200))
            self.lbl_status.setText("自动监控对局已开启")
        else:
            self.monitor_timer.stop()
            self.lbl_status.setText("自动监控已暂停")

    def on_color_toggled(self):
        self.cfg.set("my_color", "B" if self.radio_b.isChecked() else "W")

    def on_margin_changed(self):
        self.cfg.set("margin_top", self.spin_top.value() / 100.0)
        self.cfg.set("margin_bottom", self.spin_bottom.value() / 100.0)
        self.cfg.set("margin_left", self.spin_left.value() / 100.0)
        self.cfg.set("margin_right", self.spin_right.value() / 100.0)
        self.update()

    @Slot(str)
    def on_engine_status(self, msg):
        self.lbl_status.setText(msg)

    @Slot(str)
    def on_engine_error(self, err):
        self.lbl_status.setText(f"错误: {err}")

    def closeEvent(self, event):
        self.monitor_timer.stop()
        self.katago.stop()
        event.accept()
