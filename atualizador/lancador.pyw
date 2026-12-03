# -*- coding: utf-8 -*-
"""Casca do Atualizador do Rocketo. Abre com o Windows (atalho em Inicializar) e nunca muda sozinha.

Roda o atualizador.py e cuida dele:
  - saida 10: o atualizador baixou uma versao nova dele mesmo (atualizador_novo.py): troca e reabre;
  - saida 0: desligado pelo painel: para;
  - caiu logo depois de uma troca: volta para a versao anterior e marca a nova como ruim (ruins.json);
  - caiu em outra hora: espera e abre de novo.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time

APP = os.path.dirname(os.path.abspath(__file__))
SEM_JANELA = 0x08000000 if os.name == "nt" else 0
ATUAL = os.path.join(APP, "atualizador.py")
NOVO = os.path.join(APP, "atualizador_novo.py")
ANTERIOR = os.path.join(APP, "atualizador_anterior.py")


def log(msg):
    try:
        p = os.path.join(APP, "log_lancador.txt")
        if os.path.exists(p) and os.path.getsize(p) > 200_000:
            os.replace(p, os.path.join(APP, "log_lancador_antigo.txt"))
        with open(p, "a", encoding="utf-8") as f:
            f.write("%s  %s\n" % (time.strftime("%d/%m %H:%M:%S"), msg))
    except Exception:
        pass


def versao_de(caminho):
    try:
        with open(caminho, "r", encoding="utf-8") as f:
            m = re.search(r"(?m)^VERSAO = (\d+)", f.read())
        return int(m.group(1)) if m else 0
    except Exception:
        return 0


def um_so():
    if os.name != "nt":
        return True
    import ctypes
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\RocketoAtualizadorLancador")
    return ctypes.windll.kernel32.GetLastError() != 183


def main():
    if not um_so():
        return
    log("lancador ligado")
    trocou = False
    quedas = 0
    while True:
        if os.path.exists(NOVO):
            try:
                if os.path.exists(ATUAL):
                    shutil.copy2(ATUAL, ANTERIOR)
                os.replace(NOVO, ATUAL)
                trocou = True
                log("troquei o atualizador para v%d" % versao_de(ATUAL))
            except Exception as e:
                log("nao troquei: %s" % e)
        t0 = time.time()
        try:
            rc = subprocess.call([sys.executable, ATUAL], cwd=APP, creationflags=SEM_JANELA)
        except Exception as e:
            log("nao abri o atualizador: %s" % e)
            rc = -1
        dur = time.time() - t0
        if rc == 0:
            log("atualizador desligado")
            return
        if rc == 10:
            continue
        log("atualizador caiu (saida %s, %d s)" % (rc, dur))
        if trocou and dur < 180 and os.path.exists(ANTERIOR):
            ruim = versao_de(ATUAL)
            try:
                p = os.path.join(APP, "ruins.json")
                r = {}
                if os.path.exists(p):
                    with open(p, "r", encoding="utf-8") as f:
                        r = json.load(f)
                r["atualizador"] = ruim
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(r, f)
                shutil.copy2(ATUAL, os.path.join(APP, "atualizador_ruim_v%d.py" % ruim))
                shutil.copy2(ANTERIOR, ATUAL)
                log("voltei para a versao anterior (v%d); a v%d ficou marcada como ruim" % (versao_de(ATUAL), ruim))
            except Exception as e:
                log("nao consegui voltar: %s" % e)
            trocou = False
            continue
        trocou = False
        quedas = quedas + 1 if dur < 60 else 0
        time.sleep(min(300, 10 * (quedas + 1)))


if __name__ == "__main__":
    main()
