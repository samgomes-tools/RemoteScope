"""Janela principal do RemoteScope."""
import html
import os
import threading
import time

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QLabel, QMainWindow, QStatusBar, QToolButton, QVBoxLayout, QWidget

from . import icons, theme
from .kit import ask, btn, message, set_prop

from ..app import APP_NAME, VERSION
from ..core import paths, profiles, update
from ..core.monitor import fmt_ms
from ..core.deps import Env
from ..core.profiles import Store
from ..core.settings import Settings
from .dialogs import BackupPasswordDialog, ImportDialog
from .page_connections import ConnectionsPage
from .page_diag import DiagPage
from .page_settings import SettingsPage
from .widgets import app_icon


class _UpdateSignal(QObject):
    """Leva o resultado da verificação de atualização (feita numa thread) para a interface."""
    done = Signal(object, bool, str, bool)  # info, há versão nova, erro, pedida pelo usuário


class MainWindow(QMainWindow):
    def __init__(self, settings=None, store=None, env=None, startup_checks=True):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(1360, 840)
        self.setMinimumSize(1040, 640)
        self.settings = settings or Settings()
        self.store = store or Store()
        self.env = env or Env()

        root = QWidget()
        root.setObjectName("Root")
        rl = QVBoxLayout(root)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        self.banner = self._banner()
        self.p_conn = ConnectionsPage(self.store, self.settings, self.env)
        # a barra de ferramentas fica acima do aviso, como no Dolphin
        rl.addWidget(self.p_conn.toolbar_w)
        rl.addWidget(self.banner)
        from .updater import UpdateBanner, UpdatePill
        self.upd_banner = UpdateBanner()
        self.upd_banner.details.connect(lambda: self.show_update())
        self.upd_banner.update_now.connect(lambda: self.show_update(start=True))
        rl.addWidget(self.upd_banner)
        self.p_diag = DiagPage(self.env, self.settings)
        self.p_set = SettingsPage(self.settings)
        self.p_conn.home.add_page("diag", self.p_diag)
        self.p_conn.home.add_page("settings", self.p_set)
        self.p_conn.home.page_shown.connect(self._page_shown)
        self.pages = {"connections": self.p_conn, "diag": self.p_diag, "settings": self.p_set}
        rl.addWidget(self.p_conn, 1)
        self.setCentralWidget(root)
        from . import motion
        motion.set_enabled(self.settings["animations"])
        self.toast = motion.Toast(root)
        sb = QStatusBar()
        sb.setSizeGripEnabled(True)
        self.status = QLabel()
        self.status.setTextFormat(Qt.RichText)
        sb.addWidget(self.status, 1)
        self.pill = QToolButton()
        self.pill.setObjectName("Pill")
        self.pill.setAutoRaise(True)
        self.pill.setCursor(Qt.PointingHandCursor)
        self.pill.clicked.connect(lambda: self.go("diag"))
        sb.addPermanentWidget(self.pill)
        self.engines = QLabel()
        self.engines.setObjectName("Muted")
        sb.addPermanentWidget(self.engines)
        self.upd_pill = UpdatePill()
        self.upd_pill.clicked.connect(lambda: self.show_update())
        sb.addPermanentWidget(self.upd_pill)
        self.setStatusBar(sb)
        self._flash = None
        self._update_info = None
        self._update_busy = False
        self._update_sig = _UpdateSignal(self)
        self._update_sig.done.connect(self._update_result)

        # várias mudanças de status seguidas (o monitor testando muitas conexões) viram uma atualização só
        self._status_soon = QTimer(self)
        self._status_soon.setSingleShot(True)
        self._status_soon.setInterval(120)
        self._status_soon.timeout.connect(self._update_status)
        self.p_conn.status_changed.connect(lambda: self._status_soon.isActive() or self._status_soon.start())
        self.p_conn.log.connect(self.p_diag.log)
        self.p_conn.session_failed.connect(self.p_diag.add_error)
        self.p_conn.fullscreen_changed.connect(self._fullscreen)
        self.p_diag.changed.connect(self._update_status)
        self.p_set.saved.connect(self._settings_saved)

        QShortcut(QKeySequence("Ctrl+Alt+Return"), self, self.p_conn.toggle_fullscreen)
        QShortcut(QKeySequence("F5"), self, self.refresh_all)
        # Esc/Alt+←/"voltar" só valem dentro de Configurações e Diagnóstico (Esc numa sessão VNC vai para o remoto)
        for page in (self.p_diag, self.p_set):
            for key in ("Esc", "Alt+Left", "Back"):
                QShortcut(QKeySequence(key), page, self._back, context=Qt.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence("Ctrl+Q"), self, self.close)
        QShortcut(QKeySequence("Ctrl+N"), self, lambda: (self.go("connections"), self.p_conn.new_connection()))
        QShortcut(QKeySequence("Ctrl+L"), self, lambda: (self.go("connections"), self.p_conn.q_addr.setFocus(),
                                                         self.p_conn.q_addr.selectAll()))
        self.tick = QTimer(self)
        self.tick.setInterval(1000)
        self.tick.timeout.connect(self._update_status)
        self.tick.start()

        if self.settings["start_tab"] in ("diag", "settings"):
            self.go(self.settings["start_tab"])
        self._update_status()
        if startup_checks:
            QTimer.singleShot(400, self._first_run_hint)
            QTimer.singleShot(700, self.p_conn.probe_saved_passwords)
            if self.settings["check_updates"] and \
                    time.time() - float(self.settings["update_last_check"] or 0) > update.CHECK_EVERY:
                QTimer.singleShot(3000, self.check_updates)

    # ------------------------------------------------------------ montagem
    def _banner(self):
        w = QWidget()
        w.setObjectName("Banner")
        w.setAttribute(Qt.WA_StyledBackground, True)
        l = QHBoxLayout(w)
        l.setContentsMargins(12, 6, 8, 6)
        self.banner_text = QLabel()
        self.banner_text.setObjectName("BannerText")
        self.banner_text.setWordWrap(True)
        l.addWidget(self.banner_text, 1)
        self.banner_btn = btn("", None)
        l.addWidget(self.banner_btn)
        x = QToolButton()
        x.setAutoRaise(True)
        x.setIcon(icons.icon("close"))
        x.setToolTip("Fechar aviso")
        x.clicked.connect(self.hide_banner)
        l.addWidget(x)
        w.hide()
        return w

    def show_banner(self, text, button=None, action=None):
        self.banner_text.setText(text)
        if self.banner_btn.receivers("2clicked()") > 0:  # evita aviso do PySide ao desconectar sem conexões
            self.banner_btn.clicked.disconnect()
        self.banner_btn.setVisible(bool(button))
        if button:
            self.banner_btn.setText(button)
            self.banner_btn.clicked.connect(action)
        self.banner.show()

    def hide_banner(self):
        self.banner.hide()

    def go(self, key):
        self.p_conn.tabs.setCurrentIndex(0)
        self.p_conn.home.show_page(key)

    def _back(self):
        """Sai de Configurações/Diagnóstico de volta para a lista (só quando uma dessas páginas está aberta)."""
        pc = self.p_conn
        if pc.current_session() is None and pc.home.current_page() != "connections":
            pc.home.show_page("connections")

    def mousePressEvent(self, ev):
        if ev.button() == Qt.BackButton:  # botão "voltar" do mouse
            self._back()
            return
        super().mousePressEvent(ev)

    def _page_shown(self, key):
        if key == "settings":
            self.p_set.load()
        self.p_conn._update_tools()
        self._update_status()

    # ------------------------------------------------------------ estado
    def _set_status_text(self, t):
        if self.status.text() != t:  # evita redesenhar a barra toda segundo à toa
            self.status.setText(t)

    def _update_status(self):
        pr = self.p_diag.problems()
        self.p_conn.home.set_problems(len(pr))
        if pr:
            pill = (f"⚠ Falta {pr[0]}" if len(pr) == 1 else f"⚠ Faltam {len(pr)} componentes", "warn",
                    "Falta: " + ", ".join(pr) + ". Clique para ver o Diagnóstico.")
        else:
            n = self.p_conn.active_count()
            pill = ((f"{n} sessão aberta" if n == 1 else f"{n} sessões abertas") if n else "", "ok",
                    "Motores RDP, VNC e SSH encontrados.")
        if pill != getattr(self, "_pill", None):  # repolir o estilo só quando muda
            self._pill = pill
            self.pill.setText(pill[0])
            self.pill.setVisible(bool(pill[0]))
            set_prop(self.pill, "state", pill[1])
            self.pill.setToolTip(pill[2])
        fr = self.env.freerdp
        ssh = self.env.ssh
        eng = (f"{('FreeRDP ' + str(fr.get('version') or '')).strip() if fr else 'sem FreeRDP'}  ·  "
               f"{('OpenSSH ' + str(ssh.get('version') or '')).strip() if ssh else 'sem OpenSSH'}  ·  RemoteScope {VERSION}")
        if self.engines.text() != eng:
            self.engines.setText(eng)
        if self._flash:
            return
        s = self.p_conn.current_session()
        if s:
            st = self.p_conn.monitor.get(s.conn.id)
            lat = "  ·  resposta " + fmt_ms(st.last) if st and st.last is not None and s.proto != "SFTP" \
                and st.state != "offline" else ""
            self._set_status_text(html.escape(s.info() + lat))
        else:
            n = self.p_conn.status_summary()
            dot = lambda c: f"<span style='color:{c}'>●</span>"
            if self.settings["monitor_enabled"] and sum(n.values()):
                t = (f"{dot(theme.GREEN)} {n['online']} online &nbsp;&nbsp; {dot(theme.WARN)} {n['unstable']} "
                     f"instáve{'is' if n['unstable'] != 1 else 'l'} &nbsp;&nbsp; {dot(theme.ERROR)} {n['offline']} offline")
            else:
                k = len(self.store.items)
                t = f"{k} {'conexão salva' if k == 1 else 'conexões salvas'}"
            self._set_status_text(t)
        n = self.p_conn.active_count()
        title = (f"{s.conn.title()} — {APP_NAME}" if s and s.state == "connected" else
                 (f"{n} sessões — {APP_NAME}" if n > 1 else APP_NAME))
        if self.windowTitle() != title:
            self.setWindowTitle(title)

    def flash(self, text, ms=5000):
        """Aviso rápido. Na lista: aviso flutuante no rodapé (como no Plasma). Numa sessão (as janelas embutidas
        do FreeRDP/xterm ficariam por cima dele): na barra de status."""
        if self.p_conn.current_session() is None:
            self.toast.show_text(text, ms)
            return
        self._flash = text
        self.status.setText(html.escape(text))
        QTimer.singleShot(ms, self._end_flash)

    def _end_flash(self):
        self._flash = None
        self._update_status()

    def _settings_saved(self):
        st = self.settings
        from . import motion
        motion.set_enabled(st["animations"])
        home = self.p_conn.home
        if home.view != st["view_mode"]:
            home.set_view(st["view_mode"])
        home.toggle_places(st["places_panel"])
        home.toggle_info(st["info_panel"])
        self.p_conn.set_discovery(st["discovery"])
        m = self.p_conn.monitor
        m.interval = self.settings["monitor_interval"]
        m.enabled = self.settings["monitor_enabled"]
        if m.enabled:
            m.refresh()
        self.p_conn.reload()
        self.p_diag.refresh(log=False)
        self.flash("Configurações aplicadas.")

    def refresh_all(self):
        self.p_diag.refresh(log=True)
        self.store.load()
        for s in self.p_conn.sessions:
            c = self.store.get(s.conn.id)
            if c:
                s.conn = c
        self.p_conn.reload()
        self.p_conn.probe_saved_passwords()
        self.p_conn.monitor.refresh()
        self.flash("Motores verificados, lista recarregada e status testado de novo.", 3000)

    def _first_run_hint(self):
        pr = self.p_diag.problems()
        if pr:
            what = " e ".join(", ".join(pr).rsplit(", ", 1))
            self.show_banner(f"Falta {what} para usar todos os protocolos. Dá para resolver em um clique.",
                             "Abrir o diagnóstico", lambda: (self.go("diag"), self.hide_banner()))
        elif not self.store.items and profiles.find_remmina_profiles():
            n = len(profiles.find_remmina_profiles())
            self.show_banner(f"Encontrei {n} conexão(ões) do Remmina neste computador.",
                             "Importar…", lambda: (self.hide_banner(), self.import_remmina()))

    def _fullscreen(self, on):
        self.p_conn.toolbar_w.setVisible(not on)
        self.statusBar().setVisible(not on)
        if on:
            self.banner.hide()
            self._was_max = self.isMaximized()
            self.showFullScreen()
        else:
            self.showMaximized() if getattr(self, "_was_max", False) else self.showNormal()

    def changeEvent(self, ev):
        super().changeEvent(ev)
        if ev.type() == QEvent.WindowStateChange:
            # o gerenciador de janelas pode tirar a janela da tela cheia sozinho (restaurar depois de minimizar,
            # atalhos ou menu da janela do KDE): confere logo depois, quando o estado já assentou
            QTimer.singleShot(400, self._check_fullscreen)

    def _check_fullscreen(self):
        pc = self.p_conn
        if self.isMinimized():
            return
        if self.isFullScreen():
            self._restore_full = False
            return
        if not pc.fullscreen:
            return
        if getattr(self, "_restore_full", False):
            # voltou de "Minimizar" na barra da tela cheia: retoma a tela cheia, como prometido
            self._restore_full = False
            self.showFullScreen()
            QTimer.singleShot(300, pc.reposition_floatbar)
            return
        # saiu da tela cheia por fora do app: mostra a barra de opções e as abas de novo
        pc.fullscreen_lost()
        self.statusBar().setVisible(True)

    def move_to_screen(self, sc):
        """Leva a janela (em tela cheia) para outro monitor."""
        full = self.isFullScreen()
        if full:
            self.showNormal()
        h = self.windowHandle()
        if h is not None:
            h.setScreen(sc)
        g = sc.availableGeometry()
        self.move(g.x() + 40, g.y() + 40)
        if full:
            QTimer.singleShot(120, self.showFullScreen)
            QTimer.singleShot(500, self.p_conn.reposition_floatbar)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.p_conn.reposition_floatbar()
        self.toast.reposition()

    # ------------------------------------------------------------ atualizações
    def open_url(self, url):
        """Abre um link no navegador do sistema (fora do ambiente do AppImage)."""
        import shutil
        import subprocess
        opener = shutil.which("xdg-open", path=paths.clean_env().get("PATH"))
        if opener:
            try:
                subprocess.Popen([opener, url], env=paths.clean_env(), stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                return
            except OSError:
                pass
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(url))

    def check_updates(self, manual=False):
        """Procura versão nova no GitHub numa thread; manual=True mostra o resultado mesmo sem novidade."""
        if self._update_busy:
            return
        self._update_busy = True
        if manual:
            self.flash("Procurando atualizações no GitHub…", 3000)

        def run():
            info, newer, err = None, False, ""
            try:
                info, newer = update.check(VERSION)
            except OSError as e:
                err = str(e) or "falha de rede"
            except Exception as e:  # noqa: BLE001 — a verificação nunca pode derrubar o app
                err = repr(e)
            self._update_sig.done.emit(info, newer, err, manual)

        threading.Thread(target=run, name="update-check", daemon=True).start()

    def _update_result(self, info, newer, err, manual):
        self._update_busy = False
        if not err:
            self.settings["update_last_check"] = time.time()
            try:
                self.settings.save()
            except OSError:
                pass
        if err:
            if manual:
                message(self, "Verificar atualizações", "Não foi possível verificar se há versão nova.", "warn",
                        err[0].upper() + err[1:] + ".")
            return
        if newer:
            self._update_info = info
            self.upd_pill.set_info(info)
            self.upd_banner.set_info(info, not update.self_update_problem(info, update.appimage_path()))
            if not manual:
                self.upd_banner.show()
            else:
                self.show_update(info)
        elif manual:
            if info is None:
                message(self, "Verificar atualizações", "Ainda não há versão publicada no GitHub.", "info")
            else:
                message(self, "Verificar atualizações",
                        f"Você já está usando a versão mais nova ({VERSION}).", "info")

    def show_update(self, info=None, start=False):
        from .updater import UpdateDialog
        info = info or getattr(self, "_update_info", None)
        if info:
            self.upd_banner.hide()
            UpdateDialog(self, info, start=start).exec()

    def restart_app(self, target):
        """Fecha (desconectando as sessões, com a confirmação de sempre) e abre o AppImage novo."""
        self._restart_target = target
        if not self.close():
            self._restart_target = None

    def _spawn_restart(self):
        import subprocess
        target = getattr(self, "_restart_target", None)
        if not target:
            return
        env = paths.clean_env()
        for k in ("APPIMAGE", "APPDIR", "ARGV0", "OWD"):
            env.pop(k, None)
        try:
            subprocess.Popen([target], env=env, cwd=os.path.expanduser("~"), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass

    # ------------------------------------------------------------ importar
    def import_remmina(self):
        files = profiles.find_remmina_profiles()
        if not files:
            message(self, "Importar do Remmina", "Não encontrei perfis do Remmina neste computador "
                    "(~/.local/share/remmina).", "info",
                    "Se eles estiverem em outra pasta, use Importar → Arquivos .remmina ou .rdp.")
            return
        parsed = []
        for f in files:
            try:
                c = profiles.parse_remmina(f)
            except Exception:  # noqa: BLE001 — perfil corrompido não impede os outros
                c = None
            if c:
                parsed.append((f, c))
        if not parsed:
            message(self, "Importar do Remmina", "Os perfis encontrados usam protocolos não suportados "
                    "(só RDP, VNC e SSH).", "warn")
            return
        d = ImportDialog(self, parsed)
        if d.exec():
            self._do_import(d.chosen())

    # ------------------------------------------------------------ backup
    def export_backup(self):
        from ..core import backup, secrets
        conns = list(self.store.items)
        if not conns:
            message(self, "Exportar conexões", "Ainda não há conexões salvas para exportar.", "info")
            return
        d = BackupPasswordDialog(self, True, len(conns))
        if not d.exec():
            return
        import time as _t
        default = os.path.join(os.path.expanduser("~"), f"RemoteScope-conexoes-{_t.strftime('%Y-%m-%d')}{backup.EXT}")
        path, _ = QFileDialog.getSaveFileName(self, "Salvar backup das conexões", default,
                                              f"Backup do RemoteScope (*{backup.EXT})")
        if not path:
            return
        if not path.endswith(backup.EXT):
            path += backup.EXT
        pw = {}
        if d.with_pw.isChecked():
            for c in conns:
                v = self.p_conn._pw_cache.get(c.id) or secrets.lookup(c.id)
                if v:
                    pw[c.id] = v
        try:
            n = backup.export(path, conns, d.pw.text(), pw)
        except (backup.BackupError, OSError) as e:
            message(self, "Exportar conexões", "Não foi possível salvar o backup.", "error", str(e))
            return
        message(self, "Exportar conexões", f"{n} conexão(ões) exportada(s)" +
                (f", com {len(pw)} senha(s)." if pw else ", sem senhas."), "ok", path)

    def import_backup(self):
        from ..core import backup, secrets
        path, _ = QFileDialog.getOpenFileName(self, "Importar backup do RemoteScope", os.path.expanduser("~"),
                                              f"Backup do RemoteScope (*{backup.EXT});;Todos os arquivos (*)")
        if not path:
            return
        while True:
            d = BackupPasswordDialog(self, False)
            if not d.exec():
                return
            try:
                conns, pw = backup.load(path, d.pw.text())
                break
            except backup.BackupError as e:
                if "Senha" not in str(e):
                    message(self, "Importar backup", str(e), "error")
                    return
                message(self, "Importar backup", str(e), "warn")
        new, upd = backup.merge(self.store, conns)
        saved = 0
        for c in conns:
            if c.id in pw:
                ok, _ = secrets.store(c.id, c.title(), pw[c.id])
                saved += bool(ok)
                self.p_conn._pw_cache[c.id] = pw[c.id]
        self.p_conn.reload()
        self.go("connections")
        det = (f"{saved} senha(s) guardada(s) no chaveiro." if saved else
               ("As senhas ficaram só nesta sessão (chaveiro indisponível)." if pw else "O backup não tinha senhas."))
        message(self, "Importar backup", f"{len(new)} conexão(ões) nova(s) e {len(upd)} atualizada(s).", "ok", det)

    def import_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Importar conexões", os.path.expanduser("~"),
                                                "Conexões (*.remmina *.rdp);;Todos os arquivos (*)")
        if files:
            self._do_import(files)

    def _do_import(self, files):
        added, skipped, errors = profiles.import_files(self.store, files)
        self.p_conn.reload()
        self.go("connections")
        txt = f"{len(added)} conexão(ões) importada(s)."
        det = []
        if skipped:
            det.append(f"{len(skipped)} já existiam e foram ignoradas.")
        if errors:
            det.append("Não importados:\n" + "\n".join(errors[:8]))
        self.p_diag.log("ok" if added else "warn", "Importação: " + txt + (" " + " ".join(det) if det else ""))
        message(self, "Importar", txt, "ok" if added else "warn", "\n".join(det) or None)

    # ------------------------------------------------------------ fechar
    def closeEvent(self, ev):
        n = sum(1 for s in self.p_conn.sessions if s.state == "connected")
        ending = getattr(self, "ending_session", False) or QApplication.instance().isSavingSession()
        if n and self.settings["confirm_disconnect"] and not ending:
            if not ask(self, "Sair", f"Há {n} sessão(ões) conectada(s). Desconectar e sair?",
                       yes="SAIR", yes_kind="danger", kind="warn"):
                ev.ignore()
                return
        self.p_conn.capture_thumbs()
        self.p_conn.close_all()
        self.p_conn.monitor.stop()
        ev.accept()
        self._spawn_restart()
