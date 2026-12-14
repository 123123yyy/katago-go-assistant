import os
import sys
import json
import uuid
import threading
import subprocess
import time

try:
    from PySide6.QtCore import QObject, Signal
except ImportError:
    from PyQt6.QtCore import QObject
    from PyQt6.QtCore import pyqtSignal as Signal


class KataGoClient(QObject):
    """
    Manages communication with KataGo Analysis Engine via JSON over stdin/stdout.
    """
    analysis_ready = Signal(dict)       # Parsed result dict
    engine_status_changed = Signal(str) # Status message, e.g. "Ready", "Analyzing", "Error"
    engine_error = Signal(str)          # Error message
    query_failed = Signal(str, str, str) # query_id, error_msg, field

    def __init__(self, engine_path, model_path, config_path, human_model_path=None):
        super().__init__()
        self.engine_path = os.path.abspath(engine_path)
        self.model_path = os.path.abspath(model_path)
        self.config_path = os.path.abspath(config_path)
        self.human_model_path = os.path.abspath(human_model_path) if human_model_path else None
        self.has_human_model = bool(self.human_model_path and os.path.exists(self.human_model_path))

        self.proc = None
        self.reader_thread = None
        self.stderr_thread = None
        self.is_running = False
        self._lock = threading.Lock()
        self.pending_queries = {}
        self.latest_query_id = None

    def start(self):
        """Starts the katago.exe analysis subprocess."""
        if self.is_running:
            return True

        if not os.path.exists(self.engine_path):
            err = f"KataGo 可执行文件不存在: {self.engine_path}"
            self.engine_error.emit(err)
            return False

        if not os.path.exists(self.model_path):
            err = f"KataGo 神经网络模型不存在: {self.model_path}"
            self.engine_error.emit(err)
            return False

        if not os.path.exists(self.config_path):
            err = f"KataGo 配置文件不存在: {self.config_path}"
            self.engine_error.emit(err)
            return False

        # Re-check human model on disk dynamically
        self.has_human_model = bool(self.human_model_path and os.path.exists(self.human_model_path))

        engine_dir = os.path.dirname(self.engine_path)
        cmd = [
            self.engine_path,
            "analysis",
            "-config", self.config_path,
            "-model", self.model_path,
        ]
        if self.has_human_model:
            cmd.extend(["-human-model", self.human_model_path])
            self.engine_status_changed.emit("正在启动 KataGo 引擎 (HumanSL 拟人双模型)...")
        else:
            self.engine_status_changed.emit("正在启动 KataGo 引擎...")

        try:
            # Set cwd to engine dir so it loads all DLLs located next to katago.exe
            self.proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                bufsize=1,
                cwd=engine_dir,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            )
            self.is_running = True

            self.reader_thread = threading.Thread(target=self._read_stdout, daemon=True)
            self.reader_thread.start()

            self.stderr_thread = threading.Thread(target=self._read_stderr, daemon=True)
            self.stderr_thread.start()

            self.engine_status_changed.emit("KataGo 引擎已就绪")
            return True
        except Exception as e:
            err = f"启动 KataGo 引擎失败: {e}"
            self.engine_error.emit(err)
            self.engine_status_changed.emit("引擎启动失败")
            return False

    def stop(self):
        """Stops the subprocess."""
        self.is_running = False
        if self.proc:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=2)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None
        self.engine_status_changed.emit("引擎已停止")

    def _read_stdout(self):
        """Worker thread to read single-line JSON responses from KataGo stdout."""
        while self.is_running and self.proc and self.proc.stdout:
            try:
                line = self.proc.stdout.readline()
                if not line:
                    break
                line = line.strip()
                if not line:
                    continue

                # Parse JSON
                try:
                    data = json.loads(line)
                    # If this is a termination confirmation, ignore
                    if data.get("action") == "terminate":
                        continue

                    # If this is a query error response from KataGo Analysis Engine
                    if "error" in data:
                        err_msg = str(data.get("error", "未知错误"))
                        qid = str(data.get("id", ""))
                        fld = str(data.get("field", ""))
                        print(f"[KataGoClient] Query {qid} error on field '{fld}': {err_msg}")
                        self.query_failed.emit(qid, err_msg, fld)
                        continue

                    # If this is an analysis result
                    if "rootInfo" in data and "moveInfos" in data:
                        parsed = self._parse_analysis(data)
                        self.analysis_ready.emit(parsed)
                        self.engine_status_changed.emit(f"分析完成: 胜率 {parsed['winrate']:.1%}")
                except json.JSONDecodeError:
                    pass
            except Exception as e:
                break
        self.is_running = False

    def _read_stderr(self):
        """Worker thread to monitor KataGo stderr logs."""
        while self.is_running and self.proc and self.proc.stderr:
            try:
                line = self.proc.stderr.readline()
                if not line:
                    break
                line = line.strip()
                if line:
                    # Check for initialization indicators
                    if "Started" in line or "Ready" in line or "GTP ready" in line:
                        self.engine_status_changed.emit(f"KataGo: {line}")
                    elif "fatal" in line.lower():
                        self.engine_status_changed.emit(f"KataGo 严重错误: {line}")
                    elif "error" in line.lower():
                        # Log to stdout/debug; query_failed will trigger auto-recovery cleanly without corrupting UI status
                        print(f"[KataGo stderr] {line}")
            except Exception:
                break

    def query_analysis(self, initial_stones=None, moves=None, next_player="B", rules="chinese", komi=7.5, max_visits=400, override_settings=None, human_profile=None, human_weight=None):
        """
        Submits an analysis query to KataGo.
        initial_stones: list of ["B" or "W", "coord"] e.g. [["B", "Q16"], ["W", "D4"]]
        moves: list of ["B" or "W", "coord"] for continuous game progression
        next_player: "B" or "W"
        override_settings: optional dict of parameters to override (e.g. playoutDoublingAdvantage, staticScoreUtilityFactor)
        human_profile: optional humanSL profile, e.g. "rank_9d", "rank_1d", "rank_20k"
        human_weight: float 0.0 ~ 1.0 (proportion of human policy influence)
        """
        if not self.is_running or not self.proc:
            if not self.start():
                return None

        query_id = f"query_{uuid.uuid4().hex[:8]}"
        self.latest_query_id = query_id

        req = {
            "id": query_id,
            "initialStones": initial_stones if initial_stones is not None else [],
            "initialPlayer": next_player,
            "moves": moves if moves is not None else [],
            "rules": rules,
            "komi": float(komi),
            "boardXSize": 19,
            "boardYSize": 19,
            "maxVisits": int(max_visits),
            "includeOwnership": True,
            "includePolicy": True
        }
        
        merged_overrides = dict(override_settings or {})
        if self.has_human_model and human_profile:
            merged_overrides["humanSLProfile"] = human_profile
            # Official KataGo Analysis Engine settings for PIKL human-like play:
            # Force MCTS to allocate 80% of search playouts exploring top human moves
            # so they get visited, evaluated with exact winrates/scores, and returned in moveInfos.
            if "humanSLRootExploreProbWeightless" not in merged_overrides:
                merged_overrides["humanSLRootExploreProbWeightless"] = 0.80
            if "humanSLCpuctPermanent" not in merged_overrides:
                merged_overrides["humanSLCpuctPermanent"] = 2.0
            if "humanSLChosenMoveProp" not in merged_overrides:
                merged_overrides["humanSLChosenMoveProp"] = 1.0
            if "humanSLChosenMoveIgnorePass" not in merged_overrides:
                merged_overrides["humanSLChosenMoveIgnorePass"] = True
            if "ignorePreRootHistory" not in merged_overrides:
                merged_overrides["ignorePreRootHistory"] = False


        if merged_overrides:
            req["overrideSettings"] = merged_overrides

        json_str = json.dumps(req) + "\n"
        try:
            with self._lock:
                if self.proc and self.proc.stdin:
                    self.proc.stdin.write(json_str)
                    self.proc.stdin.flush()
                    self.engine_status_changed.emit(f"正在分析... (轮到{'黑' if next_player == 'B' else '白'}方)")
                    return query_id
        except Exception as e:
            self.engine_error.emit(f"写入 KataGo 失败: {e}")
            return None

    def terminate_active_query(self, query_id=None):
        """
        Instantly terminates ongoing queries (e.g. background ponder query).
        Sends terminate_all if no specific id is given, aborting in < 1 ms.
        """
        if not self.is_running or not self.proc or not self.proc.stdin:
            return
        if query_id:
            term_req = {
                "id": f"term_{uuid.uuid4().hex[:6]}",
                "action": "terminate",
                "terminateId": query_id
            }
        else:
            term_req = {
                "id": f"term_{uuid.uuid4().hex[:6]}",
                "action": "terminate_all"
            }
        try:
            with self._lock:
                self.proc.stdin.write(json.dumps(term_req) + "\n")
                self.proc.stdin.flush()
        except Exception as e:
            print(f"[KataGoClient] Error terminating query: {e}")

    def _parse_analysis(self, data):
        """
        Formats KataGo JSON output into a structured dict for the UI.
        """
        root = data.get("rootInfo", {})
        winrate = root.get("winrate", 0.5)
        score_lead = root.get("scoreLead", 0.0)
        score_stdev = root.get("scoreStdev", 0.0)
        visits = root.get("visits", 0)
        current_player = root.get("currentPlayer", "B")

        # Ownership data: 361 float values from -1.0 (100% White) to +1.0 (100% Black)
        ownership = data.get("ownership")
        if ownership is None:
            ownership = root.get("ownership")

        moves = []
        for m in data.get("moveInfos", []):
            move_coord = m.get("move", "")
            m_winrate = m.get("winrate", 0.0)
            m_score = m.get("scoreLead", 0.0)
            m_visits = m.get("visits", 0)
            m_prior = m.get("prior", 0.0)
            m_human_policy = m.get("humanPrior", m.get("humanPolicy", m_prior))
            m_order = m.get("order", 0)
            pv = m.get("pv", [])
            moves.append({
                "move": move_coord,
                "winrate": m_winrate,
                "score_lead": m_score,
                "visits": m_visits,
                "prior": m_prior,
                "human_policy": m_human_policy,
                "order": m_order,
                "pv": pv
            })

        # Sort moves by KataGo's official order (which reflects PIKL playSelectionValue ranking)
        moves.sort(key=lambda x: x.get("order", 999))

        return {
            "id": data.get("id"),
            "current_player": current_player,
            "winrate": winrate,
            "score_lead": score_lead,
            "score_stdev": score_stdev,
            "visits": visits,
            "moves": moves,
            "ownership": ownership,
            "human_policy": data.get("humanPolicy")
        }
