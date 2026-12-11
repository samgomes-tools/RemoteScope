"""Estilo das partes próprias do RemoteScope por cima do tema do sistema (Breeze/KDE).
As cores vêm do esquema de cores do Plasma lido em theme.apply()."""

from . import theme as T


def _close_png():
    """Botão de fechar das abas como no Breeze: "x" discreto que fica vermelho ao passar o mouse."""
    import os
    import tempfile
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QIcon
    from . import icons
    d = os.path.join(tempfile.gettempdir(), f"remotescope-{os.getuid()}")
    os.makedirs(d, exist_ok=True)
    normal = icons.icon("close", T.MUTED, 16, system=False)
    hover = QIcon.fromTheme("tab-close", icons.icon("close", T.ERROR, 16, system=False))
    out = {}
    tag = "d" if T.DARK else "l"
    for name, ic in (("close", normal), ("close-hover", hover)):
        path = os.path.join(d, f"{name}-{tag}.png")
        ic.pixmap(QSize(16, 16)).save(path)
        out[name] = path
    return out


def extra_qss():
    ic = _close_png()
    hover = T.alpha(T.ACCENT, 0.16)
    sel = T.alpha(T.ACCENT, 0.28 if T.DARK else 0.22)
    selb = T.alpha(T.ACCENT, 0.65)
    return f"""
/* barra de ferramentas principal */
QWidget#Toolbar {{ background: {T.HEADER}; border-bottom: 1px solid {T.BORDER}; }}
QWidget#Toolbar QToolButton {{ padding: 4px 8px; border: 1px solid transparent; border-radius: 4px; }}
QWidget#Toolbar QToolButton:hover {{ background: {hover}; border-color: {selb}; }}
QWidget#Toolbar QToolButton:checked {{ background: {sel}; border-color: {selb}; }}
QWidget#QuickBar {{ background: transparent; border: none; }}
QLabel#QuickLbl {{ color: {T.TITLE}; padding: 0 2px 0 4px; }}
QToolButton#QuickGo, QPushButton#QuickGo {{ background: {T.ACCENT}; color: {T.SEL_TEXT}; border: 1px solid {T.ACCENT};
    border-radius: 4px; padding: 3px 12px; font-weight: 600; }}
QToolButton#QuickGo:hover, QPushButton#QuickGo:hover {{ background: {T.mix(T.ACCENT, '#ffffff', 0.12)}; }}

/* abas de sessão, como no Dolphin/Konsole */
QTabWidget#Sessions::pane {{ border: none; border-top: 1px solid {T.BORDER}; top: -1px; }}
QTabBar#SessionTabs {{ background: {T.HEADER}; }}
QTabBar#SessionTabs::tab {{ min-width: 120px; min-height: 26px; padding: 2px 10px; margin: 4px 1px 0 0;
    background: transparent; color: {T.MUTED}; border: 1px solid transparent; border-bottom: none;
    border-top-left-radius: 4px; border-top-right-radius: 4px; }}
QTabBar#SessionTabs::tab:first {{ margin-left: 6px; }}
QTabBar#SessionTabs::tab:selected {{ background: {T.BG}; color: {T.TITLE}; border-color: {T.BORDER};
    border-top: 2px solid {T.ACCENT}; }}
QTabBar#SessionTabs::tab:hover:!selected {{ background: {hover}; color: {T.TITLE}; }}
QTabBar#SessionTabs::close-button {{ image: url({ic['close']}); subcontrol-position: right; width: 16px; height: 16px;
    margin: 0 2px; border-radius: 3px; }}
QTabBar#SessionTabs::close-button:hover {{ image: url({ic['close-hover']}); }}

/* painel de lugares (esquerda) */
QWidget#GroupPane {{ background: {T.BG}; border-right: 1px solid {T.BORDER}; }}
QListWidget#Groups, QListWidget#Tools {{ background: transparent; border: none; outline: none; }}
QListWidget#Groups::item, QListWidget#Tools::item {{ border: none; padding: 0; min-height: 28px; }}
QListWidget#Groups::item:hover, QListWidget#Tools::item:hover {{ background: {hover}; border-radius: 3px; }}
QListWidget#Groups::item:selected, QListWidget#Tools::item:selected {{ background: {sel}; border: 1px solid {selb};
    border-radius: 3px; color: {T.TITLE}; }}

/* centro: título da lista e filtro */
QWidget#ListHead {{ background: {T.BG}; border-bottom: 1px solid {T.BORDER}; }}
QLabel#ListTitle {{ color: {T.TITLE}; font-size: 12pt; }}
QTreeWidget#ConnList {{ border: none; border-radius: 0; }}
QTreeWidget#ConnList::item {{ min-height: 32px; padding-left: 2px; }}
QTreeWidget#ConnList QHeaderView::section {{ min-height: 28px; padding-left: 8px; }}
QTreeWidget#ConnList::item:selected {{ background: {sel}; color: {T.TITLE}; }}
QListWidget#ConnGrid {{ border: none; border-radius: 0; background: {T.PANEL}; }}
QListWidget#ConnGrid::item {{ border-radius: 6px; }}
QListWidget#ConnGrid::item:selected {{ background: {sel}; }}
QLabel#Empty {{ color: {T.MUTED}; font-size: 11pt; }}

/* painel de informações (direita) */
QWidget#Side {{ background: {T.BG}; border-left: 1px solid {T.BORDER}; }}
QLabel#InfoTitle {{ color: {T.TITLE}; font-size: 14pt; }}
QLabel#Thumb {{ background: {T.mix(T.BG, '#000000', 0.45) if T.DARK else T.PANEL_ALT}; border: 1px solid {T.BORDER}; border-radius: 4px; }}
QLabel#Key {{ color: {T.MUTED}; }}
QLabel#Val {{ color: {T.TITLE}; }}
QPushButton#Connect {{ background: {T.ACCENT}; color: {T.SEL_TEXT}; border: 1px solid {T.ACCENT}; border-radius: 4px;
    font-weight: 600; min-height: 32px; }}
QPushButton#Connect:hover {{ background: {T.mix(T.ACCENT, '#ffffff', 0.12)}; }}
QToolButton#SideAct {{ text-align: left; padding: 4px 8px; }}

/* status da barra inferior */
QToolButton#Pill {{ border: none; border-radius: 9px; padding: 1px 8px; font-weight: 600; }}
QToolButton#Pill[state="ok"] {{ color: {T.GREEN}; }}
QToolButton#Pill[state="warn"] {{ color: {T.WARN}; background: {T.alpha(T.WARN, 0.14)}; }}

/* sessão: tela de "conectando" e mosaico */
QWidget#StatusPage {{ background: {T.BG}; }}
QWidget#TileHead {{ background: {T.HEADER}; border-bottom: 1px solid {T.BORDER}; }}
QWidget#EmbedViewport, QWidget#VncViewport {{ background: #000000; }}

/* barra da tela cheia */
QWidget#FloatBar {{ background: {T.HEADER}; border: 1px solid {T.BORDER}; border-top: none; }}
QToolButton#FsBtn {{ background: transparent; border: none; border-radius: 4px; }}
QToolButton#FsBtn:hover {{ background: {hover}; }}
QToolButton#FsBtn:checked {{ background: {sel}; }}
QToolButton#FsBtn::menu-indicator, QToolButton#FsSession::menu-indicator {{ image: none; width: 0; }}
QToolButton#FsSession {{ background: transparent; border: none; border-radius: 4px; color: {T.TITLE}; font-weight: 600;
    padding: 4px 8px 4px 4px; }}
QToolButton#FsSession:hover {{ background: {hover}; }}

/* formulários das janelas de edição */
QTabWidget#Form::pane {{ border: 1px solid {T.BORDER}; border-radius: 4px; background: {T.BG}; top: -1px; }}
QWidget#Banner {{ border: 1px solid {T.WARN}; border-radius: 5px; background: {T.alpha(T.WARN, 0.18)}; }}
QWidget#Card {{ border: 1px solid {T.BORDER}; border-radius: 6px; background: {T.PANEL}; }}
/* caixas de seleção como no Breeze: borda visível nos dois temas */
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 3px; background: {T.INPUT};
    border: 1px solid {T.mix(T.BG, T.TEXT, 0.42)}; }}
QCheckBox::indicator:hover {{ border-color: {T.ACCENT}; }}
QCheckBox::indicator:checked {{ background: {T.ACCENT}; border-color: {T.ACCENT}; image: url({T._check_png()}); }}
QCheckBox::indicator:disabled {{ background: {T.BG}; border-color: {T.mix(T.BG, T.TEXT, 0.2)}; }}
QCheckBox::indicator:checked:disabled {{ background: {T.mix(T.BG, T.ACCENT, 0.45)}; border-color: transparent; }}

/* configurações */
QListWidget#SettingsCats {{ background: {T.BG}; border: none; border-right: 1px solid {T.BORDER}; outline: none;
    padding: 6px; }}
QListWidget#SettingsCats::item {{ border-radius: 3px; padding: 0 6px; color: {T.TITLE}; }}
QListWidget#SettingsCats::item:hover {{ background: {hover}; }}
QListWidget#SettingsCats::item:selected {{ background: {sel}; border: 1px solid {selb}; }}
QWidget#SettingsPage {{ background: {T.PANEL}; }}
QWidget#SettingsBar {{ background: {T.BG}; border-top: 1px solid {T.BORDER}; }}
QFrame#FormSep {{ background: {T.BORDER}; border: none; }}
QLabel#Section {{ color: {T.TITLE}; font-weight: 600; font-size: 11pt; }}
"""


def modern_qss():
    """Visual atual (no jeito do Plasma 6): cantos arredondados, destaques suaves, linhas mais altas e cartões.
    Vai por último, por cima do tema."""
    hover = T.alpha(T.ACCENT, 0.12)
    sel = T.alpha(T.ACCENT, 0.24)
    card = T.mix(T.BG, T.PANEL, 0.6) if T.DARK else T.PANEL
    side = T.mix(T.BG, "#000000", 0.10) if T.DARK else T.mix(T.BG, "#000000", 0.03)
    soft = T.alpha(T.TITLE, 0.07)
    return f"""
* {{ outline: none; }}
QPushButton {{ border-radius: 6px; min-height: 26px; padding: 5px 16px; }}
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{ border-radius: 6px; padding: 5px 8px; }}
QToolButton {{ border-radius: 6px; }}
QToolTip {{ border-radius: 6px; padding: 6px 9px; }}
QMenu {{ border-radius: 8px; padding: 6px; }}
QMenu::item {{ border-radius: 5px; padding: 6px 26px 6px 10px; }}

/* barra de cima: mesma cor do cabeçalho do KDE, sem linha dura */
QWidget#Toolbar {{ background: {T.HEADER}; border-bottom: 1px solid {soft}; }}
QWidget#Toolbar QToolButton {{ padding: 5px 10px; border: none; border-radius: 6px; }}
QWidget#Toolbar QToolButton:hover {{ background: {hover}; border: none; }}
QWidget#Toolbar QToolButton:checked {{ background: {sel}; border: none; }}
QToolButton#QuickGo, QPushButton#QuickGo {{ border-radius: 6px; padding: 3px 14px; }}

/* lateral: itens arredondados com destaque suave, como nas Configurações do Sistema do Plasma 6 */
QWidget#GroupPane {{ background: {side}; border-right: 1px solid {soft}; }}
QListWidget#Groups::item, QListWidget#Tools::item {{ min-height: 34px; margin: 1px 6px; }}
QListWidget#Groups::item:hover, QListWidget#Tools::item:hover {{ background: {hover}; border-radius: 6px; }}
QListWidget#Groups::item:selected, QListWidget#Tools::item:selected {{ background: transparent; border: none;
    border-radius: 6px; color: {T.TITLE}; }}

/* lista: linhas mais altas, sem listras, seleção arredondada */
QWidget#ListHead {{ background: {T.BG}; border-bottom: none; }}
QLabel#ListTitle {{ font-size: 15pt; font-weight: 600; }}
QTreeWidget#ConnList {{ background: {T.BG}; border: none; }}
QTreeWidget#ConnList::item {{ min-height: 40px; border: none; }}
QTreeWidget#ConnList::item:hover {{ background: {hover}; }}
QTreeWidget#ConnList::item:selected {{ background: {sel}; color: {T.TITLE}; }}
QTreeWidget#ConnList QHeaderView::section {{ background: {T.BG}; color: {T.MUTED}; border: none;
    border-bottom: 1px solid {soft}; min-height: 30px; padding-left: 10px; font-size: 9pt; }}
/* divisória discreta entre as colunas: mostra onde arrastar para mudar a largura */
QTreeWidget#ConnList QHeaderView::section:!last {{ border-right: 1px solid {soft}; }}
QTreeWidget#ConnList QHeaderView::section:hover {{ color: {T.TITLE}; }}
QListWidget#ConnGrid {{ background: {T.BG}; }}

/* painel da direita: cartões */
QWidget#Side {{ background: {side}; border-left: 1px solid {soft}; }}
QLabel#Thumb {{ border-radius: 10px; border: 1px solid {soft}; }}
QLabel#InfoTitle {{ font-size: 16pt; font-weight: 600; }}
QPushButton#Connect {{ border-radius: 8px; min-height: 38px; font-size: 11pt; }}
QFrame#SideCard {{ background: {card}; border: 1px solid {soft}; border-radius: 10px; }}
QFrame#SideCard QLabel {{ background: transparent; }}
QToolButton#SideAct {{ border-radius: 8px; background: {card}; border: 1px solid {soft}; padding: 4px; }}
QToolButton#SideAct:hover {{ background: {hover}; }}
QWidget#Toolbar QToolButton#TDisc:enabled {{ color: {T.ERROR}; }}
QWidget#Toolbar QToolButton#TDisc:hover {{ background: {T.alpha(T.ERROR, 0.16)}; }}

/* abas das sessões: arredondadas, a selecionada com a linha de destaque embaixo */
QTabBar#SessionTabs {{ background: {T.HEADER}; }}
QTabBar#SessionTabs::tab {{ min-height: 30px; margin: 5px 2px 4px 0; padding: 0 12px; border: none;
    border-radius: 6px; color: {T.MUTED}; background: transparent; }}
QTabBar#SessionTabs::tab:selected {{ background: {sel}; color: {T.TITLE}; border: none; }}
QTabBar#SessionTabs::tab:hover:!selected {{ background: {hover}; }}
QTabWidget#Sessions::pane {{ border-top: 1px solid {soft}; }}
QTabWidget#Sessions::tab-bar {{ left: 6px; }}

/* configurações */
QListWidget#SettingsCats {{ background: {side}; border-right: 1px solid {soft}; padding: 8px; }}
QListWidget#SettingsCats::item {{ border-radius: 6px; min-height: 34px; }}
QListWidget#SettingsCats::item:selected {{ background: transparent; border: none; color: {T.TITLE}; }}

/* aviso flutuante (notificação passiva do Kirigami: sempre no esquema complementar, escuro) */
QWidget#Toast {{ background: {"#3b4045" if T.DARK else "#31363b"}; border: 1px solid {T.alpha("#fcfcfc", 0.10)};
    border-radius: 8px; }}
/* atualização: aviso, selo na barra de status e janela */
QWidget#UpdateBanner {{ background: {T.alpha(T.ACCENT, 0.13)}; border: 1px solid {T.alpha(T.ACCENT, 0.45)};
    border-radius: 8px; margin: 6px 8px 2px 8px; }}
QWidget#UpdateBanner QLabel {{ background: transparent; border: none; }}
QLabel#UpdTitle {{ font-weight: 600; color: {T.TITLE}; }}
QLabel#UpdBig {{ font-size: 14pt; font-weight: 600; color: {T.TITLE}; }}
QLabel#UpdPct {{ font-weight: 600; color: {T.ACCENT}; }}
QLabel#SectionCap {{ font-weight: 600; color: {T.MUTED}; }}
QLabel#VerOld {{ color: {T.MUTED}; padding: 1px 8px; border-radius: 9px; background: {T.alpha(T.TEXT, 0.08)}; }}
QLabel#VerNew {{ color: #ffffff; font-weight: 600; padding: 1px 8px; border-radius: 9px; background: {T.ACCENT}; }}
QTextBrowser#Notes {{ background: {T.PANEL}; border: 1px solid {T.BORDER}; border-radius: 8px; padding: 6px 8px; }}
QProgressBar#UpdBar {{ background: {T.alpha(T.TEXT, 0.10)}; border: none; border-radius: 3px; }}
QProgressBar#UpdBar::chunk {{ background: {T.ACCENT}; border-radius: 3px; }}
QToolButton#UpdPill {{ background: {T.ACCENT}; color: #ffffff; border: none; border-radius: 9px;
    padding: 1px 9px 1px 6px; font-weight: 600; margin: 1px 2px; }}
QToolButton#UpdPill:hover {{ background: {T.mix(T.ACCENT, "#ffffff", 0.15)}; }}
QLabel#ToastText {{ color: #fcfcfc; background: transparent; }}
QLabel#PlaceholderTitle {{ color: {T.MUTED}; font-size: 13pt; font-weight: 600; background: transparent; }}
QWidget#SettingsPage {{ background: {T.BG}; }}
QWidget#Card {{ border-radius: 10px; border: 1px solid {soft}; }}
QTabWidget#Form::pane {{ border-radius: 8px; border: 1px solid {soft}; }}

QStatusBar {{ background: {T.HEADER}; border-top: 1px solid {soft}; }}
QScrollBar:vertical {{ width: 8px; }}
QScrollBar::handle {{ border-radius: 4px; }}
"""
