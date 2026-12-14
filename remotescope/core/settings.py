"""Configurações gerais (JSON em ~/.config/remotescope/settings.json)."""
import json
import os

from . import paths

DEFAULTS = {
    "view_mode": "details",        # details (lista) ou icons (cartões)
    "places_panel": True,          # painel de lugares à esquerda
    "info_panel": True,            # painel de informações à direita
    "custom_resolutions": [],      # resoluções personalizadas criadas pelo usuário (as mais recentes primeiro)
    "embed_sessions": True,        # abre RDP/SSH dentro das abas (X11/XWayland)
    "force_xwayland": True,        # no Wayland, roda a janela via XWayland para poder embutir
    "confirm_disconnect": True,
    "remember_passwords": False,   # guardar senhas no chaveiro do sistema (secret-tool); desligado por padrão
    "settings_rev": 2,             # versão do arquivo, para migrar padrões que mudaram
    "rdp_ignore_cert": False,
    "default_protocol": "RDP",
    "screenshot_dir": "",
    "terminal": "auto",            # auto, konsole, gnome-terminal, xterm...
    "scale_default": True,
    "keyboard_grab_default": True,
    "start_tab": "connections",
    "monitor_enabled": True,
    "monitor_interval": 20,        # segundos entre verificações de status
    "thumbnails": True,
    "animations": True,
    "auto_reconnect": True,
    "check_updates": True,         # procurar versão nova no GitHub ao abrir (no máximo uma vez por dia)
    "update_last_check": 0.0,      # quando foi a última verificação automática (epoch)
    "hidden_columns": [3],         # PROTOCOLO (o ícone do nome já mostra)
    "discovery": True,             # procurar computadores com SSH/RDP/VNC na rede local (aba "Na rede")
    "column_widths": {},           # larguras das colunas da lista ajustadas pelo usuário {"índice": px}
}


class Settings(dict):
    def __init__(self, path=None):
        super().__init__(DEFAULTS)
        self.path = path or os.path.join(paths.config_dir(), "settings.json")
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            for k, v in data.items():
                if k in DEFAULTS:
                    self[k] = v
            if data.get("settings_rev", 1) < 2:
                # até a 2.6.0 o padrão era guardar senhas; agora é não guardar (dá para ligar de novo)
                self["remember_passwords"] = False
                self["settings_rev"] = 2
        except (OSError, ValueError):
            pass

    def __getitem__(self, k):
        return self.get(k, DEFAULTS.get(k))

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict(self), f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)

    def screenshot_dir(self):
        return self["screenshot_dir"] or paths.screenshots_dir()
