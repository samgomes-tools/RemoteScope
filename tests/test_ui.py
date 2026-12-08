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
