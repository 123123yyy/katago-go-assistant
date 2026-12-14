import os
import json

WORKSPACE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEFAULT_CONFIG_PATH = os.path.join(WORKSPACE, "config", "settings.json")

DEFAULT_SETTINGS = {
    "engine_path": os.path.join(WORKSPACE, "katago_engine", "katago.exe"),
    "model_path": os.path.join(WORKSPACE, "models", "kata1-b18c384nbt-s9996604416-d4316597426.bin.gz"),
    "config_path": os.path.join(WORKSPACE, "config", "analysis.cfg"),
    "rules": "chinese",
    "komi": 7.5,
    "max_visits": 400,
    "my_color": "B",  # 'B' for Black, 'W' for White
    "auto_analyze": True,
    "monitor_interval_ms": 1200,
    "board_rect": None,  # [x, y, width, height] on virtual screen
    "margin_top": 0.0,    # percent offset (0.0 ~ 0.2)
    "margin_bottom": 0.0,
    "margin_left": 0.0,
    "margin_right": 0.0,
    "show_overlay": True,
    "overlay_click_through": False,
    "black_threshold": 80,   # Pixel brightness threshold for Black stone
    "white_threshold": 175,  # Pixel brightness threshold for White stone
    "human_model_path": os.path.join(WORKSPACE, "models", "b18c384nbt-humanv0.bin.gz"),

    # Three-Mode Architecture Settings
    "play_mode": "master",              # "master" (名家对弈), "rank" (段位陪练), "custom" (风格工坊)
    "master_name": "柯洁",              # "柯洁", "申真谞", "李世石"
    "master_condition": "大赛慢棋",       # "大赛慢棋", "敏捷快棋", "逆境搏杀"
    "ladder_rank": "rank_3d",           # "rank_20k" ~ "rank_9d"
    "ladder_visits": 400,
    "custom_rank": "rank_9d",
    "custom_territory": 1.0,
    "custom_combat": 1.0,
    "custom_tenuki": 1.0,
    "custom_ai_match": 1.0,
    "custom_pda": 0.0,
    "custom_static_score": 0.30,
    "custom_dynamic_score": 0.0,
    "custom_root_noise": 0.04,
    "custom_cpuct": 1.0,
    "custom_policy_temp": 1.0,
    "custom_sgf_dir": "",

    # Legacy & common fields
    "player_preset": "柯洁",
    "sgf_dir": os.path.join(WORKSPACE, "sgf_data"),
    "human_rank": "rank_9d",
    "human_weight": 0.5,
}

class ConfigManager:
    def __init__(self, filepath=DEFAULT_CONFIG_PATH):
        self.filepath = filepath
        self.data = dict(DEFAULT_SETTINGS)
        self.load()

    def load(self):
        if os.path.exists(self.filepath):
            try:
                with open(self.filepath, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    self.data.update(loaded)
            except Exception as e:
                print(f"[ConfigManager] Failed to load config: {e}")
        else:
            self.save()

    def save(self):
        os.makedirs(os.path.dirname(self.filepath), exist_ok=True)
        try:
            with open(self.filepath, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"[ConfigManager] Failed to save config: {e}")

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        self.save()
