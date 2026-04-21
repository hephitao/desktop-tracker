"""
Virtual Desktop Time Tracker
Tracks time spent on each Windows 11 virtual desktop
"""

import sys
import os
import ctypes
import ctypes.wintypes
import time
import threading
from datetime import datetime
from colorsys import hls_to_rgb
from PyQt6.QtWidgets import (QApplication, QWidget, QLabel, QVBoxLayout, 
                              QHBoxLayout, QSystemTrayIcon, QMenu, QInputDialog)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject, QPoint
from PyQt6.QtGui import (QFont, QColor, QPainter, QPainterPath, QFontDatabase, QIcon, 
                         QPixmap, QAction, QCursor, QPen, QBrush, QLinearGradient)
from PyQt6.QtSvg import QSvgRenderer
import winreg
import win32gui
import win32con
import win32api

# ─── Windows Virtual Desktop Detection ───────────────────────────────────────

# COM interfaces for Virtual Desktop API (Windows 10/11)
import comtypes
import comtypes.client

# GUIDs for Virtual Desktop interfaces
CLSID_VirtualDesktopManager = comtypes.GUID("{AA509086-5CA9-4C25-8F95-589D3C07B48A}")
IID_IVirtualDesktopManager = comtypes.GUID("{A5CD92FF-29BE-454C-8D04-D82879FB3F1B}")

class IVirtualDesktopManager(comtypes.IUnknown):
    _case_insensitive_ = True
    _iid_ = IID_IVirtualDesktopManager
    _methods_ = [
        comtypes.COMMETHOD([], ctypes.HRESULT, 'IsWindowOnCurrentVirtualDesktop',
                           (['in'], ctypes.wintypes.HWND, 'topLevelWindow'),
                           (['out'], ctypes.POINTER(ctypes.c_int), 'onCurrentDesktop')),
        comtypes.COMMETHOD([], ctypes.HRESULT, 'GetWindowDesktopId',
                           (['in'], ctypes.wintypes.HWND, 'topLevelWindow'),
                           (['out'], ctypes.POINTER(comtypes.GUID), 'desktopId')),
        comtypes.COMMETHOD([], ctypes.HRESULT, 'MoveWindowToDesktop',
                           (['in'], ctypes.wintypes.HWND, 'topLevelWindow'),
                           (['in'], ctypes.POINTER(comtypes.GUID), 'desktopId')),
    ]

def get_virtual_desktop_manager():
    try:
        mgr = comtypes.CoCreateInstance(
            CLSID_VirtualDesktopManager,
            interface=IVirtualDesktopManager,
            clsctx=comtypes.CLSCTX_ALL
        )
        return mgr
    except Exception as e:
        print(f"[DesktopTracker] COM init failed: {e}")
        return None

def _normalize_guid(guid_str):
    """Normalize a GUID string to uppercase for consistent comparison."""
    return guid_str.upper() if guid_str else guid_str

def _is_on_current_desktop(vd_manager, hwnd):
    """Check if a window is on the current virtual desktop (fail-safe)."""
    try:
        result = vd_manager.IsWindowOnCurrentVirtualDesktop(hwnd)
        return bool(result)
    except:
        return True  # fail-open: assume current desktop if API fails

def _get_desktop_guid(vd_manager, hwnd):
    """Get the desktop GUID for a window. Returns None on failure."""
    try:
        desktop_id = vd_manager.GetWindowDesktopId(hwnd)
        guid_str = _normalize_guid(str(desktop_id))
        if guid_str != "{00000000-0000-0000-0000-000000000000}":
            return guid_str
    except:
        pass
    return None

def get_all_desktop_guids():
    """Read all virtual desktop GUIDs from the Windows registry.
    
    Returns a list of GUID strings in the order stored by Windows.
    """
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\VirtualDesktops"
        )
        data, _ = winreg.QueryValueEx(key, "VirtualDesktopIDs")
        winreg.CloseKey(key)
        guids = []
        for i in range(0, len(data), 16):
            chunk = data[i:i+16]
            if len(chunk) < 16:
                break
            parts = [
                chunk[3::-1].hex(),
                chunk[5:3:-1].hex(),
                chunk[7:5:-1].hex(),
                chunk[8:10].hex(),
                chunk[10:16].hex(),
            ]
            guid_str = "{" + "-".join(parts).upper() + "}"
            guids.append(guid_str)
        return guids
    except Exception:
        return []

def get_current_desktop_guid(vd_manager, exclude_hwnd=0):
    """Returns the GUID string of the current virtual desktop.
    
    Tries the foreground window first; if that is our own overlay
    (exclude_hwnd) or fails, enumerates other top-level windows.
    """
    # 1) Try foreground window (fastest path)
    fg = win32gui.GetForegroundWindow()
    if fg and fg != exclude_hwnd:
        guid = _get_desktop_guid(vd_manager, fg)
        if guid:
            return guid

    # 2) Enumerate visible top-level windows on the CURRENT desktop
    found = [None]
    def _enum_cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        if hwnd == exclude_hwnd:
            return True
        if not _is_on_current_desktop(vd_manager, hwnd):
            return True
        guid = _get_desktop_guid(vd_manager, hwnd)
        if guid:
            found[0] = guid
            return False  # stop enumeration
        return True

    try:
        win32gui.EnumWindows(_enum_cb, None)
    except:
        pass
    return found[0]


# ─── Signals ─────────────────────────────────────────────────────────────────

class DesktopSignals(QObject):
    desktop_changed = pyqtSignal(str)  # emits desktop GUID


# ─── Color Palette ────────────────────────────────────────────────────────────

COLOR_PALETTE = [
    {"accent": "#00D4FF", "bg_rgb": (0, 20, 35)},     # Cyan
    {"accent": "#FF6B35", "bg_rgb": (35, 15, 5)},      # Orange
    {"accent": "#00FF88", "bg_rgb": (0, 30, 15)},      # Green
    {"accent": "#B44AFF", "bg_rgb": (25, 10, 40)},     # Purple
    {"accent": "#FF4A8D", "bg_rgb": (35, 10, 20)},     # Pink
    {"accent": "#FFD700", "bg_rgb": (35, 30, 0)},      # Gold
]

COLOR_NAMES = ["Cyan", "Orange", "Green", "Purple", "Pink", "Gold"]

MENU_STYLE = """
    QMenu {
        background-color: rgba(15, 15, 15, 0.92);
        border: 1px solid rgba(255, 255, 255, 0.12);
        border-radius: 8px;
        padding: 6px;
        color: white;
        font-family: Consolas;
        font-size: 9pt;
    }
    QMenu::item {
        padding: 6px 20px 6px 10px;
        border-radius: 4px;
        margin: 2px 4px;
    }
    QMenu::item:selected {
        background-color: rgba(255, 255, 255, 0.10);
    }
    QMenu::separator {
        height: 1px;
        background: rgba(255, 255, 255, 0.10);
        margin: 4px 8px;
    }
    QMenu::icon {
        padding-left: 6px;
    }
"""

def get_color(index):
    """Get color config for desktop index. Generates for index >= len(palette)."""
    if index < len(COLOR_PALETTE):
        c = COLOR_PALETTE[index]
    else:
        hue = (index * 137) % 360
        r, g, b = hls_to_rgb(hue / 360, 0.55, 0.9)
        accent = f"#{int(r*255):02X}{int(g*255):02X}{int(b*255):02X}"
        c = {"accent": accent, "bg_rgb": (int(r * 35), int(g * 35), int(b * 35))}
    r, g, b = c["bg_rgb"]
    return {
        "accent": c["accent"],
        "bg": f"rgba({r}, {g}, {b}, 0.92)",
        "label": f"ESCRITORIO {index + 1}",
    }


class ClickableLabel(QLabel):
    """QLabel that emits a signal on double-click."""
    double_clicked = pyqtSignal()
    def mouseDoubleClickEvent(self, event):
        self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)


# ─── Main Overlay Widget ──────────────────────────────────────────────────────

class DesktopTracker(QWidget):

    def __init__(self):
        super().__init__()
        
        # State
        self.desktop_guids = []       # ordered list of discovered GUIDs
        self.times = {}               # guid -> seconds
        self.current_guid = None      # active desktop GUID
        self.desktop_rows = []        # list of widget dicts per desktop
        self._dragging = False
        self._drag_offset = QPoint()
        self._accent = "#00D4FF"
        self._bg = "rgba(0, 20, 35, 0.92)"
        self.color_overrides = {}     # guid -> palette index
        self.removed_guids = set()    # GUIDs of deleted desktops
        self.desktop_names = {}       # guid -> custom name (max 20 chars)
        self.session_start = datetime.now()
        self.session_count = 0
        self._session_saved = False   # guard against double-save on quit
        self._paused = False          # global pause state
        
        # Init COM manager
        self.vd_manager = get_virtual_desktop_manager()
        
        # Detect initial desktop
        self._detect_initial_desktop()
        
        self._build_ui()
        self._setup_timers()
        self._setup_tray()
        self._init_session_count()
        
    def _get_own_hwnd(self):
        """Return the native window handle of this overlay."""
        try:
            return int(self.winId())
        except:
            return 0

    def _detect_initial_desktop(self):
        # Populate all desktops from registry
        registry_guids = get_all_desktop_guids()
        if registry_guids:
            for guid in registry_guids:
                if guid not in self.desktop_guids:
                    self.desktop_guids.append(guid)
                    self.times[guid] = 0.0
        
        # Detect which one is current
        if self.vd_manager:
            guid = get_current_desktop_guid(self.vd_manager, exclude_hwnd=0)
            if guid:
                if guid not in self.desktop_guids:
                    self.desktop_guids.append(guid)
                    self.times[guid] = 0.0
                self.current_guid = guid

    def _build_ui(self):
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(280)
        
        # Position: top-right corner
        screen = QApplication.primaryScreen().geometry()
        self.move(screen.width() - 300, 20)
        
        # Load font
        QFontDatabase.addApplicationFont(":/fonts/JetBrainsMono.ttf")
        
        # Layout
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(16, 14, 16, 14)
        self.main_layout.setSpacing(8)
        
        # Header
        header = QHBoxLayout()
        self.dot = QLabel("●")
        self.dot.setFont(QFont("Consolas", 10))
        
        self.desktop_label = QLabel("ESCRITORIO 1")
        self.desktop_label.setFont(QFont("Consolas", 9))
        header.addWidget(self.dot)
        header.addWidget(self.desktop_label)
        header.addStretch()
        
        # Pause toggle button
        self.pause_btn = QLabel("⏸")
        self.pause_btn.setFont(QFont("Consolas", 10))
        self.pause_btn.setStyleSheet("color: rgba(255,255,255,0.30);")
        self.pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pause_btn.mousePressEvent = lambda e: self._toggle_pause()
        self.pause_btn.setToolTip("Pausar/Reanudar")
        header.addWidget(self.pause_btn)
        
        # Drag icon (SVG)
        self.drag_icon = QLabel()
        self.drag_icon.setToolTip("Arrastrar para mover")
        self._load_drag_icon()
        header.addWidget(self.drag_icon)
        self.main_layout.addLayout(header)
        
        # Separator
        sep = QLabel("─" * 30)
        sep.setFont(QFont("Consolas", 7))
        sep.setStyleSheet("color: rgba(255,255,255,0.15);")
        self.main_layout.addWidget(sep)
        
        # Dynamic desktop rows
        self.rows_layout = QVBoxLayout()
        self.rows_layout.setSpacing(4)
        self.main_layout.addLayout(self.rows_layout)
        
        # Create rows for already-detected desktops
        for i in range(len(self.desktop_guids)):
            self._add_desktop_row(i)
        
        # Bottom: reset hint
        self.reset_lbl = QLabel("clic derecho → reiniciar")
        self.reset_lbl.setFont(QFont("Consolas", 7))
        self.reset_lbl.setStyleSheet("color: rgba(255,255,255,0.2);")
        self.reset_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.main_layout.addWidget(self.reset_lbl)
        
        self._apply_theme()
        self._resize_overlay()

    def _get_asset_path(self, filename):
        """Resolve asset path, compatible with PyInstaller bundles."""
        if getattr(sys, 'frozen', False):
            base = os.path.join(sys._MEIPASS, 'assets')
        else:
            base = os.path.join(os.path.dirname(__file__), 'assets')
        return os.path.join(base, filename)

    def _load_drag_icon(self):
        """Load the move SVG icon into the drag_icon label."""
        svg_path = self._get_asset_path('move-icon.svg')
        renderer = QSvgRenderer(svg_path)
        pixmap = QPixmap(14, 14)
        pixmap.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        self.drag_icon.setPixmap(pixmap)

    def _toggle_pause(self):
        """Toggle global pause state."""
        self._paused = not self._paused
        if self._paused:
            self.pause_btn.setText("▶")
            self.pause_btn.setStyleSheet("color: rgba(255,200,50,0.60);")
            self.pause_btn.setToolTip("Reanudar")
        else:
            self.pause_btn.setText("⏸")
            self.pause_btn.setStyleSheet("color: rgba(255,255,255,0.30);")
            self.pause_btn.setToolTip("Pausar")
        self._apply_theme()
        self._update_tray_tooltip()

    def _add_desktop_row(self, index):
        """Create and add a new desktop row to the UI."""
        row_layout = QHBoxLayout()
        lbl = ClickableLabel(f"DESK {index + 1}")
        lbl.setFont(QFont("Consolas", 8))
        lbl.setStyleSheet("color: rgba(255,255,255,0.5);")
        lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        lbl.double_clicked.connect(lambda idx=index: self._rename_desktop(idx))
        time_label = QLabel("00:00:00")
        time_label.setFont(QFont("Consolas", 18))
        indicator = QLabel("▶")
        indicator.setFont(QFont("Consolas", 10))
        row_layout.addWidget(lbl)
        row_layout.addStretch()
        row_layout.addWidget(indicator)
        row_layout.addWidget(time_label)
        self.rows_layout.addLayout(row_layout)
        self.desktop_rows.append({
            "layout": row_layout,
            "label": lbl,
            "time": time_label,
            "indicator": indicator,
        })

    def _resize_overlay(self):
        """Adjust overlay height based on number of desktop rows."""
        base_height = 100
        row_height = 35
        total = base_height + max(1, len(self.desktop_rows)) * row_height
        self.setFixedHeight(total)

    def _apply_theme(self):
        if self.current_guid is None or self.current_guid not in self.desktop_guids:
            return
        active_idx = self.desktop_guids.index(self.current_guid)
        override = self.color_overrides.get(self.current_guid)
        c = get_color(override if override is not None else active_idx)
        accent = c["accent"]
        
        # Window background via stylesheet on container
        self.setStyleSheet(f"""
            QWidget {{
                background: transparent;
                color: white;
            }}
        """)
        
        if self._paused:
            self.dot.setStyleSheet("color: rgba(255,200,50,0.60);")
            self.dot.setText("⏸")
        else:
            self.dot.setStyleSheet(f"color: {accent};")
            self.dot.setText("●")
        self.desktop_label.setStyleSheet(f"color: {accent}; letter-spacing: 2px;")
        active_name = self.desktop_names.get(self.current_guid)
        pause_tag = " — PAUSADO" if self._paused else ""
        if active_name:
            self.desktop_label.setText(f"ESCRITORIO {active_idx + 1} ({active_name}){pause_tag}")
        else:
            self.desktop_label.setText(f"{c['label']}{pause_tag}")
        
        # Active desktop shows bright, inactive dim, removed greyed out
        for i, row in enumerate(self.desktop_rows):
            guid_i = self.desktop_guids[i] if i < len(self.desktop_guids) else None
            ov = self.color_overrides.get(guid_i) if guid_i else None
            row_color = get_color(ov if ov is not None else i)
            
            custom_name = self.desktop_names.get(guid_i) if guid_i else None
            row_display = custom_name if custom_name else f"DESK {i + 1}"
            
            if guid_i and guid_i in self.removed_guids:
                row["label"].setText(f"{row_display} (cerrado)")
                row["label"].setStyleSheet("color: rgba(255,255,255,0.15);")
                row["time"].setStyleSheet("color: rgba(255,255,255,0.15);")
                row["indicator"].setStyleSheet("color: rgba(255,255,255,0.10);")
                row["indicator"].setText("✕")
            elif i == active_idx:
                row["label"].setText(row_display)
                row["label"].setStyleSheet("color: rgba(255,255,255,0.5);")
                row["time"].setStyleSheet(f"color: {row_color['accent']};")
                row["indicator"].setStyleSheet(f"color: {row_color['accent']};")
                row["indicator"].setText("▶")
            else:
                row["label"].setText(row_display)
                row["label"].setStyleSheet("color: rgba(255,255,255,0.5);")

                row["time"].setStyleSheet("color: rgba(255,255,255,0.3);")
                row["indicator"].setStyleSheet("color: rgba(255,255,255,0.15);")
                row["indicator"].setText("⏸")
        
        self._accent = accent
        self._bg = c["bg"]
        self.update()  # trigger repaint

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        # Glow effect
        for i in range(3, 0, -1):
            glow_color = QColor(self._accent)
            glow_color.setAlpha(15 * i)
            pen = QPen(glow_color, i * 2)
            painter.setPen(pen)
            path = QPainterPath()
            path.addRoundedRect(i, i, self.width() - i*2, self.height() - i*2, 12, 12)
            painter.drawPath(path)
        
        # Background
        bg = QColor(self._bg.replace("rgba(", "").replace(")", ""))
        parts = self._bg.replace("rgba(", "").replace(")", "").split(",")
        bg = QColor(int(parts[0]), int(parts[1]), int(parts[2]), int(float(parts[3]) * 255))
        painter.setBrush(bg)
        
        # Border
        accent = QColor(self._accent)
        accent.setAlpha(180)
        painter.setPen(QPen(accent, 1))
        
        path = QPainterPath()
        path.addRoundedRect(1, 1, self.width()-2, self.height()-2, 12, 12)
        painter.drawPath(path)

    def _setup_timers(self):
        # Tick every second
        self.tick_timer = QTimer()
        self.tick_timer.timeout.connect(self._tick)
        self.tick_timer.start(1000)
        
        # Poll desktop change every 500ms
        self.poll_timer = QTimer()
        self.poll_timer.timeout.connect(self._poll_desktop)
        self.poll_timer.start(500)

    def _tick(self):
        if self.current_guid is not None and not self._paused:
            self.times[self.current_guid] = self.times.get(self.current_guid, 0.0) + 1
        self._update_display()
        self._update_tray_tooltip()

    def _poll_desktop(self):
        if not self.vd_manager:
            return
        guid = get_current_desktop_guid(self.vd_manager, exclude_hwnd=self._get_own_hwnd())
        if guid is None:
            return
        
        if guid not in self.desktop_guids:
            # New desktop detected via COM
            self.desktop_guids.append(guid)
            self.times[guid] = 0.0
            self._add_desktop_row(len(self.desktop_guids) - 1)
            self._resize_overlay()
        
        # Restore if it was previously marked as removed
        if guid in self.removed_guids:
            self.removed_guids.discard(guid)
        
        # Sync with registry to detect new/removed desktops
        registry_guids = get_all_desktop_guids()
        if registry_guids:
            registry_set = set(registry_guids)
            
            # Add newly created desktops
            for rg in registry_guids:
                if rg not in self.desktop_guids:
                    self.desktop_guids.append(rg)
                    self.times[rg] = 0.0
                    self._add_desktop_row(len(self.desktop_guids) - 1)
                    self._resize_overlay()
                # Un-remove if desktop reappears
                if rg in self.removed_guids:
                    self.removed_guids.discard(rg)
            
            # Mark removed desktops
            for known_guid in self.desktop_guids:
                if known_guid not in registry_set and known_guid not in self.removed_guids:
                    self.removed_guids.add(known_guid)
        
        if guid != self.current_guid:
            self.current_guid = guid
            self._apply_theme()
        else:
            # Still refresh theme to update removed/restored row styles
            self._apply_theme()

    def _update_display(self):
        for i, guid in enumerate(self.desktop_guids):
            if i < len(self.desktop_rows):
                self.desktop_rows[i]["time"].setText(self._fmt(self.times.get(guid, 0.0)))

    def _fmt(self, seconds):
        s = int(seconds)
        h = s // 3600
        m = (s % 3600) // 60
        sec = s % 60
        return f"{h:02d}:{m:02d}:{sec:02d}"

    def _create_tray_icon(self):
        """Generate an attractive programmatic tray icon (timer/clock design)."""
        size = 64
        pixmap = QPixmap(size, size)
        pixmap.fill(QColor(0, 0, 0, 0))
        p = QPainter(pixmap)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        # Circle background
        gradient = QLinearGradient(0, 0, size, size)
        gradient.setColorAt(0, QColor("#00B4D8"))
        gradient.setColorAt(1, QColor("#0077B6"))
        p.setBrush(QBrush(gradient))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(4, 4, size - 8, size - 8)
        
        # Clock hands
        pen = QPen(QColor("white"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        cx, cy = size // 2, size // 2
        # Hour hand (pointing ~10 o'clock)
        p.drawLine(cx, cy, cx - 10, cy - 14)
        # Minute hand (pointing ~2 o'clock)
        p.drawLine(cx, cy, cx + 8, cy - 16)
        
        # Center dot
        p.setBrush(QColor("white"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(cx - 3, cy - 3, 6, 6)
        
        p.end()
        return QIcon(pixmap)

    def _setup_tray(self):
        icon = self._create_tray_icon()
        
        self.tray = QSystemTrayIcon(icon, self)
        menu = QMenu()
        menu.setStyleSheet(MENU_STYLE)
        
        show_action = QAction("Mostrar/Ocultar", self)
        show_action.triggered.connect(self._toggle_visibility)
        menu.addAction(show_action)
        
        self.tray_pause_action = QAction("Pausar", self)
        self.tray_pause_action.triggered.connect(self._toggle_pause)
        menu.addAction(self.tray_pause_action)
        
        reset_action = QAction("Reiniciar contadores", self)
        reset_action.triggered.connect(self._reset)
        menu.addAction(reset_action)
        
        menu.addSeparator()
        
        quit_action = QAction("Salir", self)
        quit_action.triggered.connect(self._quit_app)
        menu.addAction(quit_action)
        
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self._update_tray_tooltip()
        self.tray.show()

    def _tray_activated(self, reason):
        """Handle tray icon activation (double-click to show/hide)."""
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._toggle_visibility()

    def _update_tray_tooltip(self):
        """Update tray tooltip with current desktop and time info."""
        if self.current_guid and self.current_guid in self.desktop_guids:
            idx = self.desktop_guids.index(self.current_guid)
            name = self.desktop_names.get(self.current_guid, f"Escritorio {idx + 1}")
            time_str = self._fmt(self.times.get(self.current_guid, 0.0))
            paused = " (PAUSADO)" if self._paused else ""
            self.tray.setToolTip(f"Desktop Tracker — {name} — {time_str}{paused}")
        else:
            self.tray.setToolTip("Desktop Time Tracker")
        if hasattr(self, 'tray_pause_action'):
            self.tray_pause_action.setText("Reanudar" if self._paused else "Pausar")

    def _toggle_visibility(self):
        if self.isVisible():
            self.hide()
        else:
            self.show()
            self.raise_()
            self.activateWindow()

    def _quit_app(self):
        """Actually quit the application."""
        self._save_session()
        self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event):
        """Minimize to tray instead of closing."""
        event.ignore()
        self.hide()
        self.tray.showMessage(
            "Desktop Tracker",
            "La aplicación sigue ejecutándose en segundo plano.\nDoble clic en el ícono para restaurar.",
            QSystemTrayIcon.MessageIcon.Information,
            2000
        )

    def _reset(self):
        self._save_session()
        for guid in self.times:
            self.times[guid] = 0.0
        self._update_display()

    def _rename_desktop(self, index):
        """Open input dialog to rename a desktop."""
        if index >= len(self.desktop_guids):
            return
        guid = self.desktop_guids[index]
        current_name = self.desktop_names.get(guid, "")
        text, ok = QInputDialog.getText(
            self, "Renombrar escritorio",
            f"Nombre para DESK {index + 1} (máx 20 caracteres):",
            text=current_name
        )
        if ok:
            text = text.strip()[:20]
            if text:
                self.desktop_names[guid] = text
            else:
                self.desktop_names.pop(guid, None)
            self._apply_theme()

    def _get_sessions_dir(self):
        """Return the sessions directory inside %APPDATA%/DesktopTracker, creating it if needed."""
        appdata = os.getenv("APPDATA", os.path.expanduser("~"))
        sessions_dir = os.path.join(appdata, "DesktopTracker", "sessions")
        os.makedirs(sessions_dir, exist_ok=True)
        return sessions_dir

    def _init_session_count(self):
        """Read today's log file to determine the current session number."""
        today_file = os.path.join(self._get_sessions_dir(), datetime.now().strftime("%Y-%m-%d") + ".txt")
        count = 0
        if os.path.isfile(today_file):
            try:
                with open(today_file, "r", encoding="utf-8") as f:
                    for line in f:
                        if line.startswith("=== Sesión "):
                            count += 1
            except Exception:
                pass
        self.session_count = count

    def _save_session(self):
        """Append current session data to today's log file."""
        if self._session_saved:
            return
        total_seconds = sum(self.times.get(g, 0.0) for g in self.desktop_guids)
        if total_seconds == 0:
            return
        self._session_saved = True
        self.session_count += 1
        now = datetime.now()
        start_str = self.session_start.strftime("%H:%M")
        end_str = now.strftime("%H:%M")
        today_file = os.path.join(self._get_sessions_dir(), now.strftime("%Y-%m-%d") + ".txt")
        lines = []
        lines.append(f"=== Sesión {self.session_count} ({start_str} - {end_str}) ===")
        for i, guid in enumerate(self.desktop_guids):
            secs = self.times.get(guid, 0.0)
            name = f"Desktop {i + 1}"
            custom = self.desktop_names.get(guid)
            if custom:
                name += f" ({custom})"
            lines.append(f"{name}: {self._fmt(secs)}")
        lines.append(f"Total: {self._fmt(total_seconds)}")
        lines.append("---")
        lines.append("")
        try:
            with open(today_file, "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except Exception as e:
            print(f"[DesktopTracker] Error saving session: {e}")
        self.session_start = datetime.now()
        self._session_saved = False

    def _set_color_override(self, palette_index):
        """Assign a palette color to the currently active desktop."""
        if self.current_guid is not None:
            self.color_overrides[self.current_guid] = palette_index
            self._apply_theme()

    # Drag to move
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_offset = event.pos()
        elif event.button() == Qt.MouseButton.RightButton:
            menu = QMenu(self)
            menu.setStyleSheet(MENU_STYLE)
            
            pause_text = "Reanudar" if self._paused else "Pausar"
            p = menu.addAction(pause_text)
            p.triggered.connect(self._toggle_pause)
            
            r = menu.addAction("Reiniciar contadores")
            r.triggered.connect(self._reset)
            menu.addSeparator()
            
            color_menu = menu.addMenu("Cambiar color")
            for idx, palette in enumerate(COLOR_PALETTE):
                px = QPixmap(12, 12)
                px.fill(QColor(palette["accent"]))
                name = COLOR_NAMES[idx] if idx < len(COLOR_NAMES) else f"Color {idx+1}"
                action = color_menu.addAction(QIcon(px), name)
                action.triggered.connect(lambda checked, i=idx: self._set_color_override(i))
            
            menu.addSeparator()
            q = menu.addAction("Salir")
            q.triggered.connect(self._quit_app)
            menu.exec(event.globalPosition().toPoint())

    def mouseMoveEvent(self, event):
        if self._dragging:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event):
        self._dragging = False


# ─── Entry Point ──────────────────────────────────────────────────────────────

def main():
    comtypes.CoInitialize()
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    
    window = DesktopTracker()
    window.show()
    
    app.aboutToQuit.connect(window._save_session)
    
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
