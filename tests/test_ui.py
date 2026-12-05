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
    w.p_conn.home.search.setText("ssh")
    assert t.topLevelItemCount() == 1
    w.p_conn.home.search.setText("")
    for k in ("diag", "settings", "connections"):
        w.go(k)
        app.processEvents()
    d = dialogs.ConnectionDialog(w, w.store.items[0], w.store.groups())
    d.host.setText("rdp://adm@novo:3390")
    d._accept()
    c, pw, _ = d.result_values()
    assert (c.host, c.port, c.username, pw) == ("novo", 3390, "adm", None)
    d.close()
    dialogs.AboutDialog(w, w.env).close()
    assert t.headerItem().text(1) == "Status"
    w.p_conn.monitor.stop()
    w.p_conn.close_all()
    w.close()
