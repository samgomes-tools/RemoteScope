"""Tradução de teclas do Qt para keysyms X11 (usadas pelo protocolo VNC)."""
from PySide6.QtCore import Qt

K = Qt.Key
SPECIAL = {
    K.Key_Backspace: 0xFF08, K.Key_Tab: 0xFF09, K.Key_Backtab: 0xFF09, K.Key_Return: 0xFF0D, K.Key_Enter: 0xFF8D,
    K.Key_Escape: 0xFF1B, K.Key_Insert: 0xFF63, K.Key_Delete: 0xFFFF, K.Key_Home: 0xFF50, K.Key_End: 0xFF57,
    K.Key_PageUp: 0xFF55, K.Key_PageDown: 0xFF56, K.Key_Left: 0xFF51, K.Key_Up: 0xFF52, K.Key_Right: 0xFF53,
    K.Key_Down: 0xFF54, K.Key_Shift: 0xFFE1, K.Key_Control: 0xFFE3, K.Key_Meta: 0xFFE7, K.Key_Alt: 0xFFE9,
    K.Key_AltGr: 0xFE03, K.Key_CapsLock: 0xFFE5, K.Key_NumLock: 0xFF7F, K.Key_ScrollLock: 0xFF14,
    K.Key_Pause: 0xFF13, K.Key_Print: 0xFF61, K.Key_Menu: 0xFF67, K.Key_Super_L: 0xFFEB, K.Key_Super_R: 0xFFEC,
    K.Key_Space: 0x0020, K.Key_SysReq: 0xFF15,
    K.Key_Dead_Grave: 0xFE50, K.Key_Dead_Acute: 0xFE51, K.Key_Dead_Circumflex: 0xFE52, K.Key_Dead_Tilde: 0xFE53,
    K.Key_Dead_Diaeresis: 0xFE57, K.Key_Dead_Cedilla: 0xFE5B,
}
for i in range(35):
    SPECIAL[getattr(K, f"Key_F{i + 1}")] = 0xFFBE + i

# teclas do teclado numérico (com o modificador KeypadModifier)
KEYPAD = {K.Key_0: 0xFFB0, K.Key_1: 0xFFB1, K.Key_2: 0xFFB2, K.Key_3: 0xFFB3, K.Key_4: 0xFFB4, K.Key_5: 0xFFB5,
          K.Key_6: 0xFFB6, K.Key_7: 0xFFB7, K.Key_8: 0xFFB8, K.Key_9: 0xFFB9, K.Key_Asterisk: 0xFFAA,
          K.Key_Plus: 0xFFAB, K.Key_Minus: 0xFFAD, K.Key_Period: 0xFFAE, K.Key_Comma: 0xFFAC,
          K.Key_Slash: 0xFFAF, K.Key_Enter: 0xFF8D}


def keysym(ev):
    """keysym para um QKeyEvent, ou None. Usa o keysym nativo do X11 quando o Qt informa
    (mais fiel ao layout ABNT2), senão traduz pela tecla/texto."""
    native = ev.nativeVirtualKey()
    if native and native > 0 and ev.nativeScanCode():  # xcb fornece o keysym X11 de verdade
        return native
    key = ev.key()
    if ev.modifiers() & Qt.KeypadModifier and key in KEYPAD:
        return KEYPAD[key]
    if key in SPECIAL:
        return SPECIAL[key]
    t = ev.text()
    if t and t.isprintable():
        cp = ord(t[0])
        return cp if cp < 0x100 else 0x01000000 + cp
    if 0x20 <= key <= 0x7E:  # Ctrl+letra chega sem texto
        return ord(chr(key).lower())
    return None


def mouse_mask(buttons):
    m = 0
    if buttons & Qt.LeftButton:
        m |= 1
    if buttons & Qt.MiddleButton:
        m |= 2
    if buttons & Qt.RightButton:
        m |= 4
    if buttons & Qt.BackButton:
        m |= 128
    if buttons & Qt.ForwardButton:
        m |= 64  # nem todo servidor entende os botões 7/8
    return m
