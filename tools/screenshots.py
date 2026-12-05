"""Abre o RemoteScope num X de teste e salva capturas das telas e diálogos.
Uso: DISPLAY=:6 HOME=/tmp/rshome python3 tools/screenshots.py /tmp/shots"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["QT_QPA_PLATFORM"] = "xcb"
OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/shots"
os.makedirs(OUT, exist_ok=True)

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from remotescope.ui import theme  # noqa: E402

app = QApplication(["remotescope"])
theme.apply_all(app, os.environ.get("RS_THEME", "system"))
from remotescope.ui import dialogs  # noqa: E402
from remotescope.ui.window import MainWindow  # noqa: E402

w = MainWindow(startup_checks=False)
w.setGeometry(0, 0, 1360, 840)
w.show()
pc = w.p_conn
byname = {c.name: c for c in w.store.items}
pc._pw_cache[byname["Teste local (shadow)"].id] = "Senha123"
pc._pw_cache[byname["Teste local (x11vnc)"].id] = "segredo"
steps = []


def root(name):
    app.processEvents()
    g = w.frameGeometry()
    subprocess.run(f"xwd -root -silent | convert xwd:- -crop {g.width()}x{g.height()}+{g.x()}+{g.y()} "
                   f"+repage {OUT}/{name}.png", shell=True)
    print("shot", name)


def grab(widget, name):
    app.processEvents()
    widget.grab().save(f"{OUT}/{name}.png")
    print("shot", name)


def dialog(make, name, prep=None):
    def run():
        d = make()
        d.show()
        if prep:
            prep(d)
        QTimer.singleShot(400, lambda: (grab(d, name), d.reject()))
        d.exec()
    return run


def step(ms, fn):
    steps.append((ms, fn))


def select(name):
    t = pc.home.tree
    for i in range(t.topLevelItemCount()):
        if t.topLevelItem(i).text(0).lstrip("★ ") == name:
            t.setCurrentItem(t.topLevelItem(i))


step(600, lambda: select("Servidor da Loja 1"))
step(500, lambda: root("01-conexoes"))
step(200, lambda: (pc.home.select_place(("recent", None)), None))
step(400, lambda: root("02-recentes"))
step(200, lambda: (pc.home.select_place(("all", None)), pc.home.set_view("icons")))
step(500, lambda: root("02b-cartoes"))
step(200, lambda: pc.home.set_view("details"))

step(200, lambda: (pc.home.select_place(("all", None)), select("Escritório — Windows")))
step(700, dialog(lambda: dialogs.ConnectionDialog(w, pc.selected(), w.store.groups(), has_password=True),
                 "10-editar-basico"))
step(700, dialog(lambda: dialogs.ConnectionDialog(w, pc.selected(), w.store.groups()), "11-editar-tela",
                 lambda d: d.tabs.setCurrentIndex(1)))
step(700, dialog(lambda: dialogs.ConnectionDialog(w, pc.selected(), w.store.groups()), "12-editar-rdp",
                 lambda d: d.tabs.setCurrentIndex(2)))
step(700, dialog(lambda: dialogs.ConnectionDialog(w, byname["PDV Açougue"], w.store.groups()), "13-editar-vnc",
                 lambda d: d.tabs.setCurrentIndex(3)))
step(700, dialog(lambda: dialogs.ConnectionDialog(w, byname["VPS do e-commerce"], w.store.groups()),
                 "14-editar-ssh", lambda d: d.tabs.setCurrentIndex(4)))
step(700, dialog(lambda: dialogs.ConnectionDialog(w, byname["Escritório — Windows"], w.store.groups()),
                 "14a-seguranca-rdp", lambda d: d.tabs.setCurrentIndex(5)))
step(700, dialog(lambda: dialogs.ConnectionDialog(w, byname["PDV Açougue"], w.store.groups()),
                 "14b-seguranca-vnc", lambda d: d.tabs.setCurrentIndex(5)))
step(700, dialog(lambda: dialogs.ConnectionDialog(w, byname["VPS do e-commerce"], w.store.groups()),
                 "14c-seguranca-ssh", lambda d: d.tabs.setCurrentIndex(5)))
step(700, dialog(lambda: dialogs.CertDialog(w, byname["Escritório — Windows"],
                 "08:12:9e:bb:b3:f8:cf:18:13:03:47:b7:a1:5e:e8:7e:95:07:00:d3:b8:59:51:03:0d:8e:e6:6d:21:01:b7:7a",
                 "Common Name: ESCRITORIO\nIssuer: ESCRITORIO"), "19-certificado"))
step(700, dialog(lambda: dialogs.PasswordDialog(w, byname["Servidor da Loja 1"]), "15-senha"))
step(700, dialog(lambda: dialogs.AboutDialog(w, w.env), "16-sobre"))
step(700, dialog(lambda: dialogs.ImportDialog(w, [("/x/a.remmina", byname["Servidor da Loja 2"]),
                                                   ("/x/b.remmina", byname["PDV Açougue"]),
                                                   ("/x/c.remmina", byname["VPS do e-commerce"])]),
                 "17-importar"))


def confirm_delete():
    from remotescope.ui.kit import _msg_dialog
    d = _msg_dialog(w, "Excluir conexão", "Excluir \"Servidor da Loja 2\" (RDP 192.168.20.20)?", "error",
                    "A senha guardada no chaveiro também será apagada.")
    d.add_button("CANCELAR", "cancel", d.reject)
    d.add_button("EXCLUIR", "danger", d.accept)
    return d


step(700, dialog(confirm_delete, "18-excluir"))
# sessões reais
step(700, lambda: pc.open(byname["Teste local (shadow)"]))
step(9000, lambda: root("03-sessao-rdp"))
step(300, lambda: pc.open(byname["Teste local (x11vnc)"]))
step(4000, lambda: root("04-sessao-vnc"))
step(300, lambda: pc.open(byname["Teste local (ssh)"]))
step(2500, lambda: root("04b-sessao-ssh"))
step(300, lambda: pc.tabs.setCurrentIndex(2))
step(300, lambda: pc.toggle_fullscreen())
step(1200, lambda: root("05-tela-cheia"))
step(300, lambda: pc.toggle_fullscreen())
step(800, lambda: pc.tabs.setCurrentIndex(0))
step(500, lambda: root("06-conexoes-com-abas"))
step(200, lambda: w.go("diag"))
step(800, lambda: root("07-diagnostico"))
step(200, lambda: w.go("settings"))
step(500, lambda: root("08-configuracoes"))
step(200, lambda: (w.go("connections"), pc.tabs.setCurrentIndex(1), pc.current_session().hangup()))
step(1500, lambda: root("09-desconectado"))
step(300, lambda: (w.settings.__setitem__("confirm_disconnect", False), pc.close_all(), app.quit()))

def run_next(i=0):
    if i >= len(steps):
        return
    ms, fn = steps[i]

    def go():
        fn()
        run_next(i + 1)
    QTimer.singleShot(ms, go)


run_next()
app.exec()
w.p_conn.close_all()
sys.stdout.flush()
os._exit(0)
