import os
import re
import math
from typing import List, Dict, Optional, Tuple, Any

GTP_COLS = "ABCDEFGHJKLMNOPQRST"

# Three Core Modes (三层解耦架构)
MODE_MASTER = "master"    # 模式一：【名家对弈】 (柯洁/申真谞/李世石，段位锁死职业九段)
MODE_RANK = "rank"        # 模式二：【段位陪练】 (20k ~ 9d 纯粹段位拟人，无名家标签)
MODE_CUSTOM = "custom"    # 模式三：【风格工坊】 (实利/战斗/脱先/AI契合度滑块自由微调 + 自定棋谱导入)


def coord_to_gtp(row: int, col: int) -> str:
    """Converts 0-indexed (row, col) to GTP coordinate (e.g. 3, 15 -> 'Q16')."""
    if row is None or col is None or not (0 <= row < 19 and 0 <= col < 19):
        return "pass"
    return f"{GTP_COLS[col]}{19 - row}"


def gtp_to_coord(gtp_str: str) -> Optional[Tuple[int, int]]:
    """Converts GTP coordinate string (e.g. 'D4', 'Q16') to (row, col)."""
    if not gtp_str or gtp_str.lower() in ("pass", "resign"):
        return None
    gtp_str = gtp_str.strip().upper()
    col_char = gtp_str[0]
    col = GTP_COLS.find(col_char)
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


def sgf_to_coord(sgf_str: str) -> Optional[Tuple[int, int]]:
    """Converts SGF coordinate string (e.g. 'pd') to (row, col)."""
    if not sgf_str or len(sgf_str) < 2:
        return None
    sgf_str = sgf_str.lower()
    if sgf_str == "tt":  # Standard SGF pass representation on 19x19
        return None
    c = ord(sgf_str[0]) - ord('a')
    r = ord(sgf_str[1]) - ord('a')
    if 0 <= r < 19 and 0 <= c < 19:
        return (r, c)
    return None


def coord_to_sgf(row: int, col: int) -> str:
    """Converts (row, col) to SGF coordinate string (e.g. 'pd')."""
    if row is None or col is None or not (0 <= row < 19 and 0 <= col < 19):
        return "tt"
    return chr(ord('a') + col) + chr(ord('a') + row)


def apply_symmetry(row: int, col: int, sym_idx: int) -> Tuple[int, int]:
    """Applies one of the 8 Go board symmetries to (row, col)."""
    if sym_idx == 0:
        return (row, col)
    elif sym_idx == 1:  # Rotate 90 deg clockwise
        return (col, 18 - row)
    elif sym_idx == 2:  # Rotate 180 deg
        return (18 - row, 18 - col)
    elif sym_idx == 3:  # Rotate 270 deg clockwise
        return (18 - col, row)
    elif sym_idx == 4:  # Horizontal flip
        return (row, 18 - col)
    elif sym_idx == 5:  # Vertical flip
        return (18 - row, col)
    elif sym_idx == 6:  # Diagonal flip
        return (col, row)
    elif sym_idx == 7:  # Anti-diagonal flip
        return (18 - col, 18 - row)
    return (row, col)


def invert_symmetry(row: int, col: int, sym_idx: int) -> Tuple[int, int]:
    """Inverts the symmetry transformation."""
    if sym_idx == 1:
        return apply_symmetry(row, col, 3)
    elif sym_idx == 3:
        return apply_symmetry(row, col, 1)
    # The others (0, 2, 4, 5, 6, 7) are self-inverse
    return apply_symmetry(row, col, sym_idx)


class OpeningNode:
    """Node in the Go Opening Repertoire Trie."""
    def __init__(self):
        self.count: int = 0
        self.black_wins: int = 0
        self.white_wins: int = 0
        self.children: Dict[str, 'OpeningNode'] = {}  # gtp_move -> OpeningNode

    def add_game_move(self, gtp_move: str, winner: str) -> 'OpeningNode':
        if gtp_move not in self.children:
            self.children[gtp_move] = OpeningNode()
        child = self.children[gtp_move]
        child.count += 1
        if winner == "B":
            child.black_wins += 1
        elif winner == "W":
            child.white_wins += 1
        return child


class SgfParser:
    """Ultra-fast regex-based SGF parser optimized for openings and player style metrics."""

    MOVE_REGEX = re.compile(r';\s*([BW])\s*\[\s*([a-z]{0,2})\s*\]', re.IGNORECASE)
    PROP_REGEX = re.compile(r'([A-Z]{1,4})\s*\[([^\]]*)\]')

    MASTER_ALIASES = {
        "柯洁": ["ke jie", "kejie", "柯洁", "潜伏", "lurk"],
        "申真谞": ["shin jinseo", "shin jin-seo", "shinjinseo", "申真谞", "shin jin seo", "sin chin-seo", "sin chinseo", "nono"],
        "李世石": ["lee sedol", "lee se-dol", "leesedol", "李世石", "yi se-tol", "yi setol", "lee se dol", "yi se dol", "lee saedol", "bada"],
        "褚赢": ["chuying", "chu ying", "褚赢", "褚嬴", "佐为", "sai", "shusaku", "秀策", "eisai", "kuwahara", "顾师言", "依田纪基", "yoda"]
    }

    @classmethod
    def parse_sgf_content(cls, content: str, max_moves: int = 60) -> Optional[Dict[str, Any]]:
        if not content:
            return None

        # Extract root properties
        props = {}
        for m in cls.PROP_REGEX.finditer(content[:500]):
            k, v = m.group(1), m.group(2).strip()
            if k not in props:
                props[k] = v

        sz = int(props.get("SZ", 19))
        if sz != 19:
            return None

        pb = props.get("PB", "Unknown")
        pw = props.get("PW", "Unknown")
        re_str = props.get("RE", "").upper()
        winner = "B" if re_str.startswith("B") else ("W" if re_str.startswith("W") else "None")

        # Extract move sequence
        moves = []
        for match in cls.MOVE_REGEX.finditer(content):
            color = match.group(1).upper()
            coord_str = match.group(2).lower()
            rc = sgf_to_coord(coord_str)
            gtp = coord_to_gtp(rc[0], rc[1]) if rc else "pass"
            moves.append({
                "color": color,
                "coord": rc,
                "gtp": gtp
            })
            if len(moves) >= max_moves:
                break

        return {
            "black_player": pb,
            "white_player": pw,
            "winner": winner,
            "moves": moves
        }

    @classmethod
    def detect_master_color(cls, content: str, master_name: str) -> Optional[str]:
        """
        Determines whether master_name was playing Black ('B') or White ('W') in the SGF content.
        Returns 'B', 'W', or None.
        """
        if not content or not master_name:
            return None
        aliases = cls.MASTER_ALIASES.get(master_name, [master_name.lower()])

        header = content[:800].lower()
        pb_m = re.search(r'pb\[([^\]]+)\]', header)
        pw_m = re.search(r'pw\[([^\]]+)\]', header)

        pb = pb_m.group(1).strip() if pb_m else ""
        pw = pw_m.group(1).strip() if pw_m else ""

        is_b = any(a in pb for a in aliases)
        is_w = any(a in pw for a in aliases)

        if is_b and not is_w:
            return "B"
        elif is_w and not is_b:
            return "W"
        elif is_b and is_w:
            # Both matched (e.g. master self-play or exhibition)
            return "B"
        return None


class OpeningTrie:
    """Prefix tree indexing master opening moves up to depth 40."""

    def __init__(self, max_depth: int = 40):
        self.root = OpeningNode()
        self.max_depth = max_depth
        self.total_games = 0

    def insert_game(self, moves: List[Dict[str, Any]], winner: str):
        self.total_games += 1
        curr = self.root
        curr.count += 1
        for i, m in enumerate(moves[:self.max_depth]):
            gtp = m["gtp"]
            curr = curr.add_game_move(gtp, winner)

    def query(self, move_history: List[str], next_player: str = "B", top_k: int = 5) -> List[Dict[str, Any]]:
        """
        Queries candidate master moves matching current game history under all 8 symmetries.
        move_history: list of GTP coordinates played so far, e.g. ['Q16', 'D4', 'Q4']
        """
        if not move_history:
            candidates = []
            for gtp_mv, child in self.root.children.items():
                winrate = (child.black_wins / child.count) if next_player == "B" else (child.white_wins / child.count)
                candidates.append({
                    "move": gtp_mv,
                    "count": child.count,
                    "frequency": child.count / max(1, self.root.count),
                    "winrate": round(winrate, 3)
                })
            candidates.sort(key=lambda x: x["count"], reverse=True)
            return candidates[:top_k]

        coords_seq = []
        for gtp in move_history:
            rc = gtp_to_coord(gtp)
            coords_seq.append(rc)

        aggregated: Dict[str, Dict[str, Any]] = {}
        matched_symmetries = 0

        for sym_idx in range(8):
            sym_gtp_seq = []
            for rc in coords_seq:
                if rc is None:
                    sym_gtp_seq.append("pass")
                else:
                    tr_r, tr_c = apply_symmetry(rc[0], rc[1], sym_idx)
                    sym_gtp_seq.append(coord_to_gtp(tr_r, tr_c))

            node = self.root
            hit = True
            for gtp in sym_gtp_seq:
                if gtp in node.children:
                    node = node.children[gtp]
                else:
                    hit = False
                    break

            if hit and node.children:
                matched_symmetries += 1
                for child_gtp, child_node in node.children.items():
                    child_rc = gtp_to_coord(child_gtp)
                    if child_rc is None:
                        real_gtp = "pass"
                    else:
                        inv_r, inv_c = invert_symmetry(child_rc[0], child_rc[1], sym_idx)
                        real_gtp = coord_to_gtp(inv_r, inv_c)

                    if real_gtp not in aggregated:
                        aggregated[real_gtp] = {
                            "count": 0,
                            "black_wins": 0,
                            "white_wins": 0
                        }
                    aggregated[real_gtp]["count"] += child_node.count
                    aggregated[real_gtp]["black_wins"] += child_node.black_wins
                    aggregated[real_gtp]["white_wins"] += child_node.white_wins

        if not aggregated:
            return []

        total_hits = sum(item["count"] for item in aggregated.values())
        results = []
        for gtp_mv, stats in aggregated.items():
            cnt = stats["count"]
            wins = stats["black_wins"] if next_player == "B" else stats["white_wins"]
            wr = round(wins / max(1, cnt), 3)
            freq = round(cnt / max(1, total_hits), 3)
            results.append({
                "move": gtp_mv,
                "count": cnt,
                "frequency": freq,
                "winrate": wr
            })

        results.sort(key=lambda x: x["count"], reverse=True)
        return results[:top_k]


# ==============================================================================
# Statistics Dictionary supporting integer comparison for backward compatibility
# ==============================================================================

class StatsDict(dict):
    """Dictionary holding {'black': N, 'white': M, 'total': N+M} that also supports integer comparison with total."""
    def __int__(self):
        return self.get("total", 0)

    def __ge__(self, other):
        if isinstance(other, (int, float)):
            return self.get("total", 0) >= other
        return super().__ge__(other)

    def __gt__(self, other):
        if isinstance(other, (int, float)):
            return self.get("total", 0) > other
        return super().__gt__(other)

    def __le__(self, other):
        if isinstance(other, (int, float)):
            return self.get("total", 0) <= other
        return super().__le__(other)

    def __lt__(self, other):
        if isinstance(other, (int, float)):
            return self.get("total", 0) < other
        return super().__lt__(other)

    def __eq__(self, other):
        if isinstance(other, (int, float)):
            return self.get("total", 0) == other
        return super().__eq__(other)


# ==============================================================================
# Master Repertoire: Strict Black vs White Opening Separation
# 执黑专属定式库 (trie_black) vs 执白专属定式库 (trie_white)
# 彻底杜绝把对手的行棋混作名家行棋推荐的致命逻辑错误！
# ==============================================================================

class MasterRepertoire:
    """
    Dedicated dual-trie opening repertoire for a specific master.
    Strictly separates games where the master was Black (trie_black)
    from games where the master was White (trie_white).
    """
    def __init__(self, master_name: str, max_depth: int = 40):
        self.master_name = master_name
        self.max_depth = max_depth
        self.trie_black = OpeningTrie(max_depth=max_depth)
        self.trie_white = OpeningTrie(max_depth=max_depth)
        self.black_games_count = 0
        self.white_games_count = 0

    @property
    def total_games(self) -> int:
        return self.black_games_count + self.white_games_count

    def insert_game(self, moves: List[Dict[str, Any]], winner: str, master_color: str):
        if master_color == "B":
            self.trie_black.insert_game(moves, winner)
            self.black_games_count += 1
        elif master_color == "W":
            self.trie_white.insert_game(moves, winner)
            self.white_games_count += 1

    def query(self, move_history: List[str], next_player: str = "B", top_k: int = 5) -> List[Dict[str, Any]]:
        """
        When next_player == 'B': queries the master's Black repertoire (trie_black).
        When next_player == 'W': queries the master's White repertoire (trie_white).
        """
        if next_player == "B":
            candidates = self.trie_black.query(move_history, next_player="B", top_k=top_k)
            for c in candidates:
                c["master_color"] = "B"
                c["repertoire_tag"] = f"{self.master_name}执黑"
            return candidates
        else:
            candidates = self.trie_white.query(move_history, next_player="W", top_k=top_k)
            for c in candidates:
                c["master_color"] = "W"
                c["repertoire_tag"] = f"{self.master_name}执白"
            return candidates


# ==============================================================================
# 模式一：名家对弈配置 (Master Mode: Ke Jie, Shin Jinseo, Lee Sedol)
# 段位严格锁死为【职业九段】(rank_9d)，不可降为业余段位！
# 强度/状态通过【对局状态】(慢棋/快棋/搏杀) 进行真实专业化调节。
# ==============================================================================

class MasterConfig:
    def __init__(
        self,
        name: str,
        territory_weight: float,
        combat_weight: float,
        tenuki_weight: float,
        ai_policy_match: float,
        description: str,
        folder_slug: str
    ):
        self.name = name
        self.rank = "rank_9d"                # 绝对锁定：职业九段
        self.rank_display = "职业九段 [已锁定]"
        self.territory_weight = territory_weight
        self.combat_weight = combat_weight
        self.tenuki_weight = tenuki_weight
        self.ai_policy_match = ai_policy_match
        self.description = description
        self.folder_slug = folder_slug

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "rank": self.rank,
            "rank_display": self.rank_display,
            "territory_weight": self.territory_weight,
            "combat_weight": self.combat_weight,
            "tenuki_weight": self.tenuki_weight,
            "ai_policy_match": self.ai_policy_match,
            "description": self.description,
            "folder_slug": self.folder_slug
        }


MASTER_CONFIGS: Dict[str, MasterConfig] = {
    "柯洁": MasterConfig(
        name="柯洁",
        territory_weight=1.30,   # 先捞后洗，重视实利与治孤
        combat_weight=0.95,      # 避免过早无谓死斗，偏好开阔大局与腾挪
        tenuki_weight=1.25,      # 机敏脱先抢占大场
        ai_policy_match=1.05,
        description="重视实利与治孤，行棋机敏，擅于洗空腾挪",
        folder_slug="kejie"
    ),
    "申真谞": MasterConfig(
        name="申真谞",
        territory_weight=1.05,
        combat_weight=1.10,
        tenuki_weight=1.02,
        ai_policy_match=1.28,    # 极高AI吻合度与全局精算平衡
        description="申工智能，算路深远，全局均衡严谨",
        folder_slug="shinjinseo"
    ),
    "李世石": MasterConfig(
        name="李世石",
        territory_weight=0.88,
        combat_weight=1.35,      # 极敏锐好战，挑起乱战刺断与逆境反击
        tenuki_weight=1.12,
        ai_policy_match=0.95,
        description="敏锐好战，擅于制造复杂死活乱战与绝境反击",
        folder_slug="leesedol"
    ),
    "褚赢": MasterConfig(
        name="褚赢",
        territory_weight=1.20,   # 厚实坚固，不动如山（三线实利52.0%，步步为营）
        combat_weight=1.05,      # 沉着内敛，不露破绽，决战一击必杀
        tenuki_weight=0.95,      # 步步扎实，极少冒险脱先
        ai_policy_match=1.15,    # 古典大局与现代算力深度契合，神之一手追求者
        description="南梁国手/江户棋圣秀策，坚如磐石，执黑秀策流不败神话",
        folder_slug="chuying"
    )
}

MATCH_CONDITIONS: Dict[str, Dict[str, Any]] = {
    "大赛慢棋": {
        "visits": 500,
        "description": "算力充沛，算路深远，极少失误",
        "overrides": {"wideRootNoise": 0.01}
    },
    "敏捷快棋": {
        "visits": 250,
        "description": "反应迅速，侧重职业九段直觉与大局",
        "overrides": {"wideRootNoise": 0.03}
    },
    "逆境搏杀": {
        "visits": 400,
        "description": "挑起复杂乱战，积极反击拼搏",
        "overrides": {"playoutDoublingAdvantage": 0.25, "wideRootNoise": 0.04}
    },
    "老朽戏顽童": {
        "visits": 450,
        "description": "前半盘装菜留破绽，中后盘九段掀桌大反杀",
        "overrides": {"wideRootNoise": 0.02}
    }
}


# ==============================================================================
# 模式二：段位陪练配置 (Rank Ladder: 20k ~ 9d)
# 纯粹的人类段位梯度映射，不附加任何特定棋手风格。
# 依据 HumanSL 人类模型、策略权重、选点温度熵、S型非线性算力、恶手率建立的五维矩阵模型。
# ==============================================================================

class LadderRankConfig:
    def __init__(
        self,
        label: str,
        code: str,
        desc: str,
        visits: int,
        human_weight: float = 0.50,
        temperature: float = 0.15,
        blunder_rate: float = 0.02,
        safety_corridor: float = 0.035,
        pikl_lambda: float = 0.40,
        pikl_prop: float = 1.0,
        detail_desc: str = ""
    ):
        self.label = label
        self.code = code
        self.desc = desc
        self.visits = visits
        self.human_weight = human_weight
        self.temperature = temperature
        self.blunder_rate = blunder_rate
        self.safety_corridor = safety_corridor
        self.pikl_lambda = pikl_lambda
        self.pikl_prop = pikl_prop
        self.detail_desc = detail_desc

    def __iter__(self):
        # Backward compatibility: unpacks as (label, code, desc, visits)
        return iter((self.label, self.code, self.desc, self.visits))

    def __getitem__(self, item):
        fields = [
            self.label, self.code, self.desc, self.visits,
            self.human_weight, self.temperature, self.blunder_rate, self.detail_desc,
            self.safety_corridor
        ]
        return fields[item]

    def __repr__(self):
        return f"<LadderRankConfig {self.label}({self.code}): visits={self.visits}, pikl_lambda={self.pikl_lambda}>"


LADDER_RANKS = [
    LadderRankConfig("20k", "rank_20k", "入门", 25, human_weight=0.90, temperature=1.35, blunder_rate=0.30, safety_corridor=0.500, pikl_lambda=2.50, pikl_prop=1.0, detail_desc="仅知简单走子，频繁误下自拔/气紧被提"),
    LadderRankConfig("15k", "rank_15k", "初级", 40, human_weight=0.85, temperature=1.10, blunder_rate=0.22, safety_corridor=0.450, pikl_lambda=1.80, pikl_prop=1.0, detail_desc="懂吃子与简单连络，对死活无概念"),
    LadderRankConfig("10k", "rank_10k", "进阶", 70, human_weight=0.80, temperature=0.85, blunder_rate=0.15, safety_corridor=0.400, pikl_lambda=1.20, pikl_prop=1.0, detail_desc="会基本占角，易受双叫吃与征子盲区困扰"),
    LadderRankConfig("5k",  "rank_5k",  "中级", 120, human_weight=0.75, temperature=0.60, blunder_rate=0.10, safety_corridor=0.320, pikl_lambda=0.80, pikl_prop=1.0, detail_desc="具备基础死活与大眼位直觉，局部大局常脱节"),
    LadderRankConfig("1k",  "rank_1k",  "高阶", 180, human_weight=0.68, temperature=0.40, blunder_rate=0.065, safety_corridor=0.260, pikl_lambda=0.55, pikl_prop=1.0, detail_desc="熟悉常规星位定式，中盘局部常出缓手"),
    LadderRankConfig("1d",  "rank_1d",  "业余初段", 260, human_weight=0.60, temperature=0.25, blunder_rate=0.040, safety_corridor=0.220, pikl_lambda=0.40, pikl_prop=1.0, detail_desc="具备完整大局观，常见官子偏差与目数漏算"),
    LadderRankConfig("2d",  "rank_2d",  "业余2段", 320, human_weight=0.56, temperature=0.21, blunder_rate=0.032, safety_corridor=0.185, pikl_lambda=0.32, pikl_prop=1.0, detail_desc="局部计算迅速，容易因大局盲区亏损目数"),
    LadderRankConfig("3d",  "rank_3d",  "业余3段", 380, human_weight=0.52, temperature=0.18, blunder_rate=0.025, safety_corridor=0.150, pikl_lambda=0.26, pikl_prop=1.0, detail_desc="行棋扎实，定式储备丰富，中盘计算有深度"),
    LadderRankConfig("4d",  "rank_4d",  "业余4段", 460, human_weight=0.47, temperature=0.14, blunder_rate=0.018, safety_corridor=0.120, pikl_lambda=0.22, pikl_prop=1.0, detail_desc="攻防平衡，能敏锐抓住对手显见漏着"),
    LadderRankConfig("5d",  "rank_5d",  "业余5段", 550, human_weight=0.42, temperature=0.10, blunder_rate=0.012, safety_corridor=0.095, pikl_lambda=0.18, pikl_prop=1.0, detail_desc="业余强豪，大局与死活均衡，计算深远"),
    LadderRankConfig("6d",  "rank_6d",  "业余强豪", 680, human_weight=0.38, temperature=0.08, blunder_rate=0.009, safety_corridor=0.075, pikl_lambda=0.15, pikl_prop=1.0, detail_desc="顶尖业余强豪，官子精细，胜负感强"),
    LadderRankConfig("7d",  "rank_7d",  "业余顶尖", 780, human_weight=0.35, temperature=0.06, blunder_rate=0.007, safety_corridor=0.060, pikl_lambda=0.12, pikl_prop=1.0, detail_desc="业余顶尖，具备准职业水准的大局与计算"),
    LadderRankConfig("8d",  "rank_8d",  "冲段准职业", 850, human_weight=0.32, temperature=0.05, blunder_rate=0.006, safety_corridor=0.048, pikl_lambda=0.10, pikl_prop=0.95, detail_desc="准职业冲段级，极少犯中盘明显错误，胜负感敏锐"),
    LadderRankConfig("9d",  "rank_9d",  "职业九段", 1200, human_weight=0.20, temperature=0.01, blunder_rate=0.002, safety_corridor=0.035, pikl_lambda=0.08, pikl_prop=0.85, detail_desc="职业巅峰直觉与算力结合，全盘精算"),
]


LADDER_RANK_DICT = {cfg.code: cfg for cfg in LADDER_RANKS}
LADDER_RANK_LABEL_DICT = {cfg.label: cfg for cfg in LADDER_RANKS}


def get_ladder_rank_config(rank_or_code: str) -> LadderRankConfig:
    """Returns LadderRankConfig by code (e.g. 'rank_3d') or label (e.g. '3d')."""
    if rank_or_code in LADDER_RANK_DICT:
        return LADDER_RANK_DICT[rank_or_code]
    if rank_or_code in LADDER_RANK_LABEL_DICT:
        return LADDER_RANK_LABEL_DICT[rank_or_code]
    clean_code = f"rank_{rank_or_code.lower()}"
    if clean_code in LADDER_RANK_DICT:
        return LADDER_RANK_DICT[clean_code]
    return LADDER_RANK_DICT.get("rank_3d", LADDER_RANKS[7])


# ==============================================================================
# 模式三：风格工坊配置 (Style Workshop: Custom sliders & SGF import)
# 自由调整实利、战斗、脱先、AI契合度滑块，并支持导入用户本地棋谱库进行自学习。
# ==============================================================================

class CustomStyleConfig:
    def __init__(
        self,
        rank: str = "rank_9d",
        territory_weight: float = 1.0,
        combat_weight: float = 1.0,
        tenuki_weight: float = 1.0,
        ai_policy_match: float = 1.0,
        sgf_dir: str = "",
        description: str = "自由工坊自定风格"
    ):
        self.rank = rank
        self.territory_weight = territory_weight
        self.combat_weight = combat_weight
        self.tenuki_weight = tenuki_weight
        self.ai_policy_match = ai_policy_match
        self.sgf_dir = sgf_dir
        self.description = description

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rank": self.rank,
            "territory_weight": self.territory_weight,
            "combat_weight": self.combat_weight,
            "tenuki_weight": self.tenuki_weight,
            "ai_policy_match": self.ai_policy_match,
            "sgf_dir": self.sgf_dir,
            "description": self.description
        }


# Backward compatibility alias
class StyleProfile:
    def __init__(
        self,
        name: str,
        territory_weight: float = 1.0,
        combat_weight: float = 1.0,
        tenuki_weight: float = 1.0,
        ai_policy_match: float = 1.0,
        human_rank: str = "rank_9d",
        description: str = ""
    ):
        self.name = name
        self.territory_weight = territory_weight
        self.combat_weight = combat_weight
        self.tenuki_weight = tenuki_weight
        self.ai_policy_match = ai_policy_match
        self.human_rank = human_rank
        self.description = description

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "territory_weight": self.territory_weight,
            "combat_weight": self.combat_weight,
            "tenuki_weight": self.tenuki_weight,
            "ai_policy_match": self.ai_policy_match,
            "human_rank": self.human_rank,
            "description": self.description
        }


PLAYER_PRESETS: Dict[str, StyleProfile] = {
    "柯洁": StyleProfile("柯洁", territory_weight=1.30, combat_weight=0.95, tenuki_weight=1.25, ai_policy_match=1.05, human_rank="rank_9d", description="重视实利与治孤，行棋机敏"),
    "申真谞": StyleProfile("申真谞", territory_weight=1.05, combat_weight=1.10, tenuki_weight=1.02, ai_policy_match=1.28, human_rank="rank_9d", description="算路深远，全局均衡严谨"),
    "李世石": StyleProfile("李世石", territory_weight=0.88, combat_weight=1.35, tenuki_weight=1.12, ai_policy_match=0.95, human_rank="rank_9d", description="敏锐好战，擅于制造复杂死活乱战"),
}


class SgfRepertoireManager:
    """
    Manages loading, caching, and querying of opening SGF repertoire trees and player profiles
    across the 3 core modes: Master, Rank Ladder, and Custom Workshop.
    Strictly separates Master opening trees into Black vs White.
    """
    def __init__(self, base_sgf_dir: Optional[str] = None, default_dir: Optional[str] = None):
        self.base_sgf_dir = base_sgf_dir or default_dir or "sgf_data"
        self.default_dir = self.base_sgf_dir
        self.active_mode = MODE_MASTER
        self.current_master = "柯洁"
        self.current_condition = "大赛慢棋"

        # Dedicated Dual-Trie Repertoire per master (Black vs White strictly separated)
        self.master_repertoires: Dict[str, MasterRepertoire] = {
            "柯洁": MasterRepertoire("柯洁", max_depth=40),
            "申真谞": MasterRepertoire("申真谞", max_depth=40),
            "李世石": MasterRepertoire("李世石", max_depth=40),
            "褚赢": MasterRepertoire("褚赢", max_depth=40)
        }

        # Master SGF counts
        self.master_games_count: Dict[str, int] = {
            "柯洁": 0,
            "申真谞": 0,
            "李世石": 0,
            "褚赢": 0
        }
        self.master_stats: Dict[str, Dict[str, int]] = {
            "柯洁": {"black": 0, "white": 0, "total": 0},
            "申真谞": {"black": 0, "white": 0, "total": 0},
            "李世石": {"black": 0, "white": 0, "total": 0},
            "褚赢": {"black": 0, "white": 0, "total": 0}
        }

        # Custom Trie for user-imported SGF directory
        self.custom_trie = OpeningTrie(max_depth=40)
        self.custom_games_count = 0
        self.custom_config = CustomStyleConfig()

        # Legacy compatibility references
        self.trie = self.master_repertoires["柯洁"].trie_black
        self.loaded_games_count = 0

    @property
    def master_tries(self) -> Dict[str, OpeningTrie]:
        """Backward compatibility: returns black trie by default."""
        return {k: v.trie_black for k, v in self.master_repertoires.items()}

    def load_all_masters(self, base_dir: Optional[str] = None) -> Dict[str, Dict[str, int]]:
        """
        Loads authentic tournament SGF files for Ke Jie, Shin Jinseo, and Lee Sedol
        from their respective partitioned black/ and white/ subdirectories.
        """
        b_dir = base_dir or self.base_sgf_dir
        results = {}
        for master_name, cfg in MASTER_CONFIGS.items():
            p_dir = os.path.join(b_dir, cfg.folder_slug)
            stats = self.load_master_directory(master_name, p_dir)
            results[master_name] = stats
        return results

    def load_master_directory(self, master_name: str, p_dir: str) -> Dict[str, int]:
        """
        Loads SGFs from p_dir, strictly partitioning into black and white tries.
        Inspects p_dir/black, p_dir/white, as well as root p_dir.
        """
        if not os.path.exists(p_dir) or not os.path.isdir(p_dir):
            return {"black": 0, "white": 0, "total": 0}

        rep = MasterRepertoire(master_name, max_depth=40)

        # 1. Load black/ directory
        dir_b = os.path.join(p_dir, "black")
        if os.path.exists(dir_b) and os.path.isdir(dir_b):
            for root, _, files in os.walk(dir_b):
                for file in files:
                    if file.lower().endswith(".sgf"):
                        fpath = os.path.join(root, file)
                        try:
                            with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                                content = f.read()
                            parsed = SgfParser.parse_sgf_content(content, max_moves=45)
                            if parsed and parsed["moves"]:
                                rep.insert_game(parsed["moves"], parsed["winner"], master_color="B")
                        except Exception as e:
                            print(f"[SgfRepertoire] Error loading Black SGF {file}: {e}")

        # 2. Load white/ directory
        dir_w = os.path.join(p_dir, "white")
        if os.path.exists(dir_w) and os.path.isdir(dir_w):
            for root, _, files in os.walk(dir_w):
                for file in files:
                    if file.lower().endswith(".sgf"):
                        fpath = os.path.join(root, file)
                        try:
                            with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                                content = f.read()
                            parsed = SgfParser.parse_sgf_content(content, max_moves=45)
                            if parsed and parsed["moves"]:
                                rep.insert_game(parsed["moves"], parsed["winner"], master_color="W")
                        except Exception as e:
                            print(f"[SgfRepertoire] Error loading White SGF {file}: {e}")

        # 3. Fallback: Check loose files directly in p_dir root (auto-detect master color)
        for item in os.listdir(p_dir):
            fpath = os.path.join(p_dir, item)
            if os.path.isfile(fpath) and item.lower().endswith(".sgf"):
                try:
                    with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                        content = f.read()
                    parsed = SgfParser.parse_sgf_content(content, max_moves=45)
                    if parsed and parsed["moves"]:
                        color = SgfParser.detect_master_color(content, master_name) or "B"
                        rep.insert_game(parsed["moves"], parsed["winner"], master_color=color)
                except Exception as e:
                    print(f"[SgfRepertoire] Error loading root SGF {item}: {e}")

        self.master_repertoires[master_name] = rep
        self.master_games_count[master_name] = rep.total_games
        stats = StatsDict({
            "black": rep.black_games_count,
            "white": rep.white_games_count,
            "total": rep.total_games
        })
        self.master_stats[master_name] = stats

        if master_name == self.current_master:
            self.trie = rep.trie_black
            self.loaded_games_count = rep.total_games
        return stats

    def get_master_sgf_stats(self, master_name: Optional[str] = None) -> Dict[str, int]:
        name = master_name or self.current_master
        rep = self.master_repertoires.get(name)
        if rep:
            return {"black": rep.black_games_count, "white": rep.white_games_count, "total": rep.total_games}
        return {"black": 0, "white": 0, "total": 0}

    def load_custom_directory(self, dir_path: str) -> Tuple[int, CustomStyleConfig]:
        """
        Loads all .sgf files from dir_path into the custom trie, analyzes opening moves,
        and auto-computes territory vs influence balance.
        """
        if not os.path.exists(dir_path) or not os.path.isdir(dir_path):
            return 0, self.custom_config

        new_trie = OpeningTrie(max_depth=40)
        loaded = 0

        line3_count = 0
        line4_count = 0
        total_opening_moves = 0

        for root, _, files in os.walk(dir_path):
            for file in files:
                if file.lower().endswith(".sgf"):
                    fpath = os.path.join(root, file)
                    try:
                        with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                            content = f.read()
                        parsed = SgfParser.parse_sgf_content(content, max_moves=45)
                        if not parsed or not parsed["moves"]:
                            continue

                        new_trie.insert_game(parsed["moves"], parsed["winner"])
                        loaded += 1

                        for m in parsed["moves"][:40]:
                            rc = m["coord"]
                            if rc:
                                total_opening_moves += 1
                                r, c = rc
                                min_edge = min(r, 18 - r, c, 18 - c)
                                if min_edge in (1, 2):
                                    line3_count += 1
                                elif min_edge in (3, 4):
                                    line4_count += 1
                    except Exception as e:
                        print(f"[SgfRepertoire] Error reading custom {file}: {e}")

        self.custom_trie = new_trie
        self.custom_games_count = loaded

        computed_terr = 1.0
        if loaded > 0 and total_opening_moves > 0:
            terr_ratio = line3_count / max(1, line4_count)
            computed_terr = round(max(0.7, min(1.5, terr_ratio * 1.1)), 2)

        self.custom_config = CustomStyleConfig(
            rank="rank_9d",
            territory_weight=computed_terr,
            combat_weight=1.0,
            tenuki_weight=1.0,
            ai_policy_match=1.0,
            sgf_dir=dir_path,
            description=f"基于 {loaded} 局实战棋谱自学习 (实地偏置 {computed_terr})"
        )
        return loaded, self.custom_config

    def get_master_config(self, master_name: Optional[str] = None) -> MasterConfig:
        name = master_name or self.current_master
        return MASTER_CONFIGS.get(name, MASTER_CONFIGS["柯洁"])

    def query_opening_moves(
        self,
        move_history: List[str],
        next_player: str = "B",
        mode: Optional[str] = None,
        master_name: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Queries candidate moves based on the active mode:
        - MODE_MASTER: queries the authentic opening trie for the specified master,
          STRICTLY querying trie_black when next_player == 'B' and trie_white when next_player == 'W'!
        - MODE_CUSTOM: queries the user's custom opening trie.
        - MODE_RANK: returns empty list (pure neutral rank play).
        """
        curr_mode = mode or self.active_mode

        if curr_mode == MODE_MASTER:
            name = master_name or self.current_master
            rep = self.master_repertoires.get(name)
            cnt = self.master_games_count.get(name, 0)
            if not rep or cnt == 0:
                return []
            return rep.query(move_history, next_player=next_player, top_k=4)

        elif curr_mode == MODE_CUSTOM:
            if not self.custom_trie or self.custom_games_count == 0:
                return []
            return self.custom_trie.query(move_history, next_player=next_player, top_k=4)

        elif curr_mode == MODE_RANK:
            # Mode 2 is pure human rank ladder - no opening bias
            return []

        return []

    # Legacy compatibility methods
    def get_style_profile(self, preset_name: Optional[str] = None) -> StyleProfile:
        name = preset_name or self.current_master
        if name in MASTER_CONFIGS:
            mc = MASTER_CONFIGS[name]
            return StyleProfile(
                name=mc.name,
                territory_weight=mc.territory_weight,
                combat_weight=mc.combat_weight,
                tenuki_weight=mc.tenuki_weight,
                ai_policy_match=mc.ai_policy_match,
                human_rank="rank_9d",
                description=mc.description
            )
        return PLAYER_PRESETS.get(name, PLAYER_PRESETS["柯洁"])

    def load_sgf_directory(self, dir_path: str, player_filter: Optional[str] = None) -> int:
        """Loads SGFs from dir_path into master repertoire or custom trie."""
        if player_filter and player_filter in MASTER_CONFIGS:
            stats = self.load_master_directory(player_filter, dir_path)
            return stats["total"]
        cnt1 = self.load_master_directory("柯洁", dir_path)["total"]
        cnt2, _ = self.load_custom_directory(dir_path)
        return max(cnt1, cnt2)
