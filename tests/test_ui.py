from PySide6.QtCore import Qt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication
    from remotescope.ui import theme
    app = QApplication.instance() or QApplication([])
    theme.apply_all(app, os.environ.get("RS_THEME", "system"))
    return app


def test_main_window_and_dialogs(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    app = _app()
    from remotescope.core.profiles import Connection
    from remotescope.ui import dialogs
    from remotescope.ui.window import MainWindow
    w = MainWindow(startup_checks=False)
    w.show()
    w.store.add(Connection(name="B", protocol="RDP", host="b"))
    w.store.add(Connection(name="A", protocol="VNC", host="a", favorite=True))
    w.store.add(Connection(name="C", protocol="SSH", host="c"))
    w.p_conn.reload()
    t = w.p_conn.home.tree
    assert t.topLevelItemCount() == 3
    assert t.topLevelItem(0).text(0) == "A" and t.topLevelItem(0).data(0, Qt.UserRole + 5)  # favoritas no topo
    assert not hasattr(w.p_conn.home, "search")  # sem o campo Filtrar: a lateral separa as conexões
    w.p_conn.home.select_place(("proto", "SSH"))
    assert t.topLevelItemCount() == 1
    w.p_conn.home.select_place(("all", None))
    for k in ("diag", "settings", "connections"):
        w.go(k)
        app.processEvents()
    d = dialogs.ConnectionDialog(w, w.store.items[0], w.store.groups())
    d.host.setText("rdp://adm@novo:3390")
    d._accept()
    c, pw, _ = d.result_values()
    assert (c.host, c.port, c.username, pw) == ("novo", 3390, "adm", None)
    d.close()
    assert t.headerItem().text(1) == "Status"
    w.p_conn.monitor.stop()
    w.p_conn.close_all()
    w.close()


def test_files_pane_and_ssh_open(tmp_path, monkeypatch):
    """Tela de arquivos (SFTP): lista local com ".." e pastas sempre em cima, ocultos escondidos,
    e conexões SSH que abrem direto nos arquivos."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    _app()
    from PySide6.QtCore import Qt
    from remotescope.core.profiles import Connection, parse_address
    from remotescope.ui import sftp
    (tmp_path / "b-pasta").mkdir()
    (tmp_path / "a.txt").write_text("x" * 10)
    (tmp_path / "z.pdf").write_text("y")
    (tmp_path / ".oculto").write_text("z")
    p = sftp.FilePane("local", "Este computador", "computer")
    p.fill(str(tmp_path), sftp.local_list(str(tmp_path)))
    names = lambda: [p.tree.topLevelItem(i).text(0) for i in range(p.tree.topLevelItemCount())]  # noqa: E731
    assert names() == ["..", "b-pasta", "a.txt", "z.pdf"]
    p.tree.sortByColumn(0, Qt.DescendingOrder)
    assert names() == ["..", "b-pasta", "z.pdf", "a.txt"]  # ".." e pastas continuam em cima
    p.set_hidden(True)
    assert ".oculto" in names()
    assert "pasta" in p.foot.text()
    # permissões
    d = sftp.PermDialog(None, ["a.txt"], 0o640)
    assert d.octal.text() == "640"
    d._from_octal("755")
    assert d.mode() == 0o755
    # SSH pode abrir direto no gerenciador de arquivos; sftp:// também
    assert Connection(protocol="SSH").ssh_open == "terminal"
    assert parse_address("sftp://root@srv:2222", "RDP") == ("SSH", "srv", 2222, "root")


def test_conn_indicator_colors():
    _app()
    from remotescope.ui import theme
    from remotescope.ui.connstatus import bars_for, color_for
    assert color_for(20) == theme.GREEN and color_for(100) == theme.GREEN
    assert color_for(150) == theme.WARN and color_for(30, unstable=True) == theme.WARN
    assert color_for(250) == theme.ERROR and color_for(None) == theme.ERROR
    assert [bars_for(x) for x in (10, 80, 150, 400)] == [4, 3, 2, 1]


def test_keyguard_lone_alt_and_win():
    _app()
    from remotescope.core import x11
    from remotescope.ui import keyguard as kg
    g = kg.KeyGuard.__new__(kg.KeyGuard)  # sem conexão X: só a lógica
    t = kg.Track(object(), [1], defer_alt=False)
    out = x11.FocusOut
    # Alt apertado sozinho e o foco sai (Alt+Tab): vazou
    g.feed(t, x11.KeyPress, kg.ALT_L, now=0)
    assert g.feed(t, out, 0, now=0.1) == [kg.ALT_L]
    # com +defer-alt o Alt apertado não chega ao Windows
    t = kg.Track(object(), [1], defer_alt=True)
    g.feed(t, x11.KeyPress, kg.ALT_L, now=0)
    assert g.feed(t, out, 0, now=0.1) == []
    # combinação (Alt+F4) não é desfeita
    t = kg.Track(object(), [1], defer_alt=False)
    g.feed(t, x11.KeyPress, kg.ALT_L, now=0)
    g.feed(t, x11.KeyPress, 0xFFC1, now=0.05)
    assert g.feed(t, out, 0, now=0.1) == []
    # toque de Windows recém-solto (Meta do KDE no Wayland) é desfeito; um antigo, não
    g.feed(t, x11.KeyPress, kg.SUPER_L, now=1)
    g.feed(t, x11.KeyRelease, kg.SUPER_L, now=1.1)
    assert g.feed(t, out, 0, now=1.2) == [kg.SUPER_L]
    g.feed(t, x11.KeyPress, kg.SUPER_L, now=2)
    g.feed(t, x11.KeyRelease, kg.SUPER_L, now=2.1)
    assert g.feed(t, out, 0, now=5) == []
    # foco que só "pisca" por causa de um grab não conta
    g.feed(t, x11.KeyPress, kg.ALT_L, now=6)
    assert g.feed(t, out, 0, mode=x11.NotifyUngrab, now=6.1) == []


def test_vnc_keys_deferred_and_released():
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent, QFocusEvent
    from remotescope.ui.sessions import VNCView
    _app()
    sent = []

    class C:
        def key(self, k, d):
            sent.append((k, d))

    class S:
        view_only = False
        client = C()

        def _local_clip(self):
            pass

    v = VNCView.__new__(VNCView)
    VNCView.__init__(v, S())
    ev = lambda typ, key: QKeyEvent(typ, key, Qt.NoModifier)
    P, R = QEvent.KeyPress, QEvent.KeyRelease
    # Alt sozinho e o foco sai: nada chega ao remoto além das solturas
    v.keyPressEvent(ev(P, Qt.Key_Alt))
    v.focusOutEvent(QFocusEvent(QEvent.FocusOut))
    assert (0xFFE9, True) not in sent
    sent.clear()
    # Alt+F4: o Alt vai antes do F4
    v.keyPressEvent(ev(P, Qt.Key_Alt))
    v.keyPressEvent(ev(P, Qt.Key_F4))
    assert sent[:2] == [(0xFFE9, True), (0xFFC1, True)]
    sent.clear()
    # tecla comum apertada ao sair é solta
    v.keyPressEvent(ev(P, Qt.Key_F5))
    v.focusOutEvent(QFocusEvent(QEvent.FocusOut))
    assert (0xFFC2, False) in sent and (0xFFE9, False) in sent


def test_engine_opts_changes_need_reconnect():
    from remotescope.core.profiles import Connection
    from remotescope.ui.page_connections import engine_opts
    a = Connection(name="x", protocol="RDP", host="h")
    b = Connection.from_dict(a.to_dict())
    b.name, b.notes, b.favorite = "y", "nota", True
    assert engine_opts(a) == engine_opts(b)
    b.rdp_clipboard = False
    assert engine_opts(a) != engine_opts(b)


def test_files_button_only_when_useful():
    from types import SimpleNamespace as NS
    from remotescope.core.profiles import Connection
    from remotescope.ui.page_connections import files_useful
    rdp = Connection(name="w", protocol="RDP", host="h")
    assert not files_useful(NS(proto="RDP", conn=rdp))  # pasta pessoal já está no Windows como "Home"
    rdp.rdp_share_folder = "~/Compartilhada"
    assert files_useful(NS(proto="RDP", conn=rdp))
    assert files_useful(NS(proto="SSH", conn=Connection(protocol="SSH", host="h")))
    assert not files_useful(NS(proto="VNC", conn=Connection(protocol="VNC", host="h")))
    assert not files_useful(None)


def test_forget_user_and_password(tmp_path, monkeypatch):
    """Configurações → Senhas e segurança lista usuários e senhas salvos e deixa apagar."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    app = _app()
    from remotescope.core import secrets
    from remotescope.core.profiles import Connection
    from remotescope.ui import kit, page_settings
    from remotescope.ui.window import MainWindow
    keyring = {"r1": "pw", "r1:tunnel": "t", "gone": "old"}
    monkeypatch.setattr(secrets, "available", lambda: True)
    monkeypatch.setattr(secrets, "saved_ids", lambda: secrets.parse_search(
        "\n".join(f"attribute.connection = {k}" for k in keyring)))
    monkeypatch.setattr(secrets, "clear", lambda k: keyring.pop(k, None) is not None)
    monkeypatch.setattr(secrets, "lookup", lambda k: keyring.get(k))
    monkeypatch.setattr(kit, "ask", lambda *a, **k: True)
    w = MainWindow(startup_checks=False)
    r1 = Connection(name="Win", protocol="RDP", host="w", username="ana")
    r1.id = "r1"
    v = Connection(name="Vnc", protocol="VNC", host="v")
    w.store.add(r1)
    w.store.add(v)
    w.p_conn.reload()
    ps = w.findChild(page_settings.SettingsPage)
    ps._fill_creds(w.p_conn, secrets.saved_ids())
    rows = {ps.creds.topLevelItem(i).text(0): ps.creds.topLevelItem(i) for i in range(ps.creds.topLevelItemCount())}
    assert set(rows) == {"Win", "(conexão excluída)"}  # a VNC sem usuário nem senha não aparece
    assert rows["Win"].text(1) == "ana" and rows["Win"].text(2) == "conexão, túnel SSH"
    monkeypatch.setattr(ps, "load_creds", lambda: ps._fill_creds(w.p_conn, secrets.saved_ids()))
    rows["Win"].setSelected(True)
    ps._forget_creds(user=False)
    assert "r1" not in keyring and "r1:tunnel" not in keyring and w.store.get("r1").username == "ana"
    ps.creds.topLevelItem(0).setSelected(True)
    ps._forget_creds(user=True)
    assert w.store.get("r1").username == ""
    assert "gone" in keyring
    ps._forget_every()
    assert keyring == {}
    app.processEvents()


def test_keyboard_returns_to_session_on_app_activation(monkeypatch):
    """Voltar ao app devolve o teclado à sessão quando ele estava nela, mesmo que o Qt não avise a sessão (no
    XWayland o aviso de janela ativada não chega ao widget); clicar num campo de texto do app não conta."""
    app = _app()
    from PySide6.QtWidgets import QComboBox, QLineEdit, QPushButton, QWidget
    from remotescope.ui import sessions
    S = sessions.ProcessSession
    assert S._typing_widget(QLineEdit()) and not S._typing_widget(QPushButton())
    assert not S._typing_widget(QComboBox()) and S._typing_widget(QLineEdit(QWidget()))

    class Fake:
        state, child, grab, kbd_home, _focused_child = "connected", 123, False, False, False
        host = QWidget()
        calls = []
        def isVisible(self): return True
        def focus_remote(self): self.calls.append("focus")
        _typing_widget = staticmethod(S._typing_widget)
    f = Fake()
    monkeypatch.setattr(sessions.QTimer, "singleShot", lambda ms, fn: fn())
    monkeypatch.setattr(sessions.QApplication, "widgetAt", lambda *a: None)
    from PySide6.QtCore import QPoint
    monkeypatch.setattr(sessions.QCursor, "pos", lambda: QPoint(-5000, -5000))  # mouse fora da sessão
    S._activation(f, False)
    f.kbd_home = True
    f._return_keyboard = lambda: S._return_keyboard(f)
    S._activation(f, True)
    assert f.calls == ["focus"]
    S._activation(f, True)  # aviso repetido (Qt + estado do app): não faz de novo
    assert f.calls == ["focus"]
    f.calls.clear(); S._activation(f, False); f.kbd_home = False
    S._activation(f, True)
    assert f.calls == []  # o teclado estava em outra parte do app e o mouse está fora da sessão
    app.processEvents()


def test_connection_list_columns(tmp_path, monkeypatch):
    """Colunas: sempre cabem na lista (sem rolagem lateral), a borda arrastada segue o mouse com as colunas
    da direita cedendo espaço, não trocam de lugar, e as larguras escolhidas ficam salvas (em proporção)."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    app = _app()
    from PySide6.QtWidgets import QHeaderView
    from remotescope.ui.window import MainWindow
    w = MainWindow(startup_checks=False)
    from remotescope.core.profiles import Connection
    w.store.add(Connection(name="A", protocol="RDP", host="a"))
    w.p_conn.reload()
    w.p_conn.home.set_view("details")
    w.resize(1400, 800)
    w.show()
    for _ in range(5):
        app.processEvents()
    home = w.p_conn.home
    t, h = home.tree, home.tree.header()
    assert not h.sectionsMovable() and h.stretchLastSection()
    assert all(h.sectionResizeMode(i) == QHeaderView.Interactive for i in range(h.count()))
    vis = [i for i in range(h.count()) if not t.isColumnHidden(i)]

    def total():
        return sum(h.sectionSize(i) for i in vis)
    vw = t.viewport().width()
    assert abs(total() - vw) <= 1 and h.sectionSize(0) >= 200
    name0 = h.sectionSize(0)
    # o que o arrasto faz: o Servidor cresce 200 px; o Nome fica igual e as colunas da direita cedem
    h.resizeSection(4, h.sectionSize(4) + 200)
    home._fitting = False
    import unittest.mock as um
    with um.patch.object(type(h), "underMouse", return_value=True):
        home._col_resized(4, 0, 0)
    assert h.sectionSize(0) == name0 and abs(total() - vw) <= 1
    home._save_cols()
    saved = w.settings["column_widths"]
    assert saved["4"] == h.sectionSize(4)
    # janela menor: tudo continua cabendo, sem rolagem lateral
    w.resize(1200, 800)
    for _ in range(5):
        app.processEvents()
    assert abs(total() - t.viewport().width()) <= 1 and not t.horizontalScrollBar().isVisible()
    home.reset_columns()
    assert w.settings["column_widths"] == {} and abs(total() - t.viewport().width()) <= 1
    w.close()


def test_ssh_without_user_asks_user(tmp_path, monkeypatch):
    """SSH sem usuário: pergunta antes de abrir (senão o ssh usa o nome deste computador e toda senha falha)
    e guarda o usuário na conexão; cancelar não abre nada."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path))
    _app()
    from remotescope.core.profiles import Connection
    from remotescope.ui import dialogs, sessions
    from remotescope.ui.window import MainWindow
    w = MainWindow(startup_checks=False)
    pc = w.p_conn
    pc.env.ssh = pc.env.ssh or {"path": "/usr/bin/ssh", "version": "9"}
    c = Connection(name="S", protocol="SSH", host="10.9.9.9")
    w.store.add(c)
    asked = []
    monkeypatch.setattr(dialogs, "ask_ssh_user", lambda p, conn: asked.append(conn.id) or None)
    assert pc.open(c) is None and asked == [c.id] and c.username == ""
    opened = []
    monkeypatch.setattr(dialogs, "ask_ssh_user", lambda p, conn: "pi")
    monkeypatch.setattr(sessions, "make_session", lambda *a, **k: opened.append(a[0]) or (_ for _ in ()).throw(
        RuntimeError("parou aqui")))
    import pytest
    from remotescope.ui import page_connections
    monkeypatch.setattr(page_connections, "make_session", sessions.make_session)
    with pytest.raises(RuntimeError):
        pc.open(c)
    assert opened and opened[0].username == "pi" and w.store.get(c.id).username == "pi"
    w.close()


def test_discovery_tab_and_setting(tmp_path, monkeypatch):
    """Aba "Na rede": separada das salvas (que são o padrão), sem os já salvos; a configuração liga/desliga;
    as Configurações abrem sem a lateral de conexões."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    app = _app()
    from remotescope.core import discovery
    from remotescope.core.profiles import Connection
    from remotescope.ui.window import MainWindow
    w = MainWindow(startup_checks=False)
    w.show()
    pc, home = w.p_conn, w.p_conn.home
    w.store.add(Connection(name="Já salvo", protocol="SSH", host="10.0.0.5"))
    found = [discovery.Found("10.0.0.5", 22, "SSH", 1.0), discovery.Found("10.0.0.7", 3389, "RDP", 2.0, "PC-7"),
             discovery.Found("10.0.0.8", 5901, "VNC", 3.0, "", "")]
    pc._on_discovered(found, [])
    assert home.mode == "saved" and home.mode_box.isVisibleTo(w)
    assert [c.title() for c in w.store.discovered] == ["PC-7", "10.0.0.8"]
    assert w.store.discovered[0].port == 0 and w.store.discovered[1].port == 5901
    pc.reload()
    assert home.tree.topLevelItemCount() == 1  # só a salva
    monkeypatch.setattr(pc, "discover", lambda stale_only=False: None)
    home.set_mode("net")
    assert home.tree.topLevelItemCount() == 2 and home.tree.isColumnHidden(5)
    assert home.tree.topLevelItem(0).text(1) == "Na rede"
    home.select_place(("fav", None))  # clicar na lateral volta para as salvas
    assert home.mode == "saved" and not home.tree.isColumnHidden(5)
    # salvas nunca levam as encontradas para o arquivo
    import json
    assert all(not c["id"].startswith("net-") for c in json.load(open(w.store.path))["connections"])
    # desligar nas Configurações
    w.settings["discovery"] = False
    pc.set_discovery(False)
    assert w.store.discovered == [] and not home.mode_box.isVisibleTo(w)
    # Configurações em tela cheia
    w.go("settings")
    app.processEvents()
    assert not home.left.isVisibleTo(w)
    w.go("connections")
    app.processEvents()
    assert home.left.isVisibleTo(w)
    assert discovery.Found("h", 22, "SSH", 1, banner="SSH-2.0-OpenSSH_9.6p1 Ubuntu-3").software() == \
        "OpenSSH 9.6p1 Ubuntu-3"
    w.close()


def test_close_without_asking_when_session_ends(tmp_path, monkeypatch):
    """Saindo da sessão do Linux/desligando: fecha sem a pergunta "Desconectar e sair?" (que segurava o
    desligamento) e encerra as sessões."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    _app()
    from PySide6.QtGui import QCloseEvent
    from remotescope.ui import window as win
    w = win.MainWindow(startup_checks=False)
    w.settings["confirm_disconnect"] = True

    class S:
        state = "connected"
        proc = None
        closed = False

        def hangup(self, silent=False):
            self.closed = True
    s = S()
    w.p_conn.sessions.append(s)
    asked = []
    monkeypatch.setattr(win, "ask", lambda *a, **k: asked.append(1) or False)
    monkeypatch.setattr(w.p_conn, "capture_thumbs", lambda: None)
    ev = QCloseEvent()
    w.closeEvent(ev)
    assert asked and not ev.isAccepted() and not s.closed  # fechando normal: pergunta
    asked.clear()
    w.ending_session = True
    ev = QCloseEvent()
    w.closeEvent(ev)
    assert not asked and ev.isAccepted() and s.closed
    w.p_conn.sessions.clear()


def test_files_filter(tmp_path, monkeypatch):
    """Arquivos: filtro por nome (Ctrl+F) esconde o que não combina, aceita curingas e some ao trocar de pasta."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    _app()
    from remotescope.ui import sftp
    for n in ("relatorio.pdf", "Relatorio-2025.xlsx", "foto.jpg"):
        (tmp_path / n).write_text("x")
    (tmp_path / "sub").mkdir()
    p = sftp.FilePane("local", "Este computador", "computer")
    p.fill(str(tmp_path), sftp.local_list(str(tmp_path)))
    shown = lambda: [p.tree.topLevelItem(i).text(0) for i in range(p.tree.topLevelItemCount())  # noqa: E731
                     if not p.tree.topLevelItem(i).isHidden()]
    p.tree.selectAll()
    p.show_filter(True)
    p.filter_edit.setText("relat")
    assert sorted(shown()) == ["..", "Relatorio-2025.xlsx", "relatorio.pdf"]  # sem diferenciar maiúsculas
    assert {i.entry.name for i in p.tree.selected()} <= {"relatorio.pdf", "Relatorio-2025.xlsx"}
    assert "Filtro: 2 de 4 itens" in p.foot.text()
    p.filter_edit.setText("*.jpg")
    assert shown() == ["..", "foto.jpg"]
    p.fill(str(tmp_path), sftp.local_list(str(tmp_path)))  # atualizar mantém o filtro
    assert shown() == ["..", "foto.jpg"]
    p.fill(str(tmp_path / "sub"), [])  # outra pasta: filtro limpo
    assert p.filter_edit.text() == ""
    p.show_filter(False)
    assert p.filter_edit.isHidden()


def test_rdp_password_asked_only_when_online(tmp_path, monkeypatch):
    """RDP sem senha: primeiro confere se o computador responde; desligado, nem pede a senha."""
    import socket
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    app = _app()
    from PySide6.QtCore import QEventLoop, QTimer
    from remotescope.core.profiles import Connection
    from remotescope.ui import page_connections as pcm
    from remotescope.ui.window import MainWindow
    asked = []
    monkeypatch.setattr(pcm, "ask_password", lambda *a, **k: asked.append(1) or None)
    w = MainWindow(startup_checks=False)
    w.env.freerdp = w.env.freerdp or {"path": "/bin/false"}
    pc = w.p_conn

    def wait(cond, ms=8000):
        t = QTimer()
        t.setSingleShot(True)
        t.start(ms)
        while not cond() and t.isActive():
            app.processEvents(QEventLoop.AllEvents, 50)

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    free = srv.getsockname()[1]  # porta sem ninguém escutando
    off = Connection(name="Off", protocol="RDP", host="127.0.0.1", port=free, username="u")
    s = pc.open(off)
    wait(lambda: s.state == "error")
    assert s.state == "error" and "não respondeu" in s.message and not asked
    srv.listen(1)
    on = Connection(name="On", protocol="RDP", host="127.0.0.1", port=free, username="u")
    s2 = pc.open(on)
    wait(lambda: asked)
    app.processEvents()
    assert asked == [1]
    wait(lambda: s2 not in pc.sessions, 2000)
    assert s2 not in pc.sessions  # cancelou a senha: a aba fecha, como antes
    srv.close()
    pc.monitor.stop()
    pc.close_all()
    w.close()


def test_sigterm_quits_without_asking_with_connected_session(tmp_path, monkeypatch):
    """SIGTERM (desligar o Linux) com sessão conectada: sai sem a pergunta "Desconectar e sair?"."""
    import os
    import signal
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    app = _app()
    from PySide6.QtCore import QTimer
    from remotescope import main as rs_main
    from remotescope.ui import window as wmod
    from remotescope.ui.window import MainWindow
    asked = []
    monkeypatch.setattr(wmod, "ask", lambda *a, **k: asked.append(1) or False)
    w = MainWindow(startup_checks=False)
    w._spawn_restart = lambda *a: None

    class S:
        state, proto, proc = "connected", "RDP", None
    w.p_conn.sessions.append(S())
    w.show()
    old = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)}
    try:
        app._exit_watchdog = True  # sem a saída forçada em 6 s (encerraria o pytest)
        rs_main._quit_on_signals(app, w)
        QTimer.singleShot(200, lambda: os.kill(os.getpid(), signal.SIGTERM))
        guard = QTimer()
        guard.setSingleShot(True)
        guard.timeout.connect(lambda: app.exit(7))
        guard.start(5000)
        ret = app.exec()
        guard.stop()
    finally:
        for s, h in old.items():
            signal.signal(s, h)
        signal.set_wakeup_fd(-1)
        app._exit_watchdog = None
    assert ret == 0 and not asked and w.ending_session
    w.p_conn.sessions.clear()
    w.p_conn.monitor.stop()
    w.close()
