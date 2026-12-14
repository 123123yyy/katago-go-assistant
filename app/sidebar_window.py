import os
import sys

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtCore import Qt, Signal, Slot, QPoint, QRectF
    from PySide6.QtGui import QFont, QColor, QPainter, QLinearGradient, QBrush, QPen
    from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
                                   QLabel, QCheckBox, QRadioButton, QComboBox,
                                   QGroupBox, QTableWidget, QTableWidgetItem,
                                   QHeaderView, QSlider, QFileDialog, QFrame,
                                   QStackedWidget, QButtonGroup)
except ImportError:
    from PyQt6 import QtCore, QtGui, QtWidgets
    from PyQt6.QtCore import Qt, QPoint, QRectF
    from PyQt6.QtCore import pyqtSignal as Signal
    from PyQt6.QtCore import pyqtSlot as Slot
    from PyQt6.QtGui import QFont, QColor, QPainter, QLinearGradient, QBrush, QPen
    from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
                                   QLabel, QCheckBox, QRadioButton, QComboBox,
                                   QGroupBox, QTableWidget, QTableWidgetItem,
                                   QHeaderView, QSlider, QFileDialog, QFrame,
                                   QStackedWidget, QButtonGroup)

from app.sgf_repertoire import (
    MODE_MASTER, MODE_RANK, MODE_CUSTOM,
    MASTER_CONFIGS, MATCH_CONDITIONS, LADDER_RANKS
)


class WinrateCapsule(QWidget):
    """
    Sleek Nordic Dual-Color Winrate Capsule.
    Visualizes Black vs White winrate balance in a high-contrast pill shape.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(16)
        self._black_winrate = 0.50

    def set_winrate(self, black_wr: float):
        self._black_winrate = max(0.01, min(0.99, black_wr))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = self.width()
        h = self.height()
        radius = h / 2.0

        # Background track
        painter.setBrush(QColor("#161a29"))
        painter.setPen(QPen(QColor("#2b3248"), 1))
        painter.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), radius, radius)

        # Black portion (Left)
        split_x = w * self._black_winrate
        grad_b = QLinearGradient(0, 0, split_x, 0)
        grad_b.setColorAt(0.0, QColor("#0d1b2a"))
        grad_b.setColorAt(1.0, QColor("#00bcd4"))

        painter.setBrush(QBrush(grad_b))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.save()
        path_clip = QtGui.QPainterPath()
        path_clip.addRoundedRect(QRectF(1, 1, w - 2, h - 2), radius, radius)
        painter.setClipPath(path_clip)
        painter.drawRect(QRectF(1, 1, split_x - 1, h - 2))

        # White portion (Right)
        grad_w = QLinearGradient(split_x, 0, w, 0)
        grad_w.setColorAt(0.0, QColor("#e2e8f0"))
        grad_w.setColorAt(1.0, QColor("#94a3b8"))
        painter.setBrush(QBrush(grad_w))
        painter.drawRect(QRectF(split_x, 1, w - split_x - 1, h - 2))

        # Glowing divider needle
        painter.setPen(QPen(QColor("#ffffff"), 1.5))
        painter.drawLine(int(split_x), 1, int(split_x), h - 1)
        painter.restore()

class StatusBadgeLabel(QLabel):
    """
    Dramatic status badge with responsive theme highlighting for the sidebar.
    Automatically styles itself based on mode/status keywords (e.g. 🔥反杀 vs 🎭装菜).
    """
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self._apply_theme("default")

    def _apply_theme(self, theme: str):
        if theme == "fire":
            self.setStyleSheet("""
                QLabel {
                    color: #fff1b8;
                    background-color: #5c0f12;
                    border: 1px solid #ff4d4f;
                    border-radius: 4px;
                    padding: 4px 6px;
                    font-size: 11px;
                    font-weight: bold;
                    font-family: "Microsoft YaHei", sans-serif;
                }
            """)
        elif theme == "tease":
            self.setStyleSheet("""
                QLabel {
                    color: #b7eb8f;
                    background-color: #0b2b1d;
                    border: 1px solid #389e0d;
                    border-radius: 4px;
                    padding: 4px 6px;
                    font-size: 11px;
                    font-weight: bold;
                    font-family: "Microsoft YaHei", sans-serif;
                }
            """)
        else:
            self.setStyleSheet("""
                QLabel {
                    color: #00d2ff;
                    background-color: #121826;
                    border: 1px solid #283756;
                    border-radius: 4px;
                    padding: 4px 6px;
                    font-size: 11px;
                    font-weight: 500;
                    font-family: "Microsoft YaHei", sans-serif;
                }
            """)

    def setText(self, text: str):
        super().setText(text)
        if not text:
            return
        if "🔥" in text or "动真格" in text or "掀桌" in text:
            self._apply_theme("fire")
        elif "🎭" in text or "装菜" in text:
            self._apply_theme("tease")
        else:
            self._apply_theme("default")


class SidebarWindow(QWidget):
    """
    Nordic Cyber-Minimalism Sidebar with Three-Mode Architecture:
    - 模式一：【名家对弈】(柯洁/申真谞/李世石，段位严格锁死为职业九段，提供慢棋/快棋/搏杀状态调节)
    - 模式二：【段位陪练】(20k~9d 纯粹段位拟人天梯，无特定名家标签)
    - 模式三：【风格工坊】(实利/战斗/脱先/AI契合度滑块自由微调 + 自定义SGF棋谱导入自学习)
    """
    mode_changed = Signal(str)                  # "master", "rank", "custom"
    master_changed = Signal(str, str, str)      # (master_name, condition_name, rank_code)
    ladder_rank_changed = Signal(str, int)      # (rank_code, visits)
    custom_style_changed = Signal(dict)         # dict with custom style params
    sgf_dir_selected = Signal(str)
    humanized_toggled = Signal(bool)            # 拟人模式开关信号 (仅在段位陪练与风格工坊中可用)
    komi_changed = Signal(float)                # 贴目规则变更信号 (7.5, 0.0, 6.5, 0.5)

    snip_requested = Signal()
    inspect_requested = Signal()
    review_requested = Signal()                 # 打开 AI 深度复盘系统
    click_through_toggled = Signal(bool)
    my_color_changed = Signal(str)              # "B" or "W"
    turn_toggle_requested = Signal()            # Toggle between My Turn & Opponent Thinking
    refresh_requested = Signal()                # Re-scan board
    candidate_clicked = Signal(int)             # table row
    grid_toggled = Signal(bool)
    global_space_toggled = Signal(bool)
    auto_play_toggled = Signal(bool)            # 自动落子开关信号
    one_shot_play_requested = Signal(int)       # 一键单步代下信号 (携带选点序号)
    window_closed = Signal()

    # Legacy signals for backwards compatibility
    style_changed = Signal(str)
    rank_changed = Signal(str)
    visits_changed = Signal(int)
    human_weight_changed = Signal(float)

    def __init__(self, width=260):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setFixedWidth(width)
        self._my_color = "B"
        self._current_state = "MY_TURN"
        self._active_mode = MODE_MASTER
        self._drag_pos = None

        self._init_ui()
        self._apply_style()

    def _init_ui(self):
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(8, 7, 8, 7)
        self.main_layout.setSpacing(5)

        # 1. Header (Logo + Min + Close)
        h_top = QHBoxLayout()
        h_top.setSpacing(4)

        lbl_logo = QLabel("KataGo")
        lbl_logo.setStyleSheet("font-weight: 900; font-size: 13px; color: #00e5ff; letter-spacing: 0.5px;")
        h_top.addWidget(lbl_logo)

        self.lbl_mode_badge = QLabel("名家")
        self.lbl_mode_badge.setStyleSheet("""
            QLabel {
                background-color: #1a2736;
                color: #00e5ff;
                border: 1px solid #00a8cc;
                border-radius: 3px;
                padding: 1px 4px;
                font-size: 10px;
                font-weight: bold;
            }
        """)
        h_top.addWidget(self.lbl_mode_badge)

        h_top.addStretch()

        self.btn_review = QPushButton("📊 AI复盘")
        self.btn_review.setFixedHeight(20)
        self.btn_review.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_review.setToolTip("打开独立专业 AI 对局复盘分析工作台")
        self.btn_review.setStyleSheet("""
            QPushButton {
                background-color: #26193d;
                color: #d3adf7;
                border: 1px solid #722ed1;
                border-radius: 3px;
                padding: 1px 7px;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #391085;
                color: #ffffff;
                border-color: #9254de;
            }
        """)
        self.btn_review.clicked.connect(self.review_requested.emit)
        h_top.addWidget(self.btn_review)

        btn_min = QPushButton("－")
        btn_min.setFixedSize(20, 20)
        btn_min.setStyleSheet("QPushButton { border: none; color: #8892b0; font-size: 13px; font-weight: bold; background: transparent; } QPushButton:hover { color: #fff; background: #2d3748; border-radius: 3px; }")
        btn_min.clicked.connect(self.showMinimized)
        h_top.addWidget(btn_min)

        btn_close = QPushButton("✕")
        btn_close.setFixedSize(20, 20)
        btn_close.setStyleSheet("QPushButton { border: none; color: #8892b0; font-size: 11px; font-weight: bold; background: transparent; } QPushButton:hover { background-color: #e53e3e; color: #fff; border-radius: 3px; }")
        btn_close.clicked.connect(self.close)
        h_top.addWidget(btn_close)

        self.main_layout.addLayout(h_top)

        # 2. Three-Mode Segmented Selector (名家棋风 | 段位陪练 | 风格工坊)
        h_tabs = QHBoxLayout()
        h_tabs.setSpacing(2)

        self.mode_group = QButtonGroup(self)
        self.btn_mode_master = QPushButton("名家棋风")
        self.btn_mode_rank = QPushButton("段位陪练")
        self.btn_mode_custom = QPushButton("风格工坊")

        for i, btn in enumerate([self.btn_mode_master, self.btn_mode_rank, self.btn_mode_custom]):
            btn.setCheckable(True)
            btn.setFixedHeight(23)
            self.mode_group.addButton(btn, i)
            h_tabs.addWidget(btn, stretch=1)

        self.btn_mode_master.setChecked(True)
        self.mode_group.buttonClicked.connect(self._on_mode_tab_clicked)
        self.main_layout.addLayout(h_tabs)

        # 3. Stacked Panel for the 3 modes
        self.mode_stack = QStackedWidget()

        # Panel 1: Master Mode (名家对弈)
        self.panel_master = self._create_master_panel()
        self.mode_stack.addWidget(self.panel_master)

        # Panel 2: Rank Mode (段位陪练)
        self.panel_rank = self._create_rank_panel()
        self.mode_stack.addWidget(self.panel_rank)

        # Panel 3: Custom Mode (风格工坊)
        self.panel_custom = self._create_custom_panel()
        self.mode_stack.addWidget(self.panel_custom)

        self.main_layout.addWidget(self.mode_stack)

        # 4. Main Tool Actions (🎯 框选 | 🔍 局势 | ⚡ 刷新) - 局中专属工具
        h_actions = QHBoxLayout()
        h_actions.setSpacing(4)

        btn_snip = QPushButton("🎯 框选")
        btn_snip.setFixedHeight(26)
        btn_snip.setStyleSheet("""
            QPushButton {
                background-color: #16263d;
                color: #40a9ff;
                border: 1px solid #20456e;
                border-radius: 4px;
                font-weight: bold;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #20456e;
                color: #ffffff;
            }
        """)
        btn_snip.clicked.connect(self.snip_requested.emit)
        h_actions.addWidget(btn_snip, stretch=1)

        btn_inspect = QPushButton("🔍 局势")
        btn_inspect.setFixedHeight(26)
        btn_inspect.setStyleSheet("""
            QPushButton {
                background-color: #1a233a;
                color: #00e5ff;
                border: 1px solid #00a8cc;
                border-radius: 4px;
                font-weight: bold;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #153e50;
                color: #ffffff;
            }
        """)
        btn_inspect.clicked.connect(self.inspect_requested.emit)
        h_actions.addWidget(btn_inspect, stretch=1)

        btn_refresh = QPushButton("⚡ 刷新")
        btn_refresh.setFixedHeight(26)
        btn_refresh.setStyleSheet("""
            QPushButton {
                background-color: #161a29;
                color: #a0aec0;
                border: 1px solid #323b54;
                border-radius: 4px;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #252c42;
                color: #ffffff;
            }
        """)
        btn_refresh.clicked.connect(self.refresh_requested.emit)
        h_actions.addWidget(btn_refresh, stretch=1)

        self.btn_auto_play = QPushButton("🤖 自动")
        self.btn_auto_play.setCheckable(True)
        self.btn_auto_play.setChecked(False)
        self.btn_auto_play.setFixedHeight(26)
        self.btn_auto_play.setToolTip("开启全自动拟人托管落子 (或快捷键 F8 / Ctrl+空格 单步一键代下)")
        self._update_auto_play_btn_style(False)
        self.btn_auto_play.toggled.connect(self._on_auto_play_btn_toggled)
        h_actions.addWidget(self.btn_auto_play, stretch=1)

        self.main_layout.addLayout(h_actions)

        # 5. Turn Breathing Button
        self.btn_master_turn = QPushButton()
        self.btn_master_turn.setFixedHeight(38)
        self.btn_master_turn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_master_turn.clicked.connect(self.turn_toggle_requested.emit)
        self.main_layout.addWidget(self.btn_master_turn)

        # 6. Evaluation & Situation Card
        grp_eval = QGroupBox("对局评估")
        v_eval = QVBoxLayout(grp_eval)
        v_eval.setSpacing(3)
        v_eval.setContentsMargins(6, 4, 6, 5)

        h_eval_txt = QHBoxLayout()
        self.lbl_winrate = QLabel("胜率 50.0%")
        self.lbl_winrate.setStyleSheet("font-weight: 800; font-size: 13px; color: #52c41a;")
        h_eval_txt.addWidget(self.lbl_winrate)

        h_eval_txt.addStretch()

        self.lbl_score_lead = QLabel("均势")
        self.lbl_score_lead.setStyleSheet("font-weight: bold; font-size: 11px; color: #ffa940;")
        h_eval_txt.addWidget(self.lbl_score_lead)
        v_eval.addLayout(h_eval_txt)

        self.capsule_winrate = WinrateCapsule()
        v_eval.addWidget(self.capsule_winrate)

        h_sub_stat = QHBoxLayout()
        self.lbl_stone_count = QLabel("⚫ 0   ⚪ 0")
        self.lbl_stone_count.setStyleSheet("color: #a0aec0; font-size: 10px; font-weight: bold;")
        h_sub_stat.addWidget(self.lbl_stone_count)

        h_sub_stat.addStretch()

        self.lbl_ko_status = QLabel("劫争: 无")
        self.lbl_ko_status.setStyleSheet("color: #718096; font-size: 10px;")
        h_sub_stat.addWidget(self.lbl_ko_status)
        v_eval.addLayout(h_sub_stat)

        # Komi / Match Rules Dropdown inside Evaluation Card
        h_komi_row = QHBoxLayout()
        h_komi_row.setSpacing(4)
        lbl_k_tag = QLabel("规则贴目:")
        lbl_k_tag.setStyleSheet("color: #718096; font-size: 10px; font-weight: bold;")
        h_komi_row.addWidget(lbl_k_tag)

        self.combo_komi = QComboBox()
        self.combo_komi.addItem("中国 7.5目 (互先)", 7.5)
        self.combo_komi.addItem("野狐让先 0.0目 (8段打7段等)", 0.0)
        self.combo_komi.addItem("日韩 6.5目 (弈城/日韩)", 6.5)
        self.combo_komi.addItem("无和让先 0.5目 (贴半目)", 0.5)
        self.combo_komi.setFixedHeight(21)
        self.combo_komi.setToolTip("选择当前对局平台的贴目规则：\n- 7.5目：中国规则/野狐同段互先\n- 0.0目：野狐8段打7段等让先局 (无贴目)\n- 6.5目：日韩规则/弈城互先")
        self.combo_komi.setStyleSheet("""
            QComboBox {
                background-color: #121826;
                color: #00e5ff;
                border: 1px solid #20456e;
                border-radius: 3px;
                padding: 1px 4px;
                font-size: 10px;
                font-weight: bold;
            }
            QComboBox:hover {
                border-color: #00e5ff;
            }
        """)
        self.combo_komi.currentIndexChanged.connect(self._on_komi_changed)
        h_komi_row.addWidget(self.combo_komi, stretch=1)
        v_eval.addLayout(h_komi_row)

        self.main_layout.addWidget(grp_eval)

        # 7. Candidate Moves Table
        grp_moves = QGroupBox("推荐选点")
        v_moves = QVBoxLayout(grp_moves)
        v_moves.setContentsMargins(3, 3, 3, 3)

        self.table_moves = QTableWidget(0, 5)
        self.table_moves.setHorizontalHeaderLabels(["#", "选点", "人选", "胜率", "目数"])
        hh = self.table_moves.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table_moves.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_moves.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table_moves.itemClicked.connect(lambda item: self.candidate_clicked.emit(item.row()))
        self.table_moves.cellDoubleClicked.connect(lambda r, c: self.one_shot_play_requested.emit(r))
        self.table_moves.setToolTip("单击预览变化图，双击一键代下当前选点 (快捷键 F8 / Ctrl+空格)")
        self.table_moves.setFixedHeight(95)
        v_moves.addWidget(self.table_moves)
        self.main_layout.addWidget(grp_moves)

        # 8. Bottom Options (我执颜色 + 微调模式 + 全局快捷键)
        h_bottom = QHBoxLayout()
        h_bottom.setSpacing(4)
        h_bottom.addWidget(QLabel("执:"))
        self.radio_my_b = QRadioButton("黑●")
        self.radio_my_w = QRadioButton("白○")
        self.radio_my_b.setChecked(True)
        self.radio_my_b.toggled.connect(self._on_my_color_toggled)
        h_bottom.addWidget(self.radio_my_b)
        h_bottom.addWidget(self.radio_my_w)
        h_bottom.addStretch()

        self.btn_unlock_adjust = QPushButton("微调")
        self.btn_unlock_adjust.setCheckable(True)
        self.btn_unlock_adjust.setChecked(False)
        self.btn_unlock_adjust.setFixedHeight(19)
        self.btn_unlock_adjust.setStyleSheet("""
            QPushButton {
                font-size: 10px;
                color: #a0aec0;
                background-color: #161a29;
                border: 1px solid #323b54;
                border-radius: 3px;
                padding: 1px 4px;
            }
            QPushButton:checked {
                color: #00e5ff;
                border-color: #00e5ff;
                background-color: #142a42;
                font-weight: bold;
            }
        """)
        self.btn_unlock_adjust.toggled.connect(self._on_unlock_adjust_toggled)
        h_bottom.addWidget(self.btn_unlock_adjust)
        self.main_layout.addLayout(h_bottom)

        h_opts = QHBoxLayout()
        self.chk_global_space = QCheckBox("全局空格键")
        self.chk_global_space.setChecked(True)
        self.chk_global_space.toggled.connect(self.global_space_toggled.emit)
        h_opts.addWidget(self.chk_global_space)

        self.chk_grid = QCheckBox("辅助绿线")
        self.chk_grid.toggled.connect(self.grid_toggled.emit)
        h_opts.addWidget(self.chk_grid)
        self.main_layout.addLayout(h_opts)

        # Dramatic Status Banner Label
        self.lbl_status = StatusBadgeLabel("就绪 · 等待对局")
        self.lbl_status.setVisible(True)
        self.main_layout.addWidget(self.lbl_status)

        self.set_turn_state("MY_TURN", self._my_color)

    # --------------------------------------------------------------------------
    # Panel 1: Master Mode (名家对弈)
    # --------------------------------------------------------------------------
    def _create_master_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("ModePanel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(6, 5, 6, 5)
        v.setSpacing(4)

        # Master & Condition Dropdowns
        h_top = QHBoxLayout()
        h_top.setSpacing(4)

        self.combo_master = QComboBox()
        for name in MASTER_CONFIGS.keys():
            self.combo_master.addItem(name, name)
        self.combo_master.setFixedWidth(78)
        self.combo_master.currentIndexChanged.connect(self._on_master_changed)
        h_top.addWidget(self.combo_master)

        self.combo_condition = QComboBox()
        for cond in MATCH_CONDITIONS.keys():
            self.combo_condition.addItem(cond, cond)
        self.combo_condition.currentIndexChanged.connect(self._on_master_changed)
        h_top.addWidget(self.combo_condition)

        v.addLayout(h_top)

        # Rank Selection: Scalable Master Style from 20k to 9d (名家降段指导棋)
        h_rank = QHBoxLayout()
        lbl_r_title = QLabel("段位:")
        lbl_r_title.setStyleSheet("color: #718096; font-size: 10px;")
        h_rank.addWidget(lbl_r_title)

        self.combo_master_rank = QComboBox()
        for cfg in reversed(LADDER_RANKS):
            if cfg.code == "rank_9d":
                label_str = "职业九段 (完整体)"
            elif "段" in cfg.desc:
                label_str = f"{cfg.desc} (指导棋)"
            else:
                label_str = f"{cfg.label}·{cfg.desc} (级位指导)"
            self.combo_master_rank.addItem(label_str, cfg.code)

        idx_9d = self.combo_master_rank.findData("rank_9d")
        if idx_9d >= 0:
            self.combo_master_rank.setCurrentIndex(idx_9d)
        self.combo_master_rank.currentIndexChanged.connect(self._on_master_changed)
        h_rank.addWidget(self.combo_master_rank, stretch=1)

        self.lbl_master_sgf_stat = QLabel("黑171|白146局")
        self.lbl_master_sgf_stat.setStyleSheet("color: #52c41a; font-size: 10px; font-weight: bold;")
        self.lbl_master_sgf_stat.setToolTip("实战棋谱: 执黑 171 局 | 执白 146 局 (黑白严格分立定式库)")
        h_rank.addWidget(self.lbl_master_sgf_stat)

        v.addLayout(h_rank)

        # Style description
        self.lbl_master_desc = QLabel(MASTER_CONFIGS["柯洁"].description)
        self.lbl_master_desc.setStyleSheet("color: #a0aec0; font-size: 10px; font-style: italic;")
        self.lbl_master_desc.setWordWrap(True)
        v.addWidget(self.lbl_master_desc)

        return panel

    # --------------------------------------------------------------------------
    # Panel 2: Rank Mode (段位陪练)
    # --------------------------------------------------------------------------
    def _create_rank_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("ModePanel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(6, 5, 6, 5)
        v.setSpacing(4)

        h_title = QHBoxLayout()
        h_title.addWidget(QLabel("对弈梯队:"))
        self.lbl_ladder_rank = QLabel("业余3段 (rank_3d)")
        self.lbl_ladder_rank.setStyleSheet("color: #52c41a; font-weight: bold; font-size: 10px;")
        h_title.addStretch()
        h_title.addWidget(self.lbl_ladder_rank)
        v.addLayout(h_title)

        # 20k ~ 9d slider
        self.slider_ladder_rank = QSlider(Qt.Orientation.Horizontal)
        self.slider_ladder_rank.setRange(0, len(LADDER_RANKS) - 1)
        self.slider_ladder_rank.setValue(7)  # default rank_3d
        self.slider_ladder_rank.valueChanged.connect(self._on_ladder_slider_changed)
        v.addWidget(self.slider_ladder_rank)

        h_sub = QHBoxLayout()
        lbl_hint = QLabel("纯粹人类段位梯队，无名家偏置")
        lbl_hint.setStyleSheet("color: #718096; font-size: 9px;")
        h_sub.addWidget(lbl_hint)
        h_sub.addStretch()
        self.lbl_ladder_visits = QLabel("算力 380")
        self.lbl_ladder_visits.setStyleSheet("color: #ffa940; font-size: 9px;")
        h_sub.addWidget(self.lbl_ladder_visits)
        v.addLayout(h_sub)

        # 官方 HumanSL 权重状态标识
        h_hum = QHBoxLayout()
        lbl_dual_badge = QLabel("⚡ HumanSL 段位预测 · 超人胜率推演")
        lbl_dual_badge.setStyleSheet("""
            QLabel {
                color: #52c41a;
                font-size: 9px;
                font-weight: bold;
                background-color: #14241a;
                border: 1px solid #234d28;
                border-radius: 3px;
                padding: 2px 4px;
            }
        """)
        lbl_dual_badge.setToolTip("段位选点完全预测对应段位的人类偏好，胜率目数由超人KataGo全算力评估")
        h_hum.addWidget(lbl_dual_badge)
        v.addLayout(h_hum)

        return panel

    # --------------------------------------------------------------------------
    # Panel 3: Custom Mode (风格工坊)
    # --------------------------------------------------------------------------
    def _create_custom_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("ModePanel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(6, 5, 6, 5)
        v.setSpacing(3)

        # Rank selector
        h_rk = QHBoxLayout()
        h_rk.addWidget(QLabel("基础水平:"))
        self.combo_custom_rank = QComboBox()
        for cfg in LADDER_RANKS:
            self.combo_custom_rank.addItem(f"{cfg.label} ({cfg.desc})", cfg.code)
        self.combo_custom_rank.setCurrentIndex(len(LADDER_RANKS) - 1)  # 9d default
        self.combo_custom_rank.currentIndexChanged.connect(self._on_custom_controls_changed)
        h_rk.addWidget(self.combo_custom_rank)
        v.addLayout(h_rk)

        # Style Sliders: Territory, Combat, Tenuki
        # 1. Territory Slider (实利 ⟷ 外势)
        h_s1 = QHBoxLayout()
        h_s1.addWidget(QLabel("实利/外势:"))
        self.lbl_v_terr = QLabel("1.0")
        self.lbl_v_terr.setStyleSheet("color: #00e5ff; font-weight: bold; font-size: 9px;")
        h_s1.addStretch()
        h_s1.addWidget(self.lbl_v_terr)
        v.addLayout(h_s1)

        self.slider_terr = QSlider(Qt.Orientation.Horizontal)
        self.slider_terr.setRange(60, 140)
        self.slider_terr.setValue(100)
        self.slider_terr.valueChanged.connect(self._on_custom_controls_changed)
        v.addWidget(self.slider_terr)

        # 2. Combat Slider (稳健 ⟷ 战斗)
        h_s2 = QHBoxLayout()
        h_s2.addWidget(QLabel("稳健/战斗:"))
        self.lbl_v_comb = QLabel("1.0")
        self.lbl_v_comb.setStyleSheet("color: #ff4d4f; font-weight: bold; font-size: 9px;")
        h_s2.addStretch()
        h_s2.addWidget(self.lbl_v_comb)
        v.addLayout(h_s2)

        self.slider_comb = QSlider(Qt.Orientation.Horizontal)
        self.slider_comb.setRange(60, 140)
        self.slider_comb.setValue(100)
        self.slider_comb.valueChanged.connect(self._on_custom_controls_changed)
        v.addWidget(self.slider_comb)

        # KataGo Open-source Advanced Parameters
        self.btn_toggle_adv = QPushButton("⚙️ KataGo内核参数 ▼")
        self.btn_toggle_adv.setCheckable(True)
        self.btn_toggle_adv.setChecked(False)
        self.btn_toggle_adv.setFixedHeight(18)
        self.btn_toggle_adv.setStyleSheet("""
            QPushButton {
                font-size: 9px;
                color: #8892b0;
                background-color: #141926;
                border: 1px solid #232d42;
                border-radius: 3px;
                padding: 1px 4px;
            }
            QPushButton:checked {
                color: #00e5ff;
                border-color: #00e5ff;
                background-color: #142838;
            }
        """)
        v.addWidget(self.btn_toggle_adv)

        self.frame_adv = QFrame()
        self.frame_adv.setVisible(False)
        self.btn_toggle_adv.toggled.connect(self.frame_adv.setVisible)
        v_adv = QVBoxLayout(self.frame_adv)
        v_adv.setContentsMargins(0, 2, 0, 2)
        v_adv.setSpacing(3)

        # 1. PDA: playoutDoublingAdvantage (-1.5 ~ +1.5)
        h_pda = QHBoxLayout()
        h_pda.addWidget(QLabel("劣势搏杀(PDA):"))
        self.lbl_v_pda = QLabel("0.00")
        self.lbl_v_pda.setStyleSheet("color: #00e5ff; font-weight: bold; font-size: 9px;")
        h_pda.addStretch()
        h_pda.addWidget(self.lbl_v_pda)
        v_adv.addLayout(h_pda)

        self.slider_pda = QSlider(Qt.Orientation.Horizontal)
        self.slider_pda.setRange(-150, 150)
        self.slider_pda.setValue(0)
        self.slider_pda.valueChanged.connect(self._on_custom_controls_changed)
        v_adv.addWidget(self.slider_pda)

        # 2. staticScoreUtilityFactor (0.0 ~ 1.0)
        h_scf = QHBoxLayout()
        h_scf.addWidget(QLabel("实利贪婪(ScoreF):"))
        self.lbl_v_scf = QLabel("0.30")
        self.lbl_v_scf.setStyleSheet("color: #ffa940; font-weight: bold; font-size: 9px;")
        h_scf.addStretch()
        h_scf.addWidget(self.lbl_v_scf)
        v_adv.addLayout(h_scf)

        self.slider_scf = QSlider(Qt.Orientation.Horizontal)
        self.slider_scf.setRange(0, 100)
        self.slider_scf.setValue(30)
        self.slider_scf.valueChanged.connect(self._on_custom_controls_changed)
        v_adv.addWidget(self.slider_scf)

        # 3. wideRootNoise (0.0 ~ 0.20)
        h_noi = QHBoxLayout()
        h_noi.addWidget(QLabel("新手发散(Noise):"))
        self.lbl_v_noi = QLabel("0.04")
        self.lbl_v_noi.setStyleSheet("color: #52c41a; font-weight: bold; font-size: 9px;")
        h_noi.addStretch()
        h_noi.addWidget(self.lbl_v_noi)
        v_adv.addLayout(h_noi)

        self.slider_noi = QSlider(Qt.Orientation.Horizontal)
        self.slider_noi.setRange(0, 20)
        self.slider_noi.setValue(4)
        self.slider_noi.valueChanged.connect(self._on_custom_controls_changed)
        v_adv.addWidget(self.slider_noi)

        # 4. cpuctExploration (0.50 ~ 2.00)
        h_cpu = QHBoxLayout()
        h_cpu.addWidget(QLabel("搜索广度(CPUCT):"))
        self.lbl_v_cpu = QLabel("1.00")
        self.lbl_v_cpu.setStyleSheet("color: #b37feb; font-weight: bold; font-size: 9px;")
        h_cpu.addStretch()
        h_cpu.addWidget(self.lbl_v_cpu)
        v_adv.addLayout(h_cpu)

        self.slider_cpu = QSlider(Qt.Orientation.Horizontal)
        self.slider_cpu.setRange(50, 200)
        self.slider_cpu.setValue(100)
        self.slider_cpu.valueChanged.connect(self._on_custom_controls_changed)
        v_adv.addWidget(self.slider_cpu)

        # 5. rootPolicyTemperature (0.50 ~ 1.80)
        h_tmp = QHBoxLayout()
        h_tmp.addWidget(QLabel("策略平滑(Temp):"))
        self.lbl_v_tmp = QLabel("1.00")
        self.lbl_v_tmp.setStyleSheet("color: #ff85c0; font-weight: bold; font-size: 9px;")
        h_tmp.addStretch()
        h_tmp.addWidget(self.lbl_v_tmp)
        v_adv.addLayout(h_tmp)

        self.slider_tmp = QSlider(Qt.Orientation.Horizontal)
        self.slider_tmp.setRange(50, 180)
        self.slider_tmp.setValue(100)
        self.slider_tmp.valueChanged.connect(self._on_custom_controls_changed)
        v_adv.addWidget(self.slider_tmp)

        v.addWidget(self.frame_adv)

        # Custom SGF Repertoire Import
        h_sgf = QHBoxLayout()
        self.lbl_custom_sgf = QLabel("自定棋谱: 默认")
        self.lbl_custom_sgf.setStyleSheet("color: #718096; font-size: 9px;")
        h_sgf.addWidget(self.lbl_custom_sgf, stretch=1)

        btn_browse_sgf = QPushButton("📁 导入")
        btn_browse_sgf.setFixedHeight(18)
        btn_browse_sgf.setStyleSheet("""
            QPushButton {
                font-size: 9px;
                background-color: #1a2236;
                color: #63b3ed;
                border: 1px solid #2b4365;
                border-radius: 3px;
                padding: 1px 4px;
            }
            QPushButton:hover {
                background-color: #2b4365;
                color: #ffffff;
            }
        """)
        btn_browse_sgf.clicked.connect(self._on_browse_sgf_clicked)
        h_sgf.addWidget(btn_browse_sgf)
        v.addLayout(h_sgf)

        # 拟人复选框 (风格工坊专用，默认不勾选)
        h_hum_custom = QHBoxLayout()
        self.chk_humanized_custom = QCheckBox("拟人")
        self.chk_humanized_custom.setStyleSheet("""
            QCheckBox {
                color: #00e5ff;
                font-size: 10px;
                font-weight: bold;
            }
        """)
        self.chk_humanized_custom.setToolTip("开启拟人模式：结合 HumanSL 网络，模拟人类选点概率分布与恶手离散度，避免 AI 超人痕迹")
        self.chk_humanized_custom.toggled.connect(self._on_humanized_toggled_from_custom)
        h_hum_custom.addWidget(self.chk_humanized_custom)
        h_hum_custom.addStretch()
        v.addLayout(h_hum_custom)

        return panel

    # --------------------------------------------------------------------------
    # Stylesheet
    # --------------------------------------------------------------------------
    def _apply_style(self):
        self.setStyleSheet("""
            QWidget {
                background-color: #0f111a;
                color: #e2e8f0;
                font-family: 'Segoe UI', 'Microsoft YaHei', sans-serif;
                font-size: 11px;
            }
            QFrame#ModePanel {
                background-color: #141724;
                border: 1px solid #23283c;
                border-radius: 5px;
            }
            QPushButton {
                background-color: #161a29;
                color: #8892b0;
                border: 1px solid #252b3e;
                border-radius: 3px;
                font-weight: bold;
                font-size: 10px;
            }
            QPushButton:checked {
                background-color: #1c263d;
                color: #00e5ff;
                border: 1px solid #00a8cc;
            }
            QPushButton:hover {
                color: #ffffff;
                border-color: #3b4764;
            }
            QComboBox {
                background-color: #161a29;
                color: #e2e8f0;
                border: 1px solid #252b3e;
                border-radius: 3px;
                padding: 1px 4px;
                font-size: 10px;
            }
            QComboBox QAbstractItemView {
                background-color: #141724;
                color: #e2e8f0;
                selection-background-color: #2b354f;
                border: 1px solid #2e3852;
            }
            QGroupBox {
                border: 1px solid #1f2438;
                border-radius: 5px;
                margin-top: 5px;
                padding-top: 4px;
                font-weight: bold;
                color: #00e5ff;
                font-size: 10px;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 6px;
                padding: 0 3px;
            }
            QTableWidget {
                background-color: #0a0c13;
                gridline-color: #171b2a;
                border: 1px solid #1f2438;
                border-radius: 4px;
            }
            QHeaderView::section {
                background-color: #141724;
                color: #718096;
                border: none;
                font-size: 9px;
                font-weight: bold;
                padding: 2px;
            }
            QCheckBox, QRadioButton {
                color: #cbd5e0;
                font-size: 10px;
            }
            QSlider::groove:horizontal {
                height: 3px;
                background: #1e2438;
                border-radius: 1px;
            }
            QSlider::sub-page:horizontal {
                background: #00e5ff;
                border-radius: 1px;
            }
            QSlider::handle:horizontal {
                background: #e2e8f0;
                width: 10px;
                margin-top: -4px;
                margin-bottom: -4px;
                border-radius: 5px;
            }
        """)

    # --------------------------------------------------------------------------
    # Event Handlers & Signal Dispatchers
    # --------------------------------------------------------------------------
    def _on_mode_tab_clicked(self, btn):
        idx = self.mode_group.id(btn)
        self.mode_stack.setCurrentIndex(idx)
        modes = [MODE_MASTER, MODE_RANK, MODE_CUSTOM]
        self._active_mode = modes[idx]

        badges = ["名家", "段位", "工坊"]
        self.lbl_mode_badge.setText(badges[idx])

        self.mode_changed.emit(self._active_mode)
        self.adjustSize()

    def _on_master_changed(self):
        master_name = self.combo_master.currentData()
        condition_name = self.combo_condition.currentData()
        master_rank = self.combo_master_rank.currentData() if hasattr(self, "combo_master_rank") else "rank_9d"

        # Update description label
        if master_name in MASTER_CONFIGS:
            self.lbl_master_desc.setText(MASTER_CONFIGS[master_name].description)

        self.master_changed.emit(master_name, condition_name, master_rank)
        # Legacy compatibility signal
        self.style_changed.emit(master_name)

    def _on_ladder_slider_changed(self, val):
        cfg = LADDER_RANKS[val]
        self.lbl_ladder_rank.setText(f"{cfg.label} · {cfg.desc}")
        self.lbl_ladder_visits.setText(f"算力 {cfg.visits}")
        self.ladder_rank_changed.emit(cfg.code, cfg.visits)
        # Legacy compatibility
        self.rank_changed.emit(cfg.code)
        self.visits_changed.emit(cfg.visits)

    def _on_humanized_toggled_from_rank(self, checked: bool):
        if hasattr(self, "chk_humanized_custom"):
            self.chk_humanized_custom.blockSignals(True)
            self.chk_humanized_custom.setChecked(checked)
            self.chk_humanized_custom.blockSignals(False)
        self.humanized_toggled.emit(checked)

    def _on_humanized_toggled_from_custom(self, checked: bool):
        if hasattr(self, "chk_humanized_rank"):
            self.chk_humanized_rank.blockSignals(True)
            self.chk_humanized_rank.setChecked(checked)
            self.chk_humanized_rank.blockSignals(False)
        self.humanized_toggled.emit(checked)

    def set_humanized(self, enabled: bool):
        if hasattr(self, "chk_humanized_rank"):
            self.chk_humanized_rank.blockSignals(True)
            self.chk_humanized_rank.setChecked(enabled)
            self.chk_humanized_rank.blockSignals(False)
        if hasattr(self, "chk_humanized_custom"):
            self.chk_humanized_custom.blockSignals(True)
            self.chk_humanized_custom.setChecked(enabled)
            self.chk_humanized_custom.blockSignals(False)

    def is_humanized(self) -> bool:
        if self._active_mode == MODE_CUSTOM and hasattr(self, "chk_humanized_custom"):
            return self.chk_humanized_custom.isChecked()
        return False

    def _on_auto_play_btn_toggled(self, checked: bool):
        self._update_auto_play_btn_style(checked)
        self.auto_play_toggled.emit(checked)

    def _update_auto_play_btn_style(self, checked: bool):
        if hasattr(self, "btn_auto_play"):
            if checked:
                self.btn_auto_play.setText("🤖 自动开")
                self.btn_auto_play.setStyleSheet("""
                    QPushButton {
                        background-color: #143820;
                        color: #52c41a;
                        border: 1px solid #27ae60;
                        border-radius: 4px;
                        font-weight: bold;
                        font-size: 11px;
                    }
                    QPushButton:hover {
                        background-color: #1b4d2c;
                        color: #ffffff;
                    }
                """)
            else:
                self.btn_auto_play.setText("🤖 自动")
                self.btn_auto_play.setStyleSheet("""
                    QPushButton {
                        background-color: #161a29;
                        color: #a0aec0;
                        border: 1px solid #323b54;
                        border-radius: 4px;
                        font-size: 11px;
                    }
                    QPushButton:hover {
                        background-color: #252c42;
                        color: #ffffff;
                    }
                """)

    def set_auto_play(self, enabled: bool):
        if hasattr(self, "btn_auto_play"):
            self.btn_auto_play.blockSignals(True)
            self.btn_auto_play.setChecked(enabled)
            self._update_auto_play_btn_style(enabled)
            self.btn_auto_play.blockSignals(False)

    def is_auto_play(self) -> bool:
        if hasattr(self, "btn_auto_play"):
            return self.btn_auto_play.isChecked()
        return False

    def _on_custom_controls_changed(self):
        rk_code = self.combo_custom_rank.currentData()
        terr = self.slider_terr.value() / 100.0
        comb = self.slider_comb.value() / 100.0
        pda = self.slider_pda.value() / 100.0
        score_f = self.slider_scf.value() / 100.0
        noise = self.slider_noi.value() / 100.0
        cpuct = self.slider_cpu.value() / 100.0
        temp = self.slider_tmp.value() / 100.0

        self.lbl_v_terr.setText(f"{terr:.2f}")
        self.lbl_v_comb.setText(f"{comb:.2f}")
        self.lbl_v_pda.setText(f"{pda:+.2f}")
        self.lbl_v_scf.setText(f"{score_f:.2f}")
        self.lbl_v_noi.setText(f"{noise:.2f}")
        self.lbl_v_cpu.setText(f"{cpuct:.2f}")
        self.lbl_v_tmp.setText(f"{temp:.2f}")

        data = {
            "rank": rk_code,
            "territory": terr,
            "combat": comb,
            "pda": pda,
            "static_score": score_f,
            "root_noise": noise,
            "cpuct": cpuct,
            "policy_temp": temp,
            "tenuki": 1.0,
            "ai_match": 1.0
        }
        self.custom_style_changed.emit(data)

    def _on_browse_sgf_clicked(self):
        dir_path = QFileDialog.getExistingDirectory(self, "选择自定义 SGF 棋谱目录")
        if dir_path:
            folder_name = os.path.basename(dir_path) or dir_path
            self.lbl_custom_sgf.setText(f"谱库: {folder_name[:12]}")
            self.sgf_dir_selected.emit(dir_path)

    def update_master_sgf_status(self, black_or_total: int, white_count: int = 0, master_name: str = ""):
        if white_count > 0:
            self.lbl_master_sgf_stat.setText(f"黑{black_or_total}|白{white_count}局")
            self.lbl_master_sgf_stat.setToolTip(f"{master_name or '名家'}实战谱: 执黑 {black_or_total} 局 | 执白 {white_count} 局 (黑白严格分立定式库)")
        else:
            self.lbl_master_sgf_stat.setText(f"实战谱: {black_or_total}局")
            self.lbl_master_sgf_stat.setToolTip(f"{master_name or '名家'}实战谱: 共 {black_or_total} 局已载入")

    def update_custom_sgf_status(self, games_count: int, desc: str = ""):
        self.lbl_custom_sgf.setText(f"谱库: {games_count}局 ({desc[:10]})")

    # Legacy method
    def update_sgf_status(self, games_count: int, folder_name: str = ""):
        self.update_master_sgf_status(games_count)
        self.update_custom_sgf_status(games_count, folder_name)

    def set_active_mode(self, mode: str):
        if mode == MODE_MASTER:
            self.btn_mode_master.setChecked(True)
            self._on_mode_tab_clicked(self.btn_mode_master)
        elif mode == MODE_RANK:
            self.btn_mode_rank.setChecked(True)
            self._on_mode_tab_clicked(self.btn_mode_rank)
        elif mode == MODE_CUSTOM:
            self.btn_mode_custom.setChecked(True)
            self._on_mode_tab_clicked(self.btn_mode_custom)

    def set_master_selection(self, master_name: str, condition_name: str, master_rank: str = "rank_9d"):
        idx_m = self.combo_master.findData(master_name)
        if idx_m >= 0:
            self.combo_master.setCurrentIndex(idx_m)
        idx_c = self.combo_condition.findData(condition_name)
        if idx_c >= 0:
            self.combo_condition.setCurrentIndex(idx_c)
        if hasattr(self, "combo_master_rank"):
            idx_r = self.combo_master_rank.findData(master_rank)
            if idx_r >= 0:
                self.combo_master_rank.setCurrentIndex(idx_r)

    def set_ladder_rank(self, rank_code: str):
        for idx, cfg in enumerate(LADDER_RANKS):
            if cfg.code == rank_code:
                self.slider_ladder_rank.setValue(idx)
                break

    # --------------------------------------------------------------------------
    # Turn State & Evaluation display
    # --------------------------------------------------------------------------
    def set_turn_state(self, state: str, my_color: str):
        self._current_state = state
        self._my_color = my_color
        col_str = "黑棋" if my_color == "B" else "白棋"

        if state == "MY_TURN":
            self.btn_master_turn.setText(f"我方回合 [{col_str}] (点击切换)")
            self.btn_master_turn.setStyleSheet("""
                QPushButton {
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0052d4, stop:1 #4364f7);
                    color: #ffffff;
                    border: 1px solid #6fb1fc;
                    border-radius: 5px;
                    font-size: 12px;
                    font-weight: 800;
                    letter-spacing: 0.5px;
                }
                QPushButton:hover {
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0066ff, stop:1 #5a7cfa);
                    border-color: #00e5ff;
                }
            """)
        else:
            opp_str = "白棋" if my_color == "B" else "黑棋"
            self.btn_master_turn.setText(f"对方思考中 [{opp_str}] (后台预热)")
            self.btn_master_turn.setStyleSheet("""
                QPushButton {
                    background-color: #171b26;
                    color: #718096;
                    border: 1px dashed #2d3748;
                    border-radius: 5px;
                    font-size: 11px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    color: #a0aec0;
                    border-color: #4a5568;
                }
            """)

    def update_evaluation(self, winrate: float, score_lead: float, player: str, moves_data: list):
        # Always perspective of Black for winrate capsule
        black_wr = winrate if player == "B" else (1.0 - winrate)
        self.capsule_winrate.set_winrate(black_wr)

        my_wr = winrate if player == self._my_color else (1.0 - winrate)
        wr_pct = my_wr * 100.0
        self.lbl_winrate.setText(f"胜率 {wr_pct:.1f}%")

        if wr_pct >= 55.0:
            self.lbl_winrate.setStyleSheet("font-weight: 800; font-size: 13px; color: #52c41a;")
        elif wr_pct <= 45.0:
            self.lbl_winrate.setStyleSheet("font-weight: 800; font-size: 13px; color: #ff4d4f;")
        else:
            self.lbl_winrate.setStyleSheet("font-weight: 800; font-size: 13px; color: #ffa940;")

        lead_sign = "+" if score_lead > 0 else ""
        lead_str = f"{lead_sign}{score_lead:.1f} 目"
        if abs(score_lead) < 0.5:
            lead_str = "局势均势"
        elif abs(score_lead) <= 1.0 and (my_wr > 0.92 or my_wr < 0.08):
            lead_str = f"{lead_str} (半目决胜·注意贴目)"
        self.lbl_score_lead.setText(lead_str)

        self.table_moves.setRowCount(0)
        for i, m in enumerate(moves_data[:5]):
            mv_str = m.get("move", "")
            mv_wr = m.get("winrate", 0.5) * 100.0
            mv_lead = m.get("score_lead", 0.0)
            tag = m.get("tag", "")
            hp = m.get("human_policy", 0.0) * 100.0

            display_mv = f"{mv_str} ({tag})" if tag else mv_str
            hp_str = f"{hp:.1f}%" if hp >= 0.1 else "-"

            self.table_moves.insertRow(i)
            self.table_moves.setItem(i, 0, QTableWidgetItem(str(i + 1)))
            self.table_moves.setItem(i, 1, QTableWidgetItem(display_mv))
            self.table_moves.setItem(i, 2, QTableWidgetItem(hp_str))
            self.table_moves.setItem(i, 3, QTableWidgetItem(f"{mv_wr:.1f}%"))
            self.table_moves.setItem(i, 4, QTableWidgetItem(f"{mv_lead:+.1f}"))

            for c in range(5):
                item = self.table_moves.item(i, c)
                if item:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if c == 2 and hp >= 5.0:
                        item.setForeground(QBrush(QColor("#52c41a")))
                    else:
                        item.setForeground(QBrush(QColor("#00e5ff" if i == 0 else "#e2e8f0")))

    def update_stone_count(self, black_cnt: int, white_cnt: int):
        self.lbl_stone_count.setText(f"⚫ {black_cnt}   ⚪ {white_cnt}")

    def update_ko_status(self, is_ko: bool, ko_point_gtp: str = ""):
        if is_ko and ko_point_gtp:
            self.lbl_ko_status.setText(f"劫争禁着: {ko_point_gtp}")
            self.lbl_ko_status.setStyleSheet("color: #ff4d4f; font-weight: bold; font-size: 10px;")
        else:
            self.lbl_ko_status.setText("劫争: 无")
            self.lbl_ko_status.setStyleSheet("color: #718096; font-size: 10px;")

    def set_my_color_display(self, color: str):
        self._my_color = color
        if color == "B":
            self.radio_my_b.setChecked(True)
        else:
            self.radio_my_w.setChecked(True)

    def _on_my_color_toggled(self, checked):
        if self.radio_my_b.isChecked():
            self._my_color = "B"
        else:
            self._my_color = "W"
        self.my_color_changed.emit(self._my_color)
        self.set_turn_state(self._current_state, self._my_color)

    def _on_komi_changed(self, idx: int):
        komi_val = self.combo_komi.currentData()
        if komi_val is not None:
            self.komi_changed.emit(float(komi_val))

    def set_komi(self, komi: float):
        for i in range(self.combo_komi.count()):
            if abs(self.combo_komi.itemData(i) - komi) < 0.1:
                self.combo_komi.blockSignals(True)
                self.combo_komi.setCurrentIndex(i)
                self.combo_komi.blockSignals(False)
                break

    def _on_unlock_adjust_toggled(self, checked):
        self.click_through_toggled.emit(not checked)

    def toggle_click_thru_extern(self):
        new_val = not self.btn_unlock_adjust.isChecked()
        self.btn_unlock_adjust.setChecked(new_val)

    # Mouse drag window support
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.MouseButton.LeftButton and self._drag_pos:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    def closeEvent(self, event):
        self.window_closed.emit()
        super().closeEvent(event)
