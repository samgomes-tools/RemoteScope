"""Tema do sistema. No KDE, lê o esquema de cores, a cor de destaque, a fonte e o tema de ícones do Plasma
(~/.config/kdeglobals); em outras áreas de trabalho, usa claro ou escuro conforme a preferência do sistema.

Os nomes em maiúsculas (BG, TEXT, ACCENT, GREEN…) são preenchidos por apply() e usados pelo resto da interface.
"""
import configparser
import os
import shutil
import subprocess

from PySide6.QtGui import QColor, QFont, QIcon, QPalette

# valores do Breeze (Plasma 6) para quando não há kdeglobals
BREEZE_LIGHT = {
    "Window": {"BackgroundNormal": "239,240,241", "BackgroundAlternate": "227,229,231", "ForegroundNormal": "35,38,41",
               "ForegroundInactive": "112,125,138"},
    "View": {"BackgroundNormal": "255,255,255", "BackgroundAlternate": "247,247,247", "ForegroundNormal": "35,38,41",
             "ForegroundInactive": "112,125,138", "DecorationFocus": "61,174,233", "DecorationHover": "61,174,233",
             "ForegroundPositive": "39,174,96", "ForegroundNeutral": "246,116,0", "ForegroundNegative": "218,68,83",
             "ForegroundLink": "41,128,185"},
    "Button": {"BackgroundNormal": "252,252,252", "ForegroundNormal": "35,38,41"},
    "Selection": {"BackgroundNormal": "61,174,233", "ForegroundNormal": "255,255,255"},
    "Tooltip": {"BackgroundNormal": "247,247,247", "ForegroundNormal": "35,38,41"},
    "Header": {"BackgroundNormal": "222,224,226", "ForegroundNormal": "35,38,41"},
}
BREEZE_DARK = {
    "Window": {"BackgroundNormal": "32,35,38", "BackgroundAlternate": "41,44,48", "ForegroundNormal": "252,252,252",
               "ForegroundInactive": "161,169,177"},
    "View": {"BackgroundNormal": "20,22,24", "BackgroundAlternate": "29,31,34", "ForegroundNormal": "252,252,252",
             "ForegroundInactive": "161,169,177", "DecorationFocus": "61,174,233", "DecorationHover": "61,174,233",
             "ForegroundPositive": "39,174,96", "ForegroundNeutral": "246,116,0", "ForegroundNegative": "218,68,83",
             "ForegroundLink": "29,153,243"},
    "Button": {"BackgroundNormal": "41,44,48", "ForegroundNormal": "252,252,252"},
    "Selection": {"BackgroundNormal": "61,174,233", "ForegroundNormal": "252,252,252"},
    "Tooltip": {"BackgroundNormal": "41,44,48", "ForegroundNormal": "252,252,252"},
    "Header": {"BackgroundNormal": "41,44,48", "ForegroundNormal": "252,252,252"},
}

# tema padrão do app (azul-escuro, destaque azul-claro, botão verde) — mesma linha do DiskScope/HWScope
APP_DARK = {
    "Window": {"BackgroundNormal": "27,40,56", "BackgroundAlternate": "31,44,59", "ForegroundNormal": "199,213,224",
               "ForegroundInactive": "143,152,160"},
    "View": {"BackgroundNormal": "22,32,45", "BackgroundAlternate": "26,37,51", "ForegroundNormal": "199,213,224",
             "ForegroundInactive": "143,152,160", "DecorationFocus": "102,192,244", "DecorationHover": "102,192,244",
             "ForegroundPositive": "164,208,7", "ForegroundNeutral": "255,207,107", "ForegroundNegative": "255,107,107",
             "ForegroundLink": "102,192,244"},
    "Button": {"BackgroundNormal": "42,63,90", "ForegroundNormal": "199,213,224"},
    "Selection": {"BackgroundNormal": "42,71,94", "ForegroundNormal": "255,255,255"},
    "Tooltip": {"BackgroundNormal": "61,68,80", "ForegroundNormal": "220,222,223"},
    "Header": {"BackgroundNormal": "23,26,33", "ForegroundNormal": "220,222,223"},
}

# preenchidos por apply()
APP = False   # True = tema padrão do app (azul-escuro)
ICON_STYLE = "auto"   # auto, system, bundled (Breeze embutido), lines (desenhados pelo app)
ICON_STYLES = (("auto", "Automático (Breeze do sistema no KDE, Breeze embutido nas outras)"),
               ("bundled", "Breeze embutido no app (igual em qualquer distro)"),
               ("system", "Tema de ícones do sistema"),
               ("lines", "Traço simples desenhado pelo app"))
ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "icons")
DARK = False
BG = HEADER = PANEL = PANEL_ALT = INPUT = TEXT = MUTED = TITLE = ACCENT = ""
GREEN = WARN = ERROR = LINK = BUTTON = BORDER = SEL_TEXT = ""
FONT = '"Noto Sans", "Segoe UI", "Cantarell", sans-serif'
MONO = '"Hack", "JetBrains Mono", "DejaVu Sans Mono", monospace'
SOURCE = ""   # de onde veio o tema (para o Diagnóstico)
ICONS = ""    # tema de ícones em uso


def _rgb(s):
    try:
        parts = [int(x) for x in str(s).split(",")[:3]]
        return QColor(*parts) if len(parts) == 3 else None
    except ValueError:
        return None


def _hex(c):
    return c.name() if isinstance(c, QColor) else c


def mix(a, b, t):
    """Cor entre a e b (t = 0..1)."""
    a, b = QColor(a), QColor(b)
    return QColor(int(a.red() + (b.red() - a.red()) * t), int(a.green() + (b.green() - a.green()) * t),
                  int(a.blue() + (b.blue() - a.blue()) * t)).name()


def alpha(c, a):
    c = QColor(c)
    return f"rgba({c.red()},{c.green()},{c.blue()},{a})"


def _kdeglobals_paths():
    home = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    out = [os.path.join(home, "kdeglobals")]
    for d in (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":"):
        out.append(os.path.join(d, "kdeglobals"))
    return out


def read_kde():
    """Esquema de cores, destaque, fonte e ícones do Plasma; None se não houver kdeglobals."""
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    cp.optionxform = str
    found = [p for p in _kdeglobals_paths() if os.path.isfile(p)]
    if not found:
        return None
    try:
        cp.read(list(reversed(found)), encoding="utf-8")  # o do usuário por último (vale mais)
    except (configparser.Error, UnicodeDecodeError):
        return None
    groups = {}
    for g in ("Window", "View", "Button", "Selection", "Tooltip", "Header"):
        sec = f"Colors:{g}"
        if cp.has_section(sec):
            groups[g] = dict(cp.items(sec))
    gen = dict(cp.items("General")) if cp.has_section("General") else {}
    icons = cp.get("Icons", "Theme", fallback="") if cp.has_section("Icons") else ""
    return {"groups": groups, "accent": gen.get("AccentColor", ""), "font": gen.get("font", ""),
            "fixed": gen.get("fixed", ""), "icons": icons, "scheme": gen.get("ColorScheme", "")}


def _run(argv, timeout=1.5):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def prefers_dark():
    """Preferência clara/escura do sistema fora do KDE (GNOME, Cinnamon, MATE, XFCE, portal)."""
    # 1) portal do freedesktop (GNOME 42+, Cinnamon 6+, KDE…): 1 = escuro, 2 = claro
    if shutil.which("gdbus"):
        out = _run(["gdbus", "call", "--session", "--dest", "org.freedesktop.portal.Desktop",
                    "--object-path", "/org/freedesktop/portal/desktop", "--method",
                    "org.freedesktop.portal.Settings.Read", "org.freedesktop.appearance", "color-scheme"])
        if "uint32 1" in out:
            return True
        if "uint32 2" in out:
            return False
    # 2) nome do tema GTK de cada ambiente (Mint-Y-Dark, Adwaita-dark, Arc-Dark…)
    names = [os.environ.get("GTK_THEME", "")]
    if shutil.which("gsettings"):
        if "dark" in _run(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"]):
            return True
        for schema in ("org.cinnamon.desktop.interface", "org.mate.interface", "org.gnome.desktop.interface"):
            names.append(_run(["gsettings", "get", schema, "gtk-theme"]))
    if shutil.which("xfconf-query"):
        names.append(_run(["xfconf-query", "-c", "xsettings", "-p", "/Net/ThemeName"]))
    try:
        with open(os.path.expanduser("~/.config/gtk-3.0/settings.ini"), encoding="utf-8") as f:
            ini = f.read().lower()
        if "gtk-application-prefer-dark-theme=1" in ini.replace(" ", "") or \
                "gtk-application-prefer-dark-theme=true" in ini.replace(" ", ""):
            return True
        names.append(ini)
    except OSError:
        pass
    return any("dark" in (n or "").lower() for n in names)


def _get(groups, base, g, k):
    v = _rgb(groups.get(g, {}).get(k, "")) if groups else None
    return v or _rgb(base[g][k])


def _desktop_icon_theme():
    """Tema de ícones escolhido no GNOME/Cinnamon/MATE/XFCE (fora do KDE o Qt não sabe qual é)."""
    for schema in ("org.gnome.desktop.interface", "org.cinnamon.desktop.interface", "org.mate.interface"):
        try:
            out = subprocess.run(["gsettings", "get", schema, "icon-theme"], capture_output=True, text=True,
                                 timeout=1.5).stdout.strip().strip("'")
        except (OSError, subprocess.SubprocessError):
            return ""
        if out:
            return out
    return ""


def is_kde():
    return "KDE" in (os.environ.get("XDG_CURRENT_DESKTOP") or "").upper().split(":")


def _apply_icons(kde):
    """Escolhe os ícones. Fora do KDE, temas como Adwaita e Mint-Y não têm vários nomes que o app usa
    (configure, network-connect, application-menu…) ou só têm versões em preto: por isso o padrão
    lá é o Breeze embutido, e ele também fica de reserva para qualquer ícone que faltar no tema escolhido."""
    global ICONS
    paths = [os.path.expanduser("~/.local/share/icons"), os.path.expanduser("~/.icons")]
    for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"):
        paths.append(os.path.join(d, "icons"))
    paths.append(ASSETS)
    QIcon.setThemeSearchPaths([x for x in dict.fromkeys(paths) if os.path.isdir(x)])
    bundled = "remotescope-breeze-dark" if DARK else "remotescope-breeze"
    exists = lambda n: bool(n) and any(os.path.isfile(os.path.join(p, n, "index.theme"))  # noqa: E731
                                       for p in QIcon.themeSearchPaths())
    name = bundled
    if ICON_STYLE in ("auto", "system"):
        want = (kde.get("icons") if kde and not APP else "") if is_kde() else ""
        if not want and ICON_STYLE == "system":
            want = _desktop_icon_theme()
        if want and DARK and want == "breeze":
            want = "breeze-dark"  # o Plasma troca sozinho; fora dele, escolhemos pelo fundo
        if ICON_STYLE == "auto" and is_kde() and not want:
            want = "breeze-dark" if DARK else "breeze"
        if exists(want):
            name = want
    QIcon.setThemeName(name)
    QIcon.setFallbackThemeName(bundled)
    ICONS = name


def apply(app, mode="system"):
    """Aplica o tema: paleta do Qt, fonte, ícones e o estilo das partes desenhadas pelo app."""
    global DARK, BG, HEADER, PANEL, PANEL_ALT, INPUT, TEXT, MUTED, TITLE, ACCENT, GREEN, WARN, ERROR, LINK
    global BUTTON, BORDER, SEL_TEXT, SOURCE, ICONS, FONT, MONO, APP
    APP = mode not in ("system", "light", "dark")
    kde = read_kde() if mode == "app" or (mode == "system" and is_kde()) else None
    groups = kde["groups"] if kde and not APP else {}
    if APP:
        base, SOURCE = APP_DARK, "Padrão do RemoteScope (azul-escuro)"
    elif mode == "dark":
        base, SOURCE = BREEZE_DARK, "Breeze Escuro (escolhido nas Configurações)"
    elif mode == "light":
        base, SOURCE = BREEZE_LIGHT, "Breeze Claro (escolhido nas Configurações)"
    elif kde and groups:
        win = _rgb(groups.get("Window", {}).get("BackgroundNormal", ""))
        base = BREEZE_DARK if win and win.lightness() < 128 else BREEZE_LIGHT
        SOURCE = f"KDE Plasma ({kde['scheme'] or 'esquema de cores do sistema'})"
    else:
        base = BREEZE_DARK if prefers_dark() else BREEZE_LIGHT
        groups = {}
        SOURCE = "Preferência " + ("escura" if base is BREEZE_DARK else "clara") + " do sistema"

    g = lambda grp, k: _get(groups, base, grp, k)  # noqa: E731
    window, window_alt = g("Window", "BackgroundNormal"), g("Window", "BackgroundAlternate")
    view, view_alt = g("View", "BackgroundNormal"), g("View", "BackgroundAlternate")
    text, inactive = g("View", "ForegroundNormal"), g("View", "ForegroundInactive")
    wtext = g("Window", "ForegroundNormal")
    button, btext = g("Button", "BackgroundNormal"), g("Button", "ForegroundNormal")
    sel, seltext = g("Selection", "BackgroundNormal"), g("Selection", "ForegroundNormal")
    accent = (_rgb(kde["accent"]) if kde and kde.get("accent") and not APP else None) or \
        g("View", "DecorationFocus") or sel
    if kde and kde.get("accent") and not APP:
        sel = accent
    DARK = window.lightness() < 128

    p = QPalette()
    for grp in (QPalette.Active, QPalette.Inactive):
        p.setColor(grp, QPalette.Window, window)
        p.setColor(grp, QPalette.WindowText, wtext)
        p.setColor(grp, QPalette.Base, view)
        p.setColor(grp, QPalette.AlternateBase, view_alt)
        p.setColor(grp, QPalette.Text, text)
        p.setColor(grp, QPalette.Button, button)
        p.setColor(grp, QPalette.ButtonText, btext)
        p.setColor(grp, QPalette.Highlight, sel)
        p.setColor(grp, QPalette.HighlightedText, seltext)
        p.setColor(grp, QPalette.ToolTipBase, g("Tooltip", "BackgroundNormal"))
        p.setColor(grp, QPalette.ToolTipText, g("Tooltip", "ForegroundNormal"))
        p.setColor(grp, QPalette.PlaceholderText, inactive)
        p.setColor(grp, QPalette.Link, g("View", "ForegroundLink"))
        p.setColor(grp, QPalette.BrightText, QColor("#ffffff"))
        p.setColor(grp, QPalette.Light, QColor(mix(button, "#ffffff", 0.3)))
        p.setColor(grp, QPalette.Midlight, QColor(mix(button, wtext, 0.1)))
        p.setColor(grp, QPalette.Mid, QColor(mix(window, wtext, 0.25)))
        p.setColor(grp, QPalette.Dark, QColor(mix(window, "#000000", 0.3)))
        p.setColor(grp, QPalette.Shadow, QColor(mix(window, "#000000", 0.6)))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(mix(window, wtext, 0.45)))
    for role, c in ((QPalette.Window, window), (QPalette.Base, view), (QPalette.Button, button),
                    (QPalette.Highlight, QColor(mix(window, sel, 0.35)))):
        p.setColor(QPalette.Disabled, role, c)
    app.setPalette(p)

    if kde and kde.get("font") and not APP:
        f = QFont()
        if f.fromString(kde["font"]):
            app.setFont(f)
            FONT = f'"{f.family()}", sans-serif'
    else:
        f = QFont("Noto Sans")
        f.setPointSizeF(10)
        app.setFont(f)
    if kde and kde.get("fixed"):
        ff = QFont()
        if ff.fromString(kde["fixed"]):
            MONO = f'"{ff.family()}", monospace'

    _apply_icons(kde)

    BG, PANEL, PANEL_ALT = _hex(window), _hex(view), _hex(view_alt)
    HEADER, INPUT = _hex(window_alt), _hex(view)
    TEXT, MUTED, TITLE = _hex(text), _hex(inactive), _hex(wtext)
    ACCENT, LINK, SEL_TEXT = _hex(accent), _hex(g("View", "ForegroundLink")), _hex(seltext)
    BUTTON = _hex(button)
    BORDER = mix(window, wtext, 0.2)
    GREEN, WARN, ERROR = (_hex(g("View", "ForegroundPositive")), _hex(g("View", "ForegroundNeutral")),
                          _hex(g("View", "ForegroundNegative")))
    # amarelo legível nos dois fundos (o "neutro" do Breeze é laranja)
    if APP:
        HEADER, INPUT, BORDER, TITLE = "#171a21", "#0f1620", "#2a3f5a", "#ffffff"
    elif not (kde and groups.get("View", {}).get("ForegroundNeutral")):
        WARN = "#fdbc4b" if DARK else "#b8860b"
    _sync_colors()
    app.setStyle("Fusion")
    app.setStyleSheet(qss())


def _sync_colors():
    """Atualiza as tabelas de cores usadas pelo resto do app (status, protocolos, estados de sessão)."""
    import sys
    from ..core import monitor, profiles
    monitor.COLOR.update({"online": GREEN, "unstable": WARN, "offline": ERROR, "checking": MUTED})
    if APP:
        profiles.PROTO_COLOR.update({"RDP": "#47bfff", "VNC": "#a4d007", "SSH": "#ffcf6b"})
    else:
        profiles.PROTO_COLOR.update({"RDP": "#2980b9" if not DARK else "#3daee9",
                                     "VNC": "#27ae60" if not DARK else "#2ecc71",
                                     "SSH": "#e67e22" if not DARK else "#f39c1f"})
    ses = sys.modules.get("remotescope.ui.sessions")
    if ses is not None:
        ses.STATE_COLOR.update({"reconnecting": WARN, "connecting": WARN, "connected": GREEN, "closed": MUTED,
                                "error": ERROR, "external": ACCENT})


def qss():
    """Ajustes sobre o estilo Fusion para ficar com cara de Breeze (cantos, foco na cor de destaque, abas)."""
    focus = ACCENT
    hover = alpha(ACCENT, 0.18 if DARK else 0.14)
    sel = alpha(ACCENT, 0.32 if DARK else 0.24)
    frame = BORDER
    return f"""
QToolTip {{ border: 1px solid {frame}; padding: 4px 6px; }}
QPushButton {{ border: 1px solid {frame}; border-radius: 4px; padding: 5px 14px; min-height: 22px;
    background: {BUTTON}; }}
QPushButton:hover {{ border-color: {focus}; }}
QPushButton:pressed {{ background: {hover}; }}
QPushButton:focus {{ border-color: {focus}; }}
QPushButton:default {{ border-color: {focus}; }}
QPushButton:disabled {{ border-color: {mix(BG, frame, 0.6)}; }}
QPushButton[kind="primary"] {{ background: {ACCENT}; color: {SEL_TEXT}; border-color: {ACCENT}; font-weight: 600; }}
QPushButton[kind="primary"]:hover {{ background: {mix(ACCENT, '#ffffff', 0.12)}; }}
QPushButton[kind="primary"]:disabled {{ background: {mix(BG, ACCENT, 0.35)}; color: {mix(BG, SEL_TEXT, 0.6)}; }}
QPushButton[kind="danger"] {{ color: {ERROR}; }}
QPushButton[kind="danger"]:hover {{ border-color: {ERROR}; }}
QToolButton {{ border: 1px solid transparent; border-radius: 4px; padding: 4px 6px; background: transparent; }}
QToolButton:hover {{ background: {hover}; border-color: {alpha(ACCENT, 0.5)}; }}
QToolButton:pressed, QToolButton:checked {{ background: {sel}; border-color: {alpha(ACCENT, 0.6)}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{ border: 1px solid {frame}; border-radius: 4px;
    padding: 4px 6px; background: {INPUT}; selection-background-color: {ACCENT}; selection-color: {SEL_TEXT}; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {focus}; }}
QComboBox {{ background: {BUTTON}; padding-right: 22px; }}
QComboBox:editable {{ background: {INPUT}; }}
QComboBox QAbstractItemView {{ border: 1px solid {frame}; selection-background-color: {ACCENT};
    selection-color: {SEL_TEXT}; outline: none; }}
QTreeView, QListView, QTreeWidget, QListWidget {{ border: 1px solid {frame}; border-radius: 3px; outline: none;
    background: {PANEL}; alternate-background-color: {PANEL_ALT}; }}
QTreeView::item, QListView::item {{ padding: 3px 2px; }}
QTreeView::item:hover, QListView::item:hover {{ background: {hover}; }}
QTreeView::item:selected, QListView::item:selected {{ background: {sel}; color: {TITLE}; }}
QTreeView::item:selected:active, QListView::item:selected:active {{ background: {sel}; }}
QHeaderView::section {{ background: {BG}; border: none; border-right: 1px solid {alpha(TITLE, 0.08)};
    border-bottom: 1px solid {frame}; padding: 5px 8px; color: {MUTED}; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ padding: 6px 14px; border: 1px solid transparent; border-bottom: none; margin-right: 1px;
    border-top-left-radius: 4px; border-top-right-radius: 4px; color: {MUTED}; background: transparent; }}
QTabBar::tab:hover {{ color: {TITLE}; background: {hover}; }}
QTabBar::tab:selected {{ color: {TITLE}; background: {PANEL}; border-color: {frame};
    border-top: 2px solid {ACCENT}; }}
QGroupBox {{ border: 1px solid {frame}; border-radius: 4px; margin-top: 14px; padding: 12px 10px 10px 10px;
    font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; }}
QProgressBar {{ border: none; border-radius: 3px; background: {alpha(TITLE, 0.1)}; max-height: 6px;
    text-align: center; color: transparent; }}
QProgressBar::chunk {{ border-radius: 3px; background: {ACCENT}; }}
QProgressBar[state="error"]::chunk {{ background: {ERROR}; }}
QProgressBar[state="done"]::chunk {{ background: {GREEN}; }}
QScrollBar:vertical {{ width: 10px; background: transparent; margin: 2px; }}
QScrollBar:horizontal {{ height: 10px; background: transparent; margin: 2px; }}
QScrollBar::handle {{ background: {alpha(TITLE, 0.25)}; border-radius: 3px; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:hover {{ background: {alpha(TITLE, 0.45)}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QSplitter::handle {{ background: {frame}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QMenu {{ border: 1px solid {frame}; padding: 4px; }}
QMenu::item {{ padding: 5px 24px 5px 10px; border-radius: 3px; }}
QMenu::item:selected {{ background: {sel}; color: {TITLE}; }}
QMenu::separator {{ height: 1px; background: {frame}; margin: 4px 6px; }}
QMenu::section {{ color: {MUTED}; padding: 4px 10px; font-weight: 600; }}
QStatusBar {{ border-top: 1px solid {frame}; }}
QStatusBar QLabel {{ padding: 0 6px; }}
QToolBar {{ border: none; border-bottom: 1px solid {frame}; spacing: 2px; padding: 4px 6px; }}
QToolBar::separator {{ width: 1px; background: {frame}; margin: 6px 6px; }}
QLabel#Muted, QLabel#Key {{ color: {MUTED}; }}
QLabel#Section {{ color: {MUTED}; font-weight: 600; }}
QLabel#Title {{ font-size: 15pt; }}
QWidget#Places {{ background: {BG}; }}
QWidget#InfoPanel {{ background: {BG}; }}
QWidget#Banner {{ border: 1px solid {WARN}; border-radius: 4px; background: {alpha(WARN, 0.14)}; }}
QWidget#Card {{ border: 1px solid {frame}; border-radius: 6px; background: {PANEL}; }}
QPlainTextEdit#Console {{ font-family: {MONO}; font-size: 9pt; }}
QWidget#FloatBar {{ background: {alpha(BG, 0.96)}; border: 1px solid {frame}; border-top: none;
    border-bottom-left-radius: 6px; border-bottom-right-radius: 6px; }}
QCheckBox, QRadioButton {{ spacing: 8px; }}
"""


def apply_all(app, mode="system", icon_style=None):
    """Tema (padrão do app ou do sistema) + ajustes do RemoteScope."""
    global ICON_STYLE
    from .style import extra_qss
    if icon_style:
        ICON_STYLE = icon_style
    apply(app, mode)
    app.setStyleSheet(qss() + (app_qss() if APP else "") + arrows_qss() + extra_qss())


def _check_png():
    """Marca de seleção branca para as caixas marcadas."""
    import tempfile
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QPainter, QPen, QPixmap
    path = os.path.join(tempfile.gettempdir(), f"remotescope-{os.getuid()}", "check.png")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pm = QPixmap(30, 30)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor("#0f1620"), 4.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPolyline([QPointF(7, 15.5), QPointF(12.5, 21), QPointF(23, 9)])
    p.end()
    pm.save(path)
    return path


def _arrow_png(color, up=False):
    """Seta fina (chevron) na cor dada, para os menus suspensos e os campos numéricos."""
    import tempfile
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QPainter, QPen, QPixmap
    name = f"chevron-{'up' if up else 'down'}-{color.lstrip('#')}.png"
    path = os.path.join(tempfile.gettempdir(), f"remotescope-{os.getuid()}", name)
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        pm = QPixmap(40, 40)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(color), 4.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        pts = [QPointF(9, 15), QPointF(20, 26), QPointF(31, 15)]
        if up:
            pts = [QPointF(x.x(), 40 - x.y()) for x in pts]
        p.drawPolyline(pts)
        p.end()
        pm.save(path)
    return path.replace(os.sep, "/")


def arrows_qss():
    """Setas dos menus suspensos e dos campos numéricos: chevron fino, sem o quadrado do estilo Fusion."""
    down, up = _arrow_png(MUTED), _arrow_png(MUTED, up=True)
    down_h, up_h = _arrow_png(TITLE), _arrow_png(TITLE, up=True)
    down_off = _arrow_png(mix(BG, MUTED, 0.5))
    hover = alpha(ACCENT, 0.16)
    return f"""
QComboBox {{ padding-right: 28px; combobox-popup: 0; }}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 28px;
    border: none; background: transparent; }}
QComboBox::down-arrow {{ image: url({down}); width: 11px; height: 11px; }}
QComboBox::down-arrow:hover, QComboBox::down-arrow:on {{ image: url({down_h}); }}
QComboBox::down-arrow:disabled {{ image: url({down_off}); }}
QComboBox QAbstractItemView {{ padding: 4px; }}
QComboBox QAbstractItemView::item {{ min-height: 26px; padding: 0 8px; border-radius: 4px; }}
QComboBox QAbstractItemView::item:selected {{ background: {alpha(ACCENT, 0.32)}; color: {TITLE}; }}
QSpinBox {{ padding-right: 22px; }}
QSpinBox::up-button, QSpinBox::down-button {{ subcontrol-origin: border; width: 22px; border: none;
    background: transparent; }}
QSpinBox::up-button {{ subcontrol-position: top right; border-top-right-radius: 4px; }}
QSpinBox::down-button {{ subcontrol-position: bottom right; border-bottom-right-radius: 4px; }}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {hover}; }}
QSpinBox::up-arrow {{ image: url({up}); width: 9px; height: 9px; }}
QSpinBox::down-arrow {{ image: url({down}); width: 9px; height: 9px; }}
QSpinBox::up-arrow:hover {{ image: url({up_h}); }}
QSpinBox::down-arrow:hover {{ image: url({down_h}); }}
QSpinBox::up-arrow:disabled, QSpinBox::up-arrow:off {{ image: url({_arrow_png(mix(BG, MUTED, 0.5), up=True)}); }}
QSpinBox::down-arrow:disabled, QSpinBox::down-arrow:off {{ image: url({down_off}); }}
"""


def app_qss():
    """Tema padrão do RemoteScope: azul-escuro, títulos em azul-claro, botão principal verde."""
    green = "qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #75b022, stop:1 #588a1b)"
    green_h = "qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #8ed629, stop:1 #6aa621)"
    red = "qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #c43d3d, stop:1 #8f2424)"
    return f"""
* {{ font-family: "Motiva Sans", "Noto Sans", "Segoe UI", "Cantarell", sans-serif; }}
QMainWindow, QDialog {{ background: {BG}; }}
QToolTip {{ background: #3d4450; color: #dcdedf; border: 1px solid #2a3f5a; }}
QPushButton {{ background: #2a3f5a; color: {ACCENT}; border: none; border-radius: 3px; min-height: 28px;
    padding: 0 16px; font-weight: 600; }}
QPushButton:hover {{ background: {ACCENT}; color: #ffffff; }}
QPushButton:pressed {{ background: #417a9b; color: #ffffff; }}
QPushButton:focus {{ border: 1px solid {ACCENT}; }}
QPushButton:disabled {{ background: #232d39; color: #4f5a66; }}
QPushButton[kind="primary"] {{ background: {green}; color: #ffffff; font-weight: 700; border: none; }}
QPushButton[kind="primary"]:hover {{ background: {green_h}; }}
QPushButton[kind="primary"]:disabled {{ background: #2c3a22; color: #5d6b4c; }}
QPushButton[kind="danger"] {{ background: {red}; color: #ffffff; font-weight: 700; }}
QPushButton[kind="danger"]:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #dd5050, stop:1 #a83030); }}
QToolButton {{ color: {TEXT}; border: none; border-radius: 3px; padding: 4px 7px; }}
QToolButton:hover {{ background: #2a3f5a; color: #ffffff; border: none; }}
QToolButton:pressed, QToolButton:checked {{ background: #2a475e; color: #ffffff; border: none; }}
QToolButton:disabled {{ color: #4f5a66; }}
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{ background: {INPUT}; border: 1px solid {BORDER};
    border-radius: 3px; color: {TEXT}; selection-background-color: #2a475e; selection-color: #ffffff; }}
QComboBox {{ background: {INPUT}; }}
QComboBox QAbstractItemView {{ background: #3d4450; color: #dcdedf; border: 1px solid #2a3f5a;
    selection-background-color: #dcdedf; selection-color: #171a21; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 15px; height: 15px; background: {INPUT};
    border: 1px solid #4b6477; border-radius: 2px; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url({_check_png()}); }}
QRadioButton::indicator:checked {{ background: qradialgradient(cx:0.5,cy:0.5,radius:0.5,fx:0.5,fy:0.5,
    stop:0 {ACCENT}, stop:0.55 {ACCENT}, stop:0.65 {INPUT}); border-color: {ACCENT}; }}
QTreeView, QListView, QTreeWidget, QListWidget {{ background: {PANEL}; alternate-background-color: {PANEL_ALT};
    border: 1px solid #0e141b; border-radius: 0; }}
QTreeView::item:hover, QListView::item:hover {{ background: #223246; }}
QTreeView::item:selected, QListView::item:selected, QTreeView::item:selected:active,
QListView::item:selected:active {{ background: #2f5674; color: #ffffff; }}
QHeaderView::section {{ background: #1f2c3b; color: {MUTED}; font-size: 8.5pt; font-weight: 700; border: none;
    border-right: 1px solid {PANEL}; padding: 6px 8px; }}
QTabBar::tab {{ color: {MUTED}; padding: 7px 16px; border: none; border-bottom: 3px solid transparent;
    background: transparent; font-weight: 700; }}
QTabBar::tab:hover {{ color: #ffffff; background: transparent; }}
QTabBar::tab:selected {{ color: {ACCENT}; background: transparent; border: none; border-bottom: 3px solid #1a9fff; }}
QTabWidget::pane {{ border: 1px solid #22313f; background: {PANEL}; top: -1px; }}
QGroupBox {{ background: {PANEL}; border: 1px solid #22313f; border-radius: 3px; margin-top: 22px;
    padding: 14px 12px 12px 12px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 2px; top: 2px; padding: 0; color: {ACCENT};
    font-weight: 700; }}
QLabel#Section {{ color: {ACCENT}; font-weight: 700; }}
QLabel#PageTitle, QLabel#InfoTitle {{ color: #ffffff; font-weight: 300; }}
QProgressBar {{ background: {INPUT}; }}
QProgressBar::chunk {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #47bfff, stop:1 #1a44c2); }}
QProgressBar[state="done"]::chunk {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #a4d007, stop:1 #588a1b); }}
QProgressBar[state="error"]::chunk {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #ff6b6b, stop:1 #c43d3d); }}
QScrollBar::handle {{ background: #3d4b5c; }}
QScrollBar::handle:hover {{ background: {ACCENT}; }}
QMenu {{ background: #3d4450; border: 1px solid #2a3f5a; padding: 4px 0; }}
QMenu::item {{ padding: 6px 26px 6px 12px; color: #dcdedf; border-radius: 0; }}
QMenu::item:selected {{ background: #dcdedf; color: #171a21; }}
QMenu::item:disabled {{ color: #6b7380; }}
QMenu::separator {{ background: #2a3f5a; }}
QMenu::section {{ color: {ACCENT}; }}
QStatusBar {{ background: {HEADER}; color: {MUTED}; border-top: 1px solid #0e1116; }}
QStatusBar QLabel {{ color: {MUTED}; }}
QSplitter::handle {{ background: #0e141b; }}
QWidget#Banner {{ background: #3a2f1c; border: 1px solid #5a4520; }}
QWidget#Card {{ background: {PANEL}; border: 1px solid #22313f; border-radius: 3px; }}
QPlainTextEdit#Console {{ background: #0b0f14; color: #a7b6c2; border-color: #1c2733; }}
QWidget#FloatBar {{ background: rgba(23, 26, 33, 235); border: 1px solid #2a3f5a; border-top: none; }}
"""


def build_qss():
    """Compatibilidade: aplica o tema do sistema se ainda não foi aplicado e devolve o estilo."""
    from PySide6.QtWidgets import QApplication
    from .style import extra_qss
    if not BG and QApplication.instance():
        apply(QApplication.instance(), "system")
    return qss() + (app_qss() if APP else "") + arrows_qss() + extra_qss()
