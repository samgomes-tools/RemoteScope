"""Cliente VNC (RFB 3.3/3.7/3.8) próprio, sem dependências externas.

Autenticação: nenhuma, senha VNC e VeNCrypt (TLS/X509 com senha VNC ou usuário+senha).
Codificações: Tight (com JPEG), ZRLE, Zlib, CopyRect, Raw e as pseudo DesktopSize, LastRect e Cursor.
O framebuffer é um bytearray BGRX (= QImage.Format_RGB32), lido pela interface.
"""
import socket
import ssl
import struct
import threading
import time
import zlib

from . import des

ENC_RAW, ENC_COPYRECT, ENC_ZLIB, ENC_TIGHT, ENC_ZRLE = 0, 1, 6, 7, 16
PSEUDO_CURSOR, PSEUDO_DESKTOP, PSEUDO_LASTRECT = -239, -223, -224
PSEUDO_EXT_CLIPBOARD = -1063131698  # 0xC0A1E5CE: área de transferência estendida (UTF-8, compactada)
CB_TEXT = 1
CB_CAPS, CB_REQUEST, CB_PEEK, CB_NOTIFY, CB_PROVIDE = 1 << 24, 1 << 25, 1 << 26, 1 << 27, 1 << 28
CB_MAX = 20 * 1024 * 1024
QUALITY = {"best": (None, 1), "good": (7, 6), "poor": (3, 9)}  # (jpeg, compressão)


class VNCError(Exception):
    def __init__(self, msg, kind="other"):
        super().__init__(msg)
        self.kind = kind


class Client:
    """Use start(); os callbacks são chamados na thread de leitura."""

    def __init__(self, host, port, password="", username="", quality="good", shared=True, timeout=12,
                 encryption="auto", tls_min="", verify_cert=False, ca_file=""):
        self.host, self.port = host, port
        self.password, self.username = password, username
        self.quality, self.shared, self.timeout = quality, shared, timeout
        self.encryption, self.tls_min = encryption, tls_min
        self.verify_cert, self.ca_file = verify_cert, ca_file
        self.encrypted = False
        self.sock = None
        self.width = self.height = 0
        self.name = ""
        self.fb = bytearray()
        self.lock = threading.Lock()
        self._stop = False
        self._zs = [zlib.decompressobj() for _ in range(4)]  # streams do Tight
        self._zrle = zlib.decompressobj()
        self._zlib = zlib.decompressobj()
        self.security = ""
        self.protocol = ""
        self.bytes_in = 0
        self.frames = 0
        self.on_connected = self.on_resize = self.on_update = self.on_cursor = None
        self.on_clipboard = self.on_closed = self.on_bell = None
        self.need_password = None
        self.encodings = None
        self.thread = None
        self.ext_clipboard = False   # servidor aceita texto UTF-8 na área de transferência
        self._clip_out = None        # texto local aguardando o servidor pedir  # força uma ordem de codificações (testes)  # callback opcional: () -> senha ou None

    # ------------------------------------------------------------ rede
    def _recv(self, n):
        buf = bytearray()
        while len(buf) < n:
            chunk = self.sock.recv(min(n - len(buf), 1 << 20))
            if not chunk:
                raise VNCError("O servidor fechou a conexão.", "closed")
            buf += chunk
        self.bytes_in += n
        return bytes(buf)

    def _u8(self):
        return self._recv(1)[0]

    def _u16(self):
        return struct.unpack(">H", self._recv(2))[0]

    def _u32(self):
        return struct.unpack(">I", self._recv(4))[0]

    def _send(self, data):
        with self.lock:
            if self.sock:
                self.sock.sendall(data)

    # ------------------------------------------------------------ handshake
    def connect(self):
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except socket.gaierror as e:
            raise VNCError(f"O endereço {self.host} não foi encontrado (DNS).", "net") from e
        except ConnectionRefusedError as e:
            raise VNCError(f"{self.host}:{self.port} recusou a conexão. Confira se o servidor VNC está "
                           "rodando e a porta (display :0 = 5900, :1 = 5901…).", "net") from e
        except (socket.timeout, OSError) as e:
            raise VNCError(f"Sem resposta de {self.host}:{self.port} ({e}).", "net") from e
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        ver = self._recv(12)
        if not ver.startswith(b"RFB "):
            raise VNCError("O servidor não fala o protocolo VNC (RFB). A porta está certa?", "proto")
        major, minor = int(ver[4:7]), int(ver[8:11])
        minor = 8 if (major, minor) >= (3, 8) else (7 if (major, minor) >= (3, 7) else 3)
        self.protocol = f"RFB 3.{minor}"
        self.sock.sendall(b"RFB 003.%03d\n" % minor)
        if minor == 3:
            types = [self._u32()]
            if types[0] == 0:
                self._fail_reason()
        else:
            n = self._u8()
            if n == 0:
                self._fail_reason()
            types = list(self._recv(n))
        self._auth(types, minor)
        self.sock.sendall(bytes([1 if self.shared else 0]))
        self.width, self.height = self._u16(), self._u16()
        self._recv(16)  # formato de pixel do servidor: vamos impor o nosso
        self.name = self._recv(self._u32()).decode("utf-8", "replace")
        self.fb = bytearray(self.width * self.height * 4)
        # 32 bpp, profundidade 24, little-endian, true color, R<<16 G<<8 B -> bytes B,G,R,X
        pf = struct.pack(">BBBBHHHBBB3x", 32, 24, 0, 1, 255, 255, 255, 16, 8, 0)
        self._send(struct.pack(">B3x", 0) + pf)
        jpeg, comp = QUALITY.get(self.quality, QUALITY["good"])
        encs = list(self.encodings or (ENC_TIGHT, ENC_ZRLE, ENC_ZLIB, ENC_COPYRECT, ENC_RAW)) + [
                PSEUDO_DESKTOP, PSEUDO_LASTRECT, PSEUDO_CURSOR, PSEUDO_EXT_CLIPBOARD, -256 + comp]
        if jpeg is not None:
            encs.append(-32 + jpeg)
        self._send(struct.pack(">BxH", 2, len(encs)) + b"".join(struct.pack(">i", e) for e in encs))
        self.sock.settimeout(None)

    def _fail_reason(self):
        try:
            reason = self._recv(self._u32()).decode("utf-8", "replace")
        except VNCError:
            reason = ""
        raise VNCError(f"O servidor recusou a conexão{': ' + reason if reason else '.'}", "refused")

    def _ask_password(self):
        if not self.password and self.need_password:
            pw = self.need_password()
            if pw is None:
                raise VNCError("Conexão cancelada.", "cancel")
            self.password = pw
        return self.password

    def _auth(self, types, minor):
        enc = self.encryption
        if minor == 3 and enc == "require":
            raise VNCError("O servidor usa RFB 3.3, que não tem criptografia, e a conexão exige TLS.", "tls")
        # auto: prefere VeNCrypt (TLS) quando o servidor oferece; require: só TLS; none: nunca TLS
        order = {"require": [19], "none": [2, 1]}.get(enc, [19, 2, 1])
        choice = next((t for t in order if t in types), None)
        if choice is None:
            names = {1: "sem senha", 2: "senha VNC", 5: "RA2", 6: "RA2ne", 16: "Tight", 18: "TLS", 19: "VeNCrypt",
                     30: "Apple ARD", 113: "MSLogon", 129: "Unix Login"}
            got = ", ".join(names.get(t, str(t)) for t in types)
            if enc == "require":
                raise VNCError(f"O servidor não oferece criptografia TLS (oferece: {got}). Para conectar mesmo "
                               "assim, mude \"Criptografia\" em Editar → Segurança.", "tls")
            raise VNCError(f"O servidor só aceita autenticação que o RemoteScope não suporta ({got}). "
                           "Ative no servidor \"senha VNC\" ou VeNCrypt.", "auth")
        if minor >= 7:
            self.sock.sendall(bytes([choice]))
        if choice == 1:
            self.security = "Nenhuma (sem criptografia)"
            if minor == 8:
                self._check_result()
        elif choice == 2:
            self._vnc_auth()
            self.security = "Senha VNC (sem criptografia)"
            self._check_result()
        else:
            self._vencrypt()

    def _vnc_auth(self):
        challenge = self._recv(16)
        pw = self._ask_password()
        self.sock.sendall(des.vnc_response(pw, challenge))

    def _check_result(self):
        r = self._u32()
        if r != 0:
            try:
                reason = self._recv(self._u32()).decode("utf-8", "replace")
            except VNCError:
                reason = ""
            raise VNCError("Senha incorreta." + (f" ({reason})" if reason else ""), "auth")

    def _vencrypt(self):
        if self._recv(2) != b"\x00\x02":
            raise VNCError("Versão do VeNCrypt não suportada.", "auth")
        self.sock.sendall(b"\x00\x02")
        if self._u8() != 0:
            raise VNCError("O servidor recusou a versão do VeNCrypt.", "auth")
        subs = [self._u32() for _ in range(self._u8())]
        # X509 primeiro (certificado), depois TLS anônimo; Plain (sem TLS) só se a conexão não exige TLS
        pref = [262, 261, 260]
        if not self.verify_cert:
            pref += [259, 258, 257]
        if self.encryption != "require":
            pref.append(256)
        choice = next((p for p in pref if p in subs), None)
        if choice is None:
            raise VNCError("Nenhum modo do VeNCrypt aceito" + (" com verificação de certificado (o servidor "
                           "só oferece TLS anônimo)" if self.verify_cert else "") + ".", "tls")
        self.sock.sendall(struct.pack(">I", choice))
        if choice != 256:
            if self._u8() != 1:
                raise VNCError("O servidor recusou o modo TLS.", "auth")
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            if self.verify_cert and choice >= 260:
                ctx.verify_mode = ssl.CERT_REQUIRED
                if self.ca_file:
                    ctx.load_verify_locations(self.ca_file)
                else:
                    ctx.load_default_certs()
                ctx.check_hostname = True
            else:
                ctx.verify_mode = ssl.CERT_NONE  # servidores VNC costumam usar certificado próprio
            if self.tls_min in ("1.2", "1.3"):
                ctx.minimum_version = ssl.TLSVersion.TLSv1_3 if self.tls_min == "1.3" else ssl.TLSVersion.TLSv1_2
            if choice in (257, 258, 259):
                ctx.set_ciphers("aNULL:@SECLEVEL=0")
                ctx.maximum_version = ssl.TLSVersion.TLSv1_2
            try:
                self.sock = ctx.wrap_socket(self.sock, server_hostname=self.host if ctx.check_hostname else None)
            except ssl.SSLCertVerificationError as e:
                raise VNCError(f"O certificado do servidor não foi aceito: {e.verify_message}.", "cert") from e
            self.encrypted = True
            self.tls_version = self.sock.version()
        kind = {256: "Plain", 257: "TLS", 258: "TLS + senha VNC", 259: "TLS + usuário/senha",
                260: "X509", 261: "X509 + senha VNC", 262: "X509 + usuário/senha"}[choice]
        if choice in (258, 261):
            self._vnc_auth()
        elif choice in (256, 259, 262):
            pw = self._ask_password().encode()
            user = self.username.encode()
            self.sock.sendall(struct.pack(">II", len(user), len(pw)) + user + pw)
        self.security = "VeNCrypt " + kind + (f" ({self.sock.version()})" if self.encrypted else " (sem criptografia)")
        self._check_result()

    # ------------------------------------------------------------ envio
    def request(self, incremental=True, x=0, y=0, w=None, h=None):
        self._send(struct.pack(">BBHHHH", 3, 1 if incremental else 0, x, y,
                               self.width if w is None else w, self.height if h is None else h))

    def pointer(self, x, y, mask):
        x = max(0, min(self.width - 1, int(x)))
        y = max(0, min(self.height - 1, int(y)))
        try:
            self._send(struct.pack(">BBHH", 5, mask & 0xFF, x, y))
        except OSError:
            pass

    def key(self, keysym, down):
        try:
            self._send(struct.pack(">BBxxI", 4, 1 if down else 0, keysym))
        except OSError:
            pass

    def ctrl_alt_del(self):
        for k in (0xFFE3, 0xFFE9, 0xFFFF):
            self.key(k, True)
        for k in (0xFFFF, 0xFFE9, 0xFFE3):
            self.key(k, False)

    def clipboard(self, text):
        """Envia o texto copiado aqui. Com a área estendida vai em UTF-8 (acentos, emojis, qualquer idioma);
        sem ela, o protocolo antigo só aceita Latin-1."""
        try:
            if self.ext_clipboard:
                self._clip_out = text
                self._send_ext(CB_NOTIFY | CB_TEXT, b"")  # o servidor pede quando precisar
            else:
                data = text.replace("\r\n", "\n").encode("latin-1", "replace")
                self._send(struct.pack(">BxxxI", 6, len(data)) + data)
        except OSError:
            pass

    def _send_ext(self, flags, payload):
        body = struct.pack(">I", flags) + payload
        self._send(struct.pack(">Bxxxi", 6, -len(body)) + body)

    def _provide_text(self, text):
        raw = text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8") + b"\0"
        self._send_ext(CB_PROVIDE | CB_TEXT, zlib.compress(struct.pack(">I", len(raw)) + raw))

    def _ext_message(self, data):
        """Mensagem da área de transferência estendida vinda do servidor."""
        if len(data) < 4:
            return
        flags = struct.unpack(">I", data[:4])[0]
        rest = data[4:]
        if flags & CB_CAPS:
            self.ext_clipboard = True
            # responde com o que este cliente aceita: texto, até 20 MB, todas as ações
            self._send_ext(CB_CAPS | CB_REQUEST | CB_PEEK | CB_NOTIFY | CB_PROVIDE | CB_TEXT,
                           struct.pack(">I", CB_MAX))
        elif flags & CB_REQUEST:
            if flags & CB_TEXT and self._clip_out is not None:
                self._provide_text(self._clip_out)
        elif flags & CB_PEEK:
            self._send_ext(CB_NOTIFY | (CB_TEXT if self._clip_out else 0), b"")
        elif flags & CB_NOTIFY:
            if flags & CB_TEXT:
                self._send_ext(CB_REQUEST | CB_TEXT, b"")
        elif flags & CB_PROVIDE:
            if not flags & CB_TEXT:
                return
            try:
                d = zlib.decompressobj()
                plain = d.decompress(rest, CB_MAX + 8)
                n = struct.unpack(">I", plain[:4])[0]
                text = plain[4:4 + n].rstrip(b"\0").decode("utf-8", "replace").replace("\r\n", "\n")
            except (zlib.error, struct.error):
                return
            cb = self.on_clipboard
            if cb:
                cb(text)

    # ------------------------------------------------------------ laço principal
    def start(self):
        t = threading.Thread(target=self._run, name="vnc", daemon=True)
        self.thread = t
        t.start()
        return t

    def stop(self):
        self._stop = True
        s = self.sock
        if s:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                s.close()
            except OSError:
                pass

    def _run(self):
        err = None
        try:
            self.connect()
            cb = self.on_connected
            if cb:
                cb()
            self.request(False)
            while not self._stop:
                t = self._u8()
                if t == 0:
                    self._fb_update()
                    self.request(True)
                elif t == 1:  # mapa de cores (não usamos)
                    self._recv(3)
                    n = self._u16()
                    self._recv(6 * n)
                elif t == 2:
                    cb = self.on_bell
                    if cb:
                        cb()
                elif t == 3:
                    self._recv(3)
                    n = struct.unpack(">i", self._recv(4))[0]
                    if n < 0:  # comprimento negativo = área de transferência estendida
                        if -n > CB_MAX + 1024:
                            raise VNCError("Mensagem de área de transferência grande demais.", "proto")
                        self._ext_message(self._recv(-n))
                        continue
                    text = self._recv(n).decode("latin-1", "replace")
                    cb = self.on_clipboard
                    if cb:
                        cb(text)
                else:
                    raise VNCError(f"Mensagem desconhecida do servidor ({t}).", "proto")
        except VNCError as e:
            err = e
        except ssl.SSLError as e:
            err = VNCError(f"Falha no TLS: {e.reason or e}", "tls")
        except (OSError, struct.error, zlib.error, ValueError, IndexError) as e:
            err = None if self._stop else VNCError(f"Conexão perdida ({e}).", "closed")
        if self._stop and err is not None and err.kind == "closed":
            err = None
        self.stop()
        cb = self.on_closed
        if cb:
            cb(err)

    def _fb_update(self):
        self._recv(1)
        n = self._u16()
        dirty = []
        for _ in range(n):
            x, y, w, h, enc = struct.unpack(">HHHHi", self._recv(12))
            if enc == PSEUDO_LASTRECT:
                break
            if enc == PSEUDO_DESKTOP:
                self._resize(w, h)
                continue
            if enc == PSEUDO_CURSOR:
                self._cursor(x, y, w, h)
                continue
            if w == 0 or h == 0:
                continue
            if x + w > self.width or y + h > self.height:
                raise VNCError("Retângulo fora da tela recebido do servidor.", "proto")
            if enc == ENC_RAW:
                self._put(x, y, w, h, self._recv(w * h * 4))
            elif enc == ENC_COPYRECT:
                self._copyrect(x, y, w, h, self._u16(), self._u16())
            elif enc == ENC_ZLIB:
                data = self._zlib.decompress(self._recv(self._u32()))
                self._put(x, y, w, h, data)
            elif enc == ENC_TIGHT:
                self._tight(x, y, w, h)
            elif enc == ENC_ZRLE:
                self._zrle_rect(x, y, w, h)
            else:
                raise VNCError(f"Codificação não pedida ({enc}).", "proto")
            dirty.append((x, y, w, h))
        self.frames += 1
        cb = self.on_update
        if dirty and cb:
            cb(dirty)

    def _resize(self, w, h):
        self.width, self.height = w, h
        self.fb = bytearray(w * h * 4)
        cb = self.on_resize
        if cb:
            cb(w, h)

    # ------------------------------------------------------------ pintura
    def _put(self, x, y, w, h, data):
        fb, stride, row = self.fb, self.width * 4, w * 4
        for j in range(h):
            o = (y + j) * stride + x * 4
            fb[o:o + row] = data[j * row:(j + 1) * row]

    def _fill(self, x, y, w, h, px4):
        fb, stride = self.fb, self.width * 4
        line = px4 * w
        for j in range(h):
            o = (y + j) * stride + x * 4
            fb[o:o + w * 4] = line

    def _copyrect(self, x, y, w, h, sx, sy):
        fb, stride, row = self.fb, self.width * 4, w * 4
        rows = [bytes(fb[(sy + j) * stride + sx * 4:(sy + j) * stride + sx * 4 + row]) for j in range(h)]
        for j, r in enumerate(rows):
            o = (y + j) * stride + x * 4
            fb[o:o + row] = r

    @staticmethod
    def _rgb_to_bgrx(rgb):
        """b'RGBRGB…' -> b'BGRXBGRX…'"""
        n = len(rgb) // 3
        out = bytearray(n * 4)
        out[0::4] = rgb[2::3]
        out[1::4] = rgb[1::3]
        out[2::4] = rgb[0::3]
        return out

    def _cursor(self, hx, hy, w, h):
        pixels = self._recv(w * h * 4)
        mask = self._recv(((w + 7) // 8) * h)
        if self.on_cursor:
            argb = bytearray(pixels)
            mrow = (w + 7) // 8
            for j in range(h):
                for i in range(w):
                    on = (mask[j * mrow + i // 8] >> (7 - i % 8)) & 1
                    argb[(j * w + i) * 4 + 3] = 255 if on else 0
            self.on_cursor(w, h, hx, hy, bytes(argb))

    # ------------------------------------------------------------ Tight
    def _compact_len(self):
        b = self._u8()
        n = b & 0x7F
        if b & 0x80:
            b = self._u8()
            n |= (b & 0x7F) << 7
            if b & 0x80:
                n |= self._u8() << 14
        return n

    def _tight_data(self, size, stream):
        if size < 12:
            return self._recv(size)
        comp = self._recv(self._compact_len())
        d = self._zs[stream]
        out = d.decompress(comp, size)
        while len(out) < size and d.unconsumed_tail:
            out += d.decompress(d.unconsumed_tail, size - len(out))
        return out

    def _tight(self, x, y, w, h):
        ctl = self._u8()
        for i in range(4):
            if ctl & (1 << i):
                self._zs[i] = zlib.decompressobj()
        ctl >>= 4
        if ctl == 0x8:  # fill
            r, g, b = self._recv(3)
            self._fill(x, y, w, h, bytes((b, g, r, 0)))
            return
        if ctl == 0x9:  # jpeg
            data = self._recv(self._compact_len())
            self._jpeg(x, y, w, h, data)
            return
        if ctl > 0x9:
            raise VNCError("Subcodificação Tight inválida.", "proto")
        stream = ctl & 0x3
        filt = self._u8() if ctl & 0x4 else 0
        if filt == 0:
            data = self._tight_data(w * h * 3, stream)
            self._put(x, y, w, h, self._rgb_to_bgrx(data))
        elif filt == 1:
            n = self._u8() + 1
            pal = self._recv(n * 3)
            colors = [bytes((pal[i * 3 + 2], pal[i * 3 + 1], pal[i * 3], 0)) for i in range(n)]
            if n == 2:
                rowb = (w + 7) // 8
                data = self._tight_data(rowb * h, stream)
                table = _unpack_table(colors, 1)
                out = b"".join(b"".join(map(table.__getitem__, data[j * rowb:(j + 1) * rowb]))[:w * 4]
                               for j in range(h))
            else:
                data = self._tight_data(w * h, stream)
                out = b"".join(colors[v] for v in data)
            self._put(x, y, w, h, out)
        elif filt == 2:
            data = self._tight_data(w * h * 3, stream)
            out = bytearray(w * h * 3)
            for j in range(h):
                for i in range(w):
                    for c in range(3):
                        left = out[(j * w + i - 1) * 3 + c] if i else 0
                        up = out[((j - 1) * w + i) * 3 + c] if j else 0
                        ul = out[((j - 1) * w + i - 1) * 3 + c] if i and j else 0
                        p = max(0, min(255, left + up - ul))
                        out[(j * w + i) * 3 + c] = (data[(j * w + i) * 3 + c] + p) & 0xFF
            self._put(x, y, w, h, self._rgb_to_bgrx(bytes(out)))
        else:
            raise VNCError("Filtro Tight desconhecido.", "proto")

    def _jpeg(self, x, y, w, h, data):
        from PySide6.QtGui import QImage
        img = QImage.fromData(data, "JPEG")
        if img.isNull():
            return
        img = img.convertToFormat(QImage.Format_RGB32)
        bpl = img.bytesPerLine()
        raw = bytes(img.constBits())[:bpl * img.height()]
        if bpl == w * 4:
            self._put(x, y, min(w, img.width()), min(h, img.height()), raw)
        else:
            rows = b"".join(raw[j * bpl:j * bpl + w * 4] for j in range(min(h, img.height())))
            self._put(x, y, w, min(h, img.height()), rows)

    # ------------------------------------------------------------ ZRLE
    def _zrle_rect(self, x, y, w, h):
        comp = self._recv(self._u32())
        data = self._zrle.decompress(comp)
        pos = 0

        def cpix(i):  # CPIXEL = 3 bytes menos significativos do pixel little-endian: B, G, R
            return bytes((data[i], data[i + 1], data[i + 2], 0))

        for ty in range(y, y + h, 64):
            th = min(64, y + h - ty)
            for tx in range(x, x + w, 64):
                tw = min(64, x + w - tx)
                sub = data[pos]
                pos += 1
                if sub == 0:
                    raw = data[pos:pos + tw * th * 3]
                    pos += tw * th * 3
                    px = bytearray(tw * th * 4)
                    px[0::4], px[1::4], px[2::4] = raw[0::3], raw[1::3], raw[2::3]
                    self._put(tx, ty, tw, th, px)
                elif sub == 1:
                    self._fill(tx, ty, tw, th, cpix(pos))
                    pos += 3
                elif 2 <= sub <= 16:
                    pal = [cpix(pos + i * 3) for i in range(sub)]
                    pos += sub * 3
                    bits = 1 if sub == 2 else (2 if sub <= 4 else 4)
                    rowb = (tw * bits + 7) // 8
                    table = _unpack_table(pal, bits)  # 1 consulta por byte em vez de 1 por pixel
                    out = b"".join(b"".join(map(table.__getitem__, data[pos + j * rowb: pos + (j + 1) * rowb]))
                                   [:tw * 4] for j in range(th))
                    pos += rowb * th
                    self._put(tx, ty, tw, th, out)
                elif sub == 128 or sub >= 130:
                    pal = None
                    if sub >= 130:
                        n = sub - 128
                        pal = [cpix(pos + i * 3) for i in range(n)]
                        pos += n * 3
                    out = []
                    total = tw * th
                    while len(out) < total:
                        if pal is None:
                            px = cpix(pos)
                            pos += 3
                            run = True
                        else:
                            idx = data[pos]
                            pos += 1
                            run = bool(idx & 0x80)
                            px = pal[idx & 0x7F]
                        length = 1
                        if run:
                            while True:
                                b = data[pos]
                                pos += 1
                                length += b
                                if b != 255:
                                    break
                        out.extend([px] * length)
                    self._put(tx, ty, tw, th, b"".join(out[:total]))
                else:
                    raise VNCError(f"Subcodificação ZRLE inválida ({sub}).", "proto")


_TABLES = {}


def _unpack_table(pal, bits):
    """Tabela byte -> pixels BGRX já montados (8, 4 ou 2 pixels por byte)."""
    key = (bits, tuple(pal))
    t = _TABLES.get(key)
    if t is None:
        per, mask = 8 // bits, (1 << bits) - 1
        blank = pal[0]
        t = [b"".join(pal[(byte >> (8 - bits * (k + 1))) & mask] if ((byte >> (8 - bits * (k + 1))) & mask) < len(pal)
                      else blank for k in range(per)) for byte in range(256)]
        if len(_TABLES) > 64:
            _TABLES.clear()
        _TABLES[key] = t
    return t


# ------------------------------------------------------------------ teclas

def probe(host, port, timeout=5):
    """Teste rápido: o servidor responde como VNC? Retorna a versão ou levanta VNCError."""
    try:
        s = socket.create_connection((host, port), timeout=timeout)
    except OSError as e:
        raise VNCError(str(e), "net") from e
    try:
        s.settimeout(timeout)
        v = s.recv(12)
        return v.decode("ascii", "replace").strip()
    finally:
        s.close()


def now():
    return time.monotonic()
