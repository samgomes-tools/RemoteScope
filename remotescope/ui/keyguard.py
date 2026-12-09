"""Vigia do teclado das sessões RDP: evita que sair do app (Alt+Tab, tecla Meta do KDE) mexa no Windows remoto.

O problema: o FreeRDP manda cada tecla ao Windows na hora em que ela é apertada. No Alt+Tab, o Alt chega ao
Windows; o Tab fica com o KDE, que troca de janela; ao perder o foco, o FreeRDP solta o Alt. O Windows recebe
um "Alt sozinho" e ativa o menu do programa que está na frente (Explorer, Office, Bloco de Notas…). Ao voltar,
as letras digitadas viram atalhos de menu e o teclado parece "bugado". Com a tecla Meta (abrir o menu do KDE),
o Windows recebe um toque da tecla Windows e abre o Menu Iniciar, que fica esperando texto.

A solução: escutar (sem roubar) as teclas e o foco da janela do FreeRDP. Se o foco sai logo depois de um Alt
ou Windows "sozinho" (apertado ou recém-solto sem outra tecla junto), aquele toque não era para o Windows:
manda o mesmo toque de novo direto para a janela do FreeRDP, o que desfaz o efeito (fecha o menu ou o Menu
Iniciar). Com o FreeRDP 3.33 ou mais novo, o Alt apertado na hora de sair nem chega ao Windows (+defer-alt);
o toque recém-solto (que acontece no Wayland) continua sendo desfeito aqui.

Também guarda se o teclado estava na sessão quando o app perdeu o foco, para devolvê-lo à sessão ao voltar."""
import time

from PySide6.QtCore import QObject, QSocketNotifier, QTimer

from ..core import x11

ALT_L, SUPER_L, SUPER_R = 0xFFE9, 0xFFEB, 0xFFEC
LONE = (ALT_L, SUPER_L, SUPER_R)  # Alt direito fica de fora: no ABNT2 ele é o AltGr
NAMES = {ALT_L: "Alt", SUPER_L: "Windows", SUPER_R: "Windows"}
RECENT = 0.45  # um toque solto há menos que isso, seguido da saída do foco, era atalho do Linux


class Track:
    def __init__(self, session, wins, defer_alt):
        self.session = session
        self.wins = set(wins)
        self.defer_alt = defer_alt
        self.held = {}          # keysym -> True enquanto está "sozinho" (nenhuma outra tecla junto)
        self.last_tap = None    # (keysym, quando) do último toque sozinho
        self.focused = False
        self.left_at = 0.0


class KeyGuard(QObject):
    _inst = None

    @classmethod
    def get(cls):
        if cls._inst is None:
            cls._inst = KeyGuard()
        return cls._inst

    def __init__(self):
        super().__init__()
        self.w = x11.KeyWatch()
        self.tracks = {}
        self.notifier = None
        if self.w.ok():
            self.notifier = QSocketNotifier(self.w.fileno(), QSocketNotifier.Read, self)
            self.notifier.activated.connect(self._read)

    def ok(self):
        return self.w.ok()

    def attach(self, session, wins, defer_alt=False):
        self.detach(session)
        t = Track(session, wins, defer_alt)
        for wid in t.wins:
            self.tracks[wid] = t
            self.w.watch(wid)
        t.focused = x11.input_focus() in t.wins
        return t

    def detach(self, session):
        for wid, t in list(self.tracks.items()):
            if t.session is session:
                self.w.watch(wid, False)
                del self.tracks[wid]

    def track_of(self, session):
        return next((t for t in self.tracks.values() if t.session is session), None)

    def _read(self, *_):
        for typ, wid, ks, mode, detail, synth in self.w.events():
            t = self.tracks.get(wid)
            if t is not None and not synth:
                self.feed(t, typ, ks, mode, detail, time.monotonic())

    def feed(self, t, typ, ks, mode=0, detail=0, now=None):
        """Uma tecla ou mudança de foco da janela do FreeRDP (separado de _read para dar para testar)."""
        now = time.monotonic() if now is None else now
        if typ == x11.KeyPress:
            if ks in LONE:
                t.held.setdefault(ks, True)
            else:
                for k in t.held:
                    t.held[k] = False  # virou combinação (Alt+F4, Win+E…): é para o Windows mesmo
                t.last_tap = None
        elif typ == x11.KeyRelease:
            lone = t.held.pop(ks, None)
            if ks in LONE and lone:
                t.last_tap = (ks, now)
        elif typ == x11.FocusIn:
            t.focused = True
        elif typ == x11.FocusOut:
            if mode == x11.NotifyUngrab or detail in (x11.NotifyInferior, x11.NotifyPointer):
                return []
            t.focused = False
            t.left_at = now
            leaked = [k for k, lone in t.held.items() if lone and not (k == ALT_L and t.defer_alt)]
            if t.last_tap and now - t.last_tap[1] < RECENT and t.last_tap[0] not in leaked:
                leaked.append(t.last_tap[0])
            t.held.clear()
            t.last_tap = None
            if leaked:
                # espera o FreeRDP terminar de soltar as teclas e manda o mesmo toque de novo
                QTimer.singleShot(150, lambda ks=tuple(leaked), s=t.session: self._undo(s, ks))
            return leaked
        return []

    @staticmethod
    def _undo(session, keysyms):
        wid = getattr(session, "child", None)
        if not wid:
            return
        for k in keysyms:
            x11.send_key(wid, k)
        names = " e ".join(sorted({NAMES[k] for k in keysyms}))
        session.log.emit("info", f"RDP: a tecla {names} foi usada para sair do app; desfeito o efeito dela no "
                                 "computador remoto (menu do programa / Menu Iniciar)")

    def kbd_was_in(self, session, window=0.6):
        """O teclado estava na sessão quando o app perdeu o foco (ou saiu dela agora há pouco)?"""
        t = self.track_of(session)
        return bool(t and (t.focused or time.monotonic() - t.left_at < window))
