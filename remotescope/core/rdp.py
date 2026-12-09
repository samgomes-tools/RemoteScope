"""Monta a linha de comando do FreeRDP (o mesmo motor que o Remmina usa) e traduz os erros."""
import os
import re

QUALITY = {"auto": "auto", "lan": "lan", "broadband": "broadband", "modem": "modem"}

# layout de teclado anunciado ao Windows (KLID) e idioma
KEYBOARDS = {
    "abnt2": ("0x00010416", "0x0416", "Português (Brasil) ABNT2"),
    "abnt": ("0x00000416", "0x0416", "Português (Brasil) ABNT"),
    "us": ("0x00000409", "0x0409", "Inglês (EUA)"),
    "us-intl": ("0x00020409", "0x0409", "Inglês (EUA) Internacional"),
    "pt": ("0x00000816", "0x0816", "Português (Portugal)"),
}
FROM_SYSTEM = {"br": "abnt2", "us": "us", "us-intl": "us-intl", "pt": "pt"}


def share_path(folder):
    """Caminho da pasta compartilhada como o FreeRDP precisa: absoluto, com ~ expandido, sem links e existindo.
    O FreeRDP lê o espaço livre (statvfs) desse caminho sem conferir erro: com "~/...", caminho relativo ou pasta
    que não existe, o Windows recebe 0 bytes livres (e sem total). Por isso a pasta é criada se faltar."""
    import os
    folder = (folder or "").strip()
    if not folder:
        return ""
    path = os.path.realpath(os.path.expanduser(folder))
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass
    return path


def share_space(folder):
    """(livre, total) em bytes do disco onde está a pasta compartilhada, ou None. É o mesmo número que o
    FreeRDP informa ao Windows (f_bavail e f_blocks)."""
    import os
    path = share_path(folder)
    if not path:
        return None
    try:
        st = os.statvfs(path)
    except OSError:
        return None
    return st.f_bavail * st.f_frsize, st.f_blocks * st.f_frsize


def keyboard_for(conn, system_layout=""):
    kb = conn.rdp_keyboard
    if kb == "auto":
        kb = FROM_SYSTEM.get(system_layout, "")
    return kb if kb in KEYBOARDS else ""


def perf_args(conn, fr, has):
    """Modo da imagem. Fluido: pipeline gráfico do RDP 8 com H.264 (AVC444) se o FreeRDP tiver, senão RemoteFX;
    os quadros chegam inteiros, o que reduz o "tearing" (imagem rasgada ao rolar ou mover janelas).
    Leve: H.264 mais comprimido (AVC420) e sem papel de parede, temas e animações."""
    if conn.rdp_perf not in ("smooth", "light") or (conn.color_depth or 32) < 32 or not has("gfx"):
        return []  # o H.264 e o RemoteFX do pipeline gráfico exigem 32 bits
    h264 = bool(fr.get("h264"))
    if conn.rdp_perf == "smooth":
        out = ["/gfx:AVC444" if h264 else "/gfx:RFX"]
        if has("frame-ack"):
            out.append("/frame-ack:0")  # não espera a confirmação de cada quadro: menos atraso na rede local
        return out
    out = ["/gfx:AVC420" if h264 else "/gfx:progressive"]
    out += [x for x in ("-wallpaper", "-themes", "-menu-anims") if has(x[1:])]
    return out


def remoteapp(conn):
    """(programa, argumentos) do RemoteApp, ou None para a área de trabalho inteira.
    Vírgulas quebrariam a opção /app do FreeRDP 3; o caminho e os argumentos não podem tê-las."""
    prog = (getattr(conn, "rdp_remoteapp", "") or "").strip()
    if not prog:
        return None
    return prog.replace(",", " "), (getattr(conn, "rdp_remoteapp_args", "") or "").strip().replace(",", " ")


def separate_window(conn):
    """RemoteApp e vários monitores abrem na janela do próprio FreeRDP (não cabem numa aba)."""
    return bool(remoteapp(conn) or getattr(conn, "rdp_multimon", False))


def build(conn, fr, password="", size=None, parent=None, settings=None, scale=None, smart_fallback=False, no_audio=False, target=None,
          grab_keyboard=True, system_layout="", watch_display=False):
    """Retorna (argv, texto_para_stdin). A senha nunca vai na linha de comando (apareceria no ps):
    no FreeRDP 3 todos os argumentos vão por /args-from:stdin; no 2, a senha vai por /from-stdin."""
    opts = fr.get("opts") or set()
    v3 = fr["major"] >= 3

    def has(name):
        """O FreeRDP instalado aceita esta opção? (sem a lista de opções, confia na versão)"""
        return name in opts if opts else True

    host, port = target or (conn.host, conn.real_port())
    a = [f"/v:{host}"]
    if port != 3389:
        a.append(f"/port:{port}")
    if conn.username:
        a.append(f"/u:{conn.username}")
    if conn.domain:
        a.append(f"/d:{conn.domain}")
    a.append(f"/t:{conn.title()} — RemoteScope")
    w, h = size or (1280, 800)
    app = remoteapp(conn)
    fixed = conn.resolution if re.match(r"^\d+x\d+$", conn.resolution or "") else ""
    if fixed:
        # resolução fixa: o FreeRDP escala para o tamanho da janela (smart-sizing); a escala 1:1 é feita
        # pelo próprio app ajustando a janela, sem reconectar
        a.append(f"/size:{fixed}")
        a.append(f"/smart-sizing:{w}x{h}" if parent else "/smart-sizing")
    elif smart_fallback:
        # o servidor não aceita mudar a resolução: conecta no tamanho da aba e escala ao redimensionar
        a.append(f"/size:{w}x{h}")
        a.append(f"/smart-sizing:{w}x{h}" if parent else "/smart-sizing")
    else:
        a.append(f"/size:{w}x{h}")
        if has("dynamic-resolution") and not app:
            a.append("+dynamic-resolution")
    a.append(f"/bpp:{conn.color_depth or 32}")
    kb = keyboard_for(conn, system_layout)
    if kb:
        lay, lang, _ = KEYBOARDS[kb]
        if v3:
            a.append(f"/kbd:layout:{lay},lang:{lang}")  # acentos e Ç certos no Windows remoto
        else:
            a.append(f"/kbd:{lay}")  # sintaxe do FreeRDP 2 (Linux Mint, Ubuntu, Debian)
            if has("kbd-lang"):
                a.append(f"/kbd-lang:{lang}")
    if conn.rdp_security in ("nla", "ext", "tls", "rdp"):
        a.append(f"/sec:{conn.rdp_security}")
    cert = conn.rdp_cert if conn.rdp_cert in ("tofu", "deny", "ignore") else "tofu"
    if conn.rdp_ignore_cert:
        cert = "ignore"
    fp = conn.rdp_cert_fingerprint.strip().replace(" ", "")
    if fp and cert != "ignore":
        fp = fp.lower()
        if not re.match(r"^(md5|sha1|sha224|sha256|sha384|sha512):", fp):
            fp = "sha256:" + fp  # o FreeRDP mostra a impressão digital SHA-256 como 08:12:9e:…
        if has("cert"):
            a.append(f"/cert:fingerprint:{fp}")
        elif has("cert-tofu"):
            a.append("/cert-tofu")  # FreeRDP 2 antigo: sem impressão digital fixa, confia no 1º uso
    elif has("cert"):
        a.append(f"/cert:{cert}")
    elif has(f"cert-{cert}"):
        a.append(f"/cert-{cert}")  # FreeRDP 2 antigo (antes do /cert:)
    if v3 and has("tls"):
        if conn.rdp_tls_min in ("1.0", "1.1", "1.2", "1.3"):
            a.append(f"/tls:enforce:{conn.rdp_tls_min}")
        if 0 <= int(conn.rdp_tls_seclevel) <= 5:
            a.append(f"/tls:seclevel:{int(conn.rdp_tls_seclevel)}")
    else:
        # FreeRDP 2: só dá para exigir TLS 1.2 e escolher o nível de segurança
        if conn.rdp_tls_min in ("1.2", "1.3") and has("enforce-tlsv1_2"):
            a.append("+enforce-tlsv1_2")
        if 0 <= int(conn.rdp_tls_seclevel) <= 5 and has("tls-seclevel"):
            a.append(f"/tls-seclevel:{int(conn.rdp_tls_seclevel)}")
    if conn.rdp_restricted_admin and has("restricted-admin"):
        a.append("/restricted-admin")
    # sem ":sys:" o FreeRDP escolhe sozinho entre PipeWire/PulseAudio, ALSA e OSS
    if conn.rdp_sound == "local" and not no_audio:
        a.append("/sound")
    elif conn.rdp_sound == "remote" and has("audio-mode"):
        a.append("/audio-mode:1")
    elif has("audio-mode"):
        a.append("/audio-mode:2")
    if conn.rdp_microphone and not no_audio:
        a.append("/microphone")
    a.append("+clipboard" if conn.rdp_clipboard else "-clipboard")
    share = share_path(conn.rdp_share_folder)
    if share:
        a.append(f"/drive:Compartilhada,{share}")
    home = os.path.expanduser("~")
    if getattr(conn, "rdp_home", False) and os.path.isdir(home) and os.path.realpath(home) != share:
        a.append(f"/drive:Home,{home}")
    if conn.rdp_printers and has("printer"):
        # impressoras deste computador aparecem no Windows remoto (pelo CUPS)
        drv = conn.rdp_printer_driver.strip()
        name = conn.rdp_printer.strip()
        if name == "@default":
            from . import deps
            name = deps.local_printers()[1]
        if name:
            a.append(f"/printer:{name}" + (f",{drv}" if drv else ""))
        else:
            a.append("/printer")  # todas
    if conn.rdp_smartcard and has("smartcard"):
        a.append("/smartcard")  # todos os leitores (certificado digital A3, token)
    if conn.rdp_removable:
        a.append("/drive:hotplug,*")  # pendrives e HDs externos, inclusive os conectados depois
    if conn.rdp_usb and has("usb"):
        a.append("/usb:auto")  # aparelhos USB conectados com a sessão aberta (teclado e mouse ficam aqui)
    if app:
        prog, args = app
        if v3:
            a.append(f"/app:program:{prog},name:{conn.title()}" + (f",cmd:{args}" if args else ""))
        else:
            a += [f"/app:{prog}", f"/app-name:{conn.title()}"] + ([f"/app-cmd:{args}"] if args else [])
    elif conn.rdp_multimon and not parent:
        # janela própria do FreeRDP em tela cheia, ocupando todos os monitores
        a += ["/f"] + (["/multimon"] if has("multimon") else [])
    if conn.rdp_gateway:
        a.append(f"/g:{conn.rdp_gateway}")
    a += perf_args(conn, fr, has)
    if conn.rdp_quality in ("lan", "broadband", "modem") and has("network"):
        a.append(f"/network:{conn.rdp_quality}")  # "auto" mede a rede na conexão e atrasa a entrada
    elif conn.rdp_perf in ("smooth", "light") and has("network"):
        a.append("/network:lan" if conn.rdp_perf == "smooth" else "/network:broadband-low" if v3 else "/network:modem")
    if not conn.rdp_kerberos and v3 and has("auth-pkg-list"):  # o FreeRDP 2 recusa essa opção
        # sem domínio AD, tentar Kerberos antes faz consultas DNS que podem levar segundos
        a.append("/auth-pkg-list:!kerberos")
    # a reconexão é feita pelo app (com o tema e a contagem); a do FreeRDP abre uma janela própria em inglês
    if has("auto-reconnect"):
        a.append("-auto-reconnect")
    if parent:
        a.append(f"/parent-window:{int(parent)}")
        # dentro da aba, quem cuida do mouse é o app: se o FreeRDP prender o ponteiro, a barra da tela cheia,
        # as abas e os menus param de receber cliques. Ctrl+Alt+Enter também fica com o app.
        a += [x for x in ("-grab-mouse", "-toggle-fullscreen") if has(x[1:])]
        if not grab_keyboard and has("grab-keyboard"):
            a.append("-grab-keyboard")
    if "defer-alt" in opts:
        # FreeRDP 3.33+: o Alt só vai ao Windows quando outra tecla vem junto. Sair com Alt+Tab não ativa mais
        # o menu do programa remoto. (Só quando a ajuda lista a opção: versões antigas recusariam.)
        a.append("+defer-alt")
    if watch_display and has("log-filters"):
        # só para o app saber se o servidor aceita resolução dinâmica (o canal DisplayControl abriu)
        a.append("/log-filters:com.freerdp.channels.disp.client:DEBUG,com.freerdp.channels.drdynvc.client:DEBUG")
    if conn.rdp_extra.strip():
        import shlex
        try:
            a += shlex.split(conn.rdp_extra)
        except ValueError:
            pass

    if v3 and has("args-from"):
        lines = a + ([f"/p:{password}"] if password else [])
        if not password:
            lines.append("/from-stdin")  # sem senha: o FreeRDP não tenta ler uma do terminal
        return [fr["path"], "/args-from:stdin"], "\n".join(lines) + "\n"
    if password and has("from-stdin"):
        return [fr["path"], *a, "/from-stdin:force"], password + "\n"
    if password:
        return [fr["path"], *a, f"/p:{password}"], ""  # FreeRDP muito antigo, sem leitura pela entrada
    return [fr["path"], *a], ""


# Mensagens do FreeRDP -> explicação em português
ERRORS = [
    (r"Failed at index \d+ \[([^\]]+)\]", "other",
     "O FreeRDP instalado não aceitou uma opção da conexão. Se você digitou opções extras em Editar → RDP, "
     "confira; senão, atualize o FreeRDP ou mande o relatório do Diagnóstico."),
    (r"LOGON_FAILURE|STATUS_LOGON_FAILURE|0x0002000[cC]|ERRCONNECT_LOGON_FAILURE|Authentication failure",
     "auth", "Usuário ou senha incorretos."),
    (r"PASSWORD_EXPIRED|PASSWORD_MUST_CHANGE", "auth", "A senha expirou e precisa ser trocada no servidor."),
    (r"ACCOUNT_DISABLED|ACCOUNT_LOCKED|ACCOUNT_RESTRICTION", "auth", "A conta está desativada, bloqueada ou sem permissão."),
    (r"LOGON_TYPE_NOT_GRANTED|ACCESS_DENIED|INSUFFICIENT_PRIVILEGES",
     "auth", "Este usuário não tem permissão de acesso remoto nesse computador."),
    (r"IDENTIFICATION HAS CHANGED|host key.*changed|certificate.*has changed", "cert",
     "O certificado do servidor mudou desde a última conexão. Se a mudança for esperada, "
     "escolha \"Ignorar\" em Editar → Segurança → Certificado."),
    (r"ERRCONNECT_DNS_NAME_NOT_FOUND|getaddrinfo|Name or service not known|could not resolve",
     "net", "O endereço do servidor não foi encontrado (DNS)."),
    (r"ERRCONNECT_CONNECT_TRANSPORT_FAILED|Connection refused|ECONNREFUSED|failed to connect",
     "net", "O servidor recusou a conexão. Confira o endereço, a porta e se a Área de Trabalho Remota está ativada."),
    (r"ERRCONNECT_CONNECT_FAILED|timed out|ETIMEDOUT|No route to host", "net",
     "O servidor não respondeu. Confira a rede, o firewall e o endereço."),
    (r"certificate.*(rejected|not accepted|denied)|fingerprint.*(mismatch|does not match)|"
     r"ERRCONNECT_TLS_CONNECT_FAILED.*cert",
     "cert", "O certificado do servidor não é confiável ou não confere com a impressão digital configurada. "
     "Confira em Editar → Segurança."),
    (r"ERRCONNECT_TLS_CONNECT_FAILED|tls_connect.*failed|wrong version number|unsupported protocol|"
     r"no protocols available|handshake failure",
     "tls", "A negociação TLS falhou. O servidor pode exigir uma versão de TLS diferente: em Editar → Segurança, "
     "ajuste \"Versão do TLS\" (ex.: 1.0 para Windows 7) ou \"Compatibilidade com servidores antigos\"."),
    (r"SECURITY_NEGO_CONNECT_FAILED|HYBRID_REQUIRED|NLA|CredSSP", "sec",
     "O servidor exige outro tipo de segurança. Em Editar → Segurança, tente \"NLA\" ou \"TLS\"."),
    (r"ERRINFO_SERVER_INSUFFICIENT_PRIVILEGES", "auth", "Sem permissão para entrar nesse servidor."),
    (r"another user connected|ERRINFO_LOGOFF_BY_USER|DISCONNECT_BY_USER|ERRINFO_RPC_INITIATED_DISCONNECT_BY_USER",
     "logoff", "A sessão foi encerrada no computador remoto (outro usuário entrou ou houve logoff)."),
    (r"ERRINFO_IDLE_TIMEOUT", "logoff", "A sessão foi desconectada por inatividade."),
    (r"Can't open display|cannot open display|Failed to open display", "x11",
     "O FreeRDP não conseguiu abrir a tela X11. No Wayland, deixe ativado \"Usar XWayland\" nas Configurações."),
]


def explain(log, code=None, connected=False):
    """Retorna (categoria, mensagem) a partir da saída do FreeRDP, ou None se terminou normalmente.
    O FreeRDP escreve avisos de certificado/TLS mesmo quando conecta; depois de conectado eles são ignorados."""
    for pat, cat, msg in ERRORS:
        if connected and cat in ("cert", "tls", "sec", "net", "auth"):
            continue
        if re.search(pat, log, re.I):
            return cat, msg
    if code in (None, 0, 12, 1):  # 12 = desconectado pelo usuário; 1 = janela fechada
        return None
    last = [ln for ln in log.strip().splitlines() if "ERROR" in ln or "error" in ln.lower()]
    detail = re.sub(r"^\[[^\]]*\]\s*(\[[^\]]*\]\s*)*", "", last[-1]).strip() if last else f"código {code}"
    return "other", f"O FreeRDP encerrou com erro ({detail})."
