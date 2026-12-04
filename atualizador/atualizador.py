# -*- coding: utf-8 -*-
"""Atualizador universal do PC do Mossad (comecou no Rocketo) (Windows, Python 3.10 ou mais novo, so biblioteca padrao).

O que faz, sozinho:
  1. A cada minuto le um numero no Notion (o "sinal"). Quando o numero muda, le a tabela Versoes,
     baixa do canal (ramo claude/apps do ig-midia, pasta foxhole/) o arquivo cifrado da versao nova,
     confere o selo e o SHA-256, testa (AutoHotkey /Validate ou compile do Python) e troca o arquivo,
     guardando o antigo em guardados/ (nunca apaga nada).
  2. Manda ao Notion (tabela Envios) os logs, os .ini, as fotos e o print da tela:
     - quando o soldado pede (arquivo enviar_agora.txt na pasta dele, Numpad +),
     - quando um Claude pede (tabela Pedidos),
     - de 30 em 30 minutos, o que mudou nos logs principais.
  3. Grava %TEMP%\\atualizador_vivo.txt a cada 30 s e o estado no Notion (linha "estado").

Universal (v2): qualquer app do PC entra por uma linha na tabela de apps do Notion (Aparelho = pc):
  Destino {PASTA}\\arquivo ou {APPS}\\nome (pacote zip), Tipo arquivo|pacote, Depois nada|reabrir|abrir,
  Abrir = comando (ex.: {PYTHONW} "{PASTA}\\app.py"), Processo = trecho da linha de comando para fechar antes,
  Atalho = "Nome" (area de trabalho) ou "Nome|inicio" (tambem abre com o Windows). Linhas do celular sao do Instalador.

Quem chama: o lancador.pyw (casca). Saida 10 = reiniciar (versao nova do atualizador); 0 = desligar.
Uso: pythonw atualizador.py            (fundo, sem janela)
     pythonw atualizador.py --painel   (janela: estado, botoes e recados ao Claude)
"""
VERSAO = 4

import datetime
import hashlib
import hmac
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
import zipfile
import io

WIN = os.name == "nt"
TESTE = os.environ.get("ROCKETO_TESTE") == "1"
APP = os.environ.get("ROCKETO_APP") or os.path.dirname(os.path.abspath(__file__))
TEMP = os.environ.get("ROCKETO_TEMP") or os.environ.get("TEMP") or tempfile.gettempdir()
SEM_JANELA = 0x08000000 if WIN else 0
NOTION_VER = "2022-06-28"
PADRAO = {"intervalo_s": 60, "intervalo_rapido_s": 5, "rapido_min": 30, "intervalo_ocioso_s": 300, "ocioso_min": 10,
          "auto_min": 30, "log_kb_inicial": 60, "log_kb_max": 300,
          "fotos_max": 8, "fotos_primeira": 3,
          "auto_itens": ["log_vento", "log_claude", "status_vento", "soldado_estado"]}

CFG = {}      # config.json (chaves e ids), escrito pelo instalador
EST = {}      # estado_local.json (o que ja foi instalado e enviado)
REMOTA = dict(PADRAO)   # linha "config" do Notion
_ultimo_erro = [""]


# ---------------------------------------------------------------- utilidades
def agora_iso():
    return datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()


def carimbo():
    return datetime.datetime.now().strftime("%Y%m%d%H%M%S")


def log(msg):
    try:
        p = os.path.join(APP, "log.txt")
        if os.path.exists(p) and os.path.getsize(p) > 1_000_000:
            os.replace(p, os.path.join(APP, "log_antigo.txt"))
        with open(p, "a", encoding="utf-8") as f:
            f.write("%s  %s\n" % (datetime.datetime.now().strftime("%d/%m %H:%M:%S"), msg))
    except Exception:
        pass


def erro(msg):
    """Guarda o erro no log e no estado (sem repetir o mesmo erro sem parar)."""
    if msg == _ultimo_erro[0]:
        return
    _ultimo_erro[0] = msg
    log("ERRO " + msg)
    EST.setdefault("erros", []).append("%s %s" % (datetime.datetime.now().strftime("%d/%m %H:%M"), msg[:300]))
    EST["erros"] = EST["erros"][-8:]


def ler_json(p, padrao):
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return padrao


def grava_json(p, dados):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def salva_est():
    try:
        grava_json(os.path.join(APP, "estado_local.json"), EST)
    except Exception as e:
        log("nao salvei o estado: %s" % e)


def ascii_simples(s):
    trocas = str.maketrans("áàâãäéèêëíìîïóòôõöúùûüçÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇ",
                           "aaaaaeeeeiiiiooooouuuucAAAAAEEEEIIIIOOOOOUUUUC")
    return s.translate(trocas).encode("ascii", "replace").decode("ascii")


def roda(args, tempo=60, entrada=None):
    return subprocess.run(args, capture_output=True, timeout=tempo, input=entrada, creationflags=SEM_JANELA)


def powershell(script, tempo=60):
    import base64
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return roda(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-EncodedCommand", enc], tempo)


def processo_existe(nome_exe):
    if not WIN:
        return os.environ.get("ROCKETO_PROC_" + nome_exe.upper().replace(".", "_")) == "1"
    try:
        r = roda(["tasklist", "/FI", "IMAGENAME eq %s" % nome_exe, "/NH"], 20)
        return nome_exe.lower() in r.stdout.decode("cp850", "replace").lower()
    except Exception:
        return False


# ---------------------------------------------------------------- pastas
def area_de_trabalho():
    if not WIN:
        return ""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(520)
        ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf)
        return buf.value
    except Exception:
        return ""


def acha_soldado():
    env = os.environ.get("ROCKETO_SOLDADO")
    if env:
        return env
    cands = [EST.get("pastas", {}).get("soldado") or ""]
    up = os.environ.get("USERPROFILE", "")
    od = os.environ.get("OneDrive", "")
    for base in (area_de_trabalho(), os.path.join(od, "Desktop") if od else "",
                 os.path.join(up, "OneDrive", "Desktop"), os.path.join(up, "Desktop"),
                 os.path.join(od, "Área de Trabalho") if od else "", os.path.join(up, "OneDrive", "Área de Trabalho")):
        if base:
            cands.append(os.path.join(base, "AutoHotkey_2.0.32"))
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "AutoHotkey64.exe")):
            return c
    return None


def pastas():
    p = {"SOLDADO": acha_soldado(), "VENTO": os.environ.get("ROCKETO_VENTO") or r"C:\foxhole_re",
         "APP": APP, "TEMP": TEMP,
         "APPS": os.environ.get("ROCKETO_APPS") or REMOTA.get("raiz_apps") or r"C:\Mossad\Apps"}
    for k, v in (REMOTA.get("pastas") or {}).items():
        if re.fullmatch(r"[A-Z][A-Z0-9_]{1,30}", k) and isinstance(v, str) and k not in p:
            p[k] = os.path.expandvars(v)
    EST.setdefault("pastas", {})["soldado"] = p["SOLDADO"]
    return p


PROIBIDAS = ("c:\\windows", "c:\\program files", "c:\\programdata")


def resolve(tok):
    """'{SOLDADO}\\AutoHotkey64.ahk' ou '{APPS}\\pomodoro' -> caminho. Pasta conhecida + ate 4 nomes simples."""
    m = re.fullmatch(r"\{([A-Z][A-Z0-9_]{1,30})\}((?:[\\/][A-Za-z0-9_. \-]{1,80}){0,4})", (tok or "").strip())
    partes = [x for x in re.split(r"[\\/]", m.group(2)) if x] if m else []
    if not m or any(x.strip(" .") == "" for x in partes):
        raise ValueError("destino invalido: %r" % tok)
    base = pastas().get(m.group(1))
    if not base:
        raise ValueError("nao achei a pasta %s" % m.group(1))
    cam = os.path.join(base, *partes)
    if os.path.abspath(cam).replace("/", "\\").lower().startswith(PROIBIDAS):
        raise ValueError("pasta do sistema: %r" % tok)
    return cam


# ---------------------------------------------------------------- canal (MSD2)
def abrir_msd2(dados, chave):
    if len(dados) < 52 or dados[:4] != b"MSD2":
        raise ValueError("nao e um arquivo do canal")
    k_cifra = hmac.new(chave, b"cifra", "sha256").digest()
    k_selo = hmac.new(chave, b"selo", "sha256").digest()
    if not hmac.compare_digest(hmac.new(k_selo, dados[:-32], "sha256").digest(), dados[-32:]):
        raise ValueError("o arquivo nao confere com a chave")
    sorteio, corpo = dados[4:20], dados[20:-32]
    if not corpo:
        return b""
    fluxo = b"".join(hmac.new(k_cifra, sorteio + i.to_bytes(8, "big"), "sha256").digest()
                     for i in range((len(corpo) + 31) // 32))[:len(corpo)]
    return (int.from_bytes(corpo, "big") ^ int.from_bytes(fluxo, "big")).to_bytes(len(corpo), "big")


# ---------------------------------------------------------------- rede
_CTX = ssl.create_default_context()


def http(metodo, url, dados=None, cab=None, tempo=40):
    req = urllib.request.Request(url, data=dados, method=metodo, headers=cab or {})
    with urllib.request.urlopen(req, timeout=tempo, context=_CTX) as r:
        return r.read()


def notion(metodo, caminho, corpo=None, dados=None, cab_extra=None):
    cab = {"Authorization": "Bearer " + CFG["notion"], "Notion-Version": NOTION_VER}
    if corpo is not None:
        dados = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
        cab["Content-Type"] = "application/json"
    if cab_extra:
        cab.update(cab_extra)
    url = caminho if caminho.startswith("https://") else "https://api.notion.com/v1/" + caminho
    for t in range(4):
        try:
            r = http(metodo, url, dados, cab)
            return json.loads(r.decode("utf-8")) if r else {}
        except urllib.error.HTTPError as e:
            txt = e.read()[:400].decode("utf-8", "replace")
            if e.code in (409, 429, 500, 502, 503, 504) and t < 3:
                try:
                    espera = float(e.headers.get("Retry-After") or 0)
                except ValueError:
                    espera = 0
                time.sleep(min(30.0, espera or 2.0 * (t + 1)))
                continue
            raise RuntimeError("Notion %s em %s: %s" % (e.code, caminho.split("?")[0][:50], txt))


def partes_utf16(s, lim=1900):
    out, cur, n = [], [], 0
    for ch in s:
        w = 2 if ord(ch) > 0xFFFF else 1
        if n + w > lim:
            out.append("".join(cur))
            cur, n = [], 0
        cur.append(ch)
        n += w
    if cur or not out:
        out.append("".join(cur))
    return out


def rt(s):
    return [{"type": "text", "text": {"content": p}} for p in partes_utf16(s or "")[:100]]


def val(prop):
    if not prop:
        return None
    t = prop.get("type")
    v = prop.get(t)
    if t in ("title", "rich_text"):
        return "".join(x.get("plain_text", "") for x in (v or []))
    if t == "select":
        return (v or {}).get("name")
    if t == "date":
        return (v or {}).get("start")
    return v


def consulta(db, corpo=None, uma_pagina=False):
    corpo = dict(corpo or {})
    res = []
    while True:
        r = notion("POST", "databases/%s/query" % db, corpo)
        res += r.get("results", [])
        if uma_pagina or not r.get("has_more"):
            return res
        corpo["start_cursor"] = r["next_cursor"]


# ---------------------------------------------------------------- envios ao Notion
def bloco_par(texto):
    return {"object": "block", "type": "paragraph", "paragraph": {"rich_text": rt(texto)}}


def blocos_codigo(texto):
    pedacos = partes_utf16(texto.replace("\x00", ""), 1900)
    return [{"object": "block", "type": "code",
             "code": {"language": "plain text", "rich_text": [{"type": "text", "text": {"content": p}} for p in pedacos[i:i + 100]]}}
            for i in range(0, len(pedacos), 100)]


def sobe_arquivo(nome, dados, mime):
    up = notion("POST", "file_uploads", {"filename": nome, "content_type": mime})
    limite = "----rocketo" + uuid.uuid4().hex
    corpo = (("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\nContent-Type: %s\r\n\r\n"
              % (limite, nome, mime)).encode("utf-8") + dados + ("\r\n--%s--\r\n" % limite).encode("ascii"))
    url = up.get("upload_url") or "https://api.notion.com/v1/file_uploads/%s/send" % up["id"]
    notion("POST", url, dados=corpo, cab_extra={"Content-Type": "multipart/form-data; boundary=" + limite})
    return up["id"]


def cria_envio(tipo, descricao, texto=None, imagens=None, caminho="", tamanho=None):
    """Uma pagina na tabela Envios: descricao + texto em blocos de codigo + imagens."""
    blocos = [bloco_par(descricao)]
    if texto is not None:
        blocos += blocos_codigo(texto) if texto else [bloco_par("(arquivo vazio)")]
    for nome, dados, mime in imagens or []:
        try:
            fid = sobe_arquivo(nome, dados, mime)
            blocos.append({"object": "block", "type": "image",
                           "image": {"type": "file_upload", "file_upload": {"id": fid}, "caption": rt(nome)}})
        except Exception as e:
            blocos.append(bloco_par("nao subiu %s: %s" % (nome, str(e)[:200])))
    props = {"Nome": {"title": rt("%s %s" % (tipo, datetime.datetime.now().strftime("%d/%m %H:%M")))},
             "Tipo": {"select": {"name": tipo[:90]}},
             "Quando": {"date": {"start": agora_iso()}},
             "Arquivo": {"rich_text": rt(caminho)}}
    if tamanho is not None:
        props["Tamanho"] = {"number": tamanho}
    # grupos de ate 90 blocos e ~120 mil letras por pedido
    grupos, cur, n = [], [], 0
    for b in blocos:
        t = len(json.dumps(b, ensure_ascii=False))
        if cur and (len(cur) >= 90 or n + t > 120_000):
            grupos.append(cur)
            cur, n = [], 0
        cur.append(b)
        n += t
    if cur:
        grupos.append(cur)
    pag = notion("POST", "pages", {"parent": {"database_id": CFG["ids"]["envios"]}, "properties": props,
                                   "children": grupos[0]})
    for g in grupos[1:]:
        notion("PATCH", "blocks/%s/children" % pag["id"], {"children": g})
    return pag["id"]


def ler_trecho(caminho, inicio, fim):
    with open(caminho, "rb") as f:
        cab = f.read(4)
        utf16 = cab[:2] == b"\xff\xfe"
        if utf16 and inicio % 2:
            inicio += 1
        f.seek(inicio)
        dados = f.read(max(0, fim - inicio))
    if utf16:
        txt = dados.decode("utf-16-le", "replace")
    else:
        try:
            txt = dados.decode("utf-8")
        except UnicodeDecodeError:
            txt = dados.decode("utf-8", "replace") if dados.count(b"\xef\xbf\xbd") or b"\xc3" in dados else dados.decode("cp1252", "replace")
    txt = txt.lstrip("\ufeff")
    if inicio > 0 and "\n" in txt[:2000]:
        txt = txt[txt.index("\n") + 1:]
    return txt


# itens que podem ser enviados: nome -> (pasta, arquivo, jeito)
ITENS = {
    "log_claude": ("SOLDADO", "log_claude.txt", "log"),
    "log_reserva": ("TEMP", "soldado_log_claude.txt", "log"),
    "log_ciclo": ("SOLDADO", "log_ciclo.txt", "log"),
    "log_vento": ("VENTO", "log_vento.txt", "log"),
    "log_atualizador": ("APP", "log.txt", "log"),
    "posicoes": ("SOLDADO", "posicoes.ini", "inteiro"),
    "placar": ("SOLDADO", "placar.csv", "inteiro"),
    "moldes120": ("SOLDADO", "moldes120.ini", "inteiro"),
    "tiros120": ("SOLDADO", "tiros120.csv", "inteiro"),
    "soldado_vivo": ("TEMP", "soldado_vivo.txt", "inteiro"),
    "soldado_estado": ("TEMP", "soldado_estado.txt", "inteiro"),
    "status_vento": ("VENTO", "status_vento.ini", "inteiro"),
}
GRUPOS = {
    "logs": ["log_claude", "log_reserva", "log_ciclo", "log_vento", "log_atualizador"],
    "tudo": list(ITENS) + ["fotos"],
}
EXT_TEXTO = (".txt", ".ini", ".csv", ".log", ".json", ".py", ".pyw", ".ahk", ".md", ".bat")


def envia_texto(chave, caminho, jeito, kb=None, forcar=False):
    """Devolve (bytes_enviados, mensagem). 0 = nada a enviar."""
    if not caminho or not os.path.isfile(caminho):
        return 0, "%s: nao existe" % chave
    tam = os.path.getsize(caminho)
    ofs = EST.setdefault("ofs", {})
    maxb = int(REMOTA.get("log_kb_max", 300)) * 1024
    if jeito == "log":
        ate = ofs.get(chave, {}).get("ate")
        ini_b = int(kb or REMOTA.get("log_kb_inicial", 60)) * 1024
        if kb:
            inicio = max(0, tam - kb * 1024)
        elif ate is None or ate > tam:
            inicio = max(0, tam - ini_b)
        else:
            inicio = ate
        if inicio >= tam:
            if not forcar:
                return 0, "%s: nada novo" % chave
            inicio = max(0, tam - ini_b)
        cortado = tam - inicio > maxb
        if cortado:
            inicio = tam - maxb
        texto = ler_trecho(caminho, inicio, tam)
        desc = "%s | bytes %d a %d de %d%s" % (caminho, inicio, tam, tam,
                                               " (cortado: so o fim)" if cortado else "")
        cria_envio(chave, desc, texto, caminho=caminho, tamanho=tam)
        ofs[chave] = {"ate": tam}
        return tam - inicio, "%s %d KB" % (chave, max(1, (tam - inicio) // 1024))
    # inteiro
    with open(caminho, "rb") as f:
        dados = f.read()
    h = hashlib.sha1(dados).hexdigest()
    if not forcar and ofs.get(chave, {}).get("sha") == h:
        return 0, "%s: igual" % chave
    inicio = max(0, len(dados) - maxb)
    texto = ler_trecho(caminho, inicio, len(dados))
    cria_envio(chave, "%s | %d bytes%s" % (caminho, len(dados), " (so o fim)" if inicio else ""),
               texto, caminho=caminho, tamanho=len(dados))
    ofs[chave] = {"sha": h}
    return len(dados) - inicio, "%s %d KB" % (chave, max(1, (len(dados) - inicio) // 1024))


def jpeg_de(caminho_png=None, tela=False, largura=1600, qualidade=72):
    """Usa o System.Drawing do Windows (PowerShell) para fazer um JPEG leve. Devolve bytes ou None."""
    if not WIN:
        return None
    saida = os.path.join(TEMP, "rocketo_%s.jpg" % uuid.uuid4().hex[:8])
    if tela:
        origem = ("Add-Type -AssemblyName System.Windows.Forms; $r=[System.Windows.Forms.SystemInformation]::VirtualScreen; "
                  "$img=New-Object System.Drawing.Bitmap $r.Width,$r.Height; $g0=[System.Drawing.Graphics]::FromImage($img); "
                  "$g0.CopyFromScreen($r.Left,$r.Top,0,0,$img.Size); $g0.Dispose();")
    else:
        origem = "$img=[System.Drawing.Image]::FromFile('%s');" % caminho_png.replace("'", "''")
    script = ("$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Drawing; " + origem +
              "$w=$img.Width; $h=$img.Height; if ($w -gt %d) { $h=[int]($h*%d/$w); $w=%d }; "
              "$b=New-Object System.Drawing.Bitmap $w,$h; $g=[System.Drawing.Graphics]::FromImage($b); "
              "$g.InterpolationMode='HighQualityBicubic'; $g.DrawImage($img,0,0,$w,$h); $g.Dispose(); $img.Dispose(); "
              "$enc=[System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | Where-Object { $_.MimeType -eq 'image/jpeg' }; "
              "$p=New-Object System.Drawing.Imaging.EncoderParameters 1; "
              "$p.Param[0]=New-Object System.Drawing.Imaging.EncoderParameter ([System.Drawing.Imaging.Encoder]::Quality),([long]%d); "
              "$b.Save('%s',$enc,$p); $b.Dispose()") % (largura, largura, largura, qualidade, saida.replace("'", "''"))
    try:
        powershell(script, 60)
        with open(saida, "rb") as f:
            return f.read()
    except Exception as e:
        log("jpeg falhou: %s" % e)
        return None
    finally:
        try:
            os.remove(saida)
        except OSError:
            pass


def envia_fotos(n=None, primeira=False, todas=False):
    p = pastas()
    if not p["SOLDADO"]:
        return 0, "fotos: sem pasta do soldado"
    pasta = os.path.join(p["SOLDADO"], "fotos_alt")
    if not os.path.isdir(pasta):
        return 0, "fotos: sem pasta fotos_alt"
    arqs = [os.path.join(pasta, x) for x in os.listdir(pasta) if x.lower().endswith((".png", ".jpg", ".jpeg", ".bmp"))]
    arqs.sort(key=lambda x: os.path.getmtime(x))
    vistos = set(EST.setdefault("fotos_enviadas", []))
    marca = lambda x: "%s|%d" % (os.path.basename(x), os.path.getsize(x))
    novas = [a for a in arqs if todas or marca(a) not in vistos]
    n = int(n or (REMOTA.get("fotos_primeira", 3) if primeira else REMOTA.get("fotos_max", 8)))
    escolhidas = novas[-n:] if n > 0 else []
    imgs, total = [], 0
    for a in escolhidas:
        with open(a, "rb") as f:
            dados = f.read()
        nome, mime = os.path.basename(a), "image/png"
        if a.lower().endswith((".jpg", ".jpeg")):
            mime = "image/jpeg"
        elif a.lower().endswith(".bmp") or len(dados) > 4_900_000:
            j = jpeg_de(a, largura=2560, qualidade=88)
            if not j:
                continue
            dados, nome, mime = j, nome.rsplit(".", 1)[0] + ".jpg", "image/jpeg"
        imgs.append((nome, dados, mime))
        total += len(dados)
    if imgs:
        cria_envio("fotos", "%d foto(s) de %s (sobram %d sem enviar)" % (len(imgs), pasta, len(novas) - len(imgs)),
                   imagens=imgs, caminho=pasta, tamanho=total)
    for a in (arqs if primeira else escolhidas):
        vistos.add(marca(a))
    EST["fotos_enviadas"] = sorted(vistos)[-500:]
    return total, "fotos %d" % len(imgs)


def envia_tela():
    j = jpeg_de(tela=True)
    if not j:
        return 0, "tela: nao consegui"
    cria_envio("tela", "print da tela inteira (JPEG)", imagens=[("tela.jpg", j, "image/jpeg")], tamanho=len(j))
    return len(j), "tela %d KB" % (len(j) // 1024)


def envia_itens(texto_itens, forcar=False, primeira=False):
    """'tudo', 'logs', 'log_claude=200', 'fotos=5', 'tela', 'arquivo:{SOLDADO}\\x.ini'. Devolve (bytes, [msgs], [erros])."""
    p = pastas()
    pedidos = []
    for tok in re.split(r"[,;\s]+", (texto_itens or "").strip()):
        if not tok:
            continue
        nome, _, arg = tok.partition("=")
        nome = nome.strip()
        if nome in GRUPOS:
            pedidos += [(x, "", False) for x in GRUPOS[nome]]
        else:
            pedidos.append((nome, arg.strip(), True))
    feitos, total, msgs, erros = set(), 0, [], []
    for nome, arg, explicito in pedidos:
        if nome in feitos:
            continue
        feitos.add(nome)
        try:
            if nome in ITENS:
                base, arq, jeito = ITENS[nome]
                cam = os.path.join(p[base], arq) if p.get(base) else None
                b, m = envia_texto(nome, cam, jeito, kb=int(arg) if arg.isdigit() else None, forcar=forcar)
            elif nome in ("fotos", "fotos_todas"):
                b, m = envia_fotos(int(arg) if arg.isdigit() else None, primeira=primeira, todas=(nome == "fotos_todas"))
            elif nome == "tela":
                b, m = envia_tela()
            elif nome.startswith("arquivo:"):
                cam = resolve(nome[len("arquivo:"):])
                if not cam.lower().endswith(EXT_TEXTO):
                    raise ValueError("so arquivo de texto")
                b, m = envia_texto("arquivo " + os.path.basename(cam), cam, "inteiro", forcar=True)
            else:
                b, m = 0, "%s: nao conheco" % nome
            total += b
            if b:
                msgs.append(m)
            elif explicito and not m.endswith(("nada novo", "igual")):
                erros.append(m)
        except Exception as e:
            erros.append("%s: %s" % (nome, str(e)[:150]))
            erro("envio %s: %s" % (nome, e))
    salva_est()
    return total, msgs, erros


# ---------------------------------------------------------------- versoes
def ler_ruins():
    r = ler_json(os.path.join(APP, "ruins.json"), {})
    r.update(EST.get("ruins", {}))
    return r


def marca_ruim(nome, versao, motivo):
    EST.setdefault("ruins", {})[nome] = versao
    erro("%s v%s recusada: %s" % (nome, versao, motivo))
    EST.setdefault("pendentes", {}).pop(nome, None)
    salva_est()


def prepara(nome, linha):
    pr = linha["properties"]
    if (val(pr.get("Aparelho")) or "pc").strip().lower() != "pc":
        return
    versao = int(val(pr.get("Versao")) or 0)
    inst = VERSAO if nome == "atualizador" else int(EST.setdefault("instalados", {}).get(nome, 0))
    if versao <= inst or ler_ruins().get(nome) == versao:
        return
    pend = EST.setdefault("pendentes", {})
    if pend.get(nome, {}).get("versao") == versao:
        return
    arquivo = (val(pr.get("Arquivo")) or "").strip()
    sha = (val(pr.get("SHA256")) or "").strip().lower()
    destino = (val(pr.get("Destino")) or "").strip()
    checar = (val(pr.get("Checar")) or "nenhum").strip()
    depois = (val(pr.get("Depois")) or "nada").strip()
    if not re.fullmatch(r"[0-9a-f]{8,64}\.bin", arquivo):
        return marca_ruim(nome, versao, "nome de arquivo estranho")
    cam = resolve(destino)
    falhas = EST.setdefault("falhas", {})
    chave_f = "%s:%d" % (nome, versao)
    try:
        dados = http("GET", CFG["raw"] + arquivo, tempo=90)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            falhas[chave_f] = falhas.get(chave_f, 0) + 1
            if falhas[chave_f] > 30:
                marca_ruim(nome, versao, "arquivo nao aparece no canal")
            raise RuntimeError("%s ainda nao esta no canal" % arquivo)
        raise
    try:
        claro = abrir_msd2(dados, bytes.fromhex(CFG["chave"]))
        if hashlib.sha256(claro).hexdigest() != sha:
            raise ValueError("SHA-256 nao confere")
        tipo = (val(pr.get("Tipo")) or "arquivo").strip()
        if tipo == "pacote":
            confere_pacote(claro)
        elif checar == "py":
            compile(claro.decode("utf-8"), os.path.basename(cam), "exec")
    except Exception as e:
        return marca_ruim(nome, versao, str(e))
    os.makedirs(os.path.join(APP, "baixados"), exist_ok=True)
    local = os.path.join(APP, "baixados", "%s.v%d" % (nome, versao))
    with open(local, "wb") as f:
        f.write(claro)
    pend[nome] = {"versao": versao, "local": local, "destino": destino, "checar": checar, "depois": depois,
                  "tipo": tipo, "abrir": (val(pr.get("Abrir")) or "").strip(), "atalho": (val(pr.get("Atalho")) or "").strip(),
                  "processo": (val(pr.get("Processo")) or "").strip(), "notas": (val(pr.get("Notas")) or "")[:200]}
    log("baixei %s v%d (%d bytes)" % (nome, versao, len(claro)))
    salva_est()


def soldado_parado(pasta_soldado):
    if not processo_existe("AutoHotkey64.exe"):
        return True, False
    est = os.path.join(TEMP, "soldado_estado.txt")
    if os.path.isfile(est):
        try:
            with open(est, "r", encoding="utf-8", errors="replace") as f:
                kv = dict(l.strip().split("=", 1) for l in f if "=" in l)
            return kv.get("rodando", "1").strip() == "0", False
        except Exception:
            return False, False
    # versao antiga (v51) nao grava o estado nem se recarrega: troca e reabre, mas so com o jogo fechado
    if processo_existe("War-Win64-Shipping.exe"):
        return False, False
    return True, True


_ahk_ok_atual = {}


def valida_ahk(p_soldado, novos):
    """novos = {nome_do_arquivo: caminho_local}. Testa o AutoHotkey64.ahk com os arquivos novos juntos."""
    exe = os.path.join(p_soldado, "AutoHotkey64.exe")
    if not WIN or not os.path.isfile(exe):
        return True, "sem AutoHotkey para testar"
    vdir = os.path.join(p_soldado, "_validar_atualizador")
    os.makedirs(vdir, exist_ok=True)
    for x in os.listdir(vdir):
        try:
            os.remove(os.path.join(vdir, x))
        except OSError:
            pass
    for arq in ("AutoHotkey64.ahk", "arti120.ahk"):
        src = novos.get(arq) or os.path.join(p_soldado, arq)
        if os.path.isfile(src):
            shutil.copyfile(src, os.path.join(vdir, arq))
    for arq, src in novos.items():
        shutil.copyfile(src, os.path.join(vdir, arq))

    def testa(principal):
        r = roda([exe, "/ErrorStdOut", "/Validate", principal], 60)
        saida = (r.stdout + r.stderr).decode("utf-8", "replace").strip()
        return r.returncode == 0, saida

    ok, saida = testa(os.path.join(vdir, "AutoHotkey64.ahk"))
    if ok:
        return True, "ok"
    # o teste funciona nesta versao do AutoHotkey? confere o arquivo atual (que sabemos que abre)
    if "atual" not in _ahk_ok_atual:
        _ahk_ok_atual["atual"] = testa(os.path.join(p_soldado, "AutoHotkey64.ahk"))[0]
    if not _ahk_ok_atual["atual"]:
        return True, "o teste do AutoHotkey nao funciona aqui; troquei sem testar"
    return False, saida[:300]


def troca(cam, local, nome, versao_velha):
    gdir = os.path.join(APP, "guardados")
    os.makedirs(gdir, exist_ok=True)
    if os.path.exists(cam):
        shutil.copy2(cam, os.path.join(gdir, "%s.%s.v%s" % (os.path.basename(cam), carimbo(), versao_velha)))
    tmp = cam + ".novo"
    shutil.copyfile(local, tmp)
    os.replace(tmp, cam)


def reabre_vento(p):
    if not WIN:
        return "teste"
    r = powershell("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*vento_painel*' } | "
                   "ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force -ErrorAction Stop; 'parei' } catch { 'admin' } }", 60)
    saida = r.stdout.decode("utf-8", "replace")
    if "admin" in saida:
        return "o painel do vento roda como administrador: feche e abra o painel"
    if "parei" in saida:
        time.sleep(2)
        bat = os.path.join(p["VENTO"], "ABRIR_VENTO.bat")
        subprocess.Popen(["cmd", "/c", bat], cwd=p["VENTO"], creationflags=SEM_JANELA)
        return "painel do vento reaberto"
    return "painel do vento estava fechado"


def confere_pacote(dados):
    z = zipfile.ZipFile(io.BytesIO(dados))
    for n in z.namelist():
        partes = n.replace("\\", "/").split("/")
        if n.startswith(("/", "\\")) or ":" in n or ".." in partes:
            raise ValueError("nome ruim no pacote: %r" % n)
        if n.lower().endswith((".py", ".pyw")):
            compile(z.read(n).decode("utf-8"), n, "exec")
    return z


def pasta_do(it):
    cam = resolve(it["destino"])
    return cam if it.get("tipo") == "pacote" else os.path.dirname(cam)


def instala_pacote(nome, it):
    pasta = resolve(it["destino"])
    os.makedirs(pasta, exist_ok=True)
    gdir = os.path.join(APP, "guardados", nome, carimbo())
    with open(it["local"], "rb") as f:
        z = confere_pacote(f.read())
    for info in z.infolist():
        if info.is_dir():
            continue
        rel = [x for x in info.filename.replace("\\", "/").split("/") if x]
        alvo = os.path.join(pasta, *rel)
        os.makedirs(os.path.dirname(alvo), exist_ok=True)
        if os.path.exists(alvo):
            os.makedirs(os.path.dirname(os.path.join(gdir, *rel)), exist_ok=True)
            shutil.copy2(alvo, os.path.join(gdir, *rel))
        with open(alvo + ".novo", "wb") as f:
            f.write(z.read(info))
        os.replace(alvo + ".novo", alvo)


def comando(it):
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    trocas = dict(pastas())
    trocas.update({"PASTA": pasta_do(it), "PYTHONW": pyw if os.path.exists(pyw) else sys.executable,
                   "PYTHON": sys.executable.replace("pythonw.exe", "python.exe")})
    return re.sub(r"\{([A-Z][A-Z0-9_]{1,30})\}", lambda m: trocas.get(m.group(1)) or m.group(0), it.get("abrir", ""))


def para_processos(trecho):
    """Fecha os processos cuja linha de comando tem o trecho (minimo 4 letras). Devolve quantos."""
    if len(trecho) < 4 or not WIN:
        return 0
    t = trecho.replace("'", "''").replace("[", "`[").replace("]", "`]")
    r = powershell("$n=0; Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne %d -and $_.CommandLine -like '*%s*' } | "
                   "ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force -ErrorAction Stop; $n++ } catch {} }; $n"
                   % (os.getpid(), t), 60)
    try:
        return int(r.stdout.decode("ascii", "replace").strip().splitlines()[-1])
    except Exception:
        return 0


def abre(it):
    cmd = comando(it)
    if not cmd:
        return
    log("abrindo: %s" % cmd[:200])
    if WIN:
        subprocess.Popen(cmd, cwd=pasta_do(it), close_fds=True, creationflags=0x00000008 | 0x00000200)


def cria_atalho(nome, it):
    """Atalho 'Nome' na area de trabalho; 'Nome|inicio' tambem em Inicializar."""
    if not WIN:
        return
    rotulo, _, onde = it["atalho"].partition("|")
    rotulo = re.sub(r'[\\/:*?"<>|]', "", rotulo).strip() or nome
    cmd = comando(it).strip()
    if cmd.startswith('"'):
        alvo, _, resto = cmd[1:].partition('"')
    else:
        alvo, _, resto = cmd.partition(" ")
    q = lambda x: x.replace("'", "''")
    linhas = ["$w = New-Object -ComObject WScript.Shell",
              "function A($c) { $s = $w.CreateShortcut($c); $s.TargetPath = '%s'; $s.Arguments = '%s'; "
              "$s.WorkingDirectory = '%s'; $s.Save() }" % (q(alvo), q(resto.strip()), q(pasta_do(it))),
              "A (Join-Path ([Environment]::GetFolderPath('Desktop')) '%s.lnk')" % q(rotulo)]
    if "inicio" in onde:
        linhas.append("A (Join-Path ([Environment]::GetFolderPath('Startup')) '%s.lnk')" % q(rotulo))
    powershell("\n".join(linhas), 60)
    log("atalho criado: %s" % rotulo)


INICIO_PS = r"""
$w = New-Object -ComObject WScript.Shell
$c = Join-Path ([Environment]::GetFolderPath('Startup')) 'Rocketo Atualizador.lnk'
$alvo = '@PYW@'
$arg = '"@APP@\lancador.pyw"'
$r = 'ok'
if (Test-Path -LiteralPath $c) {
  $s = $w.CreateShortcut($c)
  if ($s.TargetPath -ne $alvo -or $s.Arguments -ne $arg) { $r = 'corrigido' }
} else { $r = 'criado' }
if ($r -ne 'ok') {
  $s = $w.CreateShortcut($c); $s.TargetPath = $alvo; $s.Arguments = $arg
  $s.WorkingDirectory = '@APP@'; $s.Description = 'Atualizador do Rocketo'; $s.Save()
}
$k = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder'
try {
  $v = (Get-ItemProperty -LiteralPath $k -Name 'Rocketo Atualizador.lnk' -ErrorAction Stop).'Rocketo Atualizador.lnk'
  if (($v[0] -band 1) -eq 1) {
    Set-ItemProperty -LiteralPath $k -Name 'Rocketo Atualizador.lnk' -Value ([byte[]](2,0,0,0,0,0,0,0,0,0,0,0))
    $r = $r + '+religado'
  }
} catch {}
if (Test-Path -LiteralPath $c) { Write-Output $r } else { Write-Output 'falhou' }
"""


def garante_inicio():
    """Abre com o Windows: confere o atalho em Inicializar; recria se sumiu ou mudou e religa se foi desligado
    no Gerenciador de Tarefas (aba Aplicativos de inicializacao). Guarda o resultado para o estado."""
    if not WIN:
        return
    try:
        import ctypes
        ctypes.windll.kernel32.GetTickCount64.restype = ctypes.c_ulonglong
        desde_boot = int(ctypes.windll.kernel32.GetTickCount64() // 1000)
    except Exception:
        desde_boot = -1
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    q = lambda x: x.replace("'", "''")
    try:
        r = powershell(INICIO_PS.replace("@PYW@", q(pyw)).replace("@APP@", q(APP)), 60)
        res = (r.stdout.decode("cp850", "replace").strip().splitlines() or ["sem resposta"])[-1]
        if r.returncode != 0 and res == "sem resposta":
            res = "erro: " + r.stderr.decode("cp850", "replace").strip()[:200]
    except Exception as e:
        res = "erro: %s" % e
    if "ligou_boot_s" not in EST.get("_sessao", {}):
        EST.setdefault("_sessao", {})["ligou_boot_s"] = desde_boot
    ini = {"atalho": res, "quando": datetime.datetime.now().strftime("%d/%m %H:%M"),
           "ligou_min_depois_do_windows": round(EST["_sessao"]["ligou_boot_s"] / 60, 1) if desde_boot >= 0 else None}
    if res != "ok" or not EST["_sessao"].get("logou"):
        EST["_sessao"]["logou"] = True
        log("abre com o Windows: %s (ligou %s min depois do Windows)" % (res, ini["ligou_min_depois_do_windows"]))
    EST["inicio_windows"] = ini
    salva_est()


def aplica_pendentes():
    pend = EST.get("pendentes") or {}
    if not pend:
        return
    p = pastas()
    mudou = False
    # o proprio atualizador: o lancador troca e reabre
    if "atualizador" in pend:
        it = pend["atualizador"]
        shutil.copyfile(it["local"], os.path.join(APP, "atualizador_novo.py"))
        log("versao nova do atualizador (v%d): reiniciando" % it["versao"])
        del pend["atualizador"]
        salva_est()
        if not TESTE:
            sys.exit(10)
        return
    ahk = {n: it for n, it in pend.items() if it["destino"].startswith("{SOLDADO}")}
    if ahk:
        parado, reabrir = soldado_parado(p["SOLDADO"])
        if parado:
            novos = {os.path.basename(resolve(it["destino"])): it["local"]
                     for it in ahk.values() if it["checar"] == "ahk"}
            ok, msg = valida_ahk(p["SOLDADO"], novos) if novos else (True, "")
            if not ok:
                for n, it in ahk.items():
                    if it["checar"] == "ahk":
                        marca_ruim(n, it["versao"], "AutoHotkey nao abre: " + msg)
            else:
                for n, it in list(ahk.items()):
                    try:
                        troca(resolve(it["destino"]), it["local"], n, EST["instalados"].get(n, 0))
                        EST["instalados"][n] = it["versao"]
                        EST.setdefault("historico", []).append("%s %s v%d" % (datetime.datetime.now().strftime("%d/%m %H:%M"), n, it["versao"]))
                        del pend[n]
                        mudou = True
                        log("instalei %s v%d" % (n, it["versao"]))
                    except Exception as e:
                        erro("troca %s: %s" % (n, e))
                if mudou and reabrir and WIN:
                    exe = os.path.join(p["SOLDADO"], "AutoHotkey64.exe")
                    subprocess.Popen([exe, "/restart", os.path.join(p["SOLDADO"], "AutoHotkey64.ahk")],
                                     cwd=p["SOLDADO"], creationflags=SEM_JANELA)
                    log("soldado antigo reaberto com a versao nova")
    for n, it in list(pend.items()):
        if it["destino"].startswith("{SOLDADO}"):
            continue
        try:
            velha = EST["instalados"].get(n, 0)
            parou = 0
            if it.get("depois") in ("reabrir", "abrir") and it.get("processo"):
                parou = para_processos(it["processo"])
            if it.get("tipo") == "pacote":
                instala_pacote(n, it)
            else:
                troca(resolve(it["destino"]), it["local"], n, velha)
            if not velha and it.get("atalho") and it.get("abrir"):
                cria_atalho(n, it)
            if it.get("abrir") and (it.get("depois") == "abrir" or (it.get("depois") == "reabrir" and parou)):
                abre(it)
            EST["instalados"][n] = it["versao"]
            EST.setdefault("historico", []).append("%s %s v%d" % (datetime.datetime.now().strftime("%d/%m %H:%M"), n, it["versao"]))
            del pend[n]
            mudou = True
            log("instalei %s v%d" % (n, it["versao"]))
            if it["depois"] == "reabrir_vento":
                EST["vento_msg"] = reabre_vento(p)
        except Exception as e:
            erro("troca %s: %s" % (n, e))
    EST["historico"] = EST.get("historico", [])[-20:]
    if mudou:
        salva_est()


# ---------------------------------------------------------------- Notion: sinal, versoes, pedidos, estado
_conexao = [None]


def le_sinal():
    """Le so o numero do sinal, numa conexao que fica aberta (gasta menos internet no modo de 5 s)."""
    import http.client
    caminho = "/v1/pages/%s/properties/%s" % (CFG["ids"]["sinal"], CFG["prop_versao"])
    cab = {"Authorization": "Bearer " + CFG["notion"], "Notion-Version": NOTION_VER}
    for t in range(2):
        try:
            if _conexao[0] is None:
                _conexao[0] = http.client.HTTPSConnection("api.notion.com", timeout=30, context=_CTX)
            _conexao[0].request("GET", caminho, headers=cab)
            r = _conexao[0].getresponse()
            corpo = r.read()
            if r.status != 200:
                raise RuntimeError("Notion %s no sinal: %s" % (r.status, corpo[:200].decode("utf-8", "replace")))
            return json.loads(corpo.decode("utf-8")).get("number")
        except (OSError, http.client.HTTPException):
            try:
                _conexao[0].close()
            except Exception:
                pass
            _conexao[0] = None
            if t:
                raise


def ocioso_s():
    """Segundos sem teclado e mouse no Windows (0 fora do Windows)."""
    if not WIN:
        return float(os.environ.get("ROCKETO_OCIOSO_S", "0"))
    try:
        import ctypes

        class LII(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
        lii = LII()
        lii.cbSize = ctypes.sizeof(LII)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return 0.0
        return ((ctypes.windll.kernel32.GetTickCount() - lii.dwTime) & 0xFFFFFFFF) / 1000.0
    except Exception:
        return 0.0


def intervalo_agora():
    """5 s enquanto chegam versoes ou pedidos (trabalho em curso), 60 s normal, 5 min com o PC parado."""
    agora = time.time()
    if agora < EST.get("rapido_ate", 0):
        return max(3, int(REMOTA.get("intervalo_rapido_s", 5))), "rapido"
    if ocioso_s() > float(REMOTA.get("ocioso_min", 10)) * 60:
        return max(5, int(REMOTA.get("intervalo_ocioso_s", 300))), "parado"
    return max(5, int(REMOTA.get("intervalo_s", 60))), "normal"


def modo_rapido():
    EST["rapido_ate"] = time.time() + float(REMOTA.get("rapido_min", 30)) * 60


def checa(forcar=False):
    s = le_sinal()
    if not forcar and s == EST.get("sinal") and not EST.get("repetir"):
        return
    if s != EST.get("sinal") and EST.get("sinal") is not None:
        modo_rapido()   # chegou versao ou pedido: tem alguem trabalhando, olha a cada 5 s por um tempo
    linhas = {}
    for l in consulta(CFG["ids"]["versoes"]):
        nome = (val(l["properties"].get("Nome")) or "").strip()
        if nome:
            linhas[nome] = l
    if "config" in linhas:
        try:
            REMOTA.clear()
            REMOTA.update(PADRAO)
            REMOTA.update(json.loads(val(linhas["config"]["properties"].get("Notas")) or "{}"))
        except Exception as e:
            erro("config do Notion invalida: %s" % e)
    falhou = False
    for nome, l in linhas.items():
        if nome in ("sinal", "config", "estado") or not re.fullmatch(r"[a-z0-9_]{1,30}", nome):
            continue
        try:
            prepara(nome, l)
        except Exception as e:
            falhou = True
            erro("versao %s: %s" % (nome, e))
    try:
        atende_pedidos()
    except Exception as e:
        falhou = True
        erro("pedidos: %s" % e)
    EST["repetir"] = falhou
    EST["sinal"] = s
    EST["checado"] = agora_iso()
    salva_est()


def atende_pedidos():
    linhas = consulta(CFG["ids"]["pedidos"], {"filter": {"property": "Status", "select": {"equals": "Pendente"}}})
    for l in linhas:
        itens = val(l["properties"].get("Pedido")) or ""
        total, msgs, erros = envia_itens(itens, forcar=True)
        resp = "%s | %.1f KB | %s%s" % (datetime.datetime.now().strftime("%d/%m %H:%M"), total / 1024.0,
                                      ", ".join(msgs) or "nada", (" | ERROS: " + "; ".join(erros)) if erros else "")
        notion("PATCH", "pages/%s" % l["id"], {"properties": {
            "Status": {"select": {"name": "Feito"}}, "Resposta": {"rich_text": rt(resp)}}})
        log("pedido '%s': %s" % (itens, resp))


def publica_estado(forcar=False):
    est = {"app": VERSAO, "instalados": EST.get("instalados", {}),
           "pendentes": {n: it["versao"] for n, it in (EST.get("pendentes") or {}).items()},
           "pastas": EST.get("pastas", {}), "erros": EST.get("erros", [])[-5:],
           "historico": EST.get("historico", [])[-5:], "vento": EST.get("vento_msg", ""),
           "python": sys.version.split()[0], "modo": EST.get("modo", ""), "inicio": EST.get("inicio_windows", {}),
           "config": {k: REMOTA.get(k) for k in ("intervalo_s", "intervalo_rapido_s", "intervalo_ocioso_s", "auto_min")}}
    h = hashlib.sha1(json.dumps(est, sort_keys=True).encode()).hexdigest()
    if not forcar and h == EST.get("estado_hash") and time.time() - EST.get("estado_quando", 0) < 1800:
        return
    est["visto"] = agora_iso()
    notion("PATCH", "pages/%s" % CFG["ids"]["estado"], {"properties": {
        "Notas": {"rich_text": rt(json.dumps(est, ensure_ascii=False))},
        "Data": {"date": {"start": agora_iso()}}}})
    EST["estado_hash"] = h
    EST["estado_quando"] = time.time()
    salva_est()


# ---------------------------------------------------------------- arquivos de sinal no disco
def grava_vivo():
    try:
        with open(os.path.join(TEMP, "atualizador_vivo.txt"), "w", encoding="ascii") as f:
            f.write(carimbo() + "\n")
    except Exception:
        pass


def pega_flag(caminho):
    if caminho and os.path.isfile(caminho):
        try:
            with open(caminho, "r", encoding="utf-8", errors="replace") as f:
                conteudo = f.read().strip()
            os.remove(caminho)
            return conteudo or "sim"
        except OSError:
            return None
    return None


def resultado_soldado(p, ok, texto):
    if not p["SOLDADO"]:
        return
    try:
        with open(os.path.join(p["SOLDADO"], "enviar_resultado.txt"), "w", encoding="ascii", newline="\r\n") as f:
            f.write("%s\n%s\n%s\n" % ("ok" if ok else "erro", carimbo(), ascii_simples(texto)[:60]))
    except Exception as e:
        log("nao gravei enviar_resultado: %s" % e)


def envia_agora(p, motivo):
    log("enviar agora: %s" % motivo[:80])
    try:
        total, msgs, erros = envia_itens("tudo")
        n = len(msgs)
        texto = ("%d arquivo(s), %d KB" % (n, total // 1024)) if n else "nada novo para enviar"
        if erros:
            texto += ", %d erro(s)" % len(erros)
        resultado_soldado(p, not erros, texto)
    except Exception as e:
        erro("enviar agora: %s" % e)
        resultado_soldado(p, False, str(e))


# ---------------------------------------------------------------- laco principal
def carrega():
    CFG.clear()
    CFG.update(ler_json(os.path.join(APP, "config.json"), {}))
    EST.clear()
    EST.update(ler_json(os.path.join(APP, "estado_local.json"), {}))
    EST.setdefault("instalados", {})
    if not CFG.get("notion") or not CFG.get("chave"):
        raise SystemExit("config.json sem chave")


def um_so():
    if not WIN:
        return True
    import ctypes
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\RocketoAtualizadorMiolo")
    return ctypes.windll.kernel32.GetLastError() != 183


def principal(max_voltas=None):
    carrega()
    if not um_so():
        return 0
    log("atualizador v%d ligado (python %s)" % (VERSAO, sys.version.split()[0]))
    EST.pop("_sessao", None)
    t_inicio = 0.0
    t_notion = 0.0
    t_checou = 0.0
    t_auto = time.time() + 120
    t_vivo = 0.0
    t_primeiro = 0.0
    t_aplica = 0.0
    t_estado = 0.0
    voltas = 0
    while True:
        voltas += 1
        agora = time.time()
        if agora - t_vivo >= 30:
            grava_vivo()
            t_vivo = agora
        if agora - t_inicio >= 3 * 3600:
            t_inicio = agora
            try:
                garante_inicio()
            except Exception as e:
                erro("inicio com o Windows: %s" % e)
        p = pastas()
        if pega_flag(os.path.join(APP, "desligar.txt")):
            log("desligado pelo painel")
            return 0
        forcar = bool(pega_flag(os.path.join(APP, "checar_agora.txt")))
        pedido = pega_flag(os.path.join(p["SOLDADO"], "enviar_agora.txt")) if p["SOLDADO"] else None
        pedido = pedido or pega_flag(os.path.join(APP, "enviar_agora.txt"))
        if EST.get("primeiro", True) and agora >= t_primeiro:
            t_primeiro = agora + 60
            try:
                total, msgs, erros = envia_itens("tudo", primeira=True)
                log("primeiro envio: %s %s" % (msgs, erros))
                EST["primeiro"] = False
                salva_est()
            except Exception as e:
                erro("primeiro envio: %s" % e)
        if pedido:
            envia_agora(p, pedido)
        if forcar or pedido:
            modo_rapido()
        iv, modo = intervalo_agora()
        if modo != EST.get("modo"):
            EST["modo"] = modo
            log("modo %s (%d s)" % (modo, iv))
        t_notion = min(t_notion, t_checou + iv)
        if forcar or agora >= t_notion:
            try:
                checa(forcar)
            except Exception as e:
                erro("checagem: %s" % e)
            t_checou = agora
            t_notion = agora + intervalo_agora()[0]
        if EST.get("pendentes") and (agora >= t_aplica or forcar):
            t_aplica = agora + 10
            try:
                aplica_pendentes()
            except SystemExit:
                raise
            except Exception as e:
                erro("aplicar: %s" % e)
        if agora >= t_auto:
            t_auto = agora + max(5, int(REMOTA.get("auto_min", 30))) * 60
            try:
                envia_itens(",".join(REMOTA.get("auto_itens") or []))
            except Exception as e:
                erro("envio automatico: %s" % e)
        if agora >= t_estado:
            try:
                publica_estado()
                t_estado = agora + 10
            except Exception as e:
                erro("estado: %s" % e)
                t_estado = agora + 120
        if max_voltas and voltas >= max_voltas:
            return 0
        time.sleep(2)


# ---------------------------------------------------------------- painel (janela)
def painel():
    import tkinter as tk
    carrega()
    raiz = tk.Tk()
    raiz.title("Atualizador")
    raiz.geometry("560x600")
    raiz.configure(bg="#14161a")
    COR, TXT, DIM, OK, RUIM = "#14161a", "#f2f2f2", "#9aa0a6", "#4cd07d", "#ff6b6b"
    fonte = ("Segoe UI", 11)
    st = tk.Label(raiz, text="...", font=("Segoe UI", 16, "bold"), bg=COR, fg=TXT, anchor="w")
    st.pack(fill="x", padx=16, pady=(14, 2))
    det = tk.Label(raiz, text="", font=("Segoe UI", 10), bg=COR, fg=DIM, anchor="w", justify="left")
    det.pack(fill="x", padx=16)
    aviso = tk.Label(raiz, text="", font=fonte, bg=COR, fg=OK, anchor="w")
    aviso.pack(fill="x", padx=16, pady=(4, 0))

    def flag(nome, msg):
        try:
            with open(os.path.join(APP, nome), "w", encoding="ascii") as f:
                f.write(carimbo())
            aviso.config(text=msg, fg=OK)
        except Exception as e:
            aviso.config(text="erro: %s" % e, fg=RUIM)

    def religa():
        lnk = os.path.join(APP, "Atualizador.lnk")
        try:
            os.startfile(lnk)
            aviso.config(text="Ligando de novo...", fg=OK)
        except Exception as e:
            aviso.config(text="erro: %s" % e, fg=RUIM)

    linha = tk.Frame(raiz, bg=COR)
    linha.pack(fill="x", padx=16, pady=10)
    estilo = dict(font=("Segoe UI", 11, "bold"), bg="#2b6cb0", fg="white", activebackground="#3182ce",
                  relief="flat", padx=12, pady=6, cursor="hand2")
    tk.Button(linha, text="Checar agora", command=lambda: flag("checar_agora.txt", "Checando no proximo instante."), **estilo).pack(side="left")
    tk.Button(linha, text="Enviar tudo ao Claude", command=lambda: flag("enviar_agora.txt", "Enviando os logs e as fotos novas."), **estilo).pack(side="left", padx=8)
    bt_religa = tk.Button(linha, text="Ligar", command=religa, **dict(estilo, bg="#2f855a"))

    tk.Label(raiz, text="Recado ao Claude", font=("Segoe UI", 12, "bold"), bg=COR, fg=TXT, anchor="w").pack(fill="x", padx=16, pady=(8, 2))
    caixa = tk.Text(raiz, height=4, font=fonte, bg="#22252b", fg=TXT, insertbackground=TXT, relief="flat", wrap="word")
    caixa.pack(fill="x", padx=16)
    lista = tk.Text(raiz, font=("Segoe UI", 10), bg="#1b1e23", fg=TXT, relief="flat", wrap="word", state="disabled")
    resultado = {"recados": None, "msg": None}

    def busca_recados():
        try:
            ls = consulta(CFG["ids"]["recados"], {"sorts": [{"timestamp": "created_time", "direction": "descending"}], "page_size": 10}, uma_pagina=True)
            resultado["recados"] = ls[:10]
        except Exception as e:
            resultado["msg"] = ("Sem internet ou Notion fora: %s" % str(e)[:80], RUIM)

    def manda():
        texto = caixa.get("1.0", "end").strip()
        if not texto:
            return
        caixa.delete("1.0", "end")
        aviso.config(text="Mandando...", fg=DIM)

        def trabalho():
            try:
                notion("POST", "pages", {"parent": {"database_id": CFG["ids"]["recados"]}, "properties": {
                    "Recado": {"title": rt(texto[:1900])}, "Status": {"select": {"name": "Pendente"}},
                    "Enviado": {"date": {"start": agora_iso()}}},
                    "children": [bloco_par(texto)] if len(texto) > 1900 else []})
                resultado["msg"] = ("Recado enviado. O Claude responde aqui.", OK)
                busca_recados()
            except Exception as e:
                resultado["msg"] = ("Nao mandei: %s" % str(e)[:80], RUIM)
        threading.Thread(target=trabalho, daemon=True).start()

    tk.Button(raiz, text="Mandar recado", command=manda, **estilo).pack(anchor="w", padx=16, pady=6)
    tk.Label(raiz, text="Recados e respostas", font=("Segoe UI", 12, "bold"), bg=COR, fg=TXT, anchor="w").pack(fill="x", padx=16, pady=(6, 2))
    lista.pack(fill="both", expand=True, padx=16, pady=(0, 14))

    def mostra_recados(ls):
        lista.config(state="normal")
        lista.delete("1.0", "end")
        if not ls:
            lista.insert("end", "Nenhum recado ainda.")
        for l in ls:
            pr = l["properties"]
            quando = (val(pr.get("Enviado")) or l.get("created_time", ""))[:16].replace("T", " ")
            resp = val(pr.get("Resposta")) or ""
            lista.insert("end", "%s  %s\n" % (quando, val(pr.get("Recado")) or ""))
            lista.insert("end", ("   Claude: %s\n\n" % resp) if resp else "   (esperando resposta)\n\n")
        lista.config(state="disabled")

    def atualiza():
        est = ler_json(os.path.join(APP, "estado_local.json"), {})
        try:
            with open(os.path.join(TEMP, "atualizador_vivo.txt"), "r", encoding="ascii") as f:
                ultimo = datetime.datetime.strptime(f.read().strip(), "%Y%m%d%H%M%S")
            idade = (datetime.datetime.now() - ultimo).total_seconds()
        except Exception:
            idade = 1e9
        if idade < 90:
            st.config(text="Ligado", fg=OK)
            bt_religa.pack_forget()
        else:
            st.config(text="Parado", fg=RUIM)
            bt_religa.pack(side="left")
        inst = est.get("instalados", {})
        partes = ["atualizador v%d" % VERSAO] + ["%s v%s" % (k, v) for k, v in sorted(inst.items())]
        texto = "Versoes: " + ", ".join(partes)
        if est.get("pendentes"):
            texto += "\nEsperando o script parar para trocar: " + ", ".join(est["pendentes"])
        if est.get("checado"):
            texto += "\nUltima checagem: " + est["checado"][11:16]
        modos = {"rapido": "rapido (a cada 5 s, chegando versoes)", "normal": "normal (a cada 1 min)",
                 "parado": "PC parado (a cada 5 min)"}
        if est.get("modo"):
            texto += "   Modo: " + modos.get(est["modo"], est["modo"])
        if est.get("erros"):
            texto += "\nUltimo erro: " + est["erros"][-1][:90]
        det.config(text=texto)
        if resultado["msg"]:
            aviso.config(text=resultado["msg"][0], fg=resultado["msg"][1])
            resultado["msg"] = None
        if resultado["recados"] is not None:
            mostra_recados(resultado["recados"])
            resultado["recados"] = None
        raiz.after(1500, atualiza)

    def periodico():
        threading.Thread(target=busca_recados, daemon=True).start()
        raiz.after(60000, periodico)

    periodico()
    atualiza()
    raiz.mainloop()


if __name__ == "__main__":
    if "--painel" in sys.argv:
        painel()
        sys.exit(0)
    try:
        sys.exit(principal())
    except SystemExit:
        raise
    except Exception:
        log("caiu: " + traceback.format_exc()[-1500:])
        sys.exit(1)
