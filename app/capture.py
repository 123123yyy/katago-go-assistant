import sys
import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtGui import QImage, QPixmap, QScreen
from PySide6.QtWidgets import QApplication


class ScreenCapture:
    """
    High-accuracy, DPI-aware screen capture using Qt's native QScreen.grabWindow.
    Automatically handles 125%, 150%, 175%, 200% Windows display scaling seamlessly.
    """
    def __init__(self):
        pass

    def grab_rect(self, x, y, width, height, target_screen=None):
        """
        Captures the exact screen region (x, y, width, height in logical pixels).
        Returns an RGB numpy array of shape (H, W, 3).
        """
        if width <= 0 or height <= 0:
            return None

        app = QApplication.instance()
        if not app:
            return None

        # Find the screen containing (x, y)
        if target_screen is None:
            for s in app.screens():
                if s.geometry().contains(int(x + width / 2), int(y + height / 2)):
                    target_screen = s
                    break
            if target_screen is None:
                target_screen = app.primaryScreen()

        if not target_screen:
            return None

        # Grab window (0 means root desktop window of screen)
        # In Qt6, grabWindow with global logical coordinates is natively DPI-aware
        pixmap = target_screen.grabWindow(0, int(x), int(y), int(width), int(height))
        if pixmap.isNull():
            return None

        # Convert QPixmap -> QImage (Format_RGBA8888, 4 bytes per pixel, no scanline padding)
        qimg = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        w = qimg.width()
        h = qimg.height()

        ptr = qimg.constBits()
        arr = np.frombuffer(ptr, dtype=np.uint8).reshape((h, w, 4))
        rgb = np.copy(arr[:, :, :3])

        # CRITICAL DPI FIX: On Windows with High-DPI display scaling (e.g. 125%, 150%, 175%, 200%),
        # grabWindow returns a physical pixel pixmap larger than requested logical (width, height).
        # We downsample back to exact logical pixels so that every intersection coordinate (pad, cell_size)
        # aligns 1:1 with the on-screen physical intersections down to the exact pixel!
        target_w = int(round(width))
        target_h = int(round(height))
        if (w != target_w or h != target_h) and target_w > 0 and target_h > 0:
            import cv2
            rgb = cv2.resize(rgb, (target_w, target_h), interpolation=cv2.INTER_AREA)

        return rgb
