import os
import sys


def _choose_platform(argv):
    """No Wayland (KDE/GNOME), roda a janela via XWayland para poder embutir o FreeRDP e o xterm nas abas,
    como o Remmina faz. Dá para desligar nas Configurações ou com --wayland."""
    if os.environ.get("QT_QPA_PLATFORM") or "--wayland" in argv:
        return
    if not os.environ.get("DISPLAY"):
        return
    try:
        from .core.settings import Settings
        force = Settings()["force_xwayland"]
    except Exception:  # noqa: BLE001
        force = True
    if force:
        os.environ["QT_QPA_PLATFORM"] = "xcb"


def _selftest(argv):
    """Diagnóstico pelo terminal: remotescope --selftest [usuario@host:porta chave destino:porta]"""
    import paramiko
    from PySide6 import __version__ as pv
    from .core import deps, monitor, sshlib, vnc
    from .core.profiles import parse_address
    print("RemoteScope", __import__("remotescope.app", fromlist=["VERSION"]).VERSION, "| PySide", pv,
          "| paramiko", paramiko.__version__)
    e = deps.Env()
    print("FreeRDP:", e.freerdp and e.freerdp["version"], "| ssh:", e.ssh and e.ssh["version"], "| sessão:",
          e.session["kind"])
    if len(argv) >= 3:
        _, h, p, u = parse_address(argv[0], "SSH")
        c, j = sshlib.connect(h, p or 22, u, argv[1], "", "accept-new")
        sf = c.open_sftp()
        print("SSH ok; SFTP lista", len(sshlib.listdir(sf, sf.normalize("."))), "itens")
        dh, dp = argv[2].rsplit(":", 1)
        t = sshlib.Tunnel(c, dh, int(dp), sshlib.stable_port("selftest"))
        print("túnel 127.0.0.1:%d -> %s; resposta: %s; servidor: %s" % (
            t.port, argv[2], monitor.fmt_ms(monitor.probe("127.0.0.1", t.port) or 0),
            vnc.probe("127.0.0.1", t.port)))
        t.close()
    return 0


def _quit_on_signals(app, window=None):
    """Desligar/sair da sessão do Linux manda SIGTERM (ou SIGHUP): fecha o app direito, encerrando as sessões.
    Sem isso o processo morria na hora e o FreeRDP ficava rodando sozinho, segurando o desligamento.
    Sai com exit() e marca o fim da sessão: o quit() do Qt 6 passa pelo fechamento da janela, que com sessões
    conectadas perguntava "Desconectar e sair?" e segurava o desligamento esperando a resposta."""
    import signal
    import socket
    from PySide6.QtCore import QSocketNotifier
    r, w = socket.socketpair()
    r.setblocking(False)
    w.setblocking(False)
    try:
        signal.set_wakeup_fd(w.fileno())  # acorda o laço do Qt quando chega um sinal
    except (ValueError, OSError):
        return
    def on_signal(*_):
        if window is not None:
            window.ending_session = True
        app.exit(0)
        if not getattr(app, "_exit_watchdog", None):
            # rede de segurança: se algo travar o encerramento, sai assim mesmo em 6 s (as sessões fecham junto,
            # pelo pdeathsig) para nunca segurar o desligamento do Linux
            import threading
            import time

            def watchdog():
                time.sleep(6)
                os._exit(0)
            app._exit_watchdog = threading.Thread(target=watchdog, name="saida", daemon=True)
            app._exit_watchdog.start()
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, on_signal)

    def drain(*_):
        try:
            r.recv(64)
        except OSError:
            pass
    n = QSocketNotifier(r.fileno(), QSocketNotifier.Read, app)
    n.activated.connect(drain)
    app._signal_pipe = (r, w, n)


def main(argv=None):
    argv = sys.argv if argv is None else argv
    if "--selftest" in argv:
        return _selftest(argv[argv.index("--selftest") + 1:])
    _choose_platform(argv)
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QApplication

    QCoreApplication.setApplicationName("RemoteScope")
    QCoreApplication.setOrganizationName("RemoteScope")
    app = QApplication([a for a in argv if a != "--wayland"])
    app.setDesktopFileName("remotescope")
    # um RemoteScope só: se já está aberto, entrega o arquivo/endereço (duplo clique num .rdp) a ele e sai
    try:
        from .ui import opener
    except ImportError:  # sem o QtNetwork: abre normalmente, só sem o "uma janela só"
        opener = None
    if opener and opener.forward(opener.wanted(argv[1:])):
        return 0
    # textos padrão do Qt (diálogos de arquivo, OK/Cancelar) em português
    from PySide6.QtCore import QLibraryInfo, QTranslator
    tr = QTranslator(app)
    if tr.load("qtbase_pt_BR", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(tr)
    # tema do sistema (KDE: esquema de cores, cor de destaque, fonte e ícones do Plasma)
    from .ui.theme import apply_all
    apply_all(app)  # claro ou escuro conforme o sistema

    from .ui.widgets import app_icon
    from .ui.window import MainWindow
    app.setWindowIcon(app_icon())
    w = MainWindow()
    w.show()
    _quit_on_signals(app, w)
    # saindo da sessão do Linux (ou desligando): fecha sem perguntar "Desconectar e sair?", que segurava o
    # encerramento enquanto esperava uma resposta
    app.commitDataRequest.connect(lambda *_: setattr(w, "ending_session", True))
    if opener:
        opener.Listener(w)
    # remotescope rdp://servidor  |  remotescope arquivo.rdp / .remmina
    args = opener.wanted(argv[1:]) if opener else []
    if args:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(300, lambda: opener.open_args(w, args))
    ret = app.exec()
    w.p_conn.close_all()
    w.p_conn.monitor.stop()
    # tudo já foi salvo em disco; sair direto evita a destruição fora de ordem dos objetos Qt
    # pelo coletor do Python (falha conhecida do PySide ao encerrar)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(ret)


if __name__ == "__main__":
    sys.exit(main())
