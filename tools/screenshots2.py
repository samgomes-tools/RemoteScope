"""Teste de ponta a ponta da 2.1 com capturas: status, túnel, SFTP, mosaico, tela cheia, miniaturas.
Uso: DISPLAY=:6 HOME=/tmp/rshome2 python3 tools/screenshots2.py /tmp/shots2"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["QT_QPA_PLATFORM"] = "xcb"
OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/shots2"
os.makedirs(OUT, exist_ok=True)

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from remotescope.ui import theme  # noqa: E402

app = QApplication(["remotescope"])
theme.apply_all(app, os.environ.get("RS_THEME", "system"))
from remotescope.ui import dialogs  # noqa: E402
from remotescope.ui.window import MainWindow  # noqa: E402

# confirma a chave SSH nova automaticamente (e guarda a imagem do diálogo)
_orig = dialogs.HostKeyDialog.exec


def _hk_exec(self):
    self.show()
    app.processEvents()
    self.grab().save(f"{OUT}/20-chave-ssh.png")
    print("diálogo de chave SSH mostrado")
    self.hide()
    return 1


dialogs.HostKeyDialog.exec = _hk_exec

w = MainWindow(startup_checks=False)
w.setGeometry(0, 0, 1360, 840)
w.show()
pc = w.p_conn
by = {c.name: c for c in w.store.items}
pc._pw_cache[by["Servidor da Loja 1"].id] = "Senha123"
pc._pw_cache[by["Escritório — Windows"].id] = "Senha123"
pc._pw_cache[by["PDV Açougue (via VPS)"].id] = "segredo"
pc._pw_cache[by["Caixa 2 — Loja 1"].id] = "segredo"
pc.log.connect(lambda lv, t: print("LOG", lv, t.splitlines()[0][:150]))
steps = []


def root(name):
    app.processEvents()
    g = w.frameGeometry()
    subprocess.run(f"xwd -root -silent | convert xwd:- -crop {g.width()}x{g.height()}+{g.x()}+{g.y()} "
                   f"+repage {OUT}/{name}.png", shell=True)
    print("shot", name)


def _menu_shot(menu, name):
    # o Xvfb sem compositor às vezes captura o menu ainda preto; cola a imagem do próprio menu por cima
    root(name)
    pos = menu.pos()
    menu.grab().save(f"{OUT}/_menu.png")
    subprocess.run(f"convert {OUT}/{name}.png {OUT}/_menu.png -geometry +{pos.x()}+{pos.y()} -composite "
                   f"{OUT}/{name}.png && rm -f {OUT}/_menu.png", shell=True)


def step(ms, fn):
    steps.append((ms, fn))


def select(name):
    t = pc.home.tree
    for i in range(t.topLevelItemCount()):
        if t.topLevelItem(i).text(0).lstrip("★ ") == name:
            t.setCurrentItem(t.topLevelItem(i))


def dialog(make, name, prep=None):
    def run():
        d = make()
        d.show()
        if prep:
            prep(d)
        QTimer.singleShot(400, lambda: (d.grab().save(f"{OUT}/{name}.png"), print("shot", name), d.reject()))
        d.exec()
    return run


def statuses():
    t = pc.home.tree
    for i in range(t.topLevelItemCount()):
        it = t.topLevelItem(i)
        print("STATUS", it.text(0), "|", it.text(1))


step(500, lambda: select("Servidor da Loja 1"))
step(6000, statuses)                       # espera a 1ª rodada de testes (inclui um host que não responde)
step(300, lambda: root("01-lista-status"))
step(700, dialog(lambda: dialogs.ConnectionDialog(w, by["Servidor da Loja 2"], w.store.groups()), "10-aba-rede",
                 lambda d: d.tabs.setCurrentIndex(d.tabs.count() - 2)))
step(700, dialog(lambda: dialogs.ConnectionDialog(w, by["Servidor da Loja 1"], w.store.groups()), "12-aba-tela-resolucoes",
                 lambda d: (d.tabs.setCurrentIndex(1), d.res.showPopup())))
step(700, dialog(lambda: dialogs.ConnectionDialog(w, by["PDV Açougue (via VPS)"], w.store.groups()),
                 "11-aba-rede-tunel", lambda d: d.tabs.setCurrentIndex(d.tabs.count() - 2)))
# túnel SSH: VNC e RDP passando pela "VPS"
step(300, lambda: pc.open(by["PDV Açougue (via VPS)"]))
step(6000, lambda: root("02-vnc-pelo-tunel"))
step(300, lambda: pc.open(by["Escritório — Windows"]))
step(9000, lambda: root("03-rdp-pelo-tunel"))
step(300, lambda: pc.open(by["Servidor da Loja 1"]))
step(7000, lambda: None)
# SFTP
step(300, lambda: pc.open_files(by["VPS do e-commerce"]))
step(4000, lambda: None)


def sftp_upload():
    s = pc.current_session()
    open("/tmp/relatorio-vendas.csv", "w").write("loja;total\n" + "\n".join(f"{i};{i * 1234}" for i in range(20000)))
    s.upload(["/tmp/relatorio-vendas.csv"], s.remote_path)
    s.download([s.remote_path + "/.bashrc"], "/tmp")


step(300, sftp_upload)
step(3000, lambda: root("04-sftp"))
# mosaico
step(300, lambda: pc.enter_mosaic())
step(6000, lambda: root("05-mosaico"))
step(300, lambda: pc.toggle_fullscreen())
step(2500, lambda: root("06-tela-cheia-barra"))
step(300, lambda: (pc.floatbar.start(), pc.floatbar.b_mon.menu().popup(pc.floatbar.b_mon.mapToGlobal(pc.floatbar.b_mon.rect().bottomLeft()))))
step(700, lambda: _menu_shot(pc.floatbar.b_mon.menu(), "07-tela-cheia-monitor"))
step(300, lambda: (pc.floatbar.b_mon.menu().hide(), pc.toggle_fullscreen()))
step(800, lambda: pc.leave_mosaic())


def _sess(name):
    return next(x for x in pc.sessions if x.conn.name == name)


def _tip():
    from PySide6.QtWidgets import QToolTip
    b = pc.floatbar.b_scale
    QToolTip.showText(b.mapToGlobal(b.rect().bottomLeft()) + __import__("PySide6.QtCore", fromlist=["QPoint"]).QPoint(0, 8),
                      b.toolTip(), b)


step(600, lambda: pc.show_session(_sess("Escritório — Windows")))
step(800, lambda: pc.toggle_fullscreen())
step(1500, lambda: (pc.floatbar.start(), _tip()))
step(700, lambda: root("06b-tela-cheia-sessao"))
step(300, lambda: pc.floatbar.b_sess.showMenu() if False else pc.floatbar.b_sess.menu().popup(
    pc.floatbar.b_sess.mapToGlobal(pc.floatbar.b_sess.rect().bottomLeft())))
step(900, lambda: _menu_shot(pc.floatbar.b_sess.menu(), "06c-tela-cheia-trocar"))
step(300, lambda: (pc.floatbar.b_sess.menu().hide(), pc.toggle_fullscreen()))
step(800, lambda: (pc.capture_thumbs(), pc.tabs.setCurrentIndex(0)))
step(600, lambda: select("Escritório — Windows"))
step(800, lambda: root("08-miniatura-painel"))
step(300, lambda: (w.go("settings")))
step(500, lambda: root("09-configuracoes"))
step(300, lambda: w.go("connections"))
step(200, statuses)


def finish():
    w.settings["confirm_disconnect"] = False
    print("thumbs:", sorted(os.listdir(os.path.expanduser("~/.local/share/remotescope/thumbs"))))
    print("sftp remoto tem o csv:", os.path.exists("/root/relatorio-vendas.csv"), "| baixou .bashrc:",
          os.path.exists("/tmp/.bashrc"))
    pc.close_all()
    sys.stdout.flush()
    os._exit(0)


step(500, finish)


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
