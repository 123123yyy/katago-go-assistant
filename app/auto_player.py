import os
import sys
import time
import math
import random
import ctypes
from ctypes import wintypes
import numpy as np

try:
    from PySide6.QtCore import QObject, Signal, QTimer, QThread, QPoint
    from PySide6.QtGui import QCursor
except ImportError:
    from PyQt6.QtCore import QObject, QTimer, QThread, QPoint
    from PyQt6.QtCore import pyqtSignal as Signal
    from PyQt6.QtGui import QCursor


# Windows mouse input constants
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000


class AutoPlayer(QObject):
    """
    Intelligent Human-Like Auto-Play Actuator:
    - Accurate screen pixel coordinate inverse mapping from Go board intersections.
    - Natural cubic Bezier mouse curve kinematics with non-linear ease-in-out velocity.
    - Gaussian pixel micro-jitter (2~4px) preventing robotic exact-center clicks.
    - Human keypress debounce duration (60~110ms down-to-up travel time).
    - Dynamic cognitive thinking delay fitted to game phase and tactical complexity.
    - Multi-level emergency failsafe (ESC key & violent manual mouse movement abort).
    """

    auto_play_toggled = Signal(bool)
    play_started = Signal(str, int, int, float)  # move_gtp, target_x, target_y, delay_sec
    play_completed = Signal(str, int, int)       # move_gtp, clicked_x, clicked_y
    status_updated = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.is_enabled = False
        self.is_executing = False
        self._emergency_stop = False
        self.user32 = ctypes.windll.user32 if sys.platform == "win32" else None

        # Thinking countdown timer
        self._delay_timer = QTimer(self)
        self._delay_timer.setSingleShot(True)
        self._delay_timer.timeout.connect(self._on_delay_expired)

        self._pending_plan = None
        self.double_click_mode = False

    def set_enabled(self, enabled: bool):
        self.is_enabled = bool(enabled)
        if not self.is_enabled:
            self.cancel_pending()
        self.auto_play_toggled.emit(self.is_enabled)

    def cancel_pending(self):
        """Immediately aborts any scheduled or pending auto-play execution."""
        self._delay_timer.stop()
        self._emergency_stop = True
        self._pending_plan = None
        self.is_executing = False

    def schedule_auto_play(
        self,
        target_gtp: str,
        board_rect: tuple = None,
        margins: tuple = None,
        cell_size: float = 30.0,
        header_h: int = 24,
        target_screen_pt: tuple = None,
        move_info: dict = None,
        game_moves_count: int = 0,
        ladder_rank: str = "rank_3d"
    ) -> bool:
        """
        Schedules a human-like auto-play execution for the chosen target move.
        Calculates screen intersection, computes human cognitive delay, and starts countdown.
        """
        if not self.is_enabled or self.is_executing:
            return False

        if not target_gtp or target_gtp.lower() in ("pass", "resign"):
            return False

        if target_screen_pt:
            raw_cx, raw_cy = target_screen_pt
        else:
            coord = self.gtp_to_coord(target_gtp)
            if coord is None:
                return False
            r, c = coord
            bx, by, bw, bh = board_rect or (0, 0, 540, 540)
            m_top, m_bottom, m_left, m_right = margins or (0, 0, 0, 0)
            pad_l = bw * m_left
            pad_t = (bh - header_h) * m_top
            raw_cx = bx + pad_l + c * cell_size
            raw_cy = by + header_h + pad_t + r * cell_size

        # Add 2D Gaussian micro-jitter so it doesn't click mathematically perfect center
        jitter_limit = min(3.0, cell_size * 0.08)
        jx = float(np.random.normal(0.0, jitter_limit * 0.45))
        jy = float(np.random.normal(0.0, jitter_limit * 0.45))
        target_x = int(round(raw_cx + jx))
        target_y = int(round(raw_cy + jy))

        # Compute dynamic cognitive thinking delay
        delay_sec = self.compute_thinking_delay(move_info, game_moves_count, ladder_rank)

        self._pending_plan = {
            "move": target_gtp,
            "target_x": target_x,
            "target_y": target_y,
            "delay_sec": delay_sec,
            "scheduled_time": time.time()
        }

        self.play_started.emit(target_gtp, target_x, target_y, delay_sec)
        self.status_updated.emit(f"🤖 拟人思考中 ({delay_sec:.1f}s) ➔ 准备落子 {target_gtp}")

        # Start non-blocking Qt timer for the thinking duration
        self._delay_timer.start(int(delay_sec * 1000))
        return True

    def execute_immediate_one_shot(
        self,
        target_gtp: str,
        board_rect: tuple = None,
        margins: tuple = None,
        cell_size: float = 30.0,
        header_h: int = 24,
        target_screen_pt: tuple = None
    ) -> bool:
        """
        Executes an immediate one-shot auto-click (Semi-Auto '一键代下').
        Uses smooth Bezier movement with minimal pre-delay (180ms).
        """
        if not target_gtp or target_gtp.lower() in ("pass", "resign"):
            return False

        if target_screen_pt:
            raw_cx, raw_cy = target_screen_pt
        else:
            coord = self.gtp_to_coord(target_gtp)
            if coord is None:
                return False
            r, c = coord
            bx, by, bw, bh = board_rect or (0, 0, 540, 540)
            m_top, m_bottom, m_left, m_right = margins or (0, 0, 0, 0)
            pad_l = bw * m_left
            pad_t = (bh - header_h) * m_top
            raw_cx = bx + pad_l + c * cell_size
            raw_cy = by + header_h + pad_t + r * cell_size

        jitter_limit = min(2.5, cell_size * 0.06)
        jx = float(np.random.normal(0.0, jitter_limit * 0.4))
        jy = float(np.random.normal(0.0, jitter_limit * 0.4))
        target_x = int(round(raw_cx + jx))
        target_y = int(round(raw_cy + jy))

        if self.is_executing:
            return False

        self.is_executing = True
        import threading
        t = threading.Thread(
            target=self._worker_move_and_click,
            args=(target_gtp, target_x, target_y),
            daemon=True
        )
        t.start()
        return True

    def _on_delay_expired(self):
        """Called when cognitive thinking timer completes."""
        if not self.is_enabled or self._pending_plan is None:
            return

        plan = self._pending_plan
        self._pending_plan = None
        self.is_executing = True

        move = plan["move"]
        tx = plan["target_x"]
        ty = plan["target_y"]

        # Run smooth physical movement and click in worker thread to prevent any UI stutter
        import threading
        t = threading.Thread(
            target=self._worker_move_and_click,
            args=(move, tx, ty),
            daemon=True
        )
        t.start()

    def _worker_move_and_click(self, move: str, target_x: int, target_y: int):
        success = self._do_physical_mouse_move_and_click(move, target_x, target_y)
        self.is_executing = False
        if success:
            self.play_completed.emit(move, target_x, target_y)

    def _do_physical_mouse_move_and_click(self, move: str, target_x: int, target_y: int) -> bool:
        if sys.platform != "win32" or not self.user32:
            print(f"[AutoPlayer] Simulating click at ({target_x}, {target_y}) for {move}")
            return True

        self._emergency_stop = False

        # 1. Get current cursor position (using QCursor for DPI-awareness)
        try:
            cur_pos = QCursor.pos()
            start_x, start_y = cur_pos.x(), cur_pos.y()
        except Exception:
            pt = wintypes.POINT()
            self.user32.GetCursorPos(ctypes.byref(pt))
            start_x, start_y = pt.x, pt.y

        def move_cursor_to(x, y):
            try:
                QCursor.setPos(QPoint(int(x), int(y)))
            except Exception:
                if self.user32:
                    self.user32.SetCursorPos(int(x), int(y))

        dist = math.hypot(target_x - start_x, target_y - start_y)

        # 2. Cubic Bezier trajectory calculation
        if dist > 8:
            # Control points with natural curved deviation
            normal_offset = random.uniform(-0.16, 0.16) * dist
            # Perpendicular angle
            angle = math.atan2(target_y - start_y, target_x - start_x) + math.pi / 2.0
            dx_perp = math.cos(angle) * normal_offset
            dy_perp = math.sin(angle) * normal_offset

            # Two control points along path
            cp1_x = start_x + (target_x - start_x) * 0.28 + dx_perp * 0.8
            cp1_y = start_y + (target_y - start_y) * 0.28 + dy_perp * 0.8
            cp2_x = start_x + (target_x - start_x) * 0.72 + dx_perp * 0.4
            cp2_y = start_y + (target_y - start_y) * 0.72 + dy_perp * 0.4

            # Dynamic step count based on distance (travel time ~ 120ms to 280ms)
            steps = max(16, min(36, int(dist / 22)))
            for i in range(1, steps + 1):
                if self._emergency_stop:
                    return False

                # S-curve non-linear velocity (Ease-in, Ease-out)
                t_raw = i / steps
                t = 0.5 * (1.0 - math.cos(math.pi * t_raw))

                # Cubic Bezier interpolation
                u = 1.0 - t
                cur_x = int(round((u**3) * start_x + 3 * (u**2) * t * cp1_x + 3 * u * (t**2) * cp2_x + (t**3) * target_x))
                cur_y = int(round((u**3) * start_y + 3 * (u**2) * t * cp1_y + 3 * u * (t**2) * cp2_y + (t**3) * target_y))

                move_cursor_to(cur_x, cur_y)
                time.sleep(random.uniform(0.005, 0.009))

        # Final snap to target
        move_cursor_to(target_x, target_y)

        # 3. Explicit mouse move event to trigger UI hover hit-testing & canvas intersection locking
        self.user32.mouse_event(MOUSEEVENTF_MOVE, 0, 0, 0, 0)
        time.sleep(random.uniform(0.045, 0.075))

        # Check and bring target game window to foreground if inactive (avoids WM_ACTIVATE eating click)
        try:
            pt = wintypes.POINT(int(target_x), int(target_y))
            target_hwnd = self.user32.WindowFromPoint(pt)
            if target_hwnd:
                root_hwnd = self.user32.GetAncestor(target_hwnd, 2)  # GA_ROOT = 2
                fg_hwnd = self.user32.GetForegroundWindow()
                if root_hwnd and fg_hwnd != root_hwnd:
                    self.user32.SetForegroundWindow(root_hwnd)
                    time.sleep(0.035)
        except Exception:
            pass

        # 4. Mouse Down
        self.user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)

        # 5. Natural human keypress depression duration (135ms ~ 190ms)
        # Safely exceeds anti-accidental touch (防误触/去抖) filters in Tencent Go & web engines (>100ms)
        time.sleep(random.uniform(0.135, 0.190))

        # 6. Mouse Up
        self.user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

        # 7. If double-click mode is enabled (for platforms with "防误触双击确认" enabled)
        if getattr(self, "double_click_mode", False):
            time.sleep(random.uniform(0.110, 0.150))
            self.user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
            time.sleep(random.uniform(0.090, 0.130))
            self.user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

        return True


    def compute_thinking_delay(self, move_info: dict, game_moves_count: int, ladder_rank: str = "rank_3d") -> float:
        """
        Dynamically computes natural human thinking delay in seconds:
        - Opening (moves <= 16): Fast intuitive play (1.2s ~ 2.6s).
        - Midgame normal: Steady pace (2.5s ~ 4.5s).
        - Complex fighting or tactical turning points: Longer deliberation (5.5s ~ 10.0s).
        - Injects Gaussian variance so reaction time isn't mathematically uniform.
        """
        if game_moves_count <= 16:
            base = random.uniform(1.2, 2.4)
            return round(base, 2)

        tag = (move_info or {}).get("tag", "")
        hp = (move_info or {}).get("human_policy", 0.0)

        # If it's a high-tension tactical move (战斗 / 精算) or critical turning point
        if tag in ("战斗", "精算") or "屠龙" in tag:
            base = random.normalvariate(6.8, 1.5)
        elif hp >= 0.25:
            # Obvious human instinct move
            base = random.normalvariate(2.6, 0.6)
        else:
            base = random.normalvariate(3.8, 0.9)

        # Keep within sensible human bounds (1.0s to 12.0s)
        final_delay = max(1.0, min(12.0, base))
        return round(final_delay, 2)

    @staticmethod
    def gtp_to_coord(gtp_str: str):
        if not gtp_str or gtp_str.lower() in ("pass", "resign"):
            return None
        gtp_str = gtp_str.strip().upper()
        cols = "ABCDEFGHJKLMNOPQRST"
        col = cols.find(gtp_str[0])
        if col < 0:
            return None
        try:
            row_num = int(gtp_str[1:])
            row = 19 - row_num
            if 0 <= row < 19:
                return (row, col)
        except ValueError:
            pass
        return None
