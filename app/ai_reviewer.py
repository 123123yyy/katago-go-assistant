import os
import re
import json
import subprocess
import numpy as np
from typing import List, Dict, Tuple, Optional, Any

try:
    from PySide6.QtCore import QObject, Signal, QThread
except ImportError:
    from PyQt6.QtCore import QObject, QThread
    from PyQt6.QtCore import pyqtSignal as Signal

from app.sgf_repertoire import sgf_to_coord, coord_to_gtp, gtp_to_coord
from app.detector import BoardDetector


def parse_sgf_moves_and_meta(sgf_text: str) -> Tuple[Dict[str, str], List[Tuple[str, str]]]:
    """
    Parses SGF string, returns (metadata_dict, moves_list).
    moves_list is [('B', 'Q16'), ('W', 'D4'), ...]
    """
    meta = {
        "black_player": "黑方",
        "white_player": "白方",
        "result": "未知",
        "date": "",
        "event": ""
    }

    pb = re.search(r"PB\[([^\]]*)\]", sgf_text)
    if pb:
        meta["black_player"] = pb.group(1).strip()
    pw = re.search(r"PW\[([^\]]*)\]", sgf_text)
    if pw:
        meta["white_player"] = pw.group(1).strip()
    re_m = re.search(r"RE\[([^\]]*)\]", sgf_text)
    if re_m:
        meta["result"] = re_m.group(1).strip()
    dt = re.search(r"DT\[([^\]]*)\]", sgf_text)
    if dt:
        meta["date"] = dt.group(1).strip()
    ev = re.search(r"EV\[([^\]]*)\]", sgf_text)
    if ev:
        meta["event"] = ev.group(1).strip()

    move_pattern = re.compile(r";([BW])\[([a-s]{2})?\]", re.IGNORECASE)
    moves = []
    for color, coord in move_pattern.findall(sgf_text):
        c_upper = color.upper()
        if not coord or coord.lower() == "tt":
            moves.append((c_upper, "pass"))
        else:
            rc = sgf_to_coord(coord)
            if rc:
                moves.append((c_upper, coord_to_gtp(rc[0], rc[1])))

    return meta, moves


def replay_board_states(moves: List[Tuple[str, str]]) -> List[np.ndarray]:
    """
    Replays the moves sequentially on a 19x19 Go board with stone capture rules.
    Returns a list of 19x19 board states, where state[i] is the board after move i (1-indexed).
    state[0] is initial empty board.
    """
    states = []
    curr = np.zeros((19, 19), dtype=np.int32)
    states.append(np.copy(curr))

    def get_liberties(b, r, c):
        col = b[r, c]
        if col == 0:
            return set()
        visited = {(r, c)}
        queue = [(r, c)]
        libs = set()
        while queue:
            cr, cc = queue.pop(0)
            for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                nr, nc = cr + dr, cc + dc
                if 0 <= nr < 19 and 0 <= nc < 19:
                    if b[nr, nc] == 0:
                        libs.add((nr, nc))
                    elif b[nr, nc] == col and (nr, nc) not in visited:
                        visited.add((nr, nc))
                        queue.append((nr, nc))
        return libs

    def remove_group(b, r, c):
        col = b[r, c]
        if col == 0:
            return 0
        queue = [(r, c)]
        b[r, c] = 0
        cnt = 1
        while queue:
            cr, cc = queue.pop(0)
            for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                nr, nc = cr + dr, cc + dc
                if 0 <= nr < 19 and 0 <= nc < 19 and b[nr, nc] == col:
                    b[nr, nc] = 0
                    cnt += 1
                    queue.append((nr, nc))
        return cnt

    for player, mv in moves:
        if mv.lower() != "pass":
            rc = gtp_to_coord(mv)
            if rc:
                r, c = rc
                p_val = 1 if player == "B" else 2
                opp_val = 2 if player == "B" else 1
                curr[r, c] = p_val
                # Check adjacent opponent captures
                for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                    nr, nc = r + dr, c + dc
                    if 0 <= nr < 19 and 0 <= nc < 19 and curr[nr, nc] == opp_val:
                        if len(get_liberties(curr, nr, nc)) == 0:
                            remove_group(curr, nr, nc)
                # Check suicide safety (if any)
                if len(get_liberties(curr, r, c)) == 0:
                    remove_group(curr, r, c)
        states.append(np.copy(curr))

    return states


class GameReviewWorker(QThread):
    """
    Asynchronously executes full-game analysis via KataGo Analysis Engine.
    Emits progress and completion signals.
    """
    progress = Signal(int, int, str)     # current, total, text
    finished = Signal(dict)              # complete report dict
    error = Signal(str)                  # error message

    def __init__(
        self,
        engine_path: str,
        model_path: str,
        config_path: str,
        moves: List[Tuple[str, str]],
        meta: Optional[Dict[str, str]] = None,
        visits: int = 150,
        rules: str = "chinese",
        komi: float = 7.5,
        parent=None
    ):
        super().__init__(parent)
        self.engine_path = engine_path
        self.model_path = model_path
        self.config_path = config_path
        self.moves = moves
        self.meta = meta or {}
        self.visits = visits
        self.rules = rules
        self.komi = komi
        self._is_canceled = False
        self._proc = None

    def cancel(self):
        self._is_canceled = True
        if self._proc:
            try:
                self._proc.terminate()
            except Exception:
                pass

    def run(self):
        if not self.moves:
            self.error.emit("对局记录为空，无法执行复盘。")
            return

        if not os.path.exists(self.engine_path):
            self.error.emit(f"KataGo 引擎不存在: {self.engine_path}")
            return
        if not os.path.exists(self.model_path):
            self.error.emit(f"神经网络权重文件不存在: {self.model_path}")
            return
        if not os.path.exists(self.config_path):
            self.error.emit(f"配置文件不存在: {self.config_path}")
            return

        total_moves = len(self.moves)
        self.progress.emit(0, total_moves, "正在启动 KataGo 复盘分析引擎...")

        cmd = [
            self.engine_path,
            "analysis",
            "-config", self.config_path,
            "-model", self.model_path
        ]

        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                cwd=os.path.dirname(self.engine_path),
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            )
        except Exception as e:
            self.error.emit(f"启动 KataGo 引擎失败: {e}")
            return

        # Prepare KataGo moves
        katago_moves = [[player, mv] for player, mv in self.moves]

        # Analyze each turn (0 is before move 1, up to total_moves - 1)
        analyze_turns = list(range(total_moves))

        req = {
            "id": "full_game_review",
            "initialStones": [],
            "moves": katago_moves,
            "rules": self.rules,
            "komi": float(self.komi),
            "boardXSize": 19,
            "boardYSize": 19,
            "maxVisits": int(self.visits),
            "analyzeTurns": analyze_turns,
            "includeOwnership": False
        }

        try:
            self._proc.stdin.write(json.dumps(req) + "\n")
            self._proc.stdin.flush()
        except Exception as e:
            self.error.emit(f"发送复盘任务失败: {e}")
            self._cleanup()
            return

        # Replay board states for quick visual inspection
        board_states = replay_board_states(self.moves)

        # Collect results per turn
        results_by_turn: Dict[int, dict] = {}
        processed_count = 0

        while processed_count < total_moves and not self._is_canceled:
            line = self._proc.stdout.readline()
            if not line:
                break
            line = line.strip()
            if not line:
                continue

            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue

            if "error" in data:
                continue

            turn_num = data.get("turnNumber")
            if turn_num is not None and 0 <= turn_num < total_moves:
                results_by_turn[turn_num] = data
                processed_count += 1
                pct = int((processed_count / total_moves) * 100)
                self.progress.emit(
                    processed_count,
                    total_moves,
                    f"正在深度分析第 {processed_count}/{total_moves} 手 ({pct}%)..."
                )

        self._cleanup()

        if self._is_canceled:
            return

        if not results_by_turn:
            self.error.emit("复盘分析未返回有效结果。")
            return

        # Build turn analysis report
        report = self._build_report(results_by_turn, board_states)
        self.finished.emit(report)

    def _cleanup(self):
        if self._proc:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=1)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None

    def _build_report(self, results_by_turn: Dict[int, dict], board_states: List[np.ndarray]) -> dict:
        total = len(self.moves)
        turns_detail = []

        black_moves = 0
        white_moves = 0
        b_top1 = 0
        b_top3 = 0
        w_top1 = 0
        w_top3 = 0
        b_score_loss_sum = 0.0
        w_score_loss_sum = 0.0
        b_blunders = []
        w_blunders = []

        winrate_history = []
        score_history = []

        for turn_idx in range(total):
            player, actual_mv = self.moves[turn_idx]
            turn_data = results_by_turn.get(turn_idx)

            if not turn_data or "moveInfos" not in turn_data or not turn_data["moveInfos"]:
                continue

            move_infos = turn_data["moveInfos"]
            root_info = turn_data.get("rootInfo", {})

            # Turn winrate & scoreLead normalized to Black's perspective
            root_wr = root_info.get("winrate", 0.5)
            root_score = root_info.get("scoreLead", 0.0)
            if player == "W":
                b_wr_curr = 1.0 - root_wr
                b_score_curr = -root_score
            else:
                b_wr_curr = root_wr
                b_score_curr = root_score

            winrate_history.append(b_wr_curr)
            score_history.append(b_score_curr)

            best_ai_mv = move_infos[0].get("move", "")
            top3_moves = [m.get("move", "") for m in move_infos[:3]]

            # Match checks
            is_top1 = (actual_mv.upper() == best_ai_mv.upper())
            is_top3 = any(actual_mv.upper() == m.upper() for m in top3_moves)

            # Find actual move info if searched by KataGo
            actual_info = None
            for m in move_infos:
                if m.get("move", "").upper() == actual_mv.upper():
                    actual_info = m
                    break

            best_lead = move_infos[0].get("scoreLead", root_score)
            best_wr = move_infos[0].get("winrate", root_wr)

            if actual_info:
                actual_lead = actual_info.get("scoreLead", best_lead)
                actual_wr = actual_info.get("winrate", best_wr)
            else:
                # Actual move was not in KataGo candidate list (worse than lowest)
                worst_in_list = move_infos[-1]
                actual_lead = worst_in_list.get("scoreLead", root_score)
                actual_wr = worst_in_list.get("winrate", root_wr)

            # Score loss for the moving player
            if player == "B":
                score_loss = max(0.0, best_lead - actual_lead)
                wr_loss = max(0.0, best_wr - actual_wr)
            else:
                score_loss = max(0.0, actual_lead - best_lead)
                wr_loss = max(0.0, actual_wr - best_wr)

            # Categorize judgment & 6-grade classification matching Zhangqi.com
            if score_loss <= 0.3:
                grade = "最佳"
                judgment = "优着"
            elif score_loss <= 1.0:
                grade = "好手"
                judgment = "好手"
            elif score_loss <= 2.0:
                grade = "一般"
                judgment = "正常"
            elif score_loss <= 3.5:
                grade = "欠佳"
                judgment = "缓手"
            elif score_loss <= 6.0:
                grade = "不好"
                judgment = "恶手"
            else:
                grade = "恶手"
                judgment = "大漏勺"

            pv = move_infos[0].get("pv", [])

            # Turn difficulty estimate based on position branch complexity
            viable_moves = [m for m in move_infos if abs(m.get("scoreLead", best_lead) - best_lead) <= 2.5]
            turn_diff = min(75.0, max(15.0, 15.0 + len(viable_moves) * 4.8 + min(15.0, abs(root_score) * 0.2)))

            # Turn item
            turn_item = {
                "turn": turn_idx + 1,
                "player": player,
                "actual_move": actual_mv,
                "ai_move": best_ai_mv,
                "is_top1": is_top1,
                "is_top3": is_top3,
                "winrate": b_wr_curr,
                "score_lead": b_score_curr,
                "score_loss": round(score_loss, 1),
                "wr_loss": round(wr_loss * 100, 1),
                "judgment": judgment,
                "grade": grade,
                "difficulty": round(turn_diff, 1),
                "pv": pv,
                "move_infos": move_infos,
                "board_after": board_states[turn_idx + 1] if turn_idx + 1 < len(board_states) else None
            }
            turns_detail.append(turn_item)

            if player == "B":
                black_moves += 1
                if is_top1:
                    b_top1 += 1
                if is_top3:
                    b_top3 += 1
                b_score_loss_sum += score_loss
                if score_loss >= 3.5:
                    b_blunders.append(turn_item)
            else:
                white_moves += 1
                if is_top1:
                    w_top1 += 1
                if is_top3:
                    w_top3 += 1
                w_score_loss_sum += score_loss
                if score_loss >= 3.5:
                    w_blunders.append(turn_item)

        b_top1_pct = round((b_top1 / max(1, black_moves)) * 100, 1)
        b_top3_pct = round((b_top3 / max(1, black_moves)) * 100, 1)
        b_apl = round(b_score_loss_sum / max(1, black_moves), 2)

        w_top1_pct = round((w_top1 / max(1, white_moves)) * 100, 1)
        w_top3_pct = round((w_top3 / max(1, white_moves)) * 100, 1)
        w_apl = round(w_score_loss_sum / max(1, white_moves), 2)

        # Rank estimation function
        def calc_rank(apl: float, top1: float) -> str:
            if top1 >= 68.0 and apl <= 1.9:
                return "半神/AI (12) ±0.46"
            elif apl <= 1.0:
                return "职业九段 ±0.30"
            elif apl <= 1.5:
                return "业余7段 ±0.35"
            elif apl <= 2.2:
                return "业余5段 ±0.40"
            elif apl <= 2.8:
                return "1.6段 ±0.46"
            elif apl <= 3.5:
                return "业余1段 ±0.50"
            elif apl <= 4.8:
                return "业余3级 ±0.60"
            elif apl <= 6.5:
                return "业余8级 ±0.80"
            else:
                return "12级 ±1.00"

        b_rank = calc_rank(b_apl, b_top1_pct)
        w_rank = calc_rank(w_apl, w_top1_pct)

        # Average difficulty
        b_diff_list = [t["difficulty"] for t in turns_detail if t["player"] == "B"]
        w_diff_list = [t["difficulty"] for t in turns_detail if t["player"] == "W"]
        b_avg_diff = round(float(np.mean(b_diff_list)), 1) if b_diff_list else 35.0
        w_avg_diff = round(float(np.mean(w_diff_list)), 1) if w_diff_list else 30.0

        # Good move percentage (最佳 + 好手, score_loss <= 1.0)
        b_good_cnt = sum(1 for t in turns_detail if t["player"] == "B" and t["score_loss"] <= 1.0)
        w_good_cnt = sum(1 for t in turns_detail if t["player"] == "W" and t["score_loss"] <= 1.0)
        b_good_pct = round((b_good_cnt / max(1, black_moves)) * 100, 1)
        w_good_pct = round((w_good_cnt / max(1, white_moves)) * 100, 1)

        # AI Interval detection for both Black and White
        pb = self.meta.get("black_player", "黑方")
        pw = self.meta.get("white_player", "白方")

        def detect_player_ai(turns_subset):
            for idx in range(len(turns_subset) - 15):
                win_slice = turns_subset[idx : idx + 16]
                matches = sum(1 for st in win_slice if st["is_top1"] or st["score_loss"] <= 0.6)
                pct = (matches / 16.0) * 100
                if pct >= 80.0:
                    return {
                        "detected": True,
                        "start": win_slice[0]["turn"],
                        "end": win_slice[-1]["turn"],
                        "pct": round(pct, 1)
                    }
            return {"detected": False, "start": 0, "end": 0, "pct": 0.0}

        b_turns = [t for t in turns_detail if t["player"] == "B"]
        w_turns = [t for t in turns_detail if t["player"] == "W"]
        b_res = detect_player_ai(b_turns)
        w_res = detect_player_ai(w_turns)

        # Build clear diagnostic message and verdict
        if w_res["detected"] and not b_res["detected"]:
            ai_interval = {
                "detected": True,
                "player": "W",
                "player_name": pw,
                "start": w_res["start"],
                "end": w_res["end"],
                "pct": w_res["pct"],
                "msg": f"⚠️ 检测到 白方 ({pw}) 疑似AI区间 (第 {w_res['start']} ~ {w_res['end']} 手，局部吻合度 {int(w_res['pct'])}%)",
                "verdict": f"AI 拟合度诊断: 白方 ({pw}) 存在局部 100% 极高吻合度区间，疑似使用 AI 辅助；黑方 ({pb}) 吻合度正常，为人类水平。",
                "black_is_ai": False,
                "white_is_ai": True,
            }
        elif b_res["detected"] and not w_res["detected"]:
            ai_interval = {
                "detected": True,
                "player": "B",
                "player_name": pb,
                "start": b_res["start"],
                "end": b_res["end"],
                "pct": b_res["pct"],
                "msg": f"⚠️ 检测到 黑方 ({pb}) 疑似AI区间 (第 {b_res['start']} ~ {b_res['end']} 手，局部吻合度 {int(b_res['pct'])}%)",
                "verdict": f"AI 拟合度诊断: 黑方 ({pb}) 存在局部极高吻合度区间，疑似使用 AI 辅助；白方 ({pw}) 吻合度正常，为人类水平。",
                "black_is_ai": True,
                "white_is_ai": False,
            }
        elif b_res["detected"] and w_res["detected"]:
            ai_interval = {
                "detected": True,
                "player": "BOTH",
                "player_name": f"{pb} & {pw}",
                "start": min(b_res["start"], w_res["start"]),
                "end": max(b_res["end"], w_res["end"]),
                "pct": max(b_res["pct"], w_res["pct"]),
                "msg": f"⚠️ 检测到双方均存在疑似AI区间 (黑第{b_res['start']}-{b_res['end']}手，白第{w_res['start']}-{w_res['end']}手)",
                "verdict": f"AI 拟合度诊断: 双方均表现出超高吻合度特征，疑似神仙对局或双方均使用 AI 辅助。",
                "black_is_ai": True,
                "white_is_ai": True,
            }
        else:
            ai_interval = {
                "detected": False,
                "player": "NONE",
                "player_name": "",
                "start": 0,
                "end": 0,
                "pct": 0.0,
                "msg": "✓ 全盘未检测到任何一方存在疑似 AI 区间 (双方落子符合人类特征)",
                "verdict": f"AI 拟合度诊断: 全盘未发现异常高吻合区间，黑方 ({pb}) 与白方 ({pw}) 均表现为人类正常思维特征。",
                "black_is_ai": False,
                "white_is_ai": False,
            }

        # Compute grade distribution by stage
        stages = ["全盘", "布局", "中盘", "官子"]
        grade_order = ["最佳", "好手", "一般", "欠佳", "不好", "恶手"]
        stage_stats = {}
        for stg in stages:
            if stg == "布局":
                stg_turns = [t for t in turns_detail if t["turn"] <= 50]
            elif stg == "中盘":
                stg_turns = [t for t in turns_detail if 50 < t["turn"] <= 150]
            elif stg == "官子":
                stg_turns = [t for t in turns_detail if t["turn"] > 150]
            else:
                stg_turns = turns_detail

            b_stg = [t for t in stg_turns if t["player"] == "B"]
            w_stg = [t for t in stg_turns if t["player"] == "W"]

            def get_dist(turn_list):
                tot = max(1, len(turn_list))
                res = {}
                for g in grade_order:
                    cnt = sum(1 for t in turn_list if t["grade"] == g)
                    pct = round((cnt / tot) * 100, 1)
                    res[g] = {"count": cnt, "pct": pct}
                return res

            b_apl_stg = round(float(np.mean([t["score_loss"] for t in b_stg])), 2) if b_stg else 0.0
            w_apl_stg = round(float(np.mean([t["score_loss"] for t in w_stg])), 2) if w_stg else 0.0
            b_top1_stg = round(sum(1 for t in b_stg if t["is_top1"]) / max(1, len(b_stg)) * 100, 1)
            w_top1_stg = round(sum(1 for t in w_stg if t["is_top1"]) / max(1, len(w_stg)) * 100, 1)

            stage_stats[stg] = {
                "black_dist": get_dist(b_stg),
                "white_dist": get_dist(w_stg),
                "black_apl": b_apl_stg,
                "white_apl": w_apl_stg,
                "black_top1_pct": b_top1_stg,
                "white_top1_pct": w_top1_stg,
                "black_moves": len(b_stg),
                "white_moves": len(w_stg),
            }

        return {
            "meta": self.meta,
            "total_moves": total,
            "black_moves": black_moves,
            "white_moves": white_moves,
            "black_top1_pct": b_top1_pct,
            "black_top3_pct": b_top3_pct,
            "black_good_pct": b_good_pct,
            "black_apl": b_apl,
            "black_rank": b_rank,
            "black_difficulty": b_avg_diff,
            "black_blunders": b_blunders,
            "white_top1_pct": w_top1_pct,
            "white_top3_pct": w_top3_pct,
            "white_good_pct": w_good_pct,
            "white_apl": w_apl,
            "white_rank": w_rank,
            "white_difficulty": w_avg_diff,
            "white_blunders": w_blunders,
            "winrate_history": winrate_history,
            "score_history": score_history,
            "ai_interval": ai_interval,
            "stage_stats": stage_stats,
            "turns": turns_detail
        }


def export_annotated_sgf(report: dict, output_path: str) -> bool:
    """Exports annotated SGF with winrate and loss comments."""
    try:
        meta = report.get("meta", {})
        turns = report.get("turns", [])
        pb = meta.get("black_player", "黑方")
        pw = meta.get("white_player", "白方")
        re_str = meta.get("result", "")
        dt_str = meta.get("date", "")

        sgf_lines = [
            "(;GM[1]FF[4]CA[UTF-8]AP[KataGoReviewer:v1.0]SZ[19]",
            f"PB[{pb}]PW[{pw}]RE[{re_str}]DT[{dt_str}]KM[7.5]RU[Chinese]",
        ]

        from app.sgf_repertoire import coord_to_sgf, gtp_to_coord

        for t in turns:
            p = t["player"]
            mv = t["actual_move"]
            if mv.lower() == "pass":
                sgf_coord = "tt"
            else:
                rc = gtp_to_coord(mv)
                sgf_coord = coord_to_sgf(rc[0], rc[1]) if rc else ""

            comm = (
                f"第{t['turn']}手 {p}: 胜率 {t['winrate']*100:.1f}% | "
                f"领先 {t['score_lead']:+.1f}目 | 亏损 {t['score_loss']:.1f}目 ({t['grade']}) | "
                f"AI一选: {t['ai_move']}"
            )
            sgf_lines.append(f";{p}[{sgf_coord}]C[{comm}]")

        sgf_lines.append(")")
        with open(output_path, "w", encoding="utf-8") as f:
            f.write("\n".join(sgf_lines))
        return True
    except Exception as e:
        print(f"Error exporting SGF: {e}")
        return False
