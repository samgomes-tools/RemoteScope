import os
import socket
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remotescope.core import deps, des, profiles, rdp, ssh, vnc  # noqa: E402
from remotescope.core.profiles import Connection, Store, parse_address  # noqa: E402


def test_parse_address():
    assert parse_address("rdp://admin@srv:3390", "VNC") == ("RDP", "srv", 3390, "admin")
    assert parse_address("192.168.0.9:1", "VNC") == ("VNC", "192.168.0.9", 5901, "")
    assert parse_address("[::1]:2222", "SSH") == ("SSH", "::1", 2222, "")
    assert parse_address("user@host", "SSH") == ("SSH", "host", 0, "user")


def test_des_vector():
    assert des.encrypt_block(bytes.fromhex("133457799BBCDFF1"), bytes.fromhex("0123456789ABCDEF")).hex() == \
        "85e813540f0ab405"


def test_store_roundtrip(tmp_path):
    st = Store(str(tmp_path / "c.json"))
    c = Connection(name="Loja", protocol="RDP", host="10.0.0.1", username="caixa", group="Lojas")
    st.add(c)
    d = st.duplicate(c)
    st2 = Store(str(tmp_path / "c.json"))
    assert [x.name for x in st2.items] == ["Loja", "Loja (cópia)"]
    assert st2.groups() == ["Lojas"]
    assert oct(os.stat(tmp_path / "c.json").st_mode)[-3:] == "600"
    quick = Connection(protocol="VNC", host="1.2.3.4")
    st2.touch(quick)
    st2.touch(Connection(protocol="VNC", host="1.2.3.4"))
    assert len(st2.recent) == 1
    st2.remove(d)
    assert len(st2.items) == 1


def test_remmina_import(tmp_path):
    f = tmp_path / "a.remmina"
    f.write_text("[remmina]\nname=Loja 3\nprotocol=RDP\nserver=10.1.1.3:3390\nusername=caixa\ndomain=LJ\n"
                 "group=Lojas\nsecurity=nla\ncert_ignore=1\nsound=local\nresolution_mode=3\n"
                 "resolution_width=1600\nresolution_height=900\n", encoding="utf-8")
    g = tmp_path / "b.remmina"
    g.write_text("[remmina]\nname=PDV\nprotocol=VNC\nserver=10.1.1.9:1\nviewonly=1\n", encoding="utf-8")
    h = tmp_path / "c.remmina"
    h.write_text("[remmina]\nname=X\nprotocol=SPICE\nserver=a\n", encoding="utf-8")
    rdpf = tmp_path / "Escritorio.rdp"
    rdpf.write_bytes("full address:s:escritorio:3389\r\nusername:s:EMP\\samuel\r\naudiomode:i:2\r\n".encode("utf-16"))
    st = Store(str(tmp_path / "c.json"))
    added, skipped, errors = profiles.import_files(st, [str(f), str(g), str(h), str(rdpf)])
    assert len(added) == 3 and len(errors) == 1
    a, b, r = added
    assert (a.host, a.port, a.domain, a.rdp_security, a.rdp_cert, a.resolution) == \
        ("10.1.1.3", 3390, "LJ", "nla", "ignore", "1600x900")
    assert (b.protocol, b.real_port(), b.vnc_view_only) == ("VNC", 5901, True)
    assert (r.host, r.username, r.domain, r.rdp_sound) == ("escritorio", "samuel", "EMP", "off")
    added2, skipped2, _ = profiles.import_files(st, [str(f)])
    assert not added2 and len(skipped2) == 1


def test_rdp_password_never_on_command_line(tmp_path):
    share = tmp_path / "compart"
    c = Connection(protocol="RDP", host="srv", username="u", domain="D", rdp_share_folder=str(share) + "/")
    fr3 = {"path": "/usr/bin/xfreerdp3", "major": 3}
    argv, stdin = rdp.build(c, fr3, "s3cr3t", size=(1000, 700), parent=123)
    assert argv == ["/usr/bin/xfreerdp3", "/args-from:stdin"]
    lines = stdin.splitlines()
    assert "/p:s3cr3t" in lines and "/parent-window:123" in lines and "+dynamic-resolution" in lines
    assert f"/drive:Compartilhada,{share}" in lines and share.is_dir()  # criada: o Windows precisa do espaço livre
    free, total = rdp.share_space(str(share))
    assert 0 < free <= total
    argv, stdin = rdp.build(c, {"path": "xfreerdp", "major": 2}, "s3cr3t")
    assert "s3cr3t" not in " ".join(argv) and stdin == "s3cr3t\n"
    c.resolution = "1920x1080"
    _, stdin = rdp.build(c, fr3, "", size=(800, 600), parent=5)
    assert "/size:1920x1080" in stdin and "/smart-sizing:800x600" in stdin and "/from-stdin" in stdin
    _, stdin = rdp.build(Connection(host="h"), fr3, "", size=(800, 600), parent=5, smart_fallback=True)
    assert "/smart-sizing:800x600" in stdin and "dynamic-resolution" not in stdin


def test_rdp_image_mode():
    fr = {"path": "x", "major": 3, "h264": True}
    lines = lambda c, f=fr: rdp.build(c, f, "")[1].splitlines()
    assert not any(x.startswith("/gfx") for x in lines(Connection(host="h")))
    smooth = lines(Connection(host="h", rdp_perf="smooth"))
    assert "/gfx:AVC444" in smooth and "/network:lan" in smooth
    assert "/gfx:RFX" in lines(Connection(host="h", rdp_perf="smooth"), {"path": "x", "major": 3})
    light = lines(Connection(host="h", rdp_perf="light"))
    assert "/gfx:AVC420" in light and "-wallpaper" in light and "/network:broadband-low" in light
    # qualidade de rede escolhida à mão vale mais; 16 bits não usa o pipeline gráfico
    assert "/network:modem" in lines(Connection(host="h", rdp_perf="smooth", rdp_quality="modem"))
    assert not any(x.startswith("/gfx") for x in lines(Connection(host="h", rdp_perf="smooth", color_depth=16)))


def test_rdp_errors():
    assert rdp.explain("[ERROR] ERRCONNECT_LOGON_FAILURE [0x00020014]", 131)[0] == "auth"
    assert rdp.explain("ERRCONNECT_CONNECT_TRANSPORT_FAILED", 1)[0] == "net"
    assert rdp.explain("tudo certo", 0) is None


def test_ssh_argv():
    c = Connection(protocol="SSH", host="h", port=2222, username="u", ssh_key="/k", ssh_command="htop")
    assert ssh.ssh_argv(c) == ["ssh", "-p", "2222", "-i", "/k", "-o", "ServerAliveInterval=30", "u@h", "-t", "htop"]
    a = ssh.xterm_argv("/usr/bin/xterm", c, "/usr/bin/ssh", parent=77)
    assert "-into" in a and a[a.index("-into") + 1] == "77"


def test_install_commands(tmp_path, monkeypatch):
    assert deps.install_command("arch", ["freerdp", "xterm"])[3] == "pacman -S --needed --noconfirm freerdp xterm"
    assert "freerdp2-x11" in deps.install_command("debian", ["freerdp3-x11"])[3]
    assert deps.install_command("fedora", ["freerdp"])[:3] == ["pkexec", "sh", "-c"]
    assert deps.install_command("outra", ["x"]) is None
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc/os-release").write_text('NAME="CachyOS"\nID=cachyos\nID_LIKE=arch\n')
    monkeypatch.setattr(deps, "ROOT", str(tmp_path))
    assert deps.distro()["pm"] == "pacman"


def _fake_vnc_server(port, password=None, width=64, height=32):
    """Servidor RFB mínimo: autenticação e um retângulo Raw vermelho."""
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(1)

    def run():
        c, _ = srv.accept()
        c.sendall(b"RFB 003.008\n")
        c.recv(12)
        if password is None:
            c.sendall(b"\x01\x01")
            c.recv(1)
            c.sendall(b"\0\0\0\0")
        else:
            c.sendall(b"\x01\x02")
            c.recv(1)
            ch = os.urandom(16)
            c.sendall(ch)
            resp = c.recv(16)
            if resp == des.vnc_response(password, ch):
                c.sendall(b"\0\0\0\0")
            else:
                c.sendall(b"\0\0\0\1\0\0\0\4nope")
                c.close()
                return
        c.recv(1)
        import struct
        c.sendall(struct.pack(">HH", width, height) + bytes(16) + struct.pack(">I", 4) + b"fake")
        buf = b""
        while len(buf) < 20 + 4:
            buf += c.recv(4096)
        c.sendall(struct.pack(">BxH", 0, 1) + struct.pack(">HHHHi", 0, 0, width, height, 0)
                  + bytes([0, 0, 255, 0]) * (width * height))
        import time
        time.sleep(0.5)
        c.close()
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return srv


@pytest.mark.parametrize("pw", [None, "segredo"])
def test_vnc_client_fake_server(pw):
    port = 15900 + (1 if pw else 0)
    srv = _fake_vnc_server(port, pw)
    c = vnc.Client("127.0.0.1", port, password=pw or "")
    got = threading.Event()
    c.on_update = lambda r: got.set()
    c.start()
    assert got.wait(5)
    assert (c.width, c.height, c.name) == (64, 32, "fake")
    assert bytes(c.fb[:4]) == bytes([0, 0, 255, 0])
    c.stop()
    srv.close()


def test_vnc_wrong_password():
    srv = _fake_vnc_server(15910, "certa")
    c = vnc.Client("127.0.0.1", 15910, password="errada")
    res = {}
    done = threading.Event()
    c.on_closed = lambda e: (res.setdefault("e", e), done.set())
    c.start()
    assert done.wait(5)
    assert res["e"].kind == "auth"
    srv.close()


def test_rdp_security_options():
    fr3 = {"path": "x", "major": 3}
    c = Connection(host="h", rdp_security="ext", rdp_tls_min="1.0", rdp_tls_seclevel=0, rdp_restricted_admin=True)
    lines = rdp.build(c, fr3, "")[1].splitlines()
    for want in ("/sec:ext", "/tls:enforce:1.0", "/tls:seclevel:0", "/restricted-admin", "/cert:tofu"):
        assert want in lines
    c = Connection(host="h", rdp_cert="deny", rdp_cert_fingerprint="AB:CD")
    assert "/cert:fingerprint:sha256:ab:cd" in rdp.build(c, fr3, "")[1]
    c = Connection(host="h", rdp_cert="ignore")
    assert "/cert:ignore" in rdp.build(c, fr3, "")[1]
    old = Connection.from_dict({"host": "h", "rdp_ignore_cert": True})
    assert old.rdp_cert == "ignore"
    assert rdp.explain("certificate has changed ... ERRCONNECT_LOGOFF", 0, connected=True) is None


def test_ssh_security_options():
    c = Connection(protocol="SSH", host="h", ssh_hostkey="accept-new", ssh_key_only=True, ssh_agent_forward=True,
                   ssh_jump="b@bastiao")
    a = ssh.ssh_argv(c)
    assert "StrictHostKeyChecking=accept-new" in a and "PasswordAuthentication=no" in a
    assert "-A" in a and a[a.index("-J") + 1] == "b@bastiao"
    a = ssh.ssh_argv(Connection(protocol="SSH", host="h", ssh_hostkey="no"))
    assert "UserKnownHostsFile=/dev/null" in a


def test_vnc_require_tls_refuses_plain_server():
    srv = _fake_vnc_server(15920, "x")
    c = vnc.Client("127.0.0.1", 15920, password="x", encryption="require")
    res = {}
    done = threading.Event()
    c.on_closed = lambda e: (res.setdefault("e", e), done.set())
    c.start()
    assert done.wait(5)
    assert res["e"].kind == "tls"
    srv.close()


def test_monitor_classify():
    from remotescope.core import monitor as m
    assert m.classify([]) == m.CHECKING
    assert m.classify([12, 10, 11]) == m.ONLINE
    assert m.classify([12, None]) == m.UNSTABLE          # falha isolada
    assert m.classify([None, None]) == m.OFFLINE
    assert m.classify([None]) == m.OFFLINE
    assert m.classify([400, 380, 420]) == m.UNSTABLE      # lenta
    assert m.classify([10, None, 12]) == m.ONLINE         # uma perda isolada não deixa "instável" (laranja)
    assert m.classify([3, 3, None, 3, 4, 3]) == m.ONLINE
    assert m.classify([10, None, 12, None, 11]) == m.UNSTABLE  # perdas repetidas
    assert m.classify([3, 3, 180, 3, 3]) == m.ONLINE      # um pico isolado
    assert m.classify([3, 200, 3, 190, 3]) == m.UNSTABLE  # oscilação repetida
    assert m.fmt_ms(0.3) == "<1 ms" and m.fmt_ms(42.4) == "42 ms"
    c = Connection(protocol="RDP", host="srv", tunnel="u@vps:2200")
    assert m.target_of(c) == ("vps", 2200, True)


def test_wol_packet():
    from remotescope.core import wol
    p = wol.magic_packet("aa-bb-cc-dd-ee-ff")
    assert len(p) == 102 and p[:6] == b"\xff" * 6 and p[6:12] == bytes.fromhex("aabbccddeeff")
    assert wol.normalize_mac("aabb.ccdd.eeff") == "AA:BB:CC:DD:EE:FF"
    with pytest.raises(ValueError):
        wol.magic_packet("xx")
    r = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    r.bind(("127.0.0.1", 0))
    r.settimeout(2)
    wol.send("AA:BB:CC:DD:EE:FF", "127.0.0.1", r.getsockname()[1])
    assert r.recvfrom(200)[0] == p
    r.close()


def test_rdp_through_tunnel_target():
    c = Connection(protocol="RDP", host="srv-interno", port=3389)
    stdin = rdp.build(c, {"path": "x", "major": 3}, "", target=("127.0.0.1", 41234))[1]
    assert "/v:127.0.0.1" in stdin and "/port:41234" in stdin
    from remotescope.core import sshlib
    assert 40000 <= sshlib.stable_port("abc") < 50000 and sshlib.stable_port("abc") == sshlib.stable_port("abc")


def test_rdp_keyboard_and_no_freerdp_reconnect_window():
    fr3 = {"path": "x", "major": 3}
    lines = rdp.build(Connection(host="h"), fr3, "", system_layout="br")[1].splitlines()
    assert "/kbd:layout:0x00010416,lang:0x0416" in lines      # ABNT2 igual ao PC
    assert "-auto-reconnect" in lines                          # a reconexão é do app
    lines = rdp.build(Connection(host="h", rdp_keyboard="us-intl"), fr3, "", system_layout="br")[1].splitlines()
    assert "/kbd:layout:0x00020409,lang:0x0409" in lines
    assert not [x for x in rdp.build(Connection(host="h"), fr3, "", system_layout="xx")[1].splitlines()
                if x.startswith("/kbd")]


def test_vnc_extended_clipboard_messages():
    import struct
    import zlib
    sent = []
    c = vnc.Client("h", 1)
    c._send = sent.append
    got = []
    c.on_clipboard = got.append
    c._ext_message(struct.pack(">I", vnc.CB_CAPS | vnc.CB_TEXT) + struct.pack(">I", 1 << 20))
    assert c.ext_clipboard and struct.unpack(">i", sent[-1][4:8])[0] < 0
    raw = "Pão de queijo — ç ✓\r\nfim".encode() + b"\0"
    c._ext_message(struct.pack(">I", vnc.CB_PROVIDE | vnc.CB_TEXT) + zlib.compress(struct.pack(">I", len(raw)) + raw))
    assert got == ["Pão de queijo — ç ✓\nfim"]
    c.clipboard("Açaí")
    c._ext_message(struct.pack(">I", vnc.CB_REQUEST | vnc.CB_TEXT))
    body = sent[-1][8:]
    flags = struct.unpack(">I", body[:4])[0]
    assert flags & vnc.CB_PROVIDE
    plain = zlib.decompress(body[4:])
    assert plain[4:].rstrip(b"\0").decode() == "Açaí"


def test_rdp_freerdp2_compat():
    """Linux Mint/Ubuntu/Debian usam FreeRDP 2: só opções que ele aceita."""
    from remotescope.core import rdp
    from remotescope.core.profiles import Connection
    c = Connection(name="t", protocol="RDP", host="h", username="u", rdp_tls_min="1.2", rdp_tls_seclevel=0)
    a2, _ = rdp.build(c, {"path": "xfreerdp", "major": 2, "x11": True}, "pw", size=(800, 600), system_layout="br")
    a3, _ = rdp.build(c, {"path": "xfreerdp3", "major": 3, "x11": True}, "pw", size=(800, 600), system_layout="br")
    s2, s3 = " ".join(a2), _
    assert "/auth-pkg-list" not in s2 and "/tls:" not in s2 and "/kbd:layout:" not in s2
    assert "/kbd-lang:0x0416" in s2 and "+enforce-tlsv1_2" in s2 and "/tls-seclevel:0" in s2
    assert "/auth-pkg-list:!kerberos" in s3 and "/kbd:layout:" in s3


def test_rdp_adapts_to_supported_options():
    """Com a lista de opções lida do /help, só usa o que o FreeRDP instalado aceita."""
    from remotescope.core import rdp
    from remotescope.core.profiles import Connection
    c = Connection(name="t", protocol="RDP", host="h", username="u")
    old = {"path": "xfreerdp", "major": 2, "x11": True,
           "opts": {"v", "u", "t", "size", "bpp", "kbd", "cert-tofu", "cert-ignore", "from-stdin", "clipboard"}}
    a, stdin = rdp.build(c, old, "pw", size=(800, 600), system_layout="br")
    s = " ".join(a)
    assert "/cert-tofu" in s and "/cert:" not in s and "auto-reconnect" not in s and "dynamic-resolution" not in s
    assert "/from-stdin:force" in s and stdin == "pw\n"


def test_backup_roundtrip(tmp_path):
    """Backup protegido por senha: abre com a senha certa, recusa a errada e junta sem duplicar."""
    import pytest
    from remotescope.core import backup
    from remotescope.core.profiles import Connection, Store
    a = Connection(name="Loja 1", protocol="RDP", host="10.0.0.1", username="u", rdp_printers=True,
                   rdp_printer="Termica", rdp_printer_driver="Generic / Text Only")
    b = Connection(name="VPS", protocol="SSH", host="vps.exemplo.com")
    f = str(tmp_path / "x.rsbackup")
    backup.export(f, [a, b], "segredo123", {a.id: "Senha!@#"})
    raw = open(f, "rb").read()
    assert raw.startswith(b"RSBK1") and b"Loja 1" not in raw and b"Senha" not in raw
    with pytest.raises(backup.BackupError):
        backup.load(f, "errada")
    conns, pw = backup.load(f, "segredo123")
    assert [c.name for c in conns] == ["Loja 1", "VPS"] and pw == {a.id: "Senha!@#"}
    assert conns[0].rdp_printer == "Termica"
    st = Store(str(tmp_path / "c.json"))
    st.add(a)
    new, upd = backup.merge(st, conns)
    assert len(new) == 1 and len(upd) == 1 and len(st.items) == 2


def test_monitor_ignora_conexao_excluida_durante_teste():
    from remotescope.core import monitor
    from remotescope.core.profiles import Connection
    m = monitor.Monitor(interval=999, enabled=False)
    try:
        c = Connection(name="x", host="127.0.0.1", protocol="SSH", port=1)
        m.set_connections([c])
        m.set_connections([])          # excluída antes de o teste terminar
        m._check(c.id, c)
        assert c.id not in m.status
    finally:
        m.stop()


def test_update_versions():
    from remotescope.core import update
    assert update.parse_version("v2.6.1") == (2, 6, 1)
    assert update.parse_version("RemoteScope-2.7") == (2, 7, 0)
    assert update.parse_version("sem versão") is None
    assert update.is_newer("2.6.2", "2.6.1")
    assert update.is_newer("v2.10.0", "2.9.9")
    assert not update.is_newer("2.6.1", "2.6.1")
    assert not update.is_newer("2.6", "2.6.1")


def test_update_latest_release(monkeypatch):
    import io
    import json
    import urllib.error
    from remotescope.core import update

    release = {"tag_name": "v2.7.0", "name": "RemoteScope 2.7.0", "body": "Novidades",
               "html_url": "https://github.com/samgomes-tools/RemoteScope/releases/tag/v2.7.0",
               "assets": [{"name": "RemoteScope-2.7.0-x86_64.appimage",
                           "browser_download_url": "https://example.invalid/RemoteScope.AppImage"}]}

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(update.urllib.request, "urlopen", lambda req, timeout: Resp(json.dumps(release).encode()))
    info, newer = update.check("2.6.1")
    assert newer and info["version"] == "2.7.0" and info["download"].endswith(".AppImage")
    assert update.check("2.7.0")[1] is False

    def not_found(req, timeout):
        raise urllib.error.HTTPError(update.API, 404, "Not Found", {}, None)
    monkeypatch.setattr(update.urllib.request, "urlopen", not_found)
    assert update.check("2.6.1") == (None, False)

    def offline(req, timeout):
        raise urllib.error.URLError("sem rede")
    monkeypatch.setattr(update.urllib.request, "urlopen", offline)
    try:
        update.check("2.6.1")
        assert False, "deveria falhar"
    except OSError as e:
        assert "GitHub" in str(e)


def test_clipcopy_find_mounts():
    from remotescope.core import clipcopy
    mi = ("51 27 0:41 / /tmp/FreeRDP.1370.0x7f4b380ca060 rw,nosuid,nodev,relatime - fuse /dev/fuse rw,user_id=0\n"
          "52 27 0:42 / /run/user/1000/com.freerdp.client.cliprdr.88 rw - fuse.x /dev/fuse rw\n"
          "53 27 0:43 / /tmp/FreeRDP.9.x rw - ext4 /dev/sda1 rw\n"
          "54 27 0:44 / /tmp/com\\040espaco/FreeRDP.77.0x1 rw - fuse /dev/fuse rw\n")
    assert clipcopy.find_mounts(mi) == {1370: "/tmp/FreeRDP.1370.0x7f4b380ca060",
                                        88: "/run/user/1000/com.freerdp.client.cliprdr.88",
                                        77: "/tmp/com espaco/FreeRDP.77.0x1"}


_READER = r'''
import os, sys, time
src, dst, stop = sys.argv[1], sys.argv[2], int(sys.argv[3])
n = 0
for base, dirs, names in sorted(os.walk(src)):
    for name in sorted(names):
        p = os.path.join(base, name); rel = os.path.relpath(p, src)
        out = os.path.join(dst, rel); os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(p, "rb") as f, open(out + ".part", "wb") as o:
            while True:
                b = f.read(64 * 1024)
                if not b: break
                o.write(b); o.flush(); n += 1
                if stop and n >= stop: time.sleep(30)
                time.sleep(0.02)
        os.rename(out + ".part", out)
'''


def _copy_run(tmp_path, monkeypatch, stop, vanish=False):
    import shutil
    import subprocess
    import sys
    import time
    from remotescope.core import clipcopy
    src, dst = tmp_path / "FreeRDP.4242.0xabc", tmp_path / "Downloads"
    (src / "pasta").mkdir(parents=True)
    dst.mkdir()
    for rel, kb in (("a.zip", 900), ("pasta/b.pdf", 100), ("pasta/c.pdf", 300), ("z.bak", 700)):
        (src / rel).write_bytes(os.urandom(kb * 1024))
    (tmp_path / "reader.py").write_text(_READER)
    monkeypatch.setattr(clipcopy, "find_mounts", lambda mi=None: {4242: str(src)} if src.exists() else {})
    monkeypatch.setattr(clipcopy, "descendants", lambda pid: {pid})
    monkeypatch.setattr(clipcopy, "END_GRACE", 0.6)
    w = clipcopy.Watcher()
    r = subprocess.Popen([sys.executable, str(tmp_path / "reader.py"), str(src), str(dst), str(stop)])
    seen_copy = False
    try:
        for _ in range(120):
            t = w.poll({4242: "Escritório"})
            if t and t.state == "copy" and t.percent() > 0:
                seen_copy = True
                assert t.destination == str(dst)
                if vanish and t.percent() > 30:
                    r.kill()
                    shutil.rmtree(src)
            if t and t.state != "copy":
                break
            time.sleep(0.15)
    finally:
        r.kill()
    assert seen_copy and w.visible()
    return t


def test_clipcopy_progress_until_done(tmp_path, monkeypatch):
    t = _copy_run(tmp_path, monkeypatch, stop=0)
    assert t.state == "done" and t.percent() == 100 and t.counts() == (4, 4)


def test_clipcopy_source_closed_is_error(tmp_path, monkeypatch):
    t = _copy_run(tmp_path, monkeypatch, stop=0, vanish=True)
    assert t.state == "error" and "janela" in t.reason and t.percent() < 100


_READER_REAL = r'''
import os, sys, time
src, dst = sys.argv[1], sys.argv[2]
files = sorted(os.path.relpath(os.path.join(b, n), src) for b, _, ns in os.walk(src) for n in ns)
for rel in files:  # o gerenciador abre cada arquivo para ver o tipo e fecha
    with open(os.path.join(src, rel), "rb") as f:
        f.read(4096)
time.sleep(1.0)
for rel in files:  # copia com pread (a posição do arquivo não anda), em .part, mantendo a data original
    p = os.path.join(src, rel); out = os.path.join(dst, rel); os.makedirs(os.path.dirname(out), exist_ok=True)
    fd = os.open(p, os.O_RDONLY); off = 0
    with open(out + ".part", "wb") as o:
        while True:
            b = os.pread(fd, 64 * 1024, off)
            if not b: break
            off += len(b); o.write(b); o.flush(); time.sleep(0.02)
    os.close(fd)
    os.utime(out + ".part", (0, os.stat(p).st_mtime - 86400 * 30))
    os.rename(out + ".part", out)
'''


def test_clipcopy_progress_follows_destination(tmp_path, monkeypatch):
    """Abrir para ver o tipo não conta como copiado; o progresso segue o que foi gravado no destino."""
    import subprocess
    import sys
    import time
    from remotescope.core import clipcopy
    src, dst = tmp_path / "FreeRDP.4242.0xabc", tmp_path / "Downloads"
    (src / "pasta").mkdir(parents=True)
    dst.mkdir()
    sizes = {"a.zip": 1500, "pasta/b.pdf": 200, "z.bak": 1000}
    for rel, kb in sizes.items():
        (src / rel).write_bytes(os.urandom(kb * 1024))
    total = sum(sizes.values()) * 1024
    (tmp_path / "reader.py").write_text(_READER_REAL)
    monkeypatch.setattr(clipcopy, "find_mounts", lambda mi=None: {4242: str(src)})
    monkeypatch.setattr(clipcopy, "descendants", lambda pid: {pid})
    monkeypatch.setattr(clipcopy, "END_GRACE", 0.6)
    w = clipcopy.Watcher()
    r = subprocess.Popen([sys.executable, str(tmp_path / "reader.py"), str(src), str(dst)])
    t0 = time.time()
    try:
        for _ in range(150):
            t = w.poll({4242: "x"})
            if time.time() - t0 < 0.8:
                assert not w.visible()  # só a leitura do tipo: sem aviso e sem progresso falso
            written = sum(f.stat().st_size for f in dst.rglob("*") if f.is_file())
            if t and t.state == "copy" and w.visible():
                assert t.percent() <= written * 100 / total + 1  # nunca adiantado em relação ao destino
            if t and t.state != "copy":
                break
            time.sleep(0.15)
    finally:
        r.kill()
    assert t.state == "done" and t.percent() == 100 and t.counts() == (3, 3)


def test_clipcopy_shows_without_destination(tmp_path, monkeypatch):
    """Mesmo sem descobrir a pasta de destino, uma leitura que continua vira aviso e termina como concluída."""
    import subprocess
    import sys
    import time
    from remotescope.core import clipcopy
    src = tmp_path / "FreeRDP.4242.0xabc"
    src.mkdir()
    (src / "a.bin").write_bytes(os.urandom(600 * 1024))
    reader = "import sys,time\nf=open(sys.argv[1],'rb')\nwhile f.read(32768): time.sleep(0.03)\n"
    monkeypatch.setattr(clipcopy, "find_mounts", lambda mi=None: {4242: str(src)})
    monkeypatch.setattr(clipcopy, "descendants", lambda pid: {pid})
    monkeypatch.setattr(clipcopy, "END_GRACE", 0.5)
    w = clipcopy.Watcher()
    r = subprocess.Popen([sys.executable, "-c", reader, str(src / "a.bin")])
    try:
        for _ in range(80):
            t = w.poll({4242: "x"})
            if t and t.state != "copy":
                break
            time.sleep(0.15)
    finally:
        r.kill()
    assert w.visible() and t.state == "done" and not t.destination


def test_self_update_download_and_install(tmp_path):
    import hashlib
    from remotescope.core import update
    new = b"\x7fELF" + os.urandom(300_000)
    src = tmp_path / "srv" / "RemoteScope-9.9.9-x86_64.AppImage"
    src.parent.mkdir()
    src.write_bytes(new)
    target = tmp_path / "apps" / "RemoteScope.AppImage"
    target.parent.mkdir()
    target.write_bytes(b"\x7fELF velho")
    target.chmod(0o755)
    info = {"download": src.as_uri(), "size": len(new), "sha256": hashlib.sha256(new).hexdigest()}
    assert update.appimage_path({"APPIMAGE": str(target)}) == str(target)
    assert update.appimage_path({}) == ""
    assert update.self_update_problem(info, "") and update.self_update_problem({}, str(target))
    assert update.self_update_problem(info, str(target)) == ""
    seen = []
    path = update.download(info, str(target), lambda d, t: seen.append((d, t)))
    assert seen[-1] == (len(new), len(new)) and target.read_bytes() == b"\x7fELF velho"
    update.install(path, str(target))
    assert target.read_bytes() == new and os.access(target, os.X_OK)
    assert not os.path.exists(path)
    # SHA-256 diferente, tamanho errado, arquivo que não é executável e cancelamento: nada muda
    for bad in ({"sha256": "0" * 64}, {"size": 5}):
        with pytest.raises(OSError):
            update.download({**info, **bad}, str(target))
    src.write_bytes(b"<html>erro</html>")
    with pytest.raises(OSError):
        update.download({"download": src.as_uri()}, str(target))
    src.write_bytes(new)
    with pytest.raises(update.Cancelled):
        update.download(info, str(target), cancel=lambda: True)
    assert not os.path.exists(str(target) + ".download") and target.read_bytes() == new


def test_rdp_new_connection_shares_home_and_printers(tmp_path, monkeypatch):
    from remotescope.core import rdp
    from remotescope.core.profiles import Connection
    monkeypatch.setenv("HOME", str(tmp_path))
    c = Connection(name="x", protocol="RDP", host="h")
    assert c.rdp_printers and c.rdp_home
    argv, stdin = rdp.build(c, {"path": "xfreerdp3", "major": 3, "opts": []}, "p")
    lines = (stdin or "").splitlines() + argv
    assert f"/drive:Home,{tmp_path}" in lines and "/printer" in lines
    c.rdp_home = c.rdp_printers = False
    argv, stdin = rdp.build(c, {"path": "xfreerdp3", "major": 3, "opts": []}, "p")
    lines = (stdin or "").splitlines() + argv
    assert not any("Home" in x or x.startswith("/printer") for x in lines)


def test_rdp_devices_multimon_remoteapp(tmp_path):
    from remotescope.core import rdp
    from remotescope.core.profiles import Connection
    fr = {"path": "xfreerdp3", "major": 3, "opts": []}
    c = Connection(name="ERP", protocol="RDP", host="h", rdp_home=False, rdp_printers=False)
    c.rdp_smartcard = c.rdp_removable = c.rdp_usb = True
    a, s = rdp.build(c, fr, "p")
    lines = (s or "").splitlines() + a
    assert "/smartcard" in lines and "/drive:hotplug,*" in lines and "/usb:auto" in lines
    c.rdp_multimon = True
    assert rdp.separate_window(c)
    a, s = rdp.build(c, fr, "p")
    lines = (s or "").splitlines() + a
    assert "/f" in lines and "/multimon" in lines
    c.rdp_remoteapp, c.rdp_remoteapp_args = r"C:\Sistema\erp.exe", "/empresa 1"
    a, s = rdp.build(c, fr, "p")
    lines = (s or "").splitlines() + a
    assert r"/app:program:C:\Sistema\erp.exe,name:ERP,cmd:/empresa 1" in lines
    assert "/f" not in lines and "+dynamic-resolution" not in lines
    a, s = rdp.build(c, {"path": "xfreerdp", "major": 2, "opts": []}, "p")
    assert r"/app:C:\Sistema\erp.exe" in a and "/app-name:ERP" in a


def test_rdp_file_options_and_no_home(tmp_path):
    from remotescope.core import profiles
    f = tmp_path / "Sistema.rdp"
    f.write_text("full address:s:10.0.0.5\r\nusername:s:EMP\\joao\r\nremoteapplicationmode:i:1\r\n"
                 "remoteapplicationprogram:s:||ERP\r\nremoteapplicationname:s:ERP da empresa\r\n"
                 "redirectsmartcards:i:1\r\ndrivestoredirect:s:DynamicDrives\r\nuse multimon:i:1\r\n",
                 encoding="utf-16")
    c = profiles.parse_rdp_file(str(f))
    assert c.host == "10.0.0.5" and c.username == "joao" and c.domain == "EMP"
    assert c.rdp_remoteapp == "||ERP" and c.name == "ERP da empresa"
    assert c.rdp_smartcard and c.rdp_removable and c.rdp_multimon and not c.rdp_home


def test_desktop_association(tmp_path, monkeypatch):
    from remotescope.core import desktop
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("APPIMAGE", "")
    ran = []
    monkeypatch.setattr(desktop, "_run", ran.append)  # sem mexer no mimeapps.list de verdade
    p = desktop.associate(b"\x89PNG")
    text = open(p).read()
    assert "Exec=" in text and "%U" in text and "application/x-rdp" in text
    assert (tmp_path / "mime" / "packages" / "remotescope.xml").exists()
    assert (tmp_path / "icons" / "hicolor" / "256x256" / "apps" / "remotescope.png").exists()
    assert ["xdg-mime", "default", "remotescope.desktop", "application/x-rdp"] in ran


def test_store_v2_drops_auto_share(tmp_path, monkeypatch):
    import json
    from remotescope.core import profiles
    monkeypatch.setenv("HOME", str(tmp_path))
    p = tmp_path / "connections.json"
    auto = str(tmp_path / "RemoteScope" / "Compartilhada")
    mine = str(tmp_path / "Trabalho")
    p.write_text(json.dumps({"version": 1, "connections": [
        {"name": "a", "protocol": "RDP", "host": "h", "rdp_share_folder": auto},
        {"name": "b", "protocol": "RDP", "host": "h", "rdp_share_folder": mine}], "recent": []}))
    st = profiles.Store(str(p))
    assert [c.rdp_share_folder for c in st.items] == ["", mine]
    assert json.loads(p.read_text())["version"] == 2
    # depois da migração, escolher essa pasta de propósito vale
    st.items[0].rdp_share_folder = auto
    st.save()
    assert profiles.Store(str(p)).items[0].rdp_share_folder == auto


def test_remap_keeps_focus_inside_app(monkeypatch):
    """Redesenhar a sessão (esconder e mostrar a janela do FreeRDP) não pode deixar o teclado cair na raiz da tela:
    o foco passa para a aba antes e volta para a sessão depois."""
    from remotescope.core import x11
    calls = []

    class Lib:
        def __getattr__(self, name):
            f = lambda *a: calls.append((name, a[1:3] if name == "XSetInputFocus" else a[1:2]))  # noqa: E731
            f.argtypes = None
            return f
    monkeypatch.setattr(x11, "_load", lambda: True)
    monkeypatch.setattr(x11, "_lib", Lib())
    monkeypatch.setattr(x11, "_dpy", object())
    x11.remap(20, 10, refocus=True)
    names = [c[0] for c in calls]
    assert names == ["XSetInputFocus", "XUnmapWindow", "XMapWindow", "XSetInputFocus", "XFlush"]
    assert calls[0][1] == (10, 2) and calls[3][1] == (20, 2)  # RevertToParent
    calls.clear()
    x11.remap(20, 10, refocus=False)
    assert [c[0] for c in calls] == ["XUnmapWindow", "XMapWindow", "XFlush"]


def test_secrets_search_and_clear_all(monkeypatch):
    from remotescope.core import secrets
    out = ("[/org/freedesktop/secrets/collection/login/1]\nlabel = RemoteScope: A\nsecret = x\n"
           "attribute.application = remotescope\nattribute.connection = abc\n\n"
           "[/org/freedesktop/secrets/collection/login/2]\nattribute.connection = abc:ssh\n"
           "[/3]\nattribute.connection = zzz:tunnel\n")
    assert secrets.parse_search(out) == {"abc": {"", ":ssh"}, "zzz": {":tunnel"}}
    cleared = []

    class R:
        returncode = 0
    monkeypatch.setattr(secrets, "available", lambda: True)
    monkeypatch.setattr(secrets, "_run", lambda args, inp=None, timeout=15: cleared.append(args[-1]) or R())
    assert secrets.clear_all("abc")
    assert cleared == ["abc", "abc:ssh", "abc:tunnel"]


def test_session_window_ignores_qt_helper_windows(monkeypatch):
    """Com o Muffin (Linux Mint) o Qt cria a "Qt NET_WM User Time Window" dentro da aba; a sessão é a janela do
    FreeRDP, de outro programa, e não essa (senão o teclado ia para a janela do Qt e a sessão parava de digitar)."""
    from remotescope.core import x11
    monkeypatch.setattr(x11, "_rid_mask", 0x1FFFFF)
    host, qt_helper, freerdp = 0x800011, 0x800013, 0xE00002
    monkeypatch.setattr(x11, "children", lambda wid: [freerdp, qt_helper])
    assert x11.same_client(host, qt_helper) and not x11.same_client(host, freerdp)
    assert x11.foreign_children(host) == [freerdp]


def test_ssh_without_keys_asks_password(monkeypatch):
    """Sem chave, sem agente e sem senha guardada o paramiko dá "No authentication methods available" (não um erro
    de autenticação): o app tem de pedir a senha, não dizer que não há conexão (Arquivos/SFTP não abria)."""
    import paramiko
    import pytest
    from remotescope.core import sshlib

    def boom(self, **kw):
        if kw.get("password"):
            raise paramiko.AuthenticationException("Authentication failed.")
        raise paramiko.SSHException("No authentication methods available")
    monkeypatch.setattr(paramiko.SSHClient, "connect", boom)
    with pytest.raises(sshlib.NeedPassword):
        sshlib._client("h", 22, "u", "", "", "no", set())
    with pytest.raises(sshlib.AuthFailed):
        sshlib._client("h", 22, "u", "", "errada", "no", set())
    monkeypatch.setattr(paramiko.SSHClient, "connect",
                        lambda self, **kw: (_ for _ in ()).throw(paramiko.SSHException("Error reading SSH protocol banner")))
    with pytest.raises(OSError):
        sshlib._client("h", 22, "u", "", "", "no", set())


def test_ssh_config_alias(tmp_path, monkeypatch):
    from remotescope.core import sshlib
    (tmp_path / ".ssh").mkdir()
    key = tmp_path / ".ssh" / "id_teste"
    key.write_text("x")
    (tmp_path / ".ssh" / "config").write_text(
        f"Host meuservidor\n  HostName 10.1.2.3\n  Port 2200\n  User ana\n  IdentityFile {key}\n  ProxyJump pulo\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert sshlib.ssh_config("meuservidor", 22, "", "", "") == ("10.1.2.3", 2200, "ana", [str(key)], "pulo")
    # o que foi preenchido na conexão vale mais que o config
    assert sshlib.ssh_config("meuservidor", 2222, "bia", "/k", "j") == ("10.1.2.3", 2222, "bia", "/k", "j")
    assert sshlib.ssh_config("outro", 22, "", "", "") == ("outro", 22, "", "", "")


def test_engine_dies_with_app():
    """O motor é iniciado com setpriv --pdeathsig: se o app morrer, o FreeRDP/xterm não fica rodando sozinho."""
    import shutil
    from remotescope.core import paths
    run = paths.die_with_parent(["/usr/bin/xfreerdp3", "/args-from:stdin"])
    if shutil.which("setpriv"):
        assert run[1:4] == ["--pdeathsig", "TERM", "--"] and run[4:] == ["/usr/bin/xfreerdp3", "/args-from:stdin"]
    else:
        assert run == ["/usr/bin/xfreerdp3", "/args-from:stdin"]


def test_discovery_names_do_not_block_or_touch_global_timeout(monkeypatch):
    """DNS reverso lento não segura a busca e não mexe no tempo-limite global dos sockets do app."""
    import socket
    import time
    from remotescope.core import discovery

    def slow(ip):
        if ip.endswith(".2"):
            time.sleep(6)
        return ("pc-" + ip.split(".")[-1] + ".local", [], [ip])
    monkeypatch.setattr(socket, "gethostbyaddr", slow)
    monkeypatch.setattr(discovery, "probe", lambda h, p, t: (1.0, "") if p == 3389 else None)
    import ipaddress
    t0 = time.monotonic()
    found = discovery.scan([("eth0", "10.1.1.1", ipaddress.ip_network("10.1.1.0/30"))], ports={3389: "RDP"})
    assert time.monotonic() - t0 < 5
    assert socket.getdefaulttimeout() is None
    assert [(f.host, f.name) for f in found] == [("10.1.1.2", "")]


def test_discovered_connection_becomes_monitored_recent(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    from remotescope.core.profiles import Connection, Store
    s = Store()
    c = Connection(id="net-10.0.0.5-22", protocol="SSH", host="10.0.0.5", username="u")
    c.monitor, c._found = False, object()
    s.discovered = [c]
    s.touch(c)
    assert s.discovered == [] and s.recent[0] is c
    assert c.monitor and c._found is None


def test_sftp_upload_keeps_empty_folders(tmp_path):
    """Enviar (ou mover) uma pasta leva também as subpastas vazias; antes o Mover as apagava sem enviar."""
    from remotescope.ui.sftp import Worker
    (tmp_path / "pasta" / "vazia").mkdir(parents=True)
    (tmp_path / "pasta" / "sub").mkdir()
    (tmp_path / "pasta" / "sub" / "a.txt").write_text("oi")

    class FakeSFTP:
        def __init__(self):
            self.dirs, self.files = set(), set()

        def stat(self, p):
            if p not in self.dirs:
                raise OSError(p)

        def mkdir(self, p):
            self.dirs.add(p)

        def put(self, lp, rp, callback=None):
            self.files.add(rp)

    w = Worker.__new__(Worker)
    w.sftp, w.cancel = FakeSFTP(), set()

    class Sig:
        def __getattr__(self, n):
            return type("S", (), {"emit": lambda *a: None})()
    w.sig = Sig()
    w.op_put(1, str(tmp_path / "pasta"), "/home/u", move=True)
    assert "/home/u/pasta/vazia" in w.sftp.dirs and "/home/u/pasta/sub/a.txt" in w.sftp.files
    assert not (tmp_path / "pasta").exists()


def test_package_install_disables_self_update():
    """Instalado por .deb/.rpm: o app avisa a versão nova, mas não troca arquivos sozinho."""
    from remotescope.core import update
    assert update.installed_package({"REMOTESCOPE_PACKAGE": "deb"}) == "deb"
    assert update.installed_package({"REMOTESCOPE_PACKAGE": "xyz"}) == ""
    import os
    old = os.environ.get("REMOTESCOPE_PACKAGE")
    os.environ["REMOTESCOPE_PACKAGE"] = "rpm"
    try:
        msg = update.self_update_problem({"download": "x"}, "/tmp/RemoteScope.AppImage")
    finally:
        if old is None:
            os.environ.pop("REMOTESCOPE_PACKAGE")
        else:
            os.environ["REMOTESCOPE_PACKAGE"] = old
    assert ".rpm" in msg
