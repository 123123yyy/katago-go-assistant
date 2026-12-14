import os
import sys
import time
import ctypes
import math
import numpy as np

# Ensure workspace root is in sys.path
WORKSPACE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if WORKSPACE not in sys.path:
    sys.path.insert(0, WORKSPACE)

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt, QTimer, QPoint, QRect, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication

from app.config_manager import ConfigManager
from app.capture import ScreenCapture
from app.detector import BoardDetector
from app.katago_client import KataGoClient
from app.board_overlay import BoardOverlayWindow
from app.sidebar_window import SidebarWindow
from app.snip_overlay import ScreenSnipOverlay
from app.board_inspector import BoardInspectorWindow
from app.review_window import ReviewWindow
from app.sgf_repertoire import (
    SgfRepertoireManager, MODE_MASTER, MODE_RANK, MODE_CUSTOM,
    MASTER_CONFIGS, MATCH_CONDITIONS, LADDER_RANKS, get_ladder_rank_config
)
from app.sgf_downloader import SgfDownloader
from app.auto_player import AutoPlayer


class GoAssistantApp(QtCore.QObject):
    """
    Streamlined Application Controller coordinating:
    - BoardOverlayWindow (expanded view capture + unified crimson winrate gradient)
    - SidebarWindow (user-directed manual turn progression)
    - BoardInspectorWindow (interactive mapping verification and stone correction)
    - ScreenSnipOverlay (one-click drag-to-frame board)
    - KataGoClient (fast GPU AI engine on RTX 4060)
    - Strict non-overlapping recommendation guard (never recommends an occupied spot)
    - Global Spacebar & F5 hotkey support via GetAsyncKeyState
    """
    def __init__(self):
        super().__init__()
        self.cfg = ConfigManager()
        self.capture = ScreenCapture()
        self.detector = BoardDetector(
            black_thresh=self.cfg.get("black_threshold", 110),
            white_thresh=self.cfg.get("white_threshold", 145)
        )

        # 1. Turn & Player State (Manual Workflow)
        self.my_color = self.cfg.get("my_color", "B")
        self.turn_state = "MY_TURN" if self.my_color == "B" else "OPPONENT_THINKING"
        self._last_toggle_time = 0.0
        self._space_was_down = False
        self._f8_was_down = False
        self._last_auto_played_move = None
        self.global_space_enabled = True
        self.komi = float(self.cfg.get("komi", 7.5))

        # Three-Mode Architecture State
        self.play_mode = self.cfg.get("play_mode", MODE_MASTER)
        self.master_name = self.cfg.get("master_name", "柯洁")
        self.master_condition = self.cfg.get("master_condition", "大赛慢棋")
        self.master_rank = self.cfg.get("master_rank", "rank_9d")
        self.ladder_rank = self.cfg.get("ladder_rank", "rank_3d")
        self.ladder_visits = int(self.cfg.get("ladder_visits", 400))
        self.custom_rank = self.cfg.get("custom_rank", "rank_9d")
        self.custom_style = {
            "rank": self.custom_rank,
            "territory": float(self.cfg.get("custom_territory", 1.0)),
            "combat": float(self.cfg.get("custom_combat", 1.0)),
            "tenuki": float(self.cfg.get("custom_tenuki", 1.0)),
            "ai_match": float(self.cfg.get("custom_ai_match", 1.0)),
        }
        self.current_player_preset = self.master_name
        self.human_rank = self.master_rank if self.play_mode == MODE_MASTER else self.ladder_rank
        self.human_weight = float(self.cfg.get("human_weight", 0.55))
        self.sgf_dir = self.cfg.get("sgf_dir", os.path.join(WORKSPACE, "sgf_data"))
        self.sgf_manager = SgfRepertoireManager(base_sgf_dir=self.sgf_dir)
        self.game_moves = []
        self.humanized_enabled = bool(self.cfg.get("humanized_enabled", False))

        self.last_board_state = None
        self.last_ownership = None
        self.last_score_lead = 0.0
        self.last_winrate = 0.50
        self.ai_moves_cache = []
        self.ko_forbidden_point = None

        # 2. KataGo Client (supports HumanSL dual-model)
        self.katago = KataGoClient(
            engine_path=self.cfg.get("engine_path"),
            model_path=self.cfg.get("model_path"),
            config_path=self.cfg.get("config_path"),
            human_model_path=self.cfg.get("human_model_path")
        )
        self.katago.analysis_ready.connect(self.on_analysis_ready)
        self.katago.engine_status_changed.connect(self.on_engine_status)
        self.katago.engine_error.connect(self.on_engine_error)
        self.katago.query_failed.connect(self.on_katago_query_failed)

        # Analysis watchdog timer to ensure UI never freezes if engine drops a query
        self.watchdog_timer = QTimer(self)
        self.watchdog_timer.setSingleShot(True)
        self.watchdog_timer.timeout.connect(self.on_analysis_timeout)

        # Debounced resize auto-rescan timer
        self._resize_rescan_timer = QTimer(self)
        self._resize_rescan_timer.setSingleShot(True)
        self._resize_rescan_timer.timeout.connect(self._on_resize_completed)

        # 3. Restore saved board geometry
        saved_rect = self.cfg.get("board_rect")
        if saved_rect and len(saved_rect) == 4:
            bx, by, bw, bh = saved_rect
        else:
            bx, by, bw, bh = 220, 160, 540, 564

        # 4. Create Windows
        self.board_win = BoardOverlayWindow(x=bx, y=by, w=bw, h=bh)
        self.sidebar_win = SidebarWindow()
        self.snip_overlay = ScreenSnipOverlay()
        self.inspector_win = BoardInspectorWindow()
        self.inspector_win.set_katago_config(
            engine_path=self.cfg.get("engine_path"),
            model_path=self.cfg.get("model_path"),
            config_path=self.cfg.get("config_path"),
            rules=self.cfg.get("rules", "chinese"),
            komi=float(self.cfg.get("komi", 7.5))
        )
        self.review_win = ReviewWindow(katago_config={
            "engine_path": self.cfg.get("engine_path"),
            "model_path": self.cfg.get("model_path"),
            "config_path": self.cfg.get("config_path"),
            "rules": self.cfg.get("rules", "chinese"),
            "komi": float(self.cfg.get("komi", 7.5))
        })

        # Initialize authentic curated tournament SGF library & bulk dataset (Black vs White partitioned)
        SgfDownloader.ensure_master_datasets(self.sgf_dir)
        master_stats = self.sgf_manager.load_all_masters(self.sgf_dir)

        # Restore role display, turn state, and 3-mode UI state
        self.sidebar_win.set_my_color_display(self.my_color)
        self.sidebar_win.set_turn_state(self.turn_state, self.my_color)
        self.sidebar_win.set_active_mode(self.play_mode)
        self.sidebar_win.set_master_selection(self.master_name, self.master_condition, self.master_rank)
        self.sidebar_win.set_ladder_rank(self.ladder_rank)
        self.sidebar_win.set_humanized(self.humanized_enabled)
        self.sidebar_win.set_komi(self.komi)
        st = master_stats.get(self.master_name, {"black": 0, "white": 0, "total": 0})
        self.sidebar_win.update_master_sgf_status(st["black"], st["white"], self.master_name)
        self._update_overlay_banner()

        # 5. Dock Sidebar to Board Window
        self._sync_sidebar_position()

        # 6. Connect Window Signals
        self.board_win.geometry_changed.connect(self.on_board_geometry_changed)
        self.board_win.window_closed.connect(self.quit_app)
        self.sidebar_win.window_closed.connect(self.quit_app)

        # Sidebar controls - Three Modes
        self.sidebar_win.mode_changed.connect(self.on_mode_changed)
        self.sidebar_win.master_changed.connect(self.on_master_changed)
        self.sidebar_win.ladder_rank_changed.connect(self.on_ladder_rank_changed)
        self.sidebar_win.custom_style_changed.connect(self.on_custom_style_changed)
        self.sidebar_win.sgf_dir_selected.connect(self.on_custom_sgf_dir_selected)
        self.sidebar_win.humanized_toggled.connect(self.on_humanized_toggled)
        self.sidebar_win.komi_changed.connect(self.on_komi_changed)

        # Sidebar tool controls
        self.sidebar_win.turn_toggle_requested.connect(self.toggle_turn_manual)
        self.sidebar_win.refresh_requested.connect(self.do_refresh)
        self.sidebar_win.click_through_toggled.connect(self.board_win.set_click_through)
        self.sidebar_win.grid_toggled.connect(self.on_grid_toggled)
        self.sidebar_win.global_space_toggled.connect(self.on_global_space_toggled)
        self.sidebar_win.snip_requested.connect(self.on_snip_requested)
        self.sidebar_win.inspect_requested.connect(self.on_inspect_requested)
        self.sidebar_win.review_requested.connect(self.on_review_requested)
        self.sidebar_win.candidate_clicked.connect(self.on_candidate_clicked)
        self.sidebar_win.my_color_changed.connect(self.on_my_color_changed)

        # Inspector Window controls
        self.inspector_win.apply_requested.connect(self.on_inspector_board_applied)
        self.inspector_win.rescan_requested.connect(self.do_refresh)

        # Snip overlay signal
        self.snip_overlay.snip_completed.connect(self.on_snip_completed)

        # Auto-Player Actuator (Option C: Semi-Auto + Full-Auto)
        self.auto_player = AutoPlayer(self)
        self.auto_player.double_click_mode = bool(self.cfg.get("auto_play_double_click", False))
        self.auto_play_enabled = bool(self.cfg.get("auto_play_enabled", False))
        self.sidebar_win.set_auto_play(self.auto_play_enabled)
        self.auto_player.set_enabled(self.auto_play_enabled)

        self.sidebar_win.auto_play_toggled.connect(self.on_auto_play_toggled)
        self.sidebar_win.one_shot_play_requested.connect(self.do_one_shot_play)
        self.auto_player.play_completed.connect(self.on_auto_play_completed)
        self.auto_player.status_updated.connect(self.sidebar_win.lbl_status.setText)

        # 7. Local Qt Shortcuts (Space for toggle, F5 for refresh, F9 for adjust, F8/Ctrl+Space for one-shot auto play)
        self.sc_f9_b = QShortcut(QKeySequence("F9"), self.board_win)
        self.sc_f9_b.activated.connect(self.sidebar_win.toggle_click_thru_extern)
        self.sc_f9_s = QShortcut(QKeySequence("F9"), self.sidebar_win)
        self.sc_f9_s.activated.connect(self.sidebar_win.toggle_click_thru_extern)

        self.sc_space_b = QShortcut(QKeySequence(Qt.Key.Key_Space), self.board_win)
        self.sc_space_b.activated.connect(self.toggle_turn_manual)
        self.sc_space_s = QShortcut(QKeySequence(Qt.Key.Key_Space), self.sidebar_win)
        self.sc_space_s.activated.connect(self.toggle_turn_manual)

        self.sc_f8_b = QShortcut(QKeySequence("F8"), self.board_win)
        self.sc_f8_b.activated.connect(lambda: self.do_one_shot_play(0))
        self.sc_f8_s = QShortcut(QKeySequence("F8"), self.sidebar_win)
        self.sc_f8_s.activated.connect(lambda: self.do_one_shot_play(0))

        self.sc_cspace_b = QShortcut(QKeySequence("Ctrl+Space"), self.board_win)
        self.sc_cspace_b.activated.connect(lambda: self.do_one_shot_play(0))
        self.sc_cspace_s = QShortcut(QKeySequence("Ctrl+Space"), self.sidebar_win)
        self.sc_cspace_s.activated.connect(lambda: self.do_one_shot_play(0))

        self.sc_f5_b = QShortcut(QKeySequence(Qt.Key.Key_F5), self.board_win)
        self.sc_f5_b.activated.connect(self.do_refresh)
        self.sc_f5_s = QShortcut(QKeySequence(Qt.Key.Key_F5), self.sidebar_win)
        self.sc_f5_s.activated.connect(self.do_refresh)

        # 8. Global Space & F8 Key Listener via GetAsyncKeyState
        self.key_timer = QTimer(self)
        self.key_timer.timeout.connect(self._check_global_keys)
        self.key_timer.start(35)

        # Periodic opponent stone detector for full-auto play
        self.opponent_check_timer = QTimer(self)
        self.opponent_check_timer.timeout.connect(self._check_opponent_move_auto)
        self.opponent_check_timer.start(800)

        # 9. State cache
        self.last_analyzed_state = np.zeros((19, 19), dtype=np.int32)
        self.ai_moves_cache = []

        # Show windows & ensure click-through is immediately active
        self.board_win.show()
        self.board_win.set_click_through(True)
        self.sidebar_win.show()

        # Start KataGo engine
        QTimer.singleShot(400, self.katago.start)

        # If starting in MY_TURN, trigger first analysis once KataGo starts
        if self.turn_state == "MY_TURN":
            QTimer.singleShot(1200, self.do_my_turn_analysis)

    def on_mode_changed(self, mode):
        self.play_mode = mode
        self.cfg.set("play_mode", mode)
        self.sgf_manager.active_mode = mode
        if mode == MODE_MASTER:
            self.human_rank = self.master_rank
        elif mode == MODE_RANK:
            self.human_rank = self.ladder_rank
        else:
            self.human_rank = self.custom_rank
        self._update_overlay_banner()
        if self.turn_state == "MY_TURN":
            self.do_my_turn_analysis()

    def on_master_changed(self, master_name, condition_name, master_rank="rank_9d"):
        self.master_name = master_name
        self.master_condition = condition_name
        self.master_rank = master_rank
        self.human_rank = master_rank
        self.current_player_preset = master_name
        self.cfg.set("master_name", master_name)
        self.cfg.set("master_condition", condition_name)
        self.cfg.set("master_rank", master_rank)
        self.cfg.set("player_preset", master_name)
        self.sgf_manager.current_master = master_name
        self.sgf_manager.current_condition = condition_name
        st = self.sgf_manager.get_master_sgf_stats(master_name)
        self.sidebar_win.update_master_sgf_status(st["black"], st["white"], master_name)
        self._update_overlay_banner()
        if self.turn_state == "MY_TURN":
            self.do_my_turn_analysis()

    def on_ladder_rank_changed(self, rank_code, visits):
        cfg = get_ladder_rank_config(rank_code)
        self.ladder_rank = cfg.code
        self.ladder_visits = cfg.visits
        self.human_rank = cfg.code
        self.human_weight = cfg.human_weight
        self.cfg.set("ladder_rank", cfg.code)
        self.cfg.set("ladder_visits", cfg.visits)
        self.cfg.set("human_rank", cfg.code)
        self.cfg.set("human_weight", cfg.human_weight)
        self._update_overlay_banner()
        if self.turn_state == "MY_TURN":
            self.do_my_turn_analysis()

    def on_humanized_toggled(self, enabled: bool):
        self.humanized_enabled = enabled
        self.cfg.set("humanized_enabled", enabled)
        self._update_overlay_banner()
        if self.turn_state == "MY_TURN":
            self.do_my_turn_analysis()

    @Slot(float)
    def on_komi_changed(self, komi_val: float):
        self.komi = komi_val
        self.cfg.set("komi", komi_val)
        self.cfg.save()
        self.sidebar_win.lbl_status.setText(f"对局贴目已切换为: {komi_val}目")
        if self.turn_state == "MY_TURN":
            self.do_my_turn_analysis()
        else:
            self._evaluate_current_board_quietly()

    def on_custom_style_changed(self, data):
        self.custom_rank = data.get("rank", "rank_9d")
        self.custom_style = data
        self.cfg.set("custom_rank", self.custom_rank)
        self.cfg.set("custom_territory", data.get("territory", 1.0))
        self.cfg.set("custom_combat", data.get("combat", 1.0))
        if "pda" in data:
            self.cfg.set("custom_pda", data["pda"])
        if "static_score" in data:
            self.cfg.set("custom_static_score", data["static_score"])
        if "root_noise" in data:
            self.cfg.set("custom_root_noise", data["root_noise"])
        if "cpuct" in data:
            self.cfg.set("custom_cpuct", data["cpuct"])
        if "policy_temp" in data:
            self.cfg.set("custom_policy_temp", data["policy_temp"])
        if self.turn_state == "MY_TURN":
            self.do_my_turn_analysis()

    def on_custom_sgf_dir_selected(self, dir_path):
        self.cfg.set("custom_sgf_dir", dir_path)
        cnt, cfg = self.sgf_manager.load_custom_directory(dir_path)
        self.sidebar_win.update_custom_sgf_status(cnt, os.path.basename(dir_path))
        if self.turn_state == "MY_TURN":
            self.do_my_turn_analysis()

    # Legacy compatibility slots
    def on_style_changed(self, mode_id):
        self.on_master_changed(mode_id, self.master_condition)

    def on_rank_changed(self, rank_code):
        self.on_ladder_rank_changed(rank_code, self.ladder_visits)

    def on_visits_changed(self, visits):
        self.ladder_visits = visits
        self.cfg.set("ladder_visits", visits)
        if self.turn_state == "MY_TURN":
            self.do_my_turn_analysis()

    def on_human_weight_changed(self, weight):
        self.human_weight = weight
        self.cfg.set("human_weight", weight)
        if self.turn_state == "MY_TURN":
            self.do_my_turn_analysis()

    def on_sgf_dir_selected(self, dir_path):
        self.on_custom_sgf_dir_selected(dir_path)

    def _sync_sidebar_position(self):
        screen = QApplication.primaryScreen()
        if not screen:
            return
        screen_geo = screen.availableGeometry()

        bx = self.board_win.x()
        by = self.board_win.y()
        bw = self.board_win.width()
        sw = self.sidebar_win.width()
        sh = max(380, self.sidebar_win.sizeHint().height())

        if bx + bw + 6 + sw <= screen_geo.right():
            sx = bx + bw + 6
        elif bx - sw - 6 >= screen_geo.left():
            sx = bx - sw - 6
        else:
            sx = screen_geo.right() - sw

        sy = max(screen_geo.top(), min(by, screen_geo.bottom() - sh))
        self.sidebar_win.setGeometry(sx, sy, sw, sh)

    def on_board_geometry_changed(self, x, y, w, h):
        self._sync_sidebar_position()
        self.cfg.set("board_rect", [x, y, w, h])
        self._resize_rescan_timer.start(250)

    def _on_resize_completed(self):
        self.detector.reset_calibration()
        if self.turn_state == "MY_TURN":
            self.do_my_turn_analysis()

    def on_inspect_requested(self):
        curr_state = self.last_board_state if self.last_board_state is not None else self.last_analyzed_state
        pla_col = 1 if self.my_color == "B" else 2
        self.inspector_win.update_board(
            curr_state,
            ko_point=self.ko_forbidden_point,
            player_color=pla_col,
            ownership=self.last_ownership,
            score_lead=self.last_score_lead
        )
        self.inspector_win.set_current_live_moves(self.game_moves)
        self.inspector_win.show_realtime_tab()
        # Position neatly near sidebar or overlay
        bx = self.sidebar_win.x() - self.inspector_win.width() - 8
        by = self.sidebar_win.y()
        if bx < 10:
            bx = self.board_win.x() + (self.board_win.width() - self.inspector_win.width()) // 2
            by = self.board_win.y() + (self.board_win.height() - self.inspector_win.height()) // 2
        self.inspector_win.move(max(10, bx), max(10, by))
        self.inspector_win.show()
        self.inspector_win.raise_()
        self.inspector_win.activateWindow()

    def on_review_requested(self):
        # Decoupled standalone Zhangqi-style AI Review Workbench
        if self.game_moves:
            self.review_win.load_live_game(self.game_moves)
        self.review_win.show()
        self.review_win.raise_()
        self.review_win.activateWindow()

    def on_inspector_board_applied(self, modified_board: np.ndarray):
        self.last_board_state = np.copy(modified_board)
        self.last_analyzed_state = np.copy(modified_board)
        b_cnt = int(np.sum(modified_board == 1))
        w_cnt = int(np.sum(modified_board == 2))
        self.sidebar_win.update_stone_count(b_cnt, w_cnt)

        if self.turn_state == "MY_TURN":
            rules = self.cfg.get("rules", "chinese")
            komi = self.cfg.get("komi", 7.5)
            max_visits = self.cfg.get("max_visits", 600)
            override_settings = self._get_override_settings()
            self.watchdog_timer.start(8000)
            initial_stones = self.detector.board_to_initial_stones(modified_board)
            self.katago.query_analysis(
                initial_stones=initial_stones,
                moves=[],
                next_player=self.my_color,
                rules=rules,
                komi=komi,
                max_visits=max_visits,
                override_settings=override_settings
            )
        else:
            self._evaluate_current_board_quietly()

    def on_grid_toggled(self, checked):
        self.board_win.show_calibration_grid = checked
        self.board_win.update()

    def on_global_space_toggled(self, checked):
        self.global_space_enabled = checked

    def on_snip_requested(self):
        self.board_win.hide()
        self.snip_overlay.start_snip()

    def on_snip_completed(self, x, y, w, h):
        hdr = self.board_win.header_h
        win_y = max(0, y - hdr)
        win_h = h + hdr
        self.board_win.setGeometry(x, win_y, w, win_h)
        self.board_win.show()
        self.board_win.set_click_through(True)
        self.sidebar_win.ensure_click_through_on()
        self._sync_sidebar_position()
        self.cfg.set("board_rect", [x, win_y, w, win_h])
        self.sidebar_win.lbl_status.setText(f"已锁定棋盘 ({w}×{h})")

        # Reset board state cleanly for newly snipped board
        self.detector.reset_calibration()
        self.last_board_state = None
        self.ko_forbidden_point = None
        self.sidebar_win.update_ko_status(False)
        self.board_win.set_ko_forbidden_point(None)

        if self.turn_state == "MY_TURN":
            QTimer.singleShot(250, self.do_my_turn_analysis)

    def on_my_color_changed(self, color):
        self.my_color = color
        self.cfg.set("my_color", color)
        self.last_board_state = None
        self.ko_forbidden_point = None
        self.sidebar_win.update_ko_status(False)
        self.board_win.set_ko_forbidden_point(None)
        self._update_overlay_banner()
        if self.turn_state == "MY_TURN":
            self.do_my_turn_analysis()
        else:
            self._evaluate_current_board_quietly()

    def _is_tease_master_awakened(self) -> bool:
        """
        Determines whether '老朽戏顽童' has awakened from pretending into full 9-dan counterattack.
        Triggered if:
        1. Move count >= 60 (reached midgame combat phase), OR
        2. Last analyzed winrate < 0.38 (AI is falling behind significantly), OR
        3. Score lead < -5.0 (opponent leading by 5+ points).
        """
        if self.play_mode != MODE_MASTER or self.master_condition != "老朽戏顽童":
            return False
        if getattr(self, "master_rank", "rank_9d") == "rank_9d":
            return True
        move_cnt = len(self.game_moves) if hasattr(self, "game_moves") and self.game_moves else 0
        if move_cnt >= 60:
            return True
        last_wr = getattr(self, "last_winrate", 0.50)
        last_lead = getattr(self, "last_score_lead", 0.0)
        if last_wr < 0.38 or last_lead < -5.0:
            return True
        return False

    def _update_overlay_banner(self):
        p_name = "黑方" if self.my_color == "B" else "白方"
        opp_name = "白方" if self.my_color == "B" else "黑方"

        if self.play_mode == MODE_MASTER:
            rk_cfg = get_ladder_rank_config(self.master_rank)
            is_tease = (self.master_condition == "老朽戏顽童")
            is_awakened = self._is_tease_master_awakened()
            if is_tease:
                if is_awakened:
                    mode_prefix = f"【名家棋风·{self.master_name} · 🔥老怪动真格反杀】"
                else:
                    g_lbl = rk_cfg.desc if "段" in rk_cfg.desc else f"{rk_cfg.label}级位"
                    mode_prefix = f"【名家棋风·{self.master_name} · 🎭老朽装菜中({g_lbl})】"
            elif self.master_rank == "rank_9d":
                mode_prefix = f"【名家棋风·{self.master_name} · 职业九段】"
            elif "段" in rk_cfg.desc:
                mode_prefix = f"【名家棋风·{self.master_name} · {rk_cfg.desc}指导棋】"
            else:
                mode_prefix = f"【名家棋风·{self.master_name} · {rk_cfg.label}级位指导】"
        elif self.play_mode == MODE_RANK:
            cfg = get_ladder_rank_config(self.ladder_rank)
            mode_prefix = f"【段位陪练 · {cfg.label}】"
        else:
            hum_str = " · 拟人" if self.humanized_enabled else ""
            mode_prefix = f"【风格工坊{hum_str}】"

        if self.turn_state == "MY_TURN":
            self.board_win.set_turn_status("我方回合", is_my_turn=True)
            moves = getattr(self, "ai_moves_cache", [])
            best_mv = moves[0]["move"] if moves else "-"
            if best_mv != "-":
                self.sidebar_win.lbl_status.setText(f"{mode_prefix} 一选: {best_mv}")
            else:
                self.sidebar_win.lbl_status.setText(f"{mode_prefix} 轮到我方({p_name})下棋")
        else:
            self.board_win.set_turn_status("对方思考中", is_my_turn=False)
            self.sidebar_win.lbl_status.setText(f"{mode_prefix} 对手({opp_name})思考中...")

    def toggle_turn_manual(self):
        now = time.time()
        if now - self._last_toggle_time < 0.15:
            return
        self._last_toggle_time = now
        self.auto_player.cancel_pending()
        self._last_auto_played_move = None

        if self.turn_state == "MY_TURN":
            # User played stone -> Switch to OPPONENT_THINKING
            self.turn_state = "OPPONENT_THINKING"
            self.sidebar_win.set_turn_state(self.turn_state, self.my_color)
            self._update_overlay_banner()

            # Clean board overlay completely so user has 100% unobstructed view
            self.board_win.set_ai_analysis(None)

            # Launch background pondering while opponent is thinking
            QTimer.singleShot(30, self._evaluate_current_board_quietly)

        else:
            # Opponent played stone -> Switch to MY_TURN
            self.turn_state = "MY_TURN"
            self.sidebar_win.set_turn_state(self.turn_state, self.my_color)
            self._update_overlay_banner()

            # 1. Instantly terminate background ponder query (< 0.1ms)
            self.katago.terminate_active_query()

            # 2. Fast capture & deep analysis for our turn
            QTimer.singleShot(30, self.do_my_turn_analysis)

    def do_refresh(self):
        """Manual rescan (F5)."""
        self.auto_player.cancel_pending()
        self.detector.reset_calibration()
        if self.turn_state == "MY_TURN":
            self.do_my_turn_analysis()
        else:
            self._evaluate_current_board_quietly()

    def _get_override_settings(self):
        overrides = {}
        pla_name = "BLACK" if self.my_color == "B" else "WHITE"

        if self.play_mode == MODE_MASTER:
            cond_info = MATCH_CONDITIONS.get(self.master_condition, MATCH_CONDITIONS["大赛慢棋"])
            overrides.update(cond_info.get("overrides", {}))

            master_rk = getattr(self, "master_rank", "rank_9d")
            is_tease = (self.master_condition == "老朽戏顽童")
            is_awakened = self._is_tease_master_awakened()

            if is_tease:
                if is_awakened:
                    # 老怪动真格！拉满 PDA 至 0.30 绝境刺断狂暴模式
                    pda_scale = 1.20
                    overrides["playoutDoublingAdvantage"] = 0.30
                    overrides["playoutDoublingAdvantagePla"] = pla_name
                    overrides["wideRootNoise"] = 0.04
                    overrides["humanSLProfile"] = "rank_9d"
                    overrides["humanSLChosenMoveProp"] = 0.85
                    overrides["humanSLChosenMovePiklLambda"] = 0.08
                else:
                    # 装菜潜伏期：完全不搞超人掀桌，注入对应指导棋段位的官方 PIKL 参数
                    pda_scale = 0.0
                    overrides.pop("playoutDoublingAdvantage", None)
                    rk_cfg = get_ladder_rank_config(master_rk)
                    overrides["humanSLProfile"] = rk_cfg.code
                    overrides["humanSLChosenMoveProp"] = rk_cfg.pikl_prop
                    overrides["humanSLChosenMovePiklLambda"] = rk_cfg.pikl_lambda
            elif master_rk == "rank_9d":
                pda_scale = 1.0
                overrides["humanSLProfile"] = "rank_9d"
                overrides["humanSLChosenMoveProp"] = 0.85
                overrides["humanSLChosenMovePiklLambda"] = 0.08
            else:
                rk_cfg = get_ladder_rank_config(master_rk)
                pda_scale = max(0.0, 1.0 - rk_cfg.human_weight * 1.1)
                overrides["humanSLProfile"] = rk_cfg.code
                overrides["humanSLChosenMoveProp"] = rk_cfg.pikl_prop
                overrides["humanSLChosenMovePiklLambda"] = rk_cfg.pikl_lambda

            overrides["humanSLRootExploreProbWeightless"] = 0.80
            overrides["humanSLCpuctPermanent"] = 2.0
            overrides["humanSLChosenMoveIgnorePass"] = True

            if not is_tease:
                if "playoutDoublingAdvantage" in overrides:
                    overrides["playoutDoublingAdvantage"] *= pda_scale

                if self.master_name == "李世石":
                    overrides["playoutDoublingAdvantage"] = 0.25 * pda_scale
                    overrides["playoutDoublingAdvantagePla"] = pla_name
                    overrides["staticScoreUtilityFactor"] = 0.20
                    overrides["dynamicScoreUtilityFactor"] = 0.30
                elif self.master_name == "柯洁":
                    overrides["playoutDoublingAdvantage"] = 0.05 * pda_scale
                    overrides["wideRootNoise"] = 0.03
                elif self.master_name == "申真谞":
                    overrides["playoutDoublingAdvantage"] = 0.0
                    overrides["wideRootNoise"] = 0.01
                elif self.master_name == "褚赢":
                    overrides["playoutDoublingAdvantage"] = 0.06 * pda_scale
                    overrides["wideRootNoise"] = 0.012
                    overrides["staticScoreUtilityFactor"] = 0.15
                    overrides["dynamicScoreUtilityFactor"] = 0.25

        elif self.play_mode == MODE_RANK:
            # 模式二：段位陪练，完全采用 KataGo 官方原生 PIKL 参数矩阵
            rk_cfg = get_ladder_rank_config(self.ladder_rank)
            overrides["humanSLProfile"] = rk_cfg.code
            overrides["humanSLChosenMoveProp"] = rk_cfg.pikl_prop
            overrides["humanSLChosenMovePiklLambda"] = rk_cfg.pikl_lambda
            overrides["humanSLRootExploreProbWeightless"] = 0.80
            overrides["humanSLCpuctPermanent"] = 2.0
            overrides["humanSLChosenMoveIgnorePass"] = True


        elif self.play_mode == MODE_CUSTOM:
            # 模式三：风格工坊 - KataGo开源全量可调参数矩阵
            pda = float(self.custom_style.get("pda", self.cfg.get("custom_pda", 0.0)))
            if pda != 0.0:
                overrides["playoutDoublingAdvantage"] = pda
                overrides["playoutDoublingAdvantagePla"] = pla_name

            score_f = float(self.custom_style.get("static_score", self.cfg.get("custom_static_score", 0.30)))
            overrides["staticScoreUtilityFactor"] = score_f

            dyn_score = float(self.custom_style.get("dynamic_score", self.cfg.get("custom_dynamic_score", 0.0)))
            if dyn_score != 0.0:
                overrides["dynamicScoreUtilityFactor"] = dyn_score

            root_noise = float(self.custom_style.get("root_noise", self.cfg.get("custom_root_noise", 0.04)))
            if root_noise != 0.04:
                overrides["wideRootNoise"] = root_noise

            cpuct = float(self.custom_style.get("cpuct", self.cfg.get("custom_cpuct", 1.0)))
            if cpuct != 1.0:
                overrides["cpuctExploration"] = cpuct

            pol_temp = float(self.custom_style.get("policy_temp", self.cfg.get("custom_policy_temp", 1.0)))
            if pol_temp != 1.0:
                overrides["rootPolicyTemperature"] = pol_temp

            if self.humanized_enabled:
                rk_cfg = get_ladder_rank_config(self.custom_rank)
                overrides["humanSLProfile"] = rk_cfg.code
                overrides["humanSLChosenMoveProp"] = rk_cfg.pikl_prop
                overrides["humanSLChosenMovePiklLambda"] = rk_cfg.pikl_lambda
                overrides["humanSLRootExploreProbWeightless"] = 0.80
                overrides["humanSLCpuctPermanent"] = 2.0
                overrides["humanSLChosenMoveIgnorePass"] = True

        return overrides if overrides else None


    def _process_board_diff(self, new_board_state, player_who_moved):
        """
        Tracks single-stone Ko (打劫) captures from live board changes and maintains move history.
        Forbids immediate illegal Ko recapture while keeping query stateless.
        """
        if self.last_board_state is None:
            self.last_board_state = np.copy(new_board_state)
            self.ko_forbidden_point = None
            self.sidebar_win.update_ko_status(False)
            self.board_win.set_ko_forbidden_point(None)
            return

        s_old = self.last_board_state
        s_new = new_board_state

        p_val = BoardDetector.BLACK if player_who_moved == "B" else BoardDetector.WHITE
        opp_val = BoardDetector.WHITE if player_who_moved == "B" else BoardDetector.BLACK

        # Intersections where player_who_moved placed a stone
        added = np.argwhere((s_old == BoardDetector.EMPTY) & (s_new == p_val))
        # Intersections where opponent stones were removed (captured)
        removed = np.argwhere((s_old == opp_val) & (s_new != opp_val))

        # Track chronological move in game history
        if len(added) == 1:
            ar, ac = int(added[0][0]), int(added[0][1])
            mv_gtp = BoardDetector.coord_to_gtp(ar, ac)
            if np.sum(s_new > 0) <= 2:
                self.game_moves = [mv_gtp]
            else:
                self.game_moves.append(mv_gtp)
        elif len(added) > 1 or np.sum(s_new > 0) == 0:
            self.game_moves = []

        if len(added) == 1 and len(removed) == 1:
            r, c = int(added[0][0]), int(added[0][1])
            kr, kc = int(removed[0][0]), int(removed[0][1])
            if abs(r - kr) + abs(c - kc) == 1:
                empty_libs = 0
                for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                    nr, nc = r + dr, c + dc
                    if 0 <= nr < 19 and 0 <= nc < 19:
                        if s_new[nr, nc] == BoardDetector.EMPTY:
                            empty_libs += 1
                if empty_libs <= 1:
                    if player_who_moved != self.my_color:
                        self.ko_forbidden_point = (kr, kc)
                        ko_gtp = BoardDetector.coord_to_gtp(kr, kc)
                        self.sidebar_win.update_ko_status(True, ko_gtp)
                        self.board_win.set_ko_forbidden_point((kr, kc))
                    else:
                        self.ko_forbidden_point = None
                        self.sidebar_win.update_ko_status(False)
                        self.board_win.set_ko_forbidden_point(None)
                else:
                    self.ko_forbidden_point = None
                    self.sidebar_win.update_ko_status(False)
                    self.board_win.set_ko_forbidden_point(None)
            else:
                self.ko_forbidden_point = None
                self.sidebar_win.update_ko_status(False)
                self.board_win.set_ko_forbidden_point(None)
        elif len(added) == 0 and len(removed) == 0:
            pass
        else:
            self.ko_forbidden_point = None
            self.sidebar_win.update_ko_status(False)
            self.board_win.set_ko_forbidden_point(None)

        self.last_board_state = np.copy(new_board_state)

    def do_my_turn_analysis(self):
        (cap_x, cap_y, cap_w, cap_h), (pad_left, pad_top), (bw, bh) = self.board_win.get_board_capture_params(expand_ratio=0.8)
        img_rgb = self.capture.grab_rect(cap_x, cap_y, cap_w, cap_h)

        if img_rgb is None or img_rgb.size == 0:
            self.sidebar_win.lbl_status.setText("截屏失败，请检查屏幕区域")
            return

        board_state, grid_points, cell_size = self.detector.detect_stones_expanded(img_rgb, pad_left, pad_top, bw, bh)
        self.last_analyzed_state = np.copy(board_state)

        # Auto-synchronize physical margins to overlay window if detected
        if self.detector.last_margins is not None:
            m_top, m_bottom, m_left, m_right = self.detector.last_margins
            self.board_win.set_margins(m_top, m_bottom, m_left, m_right)

        # Process opponent's move before our turn for Ko tracking
        opp_color = "W" if self.my_color == "B" else "B"
        self._process_board_diff(board_state, player_who_moved=opp_color)

        b_cnt = np.sum(board_state == BoardDetector.BLACK)
        w_cnt = np.sum(board_state == BoardDetector.WHITE)
        self.sidebar_win.update_stone_count(b_cnt, w_cnt)

        # Synchronize inspector window if open
        if self.inspector_win.isVisible():
            pla_col = 1 if self.my_color == "B" else 2
            self.inspector_win.update_board(
                board_state,
                ko_point=self.ko_forbidden_point,
                player_color=pla_col,
                ownership=self.last_ownership,
                score_lead=self.last_score_lead
            )

        rules = self.cfg.get("rules", "chinese")
        komi = self.cfg.get("komi", 7.5)

        eff_rank, eff_visits, eff_human_weight, style_desc = self._get_effective_engine_params()
        self.sidebar_win.lbl_status.setText(f"已识黑{b_cnt}/白{w_cnt}子 | 【{style_desc}】计算中...")

        override_settings = self._get_override_settings()
        self.watchdog_timer.start(8000)
        # 100% Pure live board snapshot: completely immune to user testing moves in opponent turn
        initial_stones = self.detector.board_to_initial_stones(board_state)
        self.katago.query_analysis(
            initial_stones=initial_stones,
            moves=[],
            next_player=self.my_color,
            rules=rules,
            komi=komi,
            max_visits=eff_visits,
            override_settings=override_settings,
            human_profile=eff_rank,
            human_weight=eff_human_weight
        )

    def _get_effective_engine_params(self):
        if self.play_mode == MODE_MASTER:
            # 模式一：名家棋风，支持完整体(职业九段)、降段指导棋(20k~8d)与老朽戏顽童
            eff_rank = getattr(self, "master_rank", "rank_9d")
            cond = self.master_condition
            is_tease = (cond == "老朽戏顽童")
            is_awakened = self._is_tease_master_awakened()

            if eff_rank == "rank_9d" or (is_tease and is_awakened):
                cond_info = MATCH_CONDITIONS.get(cond, {})
                eff_visits = 500 if is_tease else cond_info.get("visits", 400)
                eff_human_weight = 0.55
                eff_rank = "rank_9d"
                if is_tease:
                    style_desc = f"名家棋风·{self.master_name}·🔥老怪动真格反杀"
                else:
                    style_desc = f"名家棋风·{self.master_name}·职业九段 ({cond})"
            else:
                rank_cfg = get_ladder_rank_config(eff_rank)
                cond_factor = 1.25 if cond == "大赛慢棋" else (0.75 if cond == "敏捷快棋" else (1.10 if is_tease else 1.0))
                eff_visits = max(50, int(round(rank_cfg.visits * cond_factor)))
                eff_human_weight = rank_cfg.human_weight
                guide_str = f"{rank_cfg.desc}指导棋" if "段" in rank_cfg.desc else f"{rank_cfg.label}级位指导"
                if is_tease:
                    style_desc = f"名家棋风·{self.master_name}·🎭老朽装菜中({guide_str})"
                else:
                    style_desc = f"名家棋风·{self.master_name}·{guide_str} ({cond})"
        elif self.play_mode == MODE_RANK:
            # 模式二：段位陪练，纯人类段位五维权重矩阵
            cfg = get_ladder_rank_config(self.ladder_rank)
            eff_rank = cfg.code
            eff_visits = cfg.visits
            eff_human_weight = cfg.human_weight
            style_desc = f"段位·{cfg.label}"
        else:
            # 模式三：风格工坊
            eff_rank = self.custom_rank
            eff_visits = self.cfg.get("max_visits", 400)
            eff_human_weight = 0.50
            hum_tag = " [拟人]" if self.humanized_enabled else ""
            style_desc = f"风格工坊{hum_tag}"
        return eff_rank, eff_visits, eff_human_weight, style_desc

    def _evaluate_current_board_quietly(self):
        """
        Updates stone count and launches background PONDERING on live board snapshot.
        """
        if self.turn_state != "OPPONENT_THINKING":
            return

        (cap_x, cap_y, cap_w, cap_h), (pad_left, pad_top), (bw, bh) = self.board_win.get_board_capture_params(expand_ratio=0.8)
        img_rgb = self.capture.grab_rect(cap_x, cap_y, cap_w, cap_h)
        if img_rgb is None or img_rgb.size == 0:
            return

        board_state, _, _ = self.detector.detect_stones_expanded(img_rgb, pad_left, pad_top, bw, bh)
        self.last_analyzed_state = np.copy(board_state)

        # Auto-synchronize physical margins to overlay window if detected
        if self.detector.last_margins is not None:
            m_top, m_bottom, m_left, m_right = self.detector.last_margins
            self.board_win.set_margins(m_top, m_bottom, m_left, m_right)

        # Process user's move for Ko tracking
        self._process_board_diff(board_state, player_who_moved=self.my_color)

        b_cnt = np.sum(board_state == BoardDetector.BLACK)
        w_cnt = np.sum(board_state == BoardDetector.WHITE)
        self.sidebar_win.update_stone_count(b_cnt, w_cnt)

        # Synchronize inspector window if open
        if self.inspector_win.isVisible():
            pla_col = 1 if self.my_color == "B" else 2
            self.inspector_win.update_board(
                board_state,
                ko_point=self.ko_forbidden_point,
                player_color=pla_col,
                ownership=self.last_ownership,
                score_lead=self.last_score_lead
            )

        # Launch background pondering while opponent is thinking!
        eff_rank, eff_visits, eff_human_weight, _ = self._get_effective_engine_params()
        opp_color = "W" if self.my_color == "B" else "B"
        rules = self.cfg.get("rules", "chinese")
        override_settings = self._get_override_settings()

        initial_stones = self.detector.board_to_initial_stones(board_state)
        self.katago.query_analysis(
            initial_stones=initial_stones,
            moves=[],
            next_player=opp_color,
            rules=rules,
            max_visits=min(80, eff_visits),
            override_settings=override_settings,
            human_profile=eff_rank,
            human_weight=eff_human_weight
        )

    @Slot(dict)
    def on_analysis_ready(self, data):
        # Discard stale or terminated queries from previous turns
        qid = data.get("id")
        if qid and self.katago.latest_query_id and qid != self.katago.latest_query_id:
            return

        self.watchdog_timer.stop()
        raw_moves = data.get("moves", [])
        valid_moves = []
        current_player_num = BoardDetector.BLACK if self.my_color == "B" else BoardDetector.WHITE

        for m in raw_moves:
            coord = BoardDetector.gtp_to_coord(m.get("move"))
            if coord:
                r, c = coord
                if self.last_analyzed_state is not None:
                    # Absolute guarantee 1: NEVER recommend an intersection that is already occupied!
                    if self.last_analyzed_state[r, c] != BoardDetector.EMPTY:
                        continue
                    # Absolute guarantee 2: NEVER recommend an active Ko forbidden recapture!
                    if self.ko_forbidden_point is not None and (r, c) == self.ko_forbidden_point:
                        continue
                    # Absolute guarantee 3: NEVER recommend an illegal suicide move (e.g. inside opponent's live two-eyed group)!
                    if BoardDetector.is_suicide_move(self.last_analyzed_state, current_player_num, r, c):
                        continue
            valid_moves.append(m)

        # KataGo Official Native PIKL Architecture & Repertoire Integration
        if valid_moves:
            # 1. Query candidate opening book for active mode
            book_moves = self.sgf_manager.query_opening_moves(
                self.game_moves,
                next_player=self.my_color,
                mode=self.play_mode,
                master_name=self.master_name
            )
            book_dict = {b["move"]: b for b in book_moves}

            if self.play_mode == MODE_MASTER:
                master_cfg = MASTER_CONFIGS.get(self.master_name, MASTER_CONFIGS["柯洁"])
                master_rk = getattr(self, "master_rank", "rank_9d")
                rank_cfg = get_ladder_rank_config(master_rk)

                def master_move_score(mv):
                    order = mv.get("order", 99)
                    # Smooth score derived directly from KataGo official PIKL order
                    score = max(0.0, 1000.0 - order * 140.0)

                    mv_str = mv.get("move", "")
                    mv_coord = BoardDetector.gtp_to_coord(mv_str)

                    # Master Authentic SGF Repertoire bonus (opening / midgame book)
                    if mv_str in book_dict:
                        b_info = book_dict[mv_str]
                        pct = int(b_info["frequency"] * 100)
                        rep_tag = b_info.get("repertoire_tag", "实战")
                        mv["tag"] = f"{rep_tag} {pct}%"
                        score += b_info["frequency"] * 800.0

                    # Master style heuristics for board positioning
                    if mv_coord is not None:
                        r, c = mv_coord
                        edge_dist = min(r, 18 - r, c, 18 - c)

                        # Territory bias (Ke Jie / 柯洁: 2nd/3rd line)
                        if master_cfg.territory_weight != 1.0:
                            if edge_dist in (1, 2):
                                score *= (1.0 + (master_cfg.territory_weight - 1.0) * 0.3)
                                if not mv.get("tag"):
                                    mv["tag"] = "实利"
                            elif edge_dist >= 4:
                                score *= (1.0 - (master_cfg.territory_weight - 1.0) * 0.15)

                        # Combat / Aggression bias (Lee Sedol / 李世石)
                        if master_cfg.combat_weight != 1.0 and self.last_analyzed_state is not None:
                            opp_color = BoardDetector.WHITE if self.my_color == "B" else BoardDetector.BLACK
                            has_opp_neighbor = any(
                                0 <= r + dr < 19 and 0 <= c + dc < 19 and self.last_analyzed_state[r + dr, c + dc] == opp_color
                                for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]
                            )
                            if has_opp_neighbor:
                                score *= master_cfg.combat_weight
                                if not mv.get("tag"):
                                    mv["tag"] = "战斗"

                        # Tenuki bias (nimble corner shift)
                        if master_cfg.tenuki_weight != 1.0 and len(self.game_moves) > 0:
                            last_mv = BoardDetector.gtp_to_coord(self.game_moves[-1])
                            if last_mv:
                                dist = abs(r - last_mv[0]) + abs(c - last_mv[1])
                                if dist > 8:
                                    score *= (1.0 + (master_cfg.tenuki_weight - 1.0) * 0.25)
                                    if not mv.get("tag"):
                                        mv["tag"] = "脱先"

                        # AI Policy Match (Shin Jinseo / 申真谞)
                        if master_cfg.ai_policy_match > 1.0:
                            prior = mv.get("prior", 0.0)
                            score += prior * 150.0 * (master_cfg.ai_policy_match - 1.0)
                            if not mv.get("tag"):
                                mv["tag"] = "精算"

                    return score

                valid_moves.sort(key=master_move_score, reverse=True)

            elif self.play_mode == MODE_RANK:
                # 模式二：段位陪练 (完全遵循 KataGo 官方原生 PIKL 体系)
                # KataGo 在引擎底层已将 HumanSL 策略与 PIKL 软指数衰减融合，
                # 并已按 official order 完成了数学上最精确的人类段位综合排序。
                # 此处直接保留官方原生 order，彻底移除人为生硬加权与硬过滤！
                rk_label = self.ladder_rank.replace("rank_", "")
                for mv in valid_moves:
                    hp = mv.get("human_policy", 0.0)
                    if hp >= 0.03:
                        mv["tag"] = f"{rk_label}人选"
                    elif mv.get("order", 0) == 0:
                        mv["tag"] = "正着"
                    else:
                        mv["tag"] = "变招"
                valid_moves.sort(key=lambda x: x.get("order", 999))

            elif self.play_mode == MODE_CUSTOM:
                # 模式三：风格工坊
                terr_w = self.custom_style.get("territory", 1.0)
                comb_w = self.custom_style.get("combat", 1.0)

                def custom_move_score(mv):
                    order = mv.get("order", 99)
                    score = max(0.0, 1000.0 - order * 140.0)
                    mv_str = mv.get("move", "")
                    mv_coord = BoardDetector.gtp_to_coord(mv_str)

                    if mv_str in book_dict:
                        b_info = book_dict[mv_str]
                        pct = int(b_info["frequency"] * 100)
                        mv["tag"] = f"自定谱 {pct}%"
                        score += b_info["frequency"] * 800.0

                    if mv_coord is not None:
                        r, c = mv_coord
                        edge_dist = min(r, 18 - r, c, 18 - c)
                        if terr_w != 1.0:
                            if edge_dist in (1, 2):
                                score *= (1.0 + (terr_w - 1.0) * 0.3)
                            elif edge_dist >= 4:
                                score *= (1.0 - (terr_w - 1.0) * 0.15)
                        if comb_w != 1.0 and self.last_analyzed_state is not None:
                            opp_col = BoardDetector.WHITE if self.my_color == "B" else BoardDetector.BLACK
                            has_opp = any(
                                0 <= r + dr < 19 and 0 <= c + dc < 19 and self.last_analyzed_state[r + dr, c + dc] == opp_col
                                for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]
                            )
                            if has_opp:
                                score *= comb_w

                    return score

                valid_moves.sort(key=custom_move_score, reverse=True)


        # 拟人模式核心采样逻辑 (严格限制：仅在 MODE_CUSTOM 风格工坊中生效)
        if self.humanized_enabled and self.play_mode == MODE_CUSTOM and valid_moves:
            temp = float(self.cfg.get("custom_temperature", 0.20))

            top_mv = valid_moves[0]
            max_wr = top_mv.get("winrate", 0.5)
            max_lead = top_mv.get("score_lead", 0.0)

            # 1. 筛选安全走廊 (胜率损失 <= 3.5%, 目数损失 <= 1.8)
            corridor = []
            for mv in valid_moves:
                wr_loss = max_wr - mv.get("winrate", max_wr)
                lead_loss = max_lead - mv.get("score_lead", max_lead)
                if wr_loss <= 0.035 and lead_loss <= 1.8:
                    corridor.append(mv)

            if not corridor:
                corridor = valid_moves[:min(3, len(valid_moves))]

            # 2. 门控过滤：剔除人类先验过低 (< 2.5%) 的纯冰冷 AI 异常手
            human_candidates = [
                m for m in corridor
                if m.get("human_policy", m.get("prior", 0.0)) >= 0.025
            ]
            if not human_candidates:
                human_candidates = corridor

            # 3. Softmax 温度加权
            weights = []
            for m in human_candidates:
                hp = max(0.001, m.get("human_policy", m.get("prior", 0.01)))
                v = max(1, m.get("visits", 1))
                w = (hp ** (1.0 / max(0.05, temp))) * math.sqrt(v)
                weights.append(w)

            total_w = sum(weights)
            if total_w > 0:
                probs = [w / total_w for w in weights]
            else:
                probs = [1.0 / len(human_candidates)] * len(human_candidates)

            # 使用棋盘哈希生成稳定伪随机采样
            board_hash = int(np.sum(self.last_analyzed_state) * 97 + len(self.game_moves) * 13)
            rng = np.random.RandomState(board_hash % 2147483647)
            chosen_idx = rng.choice(len(human_candidates), p=probs)
            chosen_mv = human_candidates[chosen_idx]

            # 将选中的拟人手提至首位，并附加 [拟人] 标签
            if chosen_mv != valid_moves[0]:
                valid_moves.remove(chosen_mv)
                valid_moves.insert(0, chosen_mv)

            cur_tag = chosen_mv.get("tag", "")
            if "[拟人]" not in cur_tag:
                chosen_mv["tag"] = f"{cur_tag} [拟人]".strip()

        self.ai_moves_cache = valid_moves
        data["moves"] = valid_moves

        winrate = data.get("winrate", 0.5)
        score_lead = data.get("score_lead", 0.0)
        player = data.get("current_player", "B")

        self.last_ownership = data.get("ownership")
        self.last_score_lead = score_lead
        self.last_winrate = winrate

        # Synchronize inspector window if open
        if self.inspector_win.isVisible():
            curr_state = self.last_board_state if self.last_board_state is not None else self.last_analyzed_state
            if curr_state is not None:
                pla_col = 1 if self.my_color == "B" else 2
                self.inspector_win.update_board(
                    curr_state,
                    ko_point=self.ko_forbidden_point,
                    player_color=pla_col,
                    ownership=self.last_ownership,
                    score_lead=self.last_score_lead
                )

        # Always update sidebar evaluation & winrate
        self.sidebar_win.update_evaluation(winrate, score_lead, player, self.ai_moves_cache)
        self._update_overlay_banner()

        best_mv = self.ai_moves_cache[0]["move"] if self.ai_moves_cache else "-"
        if self.play_mode == MODE_MASTER:
            rk_cfg = get_ladder_rank_config(self.master_rank)
            is_tease = (self.master_condition == "老朽戏顽童")
            is_awakened = self._is_tease_master_awakened()
            if is_tease:
                if is_awakened:
                    status_desc = f"【名家棋风·{self.master_name} · 🔥老怪动真格反杀】"
                else:
                    g_lbl = rk_cfg.desc if "段" in rk_cfg.desc else f"{rk_cfg.label}级位"
                    status_desc = f"【名家棋风·{self.master_name} · 🎭老朽装菜中({g_lbl}让先)】"
            elif self.master_rank == "rank_9d":
                status_desc = f"【名家棋风·{self.master_name}】{self.master_condition} (职业九段)"
            elif "段" in rk_cfg.desc:
                status_desc = f"【名家棋风·{self.master_name}】{self.master_condition} ({rk_cfg.desc}指导棋)"
            else:
                status_desc = f"【名家棋风·{self.master_name}】{self.master_condition} ({rk_cfg.label}级位指导)"
        elif self.play_mode == MODE_RANK:
            cfg = get_ladder_rank_config(self.ladder_rank)
            status_desc = f"【段位陪练】{cfg.label}"
        else:
            hum_str = " [拟人]" if self.humanized_enabled else ""
            status_desc = f"【风格工坊】{hum_str}"

        if self.turn_state == "MY_TURN":
            # Display candidate moves on the transparent overlay
            self.board_win.set_ai_analysis(data)
            self.sidebar_win.lbl_status.setText(f"{status_desc} 一选: {best_mv}")
            if self.auto_play_enabled:
                self._trigger_auto_play_schedule()
        else:
            # In opponent thinking mode: ensure board overlay stays completely clean!
            self.board_win.set_ai_analysis(None)
            self.sidebar_win.lbl_status.setText(f"{status_desc} · 对手思考中 (后台推演)")

    def _check_global_keys(self):
        if sys.platform != "win32":
            return
        try:
            # 0x1B = VK_ESCAPE: Emergency auto-play cancellation
            is_esc = (ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000) != 0
            if is_esc:
                if self.auto_player.is_executing or self.auto_player._pending_plan is not None:
                    self.auto_player.cancel_pending()
                    self.sidebar_win.lbl_status.setText("⚠️ 自动落子已紧急中止 (ESC)")
                if self.auto_play_enabled:
                    self.sidebar_win.set_auto_play(False)
                    self.on_auto_play_toggled(False)

            # 0x77 = VK_F8: Global one-shot auto-play
            is_f8 = (ctypes.windll.user32.GetAsyncKeyState(0x77) & 0x8000) != 0
            if is_f8 and not self._f8_was_down:
                self.do_one_shot_play(0)
            self._f8_was_down = is_f8

            if not self.global_space_enabled:
                return

            # 0x20 = VK_SPACE
            is_down = (ctypes.windll.user32.GetAsyncKeyState(0x20) & 0x8000) != 0
            if is_down and not self._space_was_down:
                self.toggle_turn_manual()
            self._space_was_down = is_down
        except Exception:
            pass

    def on_candidate_clicked(self, row):
        if 0 <= row < len(self.ai_moves_cache):
            pv = self.ai_moves_cache[row].get("pv", [])
            self.board_win.set_preview_variation(pv)

    @Slot(str)
    def on_engine_status(self, msg):
        self.sidebar_win.lbl_status.setText(msg)

    @Slot(str)
    def on_engine_error(self, err):
        self.sidebar_win.lbl_status.setText(f"错误: {err}")

    @Slot(str, str, str)
    def on_katago_query_failed(self, qid, err_msg, field):
        """
        Auto-recovery handler when KataGo rejects a query.
        Instantly captures clean board snapshot and re-queries without move dependency.
        """
        print(f"[App] KataGo query {qid} failed: {err_msg} (field: {field}). Executing auto-recovery...")
        self.watchdog_timer.stop()
        self.sidebar_win.lbl_status.setText("局势校准恢复中...")

        self.ko_forbidden_point = None
        self.sidebar_win.update_ko_status(False)
        self.board_win.set_ko_forbidden_point(None)

        if self.last_analyzed_state is not None:
            initial_stones = self.detector.board_to_initial_stones(self.last_analyzed_state)
        else:
            initial_stones = []

        rules = self.cfg.get("rules", "chinese")
        komi = self.cfg.get("komi", 7.5)
        override_settings = self._get_override_settings()

        if self.turn_state == "MY_TURN":
            max_visits = self.cfg.get("max_visits", 600)
            self.watchdog_timer.start(8000)
            self.katago.query_analysis(
                initial_stones=initial_stones,
                moves=[],
                next_player=self.my_color,
                rules=rules,
                komi=komi,
                max_visits=max_visits,
                override_settings=override_settings
            )
        else:
            opp_color = "W" if self.my_color == "B" else "B"
            self.katago.query_analysis(
                initial_stones=initial_stones,
                moves=[],
                next_player=opp_color,
                rules=rules,
                komi=komi,
                max_visits=800,
                override_settings=override_settings
            )

    def on_analysis_timeout(self):
        """Watchdog: triggers if KataGo does not return a response within 8.0 seconds."""
        print("[App] KataGo analysis response timed out (>8.0s). Terminating active query and resetting state.")
        self.katago.terminate_active_query()
        self.sidebar_win.lbl_status.setText("计算超时，已重置引擎 (按空格或F5重新分析)")

    # -------------------------------------------------------------
    # Option C: Auto-Player Integration (Semi-Auto & Full-Auto)
    # -------------------------------------------------------------
    @Slot(bool)
    def on_auto_play_toggled(self, enabled: bool):
        """Toggles full-auto play mode."""
        self.auto_play_enabled = enabled
        self.cfg.set("auto_play_enabled", enabled)
        self.auto_player.set_enabled(enabled)
        if enabled:
            self.sidebar_win.lbl_status.setText("🤖 全自动托管已开启 (ESC可急停)")
            if self.turn_state == "MY_TURN" and self.ai_moves_cache:
                self._trigger_auto_play_schedule()
        else:
            self.auto_player.cancel_pending()
            self.sidebar_win.lbl_status.setText("🤖 自动托管已关闭 (回归手动模式)")

    def do_one_shot_play(self, move_index: int = 0):
        """
        Semi-Auto: Executes a single immediate move with natural Bezier mouse glide.
        Triggered by F8, Ctrl+Space, or double-clicking candidate move in table.
        """
        if self.turn_state != "MY_TURN":
            self.sidebar_win.lbl_status.setText("当前非我方回合，暂不落子")
            return

        if not self.ai_moves_cache:
            self.sidebar_win.lbl_status.setText("暂无推荐选点，请稍候...")
            return

        idx = max(0, min(move_index, len(self.ai_moves_cache) - 1))
        target_obj = self.ai_moves_cache[idx]
        mv_gtp = target_obj.get("move")
        if not mv_gtp or mv_gtp.lower() in ("pass", "resign"):
            return

        coord = BoardDetector.gtp_to_coord(mv_gtp)
        if not coord:
            return

        r, c = coord
        screen_pt = self.board_win.get_screen_coords_for_intersection(r, c)
        cell_size = (self.board_win.height() - self.board_win.header_h) / 18.0

        self.sidebar_win.lbl_status.setText(f"一键代下: {mv_gtp}...")
        self.auto_player.execute_immediate_one_shot(
            target_gtp=mv_gtp,
            target_screen_pt=screen_pt,
            cell_size=cell_size
        )

    def _trigger_auto_play_schedule(self):
        """Schedules human-like cognitive delay before placing the top recommended move."""
        if not self.auto_play_enabled or self.turn_state != "MY_TURN":
            return
        if not self.ai_moves_cache:
            return

        top_mv = self.ai_moves_cache[0]
        mv_gtp = top_mv.get("move")
        if not mv_gtp or mv_gtp.lower() in ("pass", "resign"):
            return

        coord = BoardDetector.gtp_to_coord(mv_gtp)
        if not coord:
            return

        r, c = coord
        screen_pt = self.board_win.get_screen_coords_for_intersection(r, c)
        cell_size = (self.board_win.height() - self.board_win.header_h) / 18.0

        self.auto_player.schedule_auto_play(
            target_gtp=mv_gtp,
            target_screen_pt=screen_pt,
            cell_size=cell_size,
            move_info=top_mv,
            game_moves_count=len(self.game_moves),
            ladder_rank=self.ladder_rank
        )

    @Slot(str, int, int)
    def on_auto_play_completed(self, move, x, y):
        """Called when auto-player finishes moving and clicking the stone."""
        self._last_auto_played_move = move
        self.sidebar_win.lbl_status.setText(f"落子完成: {move} ➔ 切换对方思考")
        if self.turn_state == "MY_TURN":
            self.toggle_turn_manual()

    def _check_opponent_move_auto(self):
        """
        Periodically checks for opponent's move when full-auto mode is enabled.
        Features triple-redundant detection, watchdog auto-healing, and unplaced move recovery.
        """
        if not self.auto_play_enabled or self.turn_state != "OPPONENT_THINKING":
            return
        if self.last_board_state is None:
            return
        elapsed = time.time() - self._last_toggle_time
        if elapsed < 0.8:
            return

        (cap_x, cap_y, cap_w, cap_h), (pad_left, pad_top), (bw, bh) = self.board_win.get_board_capture_params(expand_ratio=0.8)
        img_rgb = self.capture.grab_rect(cap_x, cap_y, cap_w, cap_h)
        if img_rgb is None or img_rgb.size == 0:
            return

        # If opponent has been thinking > 10s, periodically reset calibration to eliminate lighting/flicker drift
        if elapsed > 10.0 and int(elapsed) % 4 == 0:
            self.detector.reset_calibration()

        board_state, _, _ = self.detector.detect_stones_expanded(img_rgb, pad_left, pad_top, bw, bh)
        my_val = BoardDetector.BLACK if self.my_color == "B" else BoardDetector.WHITE
        opp_val = BoardDetector.WHITE if self.my_color == "B" else BoardDetector.BLACK

        # 1. Self-Correction: Verify whether our previous auto-move actually landed on the real board
        if self._last_auto_played_move and elapsed >= 1.6:
            coord = BoardDetector.gtp_to_coord(self._last_auto_played_move)
            if coord:
                r, c = coord
                if board_state[r, c] != my_val:
                    print(f"[AutoPlayer] Self-check: stone at {self._last_auto_played_move} not detected on real board. Reverting to MY_TURN to retry.")
                    self.sidebar_win.lbl_status.setText(f"⚠️ 我方落子({self._last_auto_played_move})未生效，自动回切重试")
                    self._last_auto_played_move = None
                    self.toggle_turn_manual()
                    return
            self._last_auto_played_move = None

        # 2. Triple-Redundant Opponent Move Detection
        # Check A: Direct stone addition at previously empty intersection
        added_opp = np.argwhere((self.last_board_state == BoardDetector.EMPTY) & (board_state == opp_val))

        # Check B: Net count of opponent stones increased
        opp_cnt_old = np.sum(self.last_board_state == opp_val)
        opp_cnt_new = np.sum(board_state == opp_val)

        # Check C: Any stone difference on board while total stone count did not drop
        total_old = np.sum(self.last_board_state > 0)
        total_new = np.sum(board_state > 0)
        diff_count = np.sum(self.last_board_state != board_state)

        move_detected = False
        if len(added_opp) >= 1:
            move_detected = True
        elif opp_cnt_new > opp_cnt_old:
            move_detected = True
        elif diff_count >= 1 and total_new >= total_old:
            move_detected = True
        elif elapsed > 12.0 and diff_count >= 1:
            # Watchdog auto-healing: if opponent has supposedly thought for > 12s and any change exists, heal!
            print(f"[AutoPlayer] Watchdog heal: diff detected after {elapsed:.1f}s. Switching to MY_TURN.")
            move_detected = True

        if move_detected:
            print(f"[AutoPlayer] Opponent move detected (added: {len(added_opp)}, opp_cnt: {opp_cnt_old}->{opp_cnt_new}, diff: {diff_count}). Auto-switching to MY_TURN.")
            self._last_auto_played_move = None
            self.toggle_turn_manual()

    def quit_app(self):
        self.opponent_check_timer.stop()
        self.auto_player.cancel_pending()
        self.watchdog_timer.stop()
        self.key_timer.stop()
        self.katago.stop()
        self.board_win.close()
        self.sidebar_win.close()
        self.inspector_win.close()
        self.review_win.close()
        self.snip_overlay.close()
        QApplication.quit()


def main():
    # Hide command line console window immediately on Windows
    if sys.platform == "win32":
        try:
            import ctypes
            hwnd = ctypes.windll.kernel32.GetConsoleWindow()
            if hwnd:
                ctypes.windll.user32.ShowWindow(hwnd, 0)  # SW_HIDE = 0
        except Exception:
            pass

    os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "1"
    os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = "1"

    app = QApplication(sys.argv)
    assistant = GoAssistantApp()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
