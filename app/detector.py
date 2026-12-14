import cv2
import numpy as np


class BoardDetector:
    """
    High-precision Go board stone detector.
    Features:
    - Expanded view support: captures surrounding margin so corner & edge stones
      are completely inside the image (no 1/4 or 1/2 stone boundary clipping).
    - Adaptive color and core solidness check (rejects hollow mouse hover square frames).
    - Accurate GTP coordinate translation.
    """
    EMPTY = 0
    BLACK = 1
    WHITE = 2

    def __init__(self, black_thresh=110, white_thresh=145):
        self.black_thresh = black_thresh
        self.white_thresh = white_thresh
        self.last_margins = None
        self.calibrated_margins = None
        # Once-Anchored Fixed-Grid Sampling (一次定盘，固定填格)
        self.is_anchored = False
        self.anchored_grid_points = None
        self.anchored_cell_size = 0.0
        self.anchored_shape = None

    def reset_calibration(self):
        """Resets sticky margin calibration and grid anchor (e.g. when user re-snips or resizes)."""
        self.calibrated_margins = None
        self.last_margins = None
        self.is_anchored = False
        self.anchored_grid_points = None
        self.anchored_cell_size = 0.0
        self.anchored_shape = None

    def get_grid_coords(self, width, height, m_top=0.0, m_bottom=0.0, m_left=0.0, m_right=0.0):
        """Calculates (19, 19) intersection pixel centers given image dimensions and margins."""
        x_start = width * m_left if (0.0 < m_left < 1.0) else m_left
        x_end = width * (1.0 - m_right) if (0.0 < m_right < 1.0) else (width - m_right)
        y_start = height * m_top if (0.0 < m_top < 1.0) else m_top
        y_end = height * (1.0 - m_bottom) if (0.0 < m_bottom < 1.0) else (height - m_bottom)

        x_end = max(x_start + 18, x_end)
        y_end = max(y_start + 18, y_end)

        xs = np.linspace(x_start, x_end, 19)
        ys = np.linspace(y_start, y_end, 19)

        grid_points = np.zeros((19, 19, 2), dtype=np.float32)
        for r in range(19):
            for c in range(19):
                grid_points[r, c] = [xs[c], ys[r]]
        return grid_points

    def _detect_board_roi(self, img_rgb):
        """
        Auto-locates wooden Go board surface boundary inside captured region.
        Detects and filters out non-board margins (e.g. Fox Go dark sidebars, window title bars, desktop borders).
        Returns:
            (c_min, r_min, c_max, r_max, has_margin)
        """
        h, w, _ = img_rgb.shape
        hsv = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2HSV)
        wood_mask = (hsv[:, :, 0] >= 7) & (hsv[:, :, 0] <= 40) & (hsv[:, :, 1] >= 25) & (hsv[:, :, 2] >= 55)
        wood_ratio = float(np.mean(wood_mask))
        if wood_ratio < 0.10:
            return 0, 0, w - 1, h - 1, False

        col_prof = np.mean(wood_mask, axis=0)
        row_prof = np.mean(wood_mask, axis=1)
        valid_cols = np.where(col_prof > 0.04)[0]
        valid_rows = np.where(row_prof > 0.04)[0]
        if len(valid_cols) == 0 or len(valid_rows) == 0:
            return 0, 0, w - 1, h - 1, False

        c_min, c_max = int(valid_cols[0]), int(valid_cols[-1])
        r_min, r_max = int(valid_rows[0]), int(valid_rows[-1])

        # Legitimate Go board must span at least 55% of captured width and height
        if (c_max - c_min + 1) < 0.55 * w or (r_max - r_min + 1) < 0.55 * h:
            return 0, 0, w - 1, h - 1, False

        has_margin = (c_min > 8) or (w - 1 - c_max > 8) or (r_min > 8) or (h - 1 - r_max > 8)
        return c_min, r_min, c_max, r_max, has_margin

    def detect_grid_lines_1d_vec(self, proj, total_dim, pad_nominal=0.0, span_nominal=None):
        """
        Ultra-fast vectorized 1D lattice matcher (~3ms).
        Identifies the 19 equidistant grid lines by finding (start, S) that maximizes projection response.
        Validates that at least 9 lines have genuine peaks and penalizes extreme edge asymmetry.
        """
        if span_nominal is None:
            span_nominal = float(total_dim)
        nominal_S = span_nominal / 18.0

        p_max = float(np.max(proj))
        p_mean = float(np.mean(proj))
        if p_max < 3000.0 or (p_mean > 0 and p_max / p_mean < 3.0):
            return None, pad_nominal, nominal_S

        kernel = np.array([0.2, 0.6, 0.2], dtype=np.float32)
        p_smooth = np.convolve(proj.astype(np.float32), kernel, mode='same')

        min_S = max(10.0, nominal_S * 0.90)
        max_S = min(total_dim / 17.0, nominal_S * 1.10)

        s_steps = np.linspace(min_S, max_S, 35, dtype=np.float32)
        max_start = int(min(total_dim * 0.14, pad_nominal + nominal_S * 1.2))
        min_start = int(max(4 if pad_nominal > 6 else 0, pad_nominal - nominal_S * 0.6))
        start_steps = np.arange(min_start, max_start + 1, dtype=np.float32)
        k_steps = np.arange(19, dtype=np.float32)

        # Vectorized lattice grid sampling: (N_start, N_s, 19)
        coords = np.round(start_steps[:, None, None] + s_steps[None, :, None] * k_steps[None, None, :]).astype(int)
        valid_mask = (coords >= 0) & (coords < total_dim)
        coords_clipped = np.clip(coords, 0, total_dim - 1)

        sampled = p_smooth[coords_clipped]
        sampled[~valid_mask] = -1e8

        scores = np.sum(sampled, axis=2)

        # Symmetry guidance: Go boards have balanced margins on left/right and top/bottom
        r_margins = total_dim - 1.0 - (start_steps[:, None] + 18.0 * s_steps[None, :])
        sym_diff = np.abs(start_steps[:, None] - r_margins)
        sym_penalty = np.maximum(0.0, sym_diff - 0.4 * s_steps[None, :]) * 600.0
        scores = scores - sym_penalty

        best_start_idx, best_s_idx = np.unravel_index(np.argmax(scores), scores.shape)
        best_start = float(start_steps[best_start_idx])
        best_S = float(s_steps[best_s_idx])

        # Validate that the 19 lines are genuine grid lines and not just outer bezel borders
        peak_count = 0
        refined_coords = np.zeros(19, dtype=np.float32)
        for k in range(19):
            nominal = int(round(best_start + k * best_S))
            w_min = max(0, nominal - 3)
            w_max = min(total_dim - 1, nominal + 3)
            if w_max > w_min:
                local_peak = w_min + np.argmax(p_smooth[w_min:w_max+1])
                refined_coords[k] = float(local_peak)
                if p_smooth[local_peak] > p_mean * 1.8 and p_smooth[local_peak] > 2500:
                    peak_count += 1
            else:
                refined_coords[k] = float(nominal)

        if peak_count < 9:
            return None, pad_nominal, nominal_S

        # Reject inter-stone crevice jump (caused by dense endgame stones obscuring real lines)
        if pad_nominal > 5 and abs(best_start - pad_nominal) > 0.22 * nominal_S:
            return None, pad_nominal, nominal_S

        return refined_coords, best_start, best_S

    def _compute_wood_fallback_grid(self, offset_x, offset_y, detect_w, detect_h, pad_left, pad_top, board_w, board_h):
        """Calculates nominal 19x19 grid from detected wood boundary (2.8% outer margin)."""
        p_x = offset_x + detect_w * 0.028
        p_y = offset_y + detect_h * 0.028
        sp_x = detect_w * 0.944
        sp_y = detect_h * 0.944
        xs = np.linspace(p_x, p_x + sp_x, 19)
        ys = np.linspace(p_y, p_y + sp_y, 19)
        grid_points = np.zeros((19, 19, 2), dtype=np.float32)
        grid_points[:, :, 0] = xs[None, :]
        grid_points[:, :, 1] = ys[:, None]
        cell_size = (sp_x + sp_y) / 36.0

        m_l = max(0.0, float((xs[0] - pad_left) / board_w))
        m_r = max(0.0, float((board_w - (xs[-1] - pad_left)) / board_w))
        m_t = max(0.0, float((ys[0] - pad_top) / board_h))
        m_b = max(0.0, float((board_h - (ys[-1] - pad_top)) / board_h))
        self.last_margins = (m_t, m_b, m_l, m_r)
        self.calibrated_margins = self.last_margins
        return grid_points, cell_size

    def _sample_grid_stones(self, img_rgb, grid_points, cell_size):
        """
        Samples and classifies stones on the 361 given grid intersections.
        - Annular Ring + Core Disc sampling (immune to last-move triangle markers, numbers, specular glare).
        - Background Context Guard: rejects solid window borders & non-board elements.
        - Ultra-fast execution (< 1.5ms).
        """
        h, w, _ = img_rgb.shape
        gray = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2GRAY)
        hsv = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2HSV)
        sat = hsv[:, :, 1]

        radius = max(3, int(round(cell_size * 0.40)))
        delta = max(2, min(14, int(round(cell_size * 0.16))))
        core_k = max(3, int(round(cell_size * 0.25)) * 2 + 1)

        core_gray = cv2.boxFilter(gray, ddepth=-1, ksize=(core_k, core_k), normalize=True)
        core_sat = cv2.boxFilter(sat, ddepth=-1, ksize=(core_k, core_k), normalize=True)

        board_state = np.zeros((19, 19), dtype=np.int32)

        for r in range(19):
            is_r_edge = (r == 0 or r == 18)
            for c in range(19):
                is_edge = is_r_edge or (c == 0 or c == 18)
                cx, cy = int(round(grid_points[r, c, 0])), int(round(grid_points[r, c, 1]))

                sy1, sy2 = max(0, cy - delta), min(h, cy + delta + 1)
                sx1, sx2 = max(0, cx - delta), min(w, cx + delta + 1)

                sub_cg = core_gray[sy1:sy2, sx1:sx2]
                sub_cs = core_sat[sy1:sy2, sx1:sx2]

                if sub_cg.size == 0 or sub_cs.size == 0:
                    continue

                # 1. Fast Black Stone Check (supports Fox Go last-move white triangle markers & specular glare)
                min_cg = np.min(sub_cg)
                min_cs = np.min(sub_cs)
                if min_cg < 92 and min_cs < 80:
                    min_pos = np.unravel_index(np.argmin(sub_cg), sub_cg.shape)
                    bx = sx1 + min_pos[1]
                    by = sy1 + min_pos[0]
                    p_g = gray[max(0, by - radius):min(h, by + radius + 1), max(0, bx - radius):min(w, bx + radius + 1)]
                    p_s = sat[max(0, by - radius):min(h, by + radius + 1), max(0, bx - radius):min(w, bx + radius + 1)]
                    min_dark = 0.40 if is_edge else 0.45
                    max_med = 90.0 if is_edge else 85.0
                    # Board Context Guard: Real stones have shading, reflections or line contrast (std >= 5.0).
                    # Flat solid UI borders/sidebars (std < 4.0) are strictly rejected!
                    if p_g.size > 0 and np.std(p_g) >= 5.0 and np.median(p_g) < max_med and np.mean(p_g < 110) >= min_dark and np.median(p_s) < 65.0:
                        board_state[r, c] = self.BLACK
                        continue

                # 2. Fast White Stone Check (supports Fox Go last-move triangle markers & glare)
                max_cg = np.max(sub_cg)
                min_cs = np.min(sub_cs)
                if max_cg > 150 and min_cs < 75:
                    w_scores = sub_cg.astype(float) - 1.2 * sub_cs.astype(float)
                    if np.max(w_scores) > 90.0:
                        max_pos = np.unravel_index(np.argmax(w_scores), w_scores.shape)
                        wx = sx1 + max_pos[1]
                        wy = sy1 + max_pos[0]
                        p_g = gray[max(0, wy - radius):min(h, wy + radius + 1), max(0, wx - radius):min(w, wx + radius + 1)]
                        p_s = sat[max(0, wy - radius):min(h, wy + radius + 1), max(0, wx - radius):min(w, wx + radius + 1)]
                        max_sat = 70.0 if is_edge else 65.0
                        min_bright = 0.38 if is_edge else 0.42
                        med_g = np.median(p_g)
                        med_s = np.median(p_s)
                        if p_g.size > 0 and np.std(p_g) >= 5.0 and ((med_g >= 155.0 and med_s < max_sat) or (np.mean(p_g > 145) >= min_bright and med_s < 60.0)):
                            board_state[r, c] = self.WHITE
                            continue

                board_state[r, c] = self.EMPTY

        return board_state

    def detect_stones_expanded(self, img_rgb, pad_left, pad_top, board_w, board_h):
        """
        High-precision Go board stone detector with Once-Anchored Fixed-Grid Sampling (一次定盘，固定填格).
        - Fast-Path: If anchored, directly samples the 361 pre-fixed intersections (< 1.5ms, 0px drift).
        - Slow-Path: Calibrates and anchors the 19x19 grid coordinates once upon initial snip/placement.
        - Endgame Cold-Start Immunity: Uses wood ROI physical boundaries if lines are obscured.
        """
        if img_rgb is None or img_rgb.size == 0:
            return np.zeros((19, 19), dtype=np.int32), None, 0

        h, w, _ = img_rgb.shape

        # 1. Fast-Path: Once-Anchored Fixed-Grid Sampling (一次定盘，固定填格)
        if self.is_anchored and self.anchored_grid_points is not None and self.anchored_shape == (h, w):
            grid_points = self.anchored_grid_points
            cell_size = self.anchored_cell_size
            board_state = self._sample_grid_stones(img_rgb, grid_points, cell_size)
            return board_state, grid_points, cell_size

        # 2. Slow-Path: Initial Grid Detection & Alignment
        c_min, r_min, c_max, r_max, has_margin = self._detect_board_roi(img_rgb)

        if has_margin:
            roi_img = img_rgb[r_min:r_max+1, c_min:c_max+1]
            roi_h, roi_w, _ = roi_img.shape
            offset_x, offset_y = c_min, r_min
            gray_for_lines = cv2.cvtColor(roi_img, cv2.COLOR_RGB2GRAY)
            detect_w, detect_h = roi_w, roi_h
            p_nom_x = roi_w * 0.028
            p_nom_y = roi_h * 0.028
            s_nom_x = roi_w * 0.944
            s_nom_y = roi_h * 0.944
        else:
            offset_x, offset_y = 0, 0
            gray_for_lines = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2GRAY)
            detect_w, detect_h = w, h
            p_nom_x, p_nom_y = pad_left, pad_top
            s_nom_x, s_nom_y = board_w, board_h

        # Morphological Grid Line Auto-Detection
        est_cell = min(detect_w, detect_h) / 19.0
        k_len = max(15, int(est_cell * 0.65))
        blur = cv2.blur(gray_for_lines, (k_len, k_len))
        diff = cv2.subtract(blur, gray_for_lines)

        h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (k_len, 1))
        v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, k_len))

        h_lines = cv2.morphologyEx(diff, cv2.MORPH_OPEN, h_kernel)
        v_lines = cv2.morphologyEx(diff, cv2.MORPH_OPEN, v_kernel)

        # Zero out outer 4 border pixels to eliminate boundary slicing jumps
        h_lines[:4, :] = 0; h_lines[-4:, :] = 0
        v_lines[:, :4] = 0; v_lines[:, -4:] = 0

        hp = np.sum(h_lines, axis=1)
        vp = np.sum(v_lines, axis=0)

        xs_d, x_start, x_S = self.detect_grid_lines_1d_vec(vp, detect_w, p_nom_x, s_nom_x)
        ys_d, y_start, y_S = self.detect_grid_lines_1d_vec(hp, detect_h, p_nom_y, s_nom_y)

        if xs_d is not None and ys_d is not None:
            xs = xs_d + offset_x
            ys = ys_d + offset_y
            m_l = max(0.0, float((xs[0] - pad_left) / board_w))
            m_r = max(0.0, float((board_w - (xs[-1] - pad_left)) / board_w))
            m_t = max(0.0, float((ys[0] - pad_top) / board_h))
            m_b = max(0.0, float((board_h - (ys[-1] - pad_top)) / board_h))
            cur_margins = (m_t, m_b, m_l, m_r)

            # Plausibility check (0.5% ~ 14.0% border margin)
            is_plausible = (0.005 <= m_l <= 0.14 and 0.005 <= m_r <= 0.14 and
                            0.005 <= m_t <= 0.14 and 0.005 <= m_b <= 0.14)

            if is_plausible:
                self.last_margins = cur_margins
                self.calibrated_margins = cur_margins
                cell_size = (x_S + y_S) / 2.0
                grid_points = np.zeros((19, 19, 2), dtype=np.float32)
                grid_points[:, :, 0] = xs[None, :]
                grid_points[:, :, 1] = ys[:, None]

                # Anchor the verified grid!
                self.anchored_grid_points = np.copy(grid_points)
                self.anchored_cell_size = cell_size
                self.anchored_shape = (h, w)
                self.is_anchored = True
            elif self.calibrated_margins is not None:
                self.last_margins = self.calibrated_margins
                cm_t, cm_b, cm_l, cm_r = self.calibrated_margins
                grid_points = self.get_grid_coords(board_w, board_h, cm_t, cm_b, cm_l, cm_r)
                grid_points[:, :, 0] += pad_left
                grid_points[:, :, 1] += pad_top
                cell_size = (grid_points[0, -1, 0] - grid_points[0, 0, 0] +
                             grid_points[-1, 0, 1] - grid_points[0, 0, 1]) / 36.0

                self.anchored_grid_points = np.copy(grid_points)
                self.anchored_cell_size = cell_size
                self.anchored_shape = (h, w)
                self.is_anchored = True
            else:
                grid_points, cell_size = self._compute_wood_fallback_grid(offset_x, offset_y, detect_w, detect_h, pad_left, pad_top, board_w, board_h)
                self.anchored_grid_points = np.copy(grid_points)
                self.anchored_cell_size = cell_size
                self.anchored_shape = (h, w)
                self.is_anchored = True
        elif self.calibrated_margins is not None:
            self.last_margins = self.calibrated_margins
            cm_t, cm_b, cm_l, cm_r = self.calibrated_margins
            grid_points = self.get_grid_coords(board_w, board_h, cm_t, cm_b, cm_l, cm_r)
            grid_points[:, :, 0] += pad_left
            grid_points[:, :, 1] += pad_top
            cell_size = (grid_points[0, -1, 0] - grid_points[0, 0, 0] +
                         grid_points[-1, 0, 1] - grid_points[0, 0, 1]) / 36.0

            self.anchored_grid_points = np.copy(grid_points)
            self.anchored_cell_size = cell_size
            self.anchored_shape = (h, w)
            self.is_anchored = True
        elif has_margin or (c_max - c_min + 1 >= 0.55 * w and r_max - r_min + 1 >= 0.55 * h):
            # Endgame Cold Start: Grid lines obscured by dense stones (>250 stones).
            # Fallback to physical wood boundary with nominal 2.8% outer margins.
            grid_points, cell_size = self._compute_wood_fallback_grid(offset_x, offset_y, detect_w, detect_h, pad_left, pad_top, board_w, board_h)
            self.anchored_grid_points = np.copy(grid_points)
            self.anchored_cell_size = cell_size
            self.anchored_shape = (h, w)
            self.is_anchored = True
        else:
            self.last_margins = None
            cell_w = board_w / 18.0
            cell_h = board_h / 18.0
            cell_size = (cell_w + cell_h) / 2.0
            xs = pad_left + np.linspace(0, board_w, 19)
            ys = pad_top + np.linspace(0, board_h, 19)
            grid_points = np.zeros((19, 19, 2), dtype=np.float32)
            grid_points[:, :, 0] = xs[None, :]
            grid_points[:, :, 1] = ys[:, None]

            self.anchored_grid_points = np.copy(grid_points)
            self.anchored_cell_size = cell_size
            self.anchored_shape = (h, w)
            self.is_anchored = True

        board_state = self._sample_grid_stones(img_rgb, grid_points, cell_size)
        return board_state, grid_points, cell_size

    def detect_stones(self, img_rgb, m_top=0.0, m_bottom=0.0, m_left=0.0, m_right=0.0):
        """Fallback direct detection."""
        if img_rgb is None or img_rgb.size == 0:
            return np.zeros((19, 19), dtype=np.int32), None, 0

        h, w, _ = img_rgb.shape
        grid_points = self.get_grid_coords(w, h, m_top, m_bottom, m_left, m_right)
        cell_w = (grid_points[0, -1, 0] - grid_points[0, 0, 0]) / 18.0
        cell_h = (grid_points[-1, 0, 1] - grid_points[0, 0, 1]) / 18.0
        bw = grid_points[0, -1, 0] - grid_points[0, 0, 0]
        bh = grid_points[-1, 0, 1] - grid_points[0, 0, 1]
        pad_left = grid_points[0, 0, 0]
        pad_top = grid_points[0, 0, 1]
        return self.detect_stones_expanded(img_rgb, pad_left, pad_top, bw, bh)

    @staticmethod
    def get_group_liberties(board, start_r, start_c):
        """
        Returns the set of liberty coordinates (r, c) for the connected stone group at (start_r, start_c).
        """
        color = board[start_r, start_c]
        if color == 0:
            return set()
        visited = {(start_r, start_c)}
        queue = [(start_r, start_c)]
        liberties = set()

        while queue:
            r, c = queue.pop(0)
            for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                nr, nc = r + dr, c + dc
                if 0 <= nr < 19 and 0 <= nc < 19:
                    if board[nr, nc] == 0:
                        liberties.add((nr, nc))
                    elif board[nr, nc] == color and (nr, nc) not in visited:
                        visited.add((nr, nc))
                        queue.append((nr, nc))
        return liberties

    @staticmethod
    def is_suicide_move(board, player, r, c):
        """
        Strict Go Rules Validator:
        Determines whether placing a stone of color `player` at (r, c) is an illegal suicide move.
        Under Chinese rules / standard Go rules:
        - A move is LEGAL if it captures at least one opponent group (even if the stone itself has 0 immediate liberties).
        - A move is ILLEGAL SUICIDE if it captures NO opponent stones AND its own connected group has 0 liberties
          (e.g., attempting to play inside an opponent's live two-eyed group).
        Returns:
            True if move is SUICIDE (strictly forbidden), False if legal.
        """
        if board[r, c] != 0:
            return True  # Occupied intersection is never a legal placement

        test_board = np.copy(board)
        test_board[r, c] = player
        opp = 3 - player

        # 1. Check if placing at (r, c) captures any adjacent opponent group
        for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
            nr, nc = r + dr, c + dc
            if 0 <= nr < 19 and 0 <= nc < 19 and test_board[nr, nc] == opp:
                if len(BoardDetector.get_group_liberties(test_board, nr, nc)) == 0:
                    # Captures opponent stones -> Legal (not suicide)
                    return False

        # 2. If no opponent stones captured, check if the placed group has any liberties
        our_libs = BoardDetector.get_group_liberties(test_board, r, c)
        if len(our_libs) == 0:
            # 0 liberties and captured nothing -> Suicide Move (自杀禁手)!
            return True

        return False

    @staticmethod
    def coord_to_gtp(row, col):
        """Converts 0-indexed (row, col) (row=0 is top, col=0 is left) to Go coordinate (e.g. 'D16')."""
        cols = "ABCDEFGHJKLMNOPQRST"
        col_char = cols[col]
        row_num = 19 - row
        return f"{col_char}{row_num}"

    @staticmethod
    def gtp_to_coord(gtp_str):
        """Converts Go coordinate string (e.g. 'D16', 'pass') to 0-indexed (row, col)."""
        if not gtp_str or gtp_str.lower() == "pass":
            return None
        cols = "ABCDEFGHJKLMNOPQRST"
        gtp_str = gtp_str.upper()
        col_char = gtp_str[0]
        if col_char not in cols:
            return None
        col = cols.index(col_char)
        try:
            row_num = int(gtp_str[1:])
            row = 19 - row_num
            if 0 <= row < 19 and 0 <= col < 19:
                return (row, col)
        except ValueError:
            pass
        return None

    @staticmethod
    def board_to_initial_stones(board_state):
        """Converts 19x19 board state into KataGo initialStones format."""
        stones = []
        for r in range(19):
            for c in range(19):
                color_val = board_state[r, c]
                if color_val == 1:
                    stones.append(["B", BoardDetector.coord_to_gtp(r, c)])
                elif color_val == 2:
                    stones.append(["W", BoardDetector.coord_to_gtp(r, c)])
        return stones
