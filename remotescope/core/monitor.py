"""Verificação contínua de status: Online, Instável ou Offline, com latência."""
import socket
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Signal

from .profiles import parse_address

ONLINE, UNSTABLE, OFFLINE, CHECKING = "online", "unstable", "offline", "checking"
LABEL = {ONLINE: "Online", UNSTABLE: "Instável", OFFLINE: "Offline", CHECKING: "Verificando…"}
# cores padrão do Breeze; a interface troca pelas do esquema de cores do sistema (theme.apply)
COLOR = {ONLINE: "#27ae60", UNSTABLE: "#f67400", OFFLINE: "#da4453", CHECKING: "#a1a9b1"}
SLOW_MS = 300     # acima disso a conexão é considerada instável
HISTORY = 6
FOCUS_EVERY = 2   # segundos entre testes da conexão da aba aberta (o ping da barra da sessão)


def target_of(conn):
    """(host, porta, via_tunel) que dá para testar daqui."""
    if conn.tunnel:
        _, h, p, _ = parse_address(conn.tunnel, "SSH")
        return h, p or 22, True
    return conn.host, conn.real_port(), False


def probe(host, port, timeout=2.5):
    """Latência em ms de uma conexão TCP, ou None se falhou."""
    t = time.monotonic()
    try:
        s = socket.create_connection((host, port), timeout=timeout)
    except OSError:
        return None
    ms = (time.monotonic() - t) * 1000
    try:
        s.close()
    except OSError:
        pass
    return ms


def fmt_ms(ms):
    return "<1 ms" if ms < 1 else f"{ms:.0f} ms"


def classify(hist):
    """hist: lista de latências (None = falha), mais recente por último.
    Uma resposta perdida de vez em quando (comum com o servidor ocupado durante a sessão) não deixa a conexão
    "instável": é preciso perder de novo, demorar muito ou oscilar várias vezes."""
    if not hist:
        return CHECKING
    if hist[-1] is None:
        # falha agora depois de sucessos é instabilidade; duas seguidas (ou nunca respondeu) é offline
        if len(hist) >= 2 and hist[-2] is not None:
            return UNSTABLE
        return OFFLINE
    if sum(1 for h in hist if h is None) >= 2:
        return UNSTABLE  # perdas repetidas
    oks = [h for h in hist if h is not None]
    if hist[-1] > SLOW_MS or (len(oks) >= 3 and sum(oks) / len(oks) > SLOW_MS):
        return UNSTABLE
    if len(oks) >= 3:
        base = sorted(oks)[len(oks) // 2]  # mediana
        if sum(1 for h in oks if h > max(150.0, 4 * max(20.0, base))) >= 2:
            return UNSTABLE  # variação muito grande (jitter), não um pico isolado
    return ONLINE


class Status:
    def __init__(self):
        self.hist = deque(maxlen=HISTORY)
        self.state = CHECKING
        self.last = None
        self.checked = 0.0
        self.via_tunnel = False

    def text(self):
        t = LABEL[self.state]
        if self.state in (ONLINE, UNSTABLE) and self.last is not None:
            t += " · " + fmt_ms(self.last)
        return t

    def loss(self):
        return sum(1 for h in self.hist if h is None)


class Monitor(QObject):
    """Testa as conexões em segundo plano e avisa a interface a cada resultado."""

    changed = Signal(str)  # id da conexão

    def __init__(self, interval=20, enabled=True):
        super().__init__()
        self.interval = interval
        self.enabled = enabled
        self.status = {}
        self.conns = {}
        self.focus_id = None       # conexão testada com mais frequência (tela cheia)
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="monitor")
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._busy = set()
        self._thread = threading.Thread(target=self._loop, name="monitor", daemon=True)
        self._thread.start()

    def set_connections(self, conns):
        with self._lock:
            self.conns = {c.id: c for c in conns if c.monitor and c.host}
            for cid in list(self.status):
                if cid not in self.conns:
                    del self.status[cid]
            new = [cid for cid in self.conns if cid not in self.status]
        if self.enabled:
            for cid in new:
                self._submit(cid)

    def get(self, cid):
        return self.status.get(cid)

    def refresh(self, cid=None):
        """Testa agora (todas ou uma conexão)."""
        with self._lock:
            ids = [cid] if cid else list(self.conns)
        for i in ids:
            self._submit(i)

    def stop(self):
        self._stop.set()
        self._wake.set()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _submit(self, cid):
        with self._lock:
            c = self.conns.get(cid)
            if c is None or cid in self._busy:
                return
            self._busy.add(cid)
        try:
            self._pool.submit(self._check, cid, c)
        except RuntimeError:
            pass

    def _check(self, cid, c):
        try:
            host, port, tun = target_of(c)
            ms = probe(host, port)
            with self._lock:
                if cid not in self.conns:  # a conexão foi excluída enquanto era testada
                    return
                st = self.status.setdefault(cid, Status())
            st.hist.append(ms)
            st.last = ms if ms is not None else st.last
            st.state = classify(list(st.hist))
            st.checked = time.time()
            st.via_tunnel = tun
            if not self._stop.is_set():
                self.changed.emit(cid)
        finally:
            with self._lock:
                self._busy.discard(cid)

    def _loop(self):
        next_full = 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            if self.enabled and now >= next_full:
                with self._lock:
                    ids = list(self.conns)
                for cid in ids:
                    self._submit(cid)
                next_full = now + max(5, int(self.interval))
            if self.enabled and self.focus_id:
                self._submit(self.focus_id)
            self._wake.wait(FOCUS_EVERY if self.focus_id else 1)
            self._wake.clear()
