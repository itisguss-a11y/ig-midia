#!/usr/bin/env python3
"""Ferramenta do Claude para o mecanismo universal de atualizacao do Mossad (PC e celular). Roda na nuvem.

Um registro so (tabela de apps no Notion) e um comando so para publicar. PC: o Atualizador (C:\\foxhole_re\\atualizador)
baixa e troca. Celular: o app Instalador baixa do mesmo canal (m.bin); precisa da chave dele no Notion,
pagina "Chaves dos canais (Claude)" dentro de "Mossad OS".

Precisa: a chave do Notion do Mossad (esta nas preferencias dele) em ROCKETO_NOTION ou --notion,
         api.notion.com liberado no ambiente (ja esta no ambiente Default),
         e, para publicar, o repositorio itisguss-a11y/ig-midia ligado na sessao com push (git push no ramo claude/apps).

Uso:
  canal.py estado                         # o que o PC tem instalado, ultimo sinal de vida, erros
  canal.py publicar --app soldado --arquivo AutoHotkey64.ahk --versao 52 --notas "menu novo"
        apps conhecidos: soldado, arti120, vento_miolo, vento_painel, atualizador, lancador
  canal.py publicar --app pomodoro --pasta ./pomodoro --versao 3 --abrir '{PYTHONW} "{PASTA}\\pomodoro.py"' \\
        --processo pomodoro.py --depois reabrir --atalho "Pomodoro|inicio"      # app novo do PC: pacote em {APPS}\\pomodoro
  canal.py publicar --aparelho celular --apk Mentor.apk --app mentor --notas "..."   # celular, pelo Instalador
        (outro arquivo do PC: --destino "{PASTA_CONHECIDA}\\nome.ext" --checar ahk|py|nenhum --depois nada|reabrir|abrir|reabrir_vento)
  canal.py pedir "log_vento,log_claude,fotos" [--esperar 150]
        itens: tudo, logs, log_claude, log_reserva, log_ciclo, log_vento, log_atualizador, posicoes, placar,
               moldes120, tiros120, soldado_vivo, soldado_estado, status_vento, fotos[=N], fotos_todas,
               tela, log_claude=KB (fim do arquivo), arquivo:{SOLDADO}\\nome.txt
  canal.py envios [--tipo log_vento] [--n 10]
  canal.py ler --tipo log_vento | --id PAGINA [--saida PASTA]   (texto na tela; imagens na pasta)
  canal.py recados [--todos]
  canal.py responder --id PAGINA --texto "feito: ..."
  canal.py config '{"intervalo_s": 60}'
  canal.py instalador                     # remonta o INSTALAR_ATUALIZADOR.bat
  canal.py setup                          # so uma vez (ja feito em 03/12/2026)
"""
import argparse
import base64
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)                       # /mnt/project-files/atualizador
FONTE = os.path.join(RAIZ, "fonte") if os.path.isdir(os.path.join(RAIZ, "fonte")) else AQUI   # no canal: tudo na mesma pasta
REPO = "itisguss-a11y/ig-midia"
RAMO = "claude/apps"
PASTA_CANAL = "foxhole"
RAW = "https://raw.githubusercontent.com/%s/%s/%s/" % (REPO, RAMO, PASTA_CANAL)
PAI_NOTION = "3a702a9f-e7a9-815b-9a43-f3a7d2817701"    # pagina "Mossad OS"
TITULO_CONFIG = "Atualizador Foxhole - config (Claude)"
PAGINA_RAIZ = "42b02a9f-e7a9-8145-badc-d5d38a0d412c"   # "Rocketo - Atualizador do PC" (criada pelo setup em 03/12/2026)
NOTION_VER = "2022-06-28"
APPS = {
    "soldado": ("{SOLDADO}\\AutoHotkey64.ahk", "ahk", "nada"),
    "arti120": ("{SOLDADO}\\arti120.ahk", "ahk", "nada"),
    "vento_miolo": ("{VENTO}\\vento_miolo.py", "py", "reabrir_vento"),
    "vento_painel": ("{VENTO}\\vento_painel.pyw", "py", "reabrir_vento"),
    "atualizador": ("{APP}\\atualizador.py", "py", "reiniciar"),
    "lancador": ("{APP}\\lancador.pyw", "py", "nada"),
}
SEGREDOS = ("ntn_", "secret_", "sk-ant-", "ghp_", "github_pat_")
KEY = {"notion": os.environ.get("ROCKETO_NOTION") or os.environ.get("NOTION_KEY") or ""}
_CFG = {}


# ------------------------------------------------------------------ Notion
def notion(metodo, caminho, corpo=None):
    if not KEY["notion"]:
        sys.exit("falta a chave do Notion: export ROCKETO_NOTION=ntn_... (esta nas preferencias do Mossad)")
    cab = {"Authorization": "Bearer " + KEY["notion"], "Notion-Version": NOTION_VER}
    dados = None
    if corpo is not None:
        dados = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
        cab["Content-Type"] = "application/json"
    url = "https://api.notion.com/v1/" + caminho
    for t in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=dados, method=metodo, headers=cab), timeout=60) as r:
                return json.loads(r.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            txt = e.read()[:500].decode("utf-8", "replace")
            if e.code in (409, 429, 500, 502, 503, 504) and t < 3:
                time.sleep(2 * (t + 1))
                continue
            sys.exit("Notion %s em %s: %s" % (e.code, caminho[:60], txt))


def rt(s):
    s = s or ""
    return [{"type": "text", "text": {"content": s[i:i + 1900]}} for i in range(0, max(1, len(s)), 1900)][:100]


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


def filhos(bloco):
    res, cur = [], None
    while True:
        r = notion("GET", "blocks/%s/children?page_size=100%s" % (bloco, "&start_cursor=" + cur if cur else ""))
        res += r.get("results", [])
        if not r.get("has_more"):
            return res
        cur = r["next_cursor"]


def cfg():
    if _CFG:
        return _CFG
    cands = [b["id"] for b in filhos(PAGINA_RAIZ) if b["type"] == "child_page"
             and b["child_page"]["title"].strip() == TITULO_CONFIG] if PAGINA_RAIZ else []
    if not cands:
        r = notion("POST", "search", {"query": TITULO_CONFIG, "filter": {"property": "object", "value": "page"}})
        cands = [p["id"] for p in r.get("results", []) if "".join(val(v) or "" for v in p.get("properties", {}).values()
                                                                  if v.get("type") == "title").strip() == TITULO_CONFIG]
    for pid in cands:
        if True:
            p = {"id": pid}
            for b in filhos(p["id"]):
                if b["type"] == "code":
                    _CFG.update(json.loads("".join(x["plain_text"] for x in b["code"]["rich_text"])))
                    _CFG["pagina"] = p["id"]
                    return _CFG
    sys.exit("nao achei a pagina '%s' no Notion (rode setup)" % TITULO_CONFIG)


def linha_versoes(nome):
    for l in consulta(cfg()["ids"]["versoes"], {"filter": {"property": "Nome", "title": {"equals": nome}}}):
        return l
    return None


def sobe_sinal():
    s = notion("GET", "pages/%s" % cfg()["ids"]["sinal"])
    n = int(val(s["properties"]["Versao"]) or 0) + 1
    notion("PATCH", "pages/%s" % cfg()["ids"]["sinal"], {"properties": {
        "Versao": {"number": n}, "Data": {"date": {"start": agora()}}}})
    return n


def agora():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-4))).replace(microsecond=0).isoformat()


# ------------------------------------------------------------------ canal MSD2 (o mesmo do publica_pc.py)
def fechar(claro, chave):
    k_cifra = hmac.new(chave, b"cifra", "sha256").digest()
    k_selo = hmac.new(chave, b"selo", "sha256").digest()
    sorteio = secrets.token_bytes(16)
    corpo = b""
    if claro:
        fluxo = b"".join(hmac.new(k_cifra, sorteio + i.to_bytes(8, "big"), "sha256").digest()
                         for i in range((len(claro) + 31) // 32))[:len(claro)]
        corpo = (int.from_bytes(claro, "big") ^ int.from_bytes(fluxo, "big")).to_bytes(len(claro), "big")
    sem_selo = b"MSD2" + sorteio + corpo
    return sem_selo + hmac.new(k_selo, sem_selo, "sha256").digest()


REPO_DIR = os.environ.get("ROCKETO_REPO_DIR") or "/home/user/ig-midia-canal"
TRAILER = os.environ.get("ROCKETO_COMMIT_TRAILER") or "Co-Authored-By: Claude <noreply@anthropic.com>"


def git(*args, tempo=300):
    return subprocess.run(["git"] + list(args), cwd=REPO_DIR, capture_output=True, text=True, timeout=tempo)


def git_put(caminho, dados, msg):
    """Poe um arquivo no ramo claude/apps por git push (a API de escrita do GitHub e bloqueada aqui)."""
    def escreve():
        alvo = os.path.join(REPO_DIR, caminho)
        os.makedirs(os.path.dirname(alvo), exist_ok=True)
        with open(alvo, "wb") as f:
            f.write(dados)
    git_lote(escreve, msg)


def git_lote(escreve, msg):
    """Atualiza o clone, chama escreve() para mexer nos arquivos, faz commit de tudo e push. Repete se o ramo andou."""
    if not os.path.isdir(os.path.join(REPO_DIR, ".git")):
        r = subprocess.run(["git", "clone", "--depth", "1", "--branch", RAMO, "--single-branch",
                            "https://github.com/%s" % REPO, REPO_DIR], capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            sys.exit("nao clonei %s (ligue o repositorio na sessao com add_repo, push): %s" % (REPO, r.stderr[-400:]))
    for t in range(5):
        git("fetch", "--depth", "1", "origin", RAMO)
        git("reset", "--hard", "origin/" + RAMO)
        escreve()
        git("add", "-A")
        r = git("-c", "user.name=Claude", "-c", "user.email=noreply@anthropic.com", "commit", "-q", "-m", msg + "\n\n" + TRAILER)
        if r.returncode != 0:
            sys.exit("commit falhou: " + (r.stderr or r.stdout)[-300:])
        r = git("-c", "push.negotiate=true", "push", "origin", "HEAD:" + RAMO)
        if r.returncode == 0:
            return
        time.sleep(3 * (t + 1))
    sys.exit("push falhou: " + r.stderr[-400:])


# ------------------------------------------------------------------ comandos
def empacota(pasta):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for raiz, dirs, arqs in os.walk(pasta):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git", "build", "out")]
            for n in sorted(arqs):
                cam = os.path.join(raiz, n)
                rel = os.path.relpath(cam, pasta).replace(os.sep, "/")
                with open(cam, "rb") as f:
                    dados = f.read()
                if n.endswith((".py", ".pyw")):
                    compile(dados.decode("utf-8"), rel, "exec")
                z.writestr(rel, dados)
    return buf.getvalue()


def cmd_publicar(a):
    c = cfg()
    if a.aparelho == "celular":
        return publicar_celular(a)
    if not re.fullmatch(r"[a-z0-9_]{1,30}", a.app):
        sys.exit("nome de app invalido (minusculas, numeros e _)")
    if bool(a.arquivo) == bool(a.pasta):
        sys.exit("passe --arquivo (um arquivo) ou --pasta (pacote com varios)")
    tipo = "pacote" if a.pasta else "arquivo"
    padrao = APPS.get(a.app) or ((("{APPS}\\" + a.app), "nenhum", "nada") if a.pasta else (None, "nenhum", "nada"))
    destino, checar, depois = a.destino or padrao[0], a.checar or padrao[1], a.depois or padrao[2]
    if not destino:
        sys.exit("app novo de um arquivo: passe --destino \"{APPS}\\%s\\nome.ext\" (ou use --pasta)" % a.app)
    if a.pasta:
        claro = empacota(a.pasta)
        import zipfile, io
        texto = "".join(zipfile.ZipFile(io.BytesIO(claro)).read(n).decode("utf-8", "replace")
                        for n in zipfile.ZipFile(io.BytesIO(claro)).namelist())
    else:
        with open(a.arquivo, "rb") as f:
            claro = f.read()
        texto = claro.decode("utf-8", "replace")
    for s in SEGREDOS:
        if s in texto:
            sys.exit("PARADO: o arquivo tem um segredo (%s...). Tire antes de publicar." % s)
    versao = a.versao
    if not versao and a.app in ("atualizador", "lancador"):
        m = re.search(r"(?m)^VERSAO = (\d+)", texto)
        versao = int(m.group(1)) if m else None
    if not versao:
        m = re.search(r'(?m)^VERSAO_CURTA := "v(\d+)', texto)
        versao = int(m.group(1)) if m else None
    if not versao:
        sys.exit("passe --versao N")
    if checar == "py" and tipo == "arquivo":
        compile(texto, os.path.basename(a.arquivo), "exec")
    antiga = linha_versoes(a.app)
    v_antiga = int(val(antiga["properties"]["Versao"]) or 0) if antiga else 0
    if versao <= v_antiga and not a.forcar:
        sys.exit("a versao %d nao e maior que a publicada (%d); use --forcar para repetir" % (versao, v_antiga))
    nome_bin = secrets.token_hex(8) + ".bin"
    git_put("%s/%s" % (PASTA_CANAL, nome_bin), fechar(claro, bytes.fromhex(c["chave"])),
           "foxhole: %s v%d" % (a.app, versao))
    # confere se o raw ja serve o arquivo
    for _ in range(12):
        try:
            with urllib.request.urlopen(RAW + nome_bin, timeout=30) as r:
                if r.status == 200:
                    break
        except Exception:
            time.sleep(5)
    props = {"Nome": {"title": rt(a.app)}, "Versao": {"number": versao}, "Arquivo": {"rich_text": rt(nome_bin)},
             "SHA256": {"rich_text": rt(hashlib.sha256(claro).hexdigest())}, "Destino": {"rich_text": rt(destino)},
             "Checar": {"select": {"name": checar}}, "Depois": {"select": {"name": depois}},
             "Notas": {"rich_text": rt(a.notas or "")}, "Data": {"date": {"start": agora()}},
             "Aparelho": {"select": {"name": "pc"}}, "Tipo": {"select": {"name": tipo}},
             "Abrir": {"rich_text": rt(a.abrir or "")}, "Atalho": {"rich_text": rt(a.atalho or "")},
             "Processo": {"rich_text": rt(a.processo or "")}}
    if antiga:
        notion("PATCH", "pages/%s" % antiga["id"], {"properties": props})
    else:
        notion("POST", "pages", {"parent": {"database_id": c["ids"]["versoes"]}, "properties": props})
    s = sobe_sinal()
    print("publicado (pc, %s): %s v%d (%d bytes) -> %s ; sinal %d. O PC pega em ate %s s." % (
        tipo, a.app, versao, len(claro), destino, s, json.loads(val(linha_versoes("config")["properties"]["Notas"]) or "{}").get("intervalo_s", 60)))


TITULO_CHAVES = "Chaves dos canais (Claude)"


def chave_instalador():
    for b in filhos(PAI_NOTION):
        if b["type"] == "child_page" and b["child_page"]["title"].strip() == TITULO_CHAVES:
            for x in filhos(b["id"]):
                if x["type"] == "code":
                    txt = "".join(y["plain_text"] for y in x["code"]["rich_text"])
                    m = re.search(r"[0-9a-fA-F]{64}", txt)
                    if m:
                        return m.group(0)
    sys.exit("falta a chave do Instalador: peca ao Mossad para o projeto do Instalador guarda-la na pagina "
             "'%s' dentro de 'Mossad OS'" % TITULO_CHAVES)


def publicar_celular(a):
    """APK para o celular: usa o publica.py do canal (m.bin, AES-GCM) e registra a versao na tabela de apps."""
    if not a.apk or not a.app:
        sys.exit("celular: passe --apk e --app (nome curto do registro)")
    chave = chave_instalador()
    with tempfile.TemporaryDirectory() as tmp:
        kf = os.path.join(tmp, "chave.hex")
        with open(kf, "w") as f:
            f.write(chave)

        def escreve():
            r = subprocess.run([sys.executable, os.path.join(REPO_DIR, "publica.py"), "--repo", REPO_DIR, "--chave", kf,
                                "--apk", a.apk, "--nome", a.nome or a.app, "--notas", a.notas or ""] + (["--forcar"] if a.forcar else []),
                               capture_output=True, text=True, timeout=600)
            if r.returncode != 0:
                sys.exit("publica.py falhou: " + (r.stderr or r.stdout)[-600:])
            print(r.stdout[-800:])
        git_lote(escreve, "celular: %s" % (a.nome or a.app))
    l = linha_versoes(a.app)
    props = {"Nome": {"title": rt(a.app)}, "Aparelho": {"select": {"name": "celular"}}, "Tipo": {"select": {"name": "apk"}},
             "Notas": {"rich_text": rt(a.notas or "")}, "Data": {"date": {"start": agora()}},
             "Versao": {"number": a.versao or ((int(val(l["properties"]["Versao"]) or 0) + 1) if l else 1)}}
    if l:
        notion("PATCH", "pages/%s" % l["id"], {"properties": props})
    else:
        notion("POST", "pages", {"parent": {"database_id": cfg()["ids"]["versoes"]}, "properties": props})
    print("celular: publicado no canal do Instalador (ele checa de hora em hora) e registrado na tabela de apps")


def cmd_universal(a):
    """Uma vez: deixa a tabela de versoes como registro universal (colunas novas) e renomeia as paginas."""
    c = cfg()
    notion("PATCH", "databases/%s" % c["ids"]["versoes"], {"title": rt("Apps (registro universal: PC e celular)"), "properties": {
        "Aparelho": {"select": {"options": [{"name": "pc"}, {"name": "celular"}]}},
        "Tipo": {"select": {"options": [{"name": "arquivo"}, {"name": "pacote"}, {"name": "apk"}]}},
        "Abrir": {"rich_text": {}}, "Atalho": {"rich_text": {}}, "Processo": {"rich_text": {}},
        "Depois": {"select": {"options": [{"name": "nada"}, {"name": "reabrir_vento"}, {"name": "reiniciar"},
                                          {"name": "reabrir"}, {"name": "abrir"}]}}}})
    notion("PATCH", "pages/%s" % c["ids"]["pai"], {"properties": {"title": {"title": rt("Atualizador universal (PC e celular)")}}})
    for l in consulta(c["ids"]["versoes"]):
        if val(l["properties"]["Nome"]) not in ("sinal", "config", "estado") and not val(l["properties"].get("Aparelho")):
            notion("PATCH", "pages/%s" % l["id"], {"properties": {"Aparelho": {"select": {"name": "pc"}}}})
    print("registro universal pronto")


def cmd_pedir(a):
    c = cfg()
    p = notion("POST", "pages", {"parent": {"database_id": c["ids"]["pedidos"]}, "properties": {
        "Pedido": {"title": rt(a.itens)}, "Status": {"select": {"name": "Pendente"}}, "Quando": {"date": {"start": agora()}}}})
    sobe_sinal()
    print("pedido criado: %s (%s)" % (a.itens, p["id"]))
    if a.esperar:
        fim = time.time() + a.esperar
        while time.time() < fim:
            time.sleep(10)
            r = notion("GET", "pages/%s" % p["id"])
            if val(r["properties"]["Status"]) == "Feito":
                print("feito:", val(r["properties"]["Resposta"]))
                return
        print("o PC ainda nao atendeu (desligado ou sem internet?). Veja depois com: envios")


def cmd_envios(a):
    corpo = {"sorts": [{"property": "Quando", "direction": "descending"}], "page_size": a.n}
    if a.tipo:
        corpo["filter"] = {"property": "Tipo", "select": {"equals": a.tipo}}
    for l in consulta(cfg()["ids"]["envios"], corpo, uma_pagina=True):
        pr = l["properties"]
        print("%s  %-16s %8s B  %s  id=%s" % ((val(pr["Quando"]) or "")[:16], val(pr["Tipo"]), val(pr["Tamanho"]) or "",
                                            val(pr["Arquivo"]) or "", l["id"]))


def cmd_ler(a):
    pid = a.id
    if not pid:
        corpo = {"sorts": [{"property": "Quando", "direction": "descending"}], "page_size": 1,
                 "filter": {"property": "Tipo", "select": {"equals": a.tipo}}}
        ls = consulta(cfg()["ids"]["envios"], corpo, uma_pagina=True)
        if not ls:
            sys.exit("nenhum envio do tipo %s" % a.tipo)
        pid = ls[0]["id"]
    n_img = 0
    for b in filhos(pid):
        t = b["type"]
        if t == "paragraph":
            print("## " + "".join(x["plain_text"] for x in b[t]["rich_text"]))
        elif t == "code":
            sys.stdout.write("".join(x["plain_text"] for x in b[t]["rich_text"]))
            print()
        elif t == "image":
            img = b[t]
            url = (img.get("file") or img.get("external") or {}).get("url")
            nome = "".join(x["plain_text"] for x in img.get("caption", [])) or "imagem%d.png" % n_img
            n_img += 1
            if a.saida and url:
                os.makedirs(a.saida, exist_ok=True)
                destino = os.path.join(a.saida, os.path.basename(nome))
                try:
                    with urllib.request.urlopen(url, timeout=120) as r, open(destino, "wb") as f:
                        f.write(r.read())
                    print("## imagem salva: %s" % destino)
                except Exception as e:
                    print("## imagem %s: nao baixei (%s). URL: %s" % (nome, e, url[:120]))
            else:
                print("## imagem %s (use --saida PASTA para baixar)" % nome)


def cmd_recados(a):
    corpo = {"sorts": [{"timestamp": "created_time", "direction": "descending"}], "page_size": 30}
    if not a.todos:
        corpo["filter"] = {"property": "Status", "select": {"equals": "Pendente"}}
    ls = consulta(cfg()["ids"]["recados"], corpo, uma_pagina=True)
    if not ls:
        print("nenhum recado pendente")
    for l in ls:
        pr = l["properties"]
        print("[%s] %s  id=%s\n   %s%s" % (val(pr["Status"]), (val(pr["Enviado"]) or "")[:16], l["id"], val(pr["Recado"]),
                                          ("\n   resposta: " + val(pr["Resposta"])) if val(pr["Resposta"]) else ""))


def cmd_responder(a):
    notion("PATCH", "pages/%s" % a.id, {"properties": {
        "Resposta": {"rich_text": rt(a.texto)}, "Status": {"select": {"name": "Respondido"}},
        "Respondido": {"date": {"start": agora()}}}})
    print("respondido")


def cmd_estado(a):
    for nome in ("estado", "sinal", "config"):
        l = linha_versoes(nome)
        if l:
            print("%s: %s | %s" % (nome, val(l["properties"]["Data"]) or "", val(l["properties"]["Notas"]) or val(l["properties"]["Versao"])))
    for l in consulta(cfg()["ids"]["versoes"]):
        pr = l["properties"]
        if val(pr["Nome"]) not in ("estado", "sinal", "config"):
            print("publicado: %-12s v%-4s %s  %s" % (val(pr["Nome"]), val(pr["Versao"]), val(pr["Data"]) or "", val(pr["Notas"]) or ""))


def cmd_config(a):
    l = linha_versoes("config")
    atual = json.loads(val(l["properties"]["Notas"]) or "{}")
    atual.update(json.loads(a.json))
    notion("PATCH", "pages/%s" % l["id"], {"properties": {"Notas": {"rich_text": rt(json.dumps(atual, ensure_ascii=False))},
                                                          "Data": {"date": {"start": agora()}}}})
    sobe_sinal()
    print("config:", json.dumps(atual, ensure_ascii=False))


def cmd_setup(a):
    try:
        cfg()
        sys.exit("ja existe a pagina de config; nada feito")
    except SystemExit as e:
        if "ja existe" in str(e):
            raise
    pai = notion("POST", "pages", {"parent": {"page_id": PAI_NOTION}, "properties": {"title": {"title": rt("Rocketo - Atualizador do PC")}},
                                   "children": [{"object": "block", "type": "paragraph", "paragraph": {"rich_text": rt(
                                       "Usado pelo Atualizador do PC do Mossad e pelo Claude. Nao mexer: o app le e escreve aqui.")}}]})

    def db(titulo, props):
        r = notion("POST", "databases", {"parent": {"page_id": pai["id"]}, "title": rt(titulo), "properties": props})
        return r

    sel = lambda *ns: {"select": {"options": [{"name": n} for n in ns]}}
    versoes = db("Versoes", {"Nome": {"title": {}}, "Versao": {"number": {}}, "Arquivo": {"rich_text": {}},
                             "SHA256": {"rich_text": {}}, "Destino": {"rich_text": {}}, "Checar": sel("ahk", "py", "nenhum"),
                             "Depois": sel("nada", "reabrir_vento", "reiniciar"), "Notas": {"rich_text": {}}, "Data": {"date": {}}})
    envios = db("Envios do PC", {"Nome": {"title": {}}, "Tipo": {"select": {}}, "Quando": {"date": {}},
                                 "Tamanho": {"number": {}}, "Arquivo": {"rich_text": {}}})
    pedidos = db("Pedidos ao PC", {"Pedido": {"title": {}}, "Status": sel("Pendente", "Feito"), "Quando": {"date": {}},
                                   "Resposta": {"rich_text": {}}})
    recados = db("Recados do Atualizador", {"Recado": {"title": {}}, "Status": sel("Pendente", "Respondido"),
                                            "Resposta": {"rich_text": {}}, "Enviado": {"date": {}}, "Respondido": {"date": {}}})
    ids = {"pai": pai["id"], "versoes": versoes["id"], "envios": envios["id"], "pedidos": pedidos["id"], "recados": recados["id"]}
    padrao = {"intervalo_s": 60, "auto_min": 30, "log_kb_inicial": 60, "log_kb_max": 300, "fotos_max": 8, "fotos_primeira": 3,
              "auto_itens": ["log_vento", "log_claude", "status_vento", "soldado_estado"]}
    for nome, num, notas in (("sinal", 1, ""), ("config", None, json.dumps(padrao)), ("estado", None, "{}")):
        props = {"Nome": {"title": rt(nome)}, "Notas": {"rich_text": rt(notas)}, "Data": {"date": {"start": agora()}}}
        if num is not None:
            props["Versao"] = {"number": num}
        r = notion("POST", "pages", {"parent": {"database_id": versoes["id"]}, "properties": props})
        ids[nome] = r["id"]
    conf = {"ids": ids, "prop_versao": versoes["properties"]["Versao"]["id"], "chave": secrets.token_hex(32), "raw": RAW}
    notion("POST", "pages", {"parent": {"page_id": pai["id"]}, "properties": {"title": {"title": rt(TITULO_CONFIG)}},
                             "children": [{"object": "block", "type": "code", "code": {"language": "json", "rich_text": rt(json.dumps(conf))}}]})
    print("setup feito:", json.dumps(ids))


INSTALADOR_TOPO = r'''@echo off & goto :bat
"""
:bat
title Instalar o Atualizador do Rocketo
where py >nul 2>&1 || goto sempy
py -3 -x "%~f0"
goto fim
:sempy
python -x "%~f0"
if errorlevel 9009 echo Python nao encontrado. Instale o Python 3 em python.org e rode de novo.
if errorlevel 1 pause
:fim
exit /b
"""
'''

INSTALADOR_CORPO = r'''
import base64, json, os, shutil, subprocess, sys, time

DEST = r"C:\foxhole_re\atualizador"


def ps(script, tempo=60):
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                          capture_output=True, timeout=tempo)


def versao_txt(x):
    """VERSAO = N de um caminho ou de bytes; 0 se nao achar."""
    import re
    try:
        if isinstance(x, bytes):
            t = x.decode("utf-8", "replace")
        else:
            with open(x, "r", encoding="utf-8", errors="replace") as f:
                t = f.read()
        m = re.search(r"(?m)^VERSAO = (\d+)", t)
        return int(m.group(1)) if m else 0
    except Exception:
        return 0


def ultimas(caminho, n=8):
    try:
        with open(caminho, "r", encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n:])
    except Exception:
        return ""


def main():
    print()
    print("  Instalando o Atualizador do Rocketo em " + DEST)
    print()
    os.makedirs(DEST, exist_ok=True)
    ps("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*foxhole_re\\atualizador\\*' } | "
       "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")
    time.sleep(1)
    marca = time.strftime("%Y%m%d%H%M%S")
    for nome, b64 in ARQS.items():
        alvo = os.path.join(DEST, nome)
        novo = base64.b64decode("".join(b64.split()))
        if nome == "atualizador.py" and versao_txt(alvo) > versao_txt(novo):
            print("  O Atualizador instalado ja e mais novo (v%d): fica." % versao_txt(alvo))
            continue
        if os.path.exists(alvo):
            os.makedirs(os.path.join(DEST, "guardados"), exist_ok=True)
            shutil.copy2(alvo, os.path.join(DEST, "guardados", nome + "." + marca))
        with open(alvo, "wb") as f:
            f.write(novo)
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    q = lambda s: s.replace("'", "''")
    r = ps("$w = New-Object -ComObject WScript.Shell\n"
           "function Atalho($cam, $argumentos, $desc) { $s = $w.CreateShortcut($cam); $s.TargetPath = '%s'; "
           "$s.Arguments = $argumentos; $s.WorkingDirectory = '%s'; $s.Description = $desc; $s.Save() }\n"
           "Atalho (Join-Path ([Environment]::GetFolderPath('Startup')) 'Rocketo Atualizador.lnk') '\"%s\\lancador.pyw\"' 'Atualizador do Rocketo'\n"
           "Atalho (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Rocketo Atualizador.lnk') '\"%s\\atualizador.py\" --painel' 'Painel do Atualizador'\n"
           "Atalho '%s\\Atualizador.lnk' '\"%s\\lancador.pyw\"' 'Liga o Atualizador'\n"
           % (q(pyw), q(DEST), q(DEST), q(DEST), q(DEST), q(DEST)))
    if r.returncode != 0:
        print("  Aviso: nao criei os atalhos: " + r.stderr.decode("cp850", "replace")[:300])
    t0 = time.time()
    subprocess.Popen([pyw, os.path.join(DEST, "lancador.pyw")], cwd=DEST, close_fds=True,
                     creationflags=0x00000008 | 0x00000200)
    vivo = os.path.join(os.environ.get("TEMP", DEST), "atualizador_vivo.txt")
    ligado = enviou = False
    print("  Ligando e mandando o log do vento ao Claude (ate 1 minuto)...")
    while time.time() - t0 < 90:
        time.sleep(2)
        if os.path.exists(vivo) and os.path.getmtime(vivo) >= t0 - 2:
            ligado = True
        try:
            with open(os.path.join(DEST, "estado_local.json"), "r", encoding="utf-8") as f:
                if json.load(f).get("primeiro") is False:
                    enviou = True
        except Exception:
            pass
        if ligado and enviou:
            break
    print()
    if ligado and enviou:
        print("  PRONTO. O Atualizador esta ligado e ja mandou o log do vento ao Claude.")
        print("  Ele abre sozinho com o Windows. Nao precisa fazer mais nada.")
        print("  Na area de trabalho ficou o atalho 'Rocketo Atualizador' (estado e recados).")
        subprocess.Popen([pyw, os.path.join(DEST, "atualizador.py"), "--painel"], cwd=DEST, close_fds=True)
        time.sleep(15)
        return 0
    if ligado:
        print("  O Atualizador ligou, mas ainda nao conseguiu mandar ao Notion (internet?).")
        print("  Ele tenta de novo sozinho a cada minuto. Pode fechar esta janela.")
    else:
        print("  ERRO: o Atualizador nao ligou. Tire uma foto desta janela e mande ao Claude.")
    print()
    print(ultimas(os.path.join(DEST, "log.txt")) + ultimas(os.path.join(DEST, "log_lancador.txt")))
    input("  Aperte Enter para fechar.")
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print("  ERRO: %s" % e)
        input("  Aperte Enter para fechar.")
        sys.exit(1)
'''


def cmd_instalador(a):
    c = cfg()
    conf = {"notion": KEY["notion"], "chave": c["chave"], "raw": c["raw"], "ids": c["ids"], "prop_versao": c["prop_versao"]}
    arqs = {}
    for nome in ("lancador.pyw", "atualizador.py"):
        with open(os.path.join(FONTE, nome), "rb") as f:
            arqs[nome] = f.read()
    arqs["config.json"] = json.dumps(conf, indent=1).encode("utf-8")
    linhas = ["ARQS = {"]
    for nome, dados in arqs.items():
        b = base64.b64encode(dados).decode("ascii")
        linhas.append('    "%s": """' % nome)
        linhas += [b[i:i + 100] for i in range(0, len(b), 100)]
        linhas.append('""",')
    linhas.append("}")
    texto = INSTALADOR_TOPO + "\n".join(linhas) + "\n" + INSTALADOR_CORPO
    compile(texto.split('"""\n', 2)[2] if False else "\n".join(texto.splitlines()[1:]), "instalador", "exec")
    saida = a.saida or os.path.join(RAIZ if FONTE != AQUI else tempfile.gettempdir(), "INSTALAR_ATUALIZADOR.bat")
    with open(saida, "w", encoding="ascii", newline="\r\n") as f:
        f.write(texto)
    print("instalador: %s (%d KB)" % (saida, os.path.getsize(saida) // 1024))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--notion")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("publicar")
    p.add_argument("--app", required=True)
    p.add_argument("--arquivo")
    p.add_argument("--pasta")
    p.add_argument("--apk")
    p.add_argument("--nome")
    p.add_argument("--aparelho", choices=["pc", "celular"], default="pc")
    p.add_argument("--abrir")
    p.add_argument("--atalho")
    p.add_argument("--processo")
    p.add_argument("--versao", type=int)
    p.add_argument("--notas", default="")
    p.add_argument("--destino")
    p.add_argument("--checar", choices=["ahk", "py", "nenhum"])
    p.add_argument("--depois", choices=["nada", "reabrir_vento", "reiniciar", "reabrir", "abrir"])
    p.add_argument("--forcar", action="store_true")
    p = sub.add_parser("pedir")
    p.add_argument("itens")
    p.add_argument("--esperar", type=int, default=0)
    p = sub.add_parser("envios")
    p.add_argument("--tipo")
    p.add_argument("--n", type=int, default=10)
    p = sub.add_parser("ler")
    p.add_argument("--tipo")
    p.add_argument("--id")
    p.add_argument("--saida")
    p = sub.add_parser("recados")
    p.add_argument("--todos", action="store_true")
    p = sub.add_parser("responder")
    p.add_argument("--id", required=True)
    p.add_argument("--texto", required=True)
    sub.add_parser("estado")
    p = sub.add_parser("config")
    p.add_argument("json")
    p = sub.add_parser("instalador")
    p.add_argument("--saida")
    sub.add_parser("setup")
    sub.add_parser("universal")
    a = ap.parse_args()
    if a.notion:
        KEY["notion"] = a.notion
    globals()["cmd_" + a.cmd](a)


if __name__ == "__main__":
    main()
