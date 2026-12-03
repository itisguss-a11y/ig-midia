# Atualização universal dos apps do Mossad (PC e celular)

Um registro só (tabela "Apps (registro universal: PC e celular)" no Notion, dentro de "Atualizador universal (PC e celular)" em "Mossad OS") e um comando só: `canal.py publicar`.
- **PC:** o Atualizador (C:\foxhole_re\atualizador, Python, abre com o Windows) olha o Notion a cada 1 min, baixa do canal cifrado (ig-midia, ramo `claude/apps`, pasta `foxhole/`), testa e troca. Também manda logs e fotos ao Notion.
- **Celular:** o app Android Instalador baixa do mesmo canal (`m.bin`). Para publicar no celular, a chave dele precisa estar no Notion, página "Chaves dos canais (Claude)" em "Mossad OS".
- **Nunca** mande zip nem peça arquivo ao Mossad.

## Preparar (uma vez por sessão)
```bash
export ROCKETO_NOTION='<chave do Notion das preferências do Mossad>'
T=/mnt/project-files/atualizador/ferramentas/canal.py      # no projeto Rocketo
# em outro projeto: clone o ramo claude/apps do ig-midia e use atualizador/canal.py
```
Para publicar, ligue `itisguss-a11y/ig-midia` na sessão com push (add_repo). Publicar é por git push no ramo `claude/apps` (a API de escrita do GitHub é bloqueada).

## Publicar no PC
```bash
python3 $T publicar --app soldado --arquivo AutoHotkey64.ahk --notas "..."      # versão de VERSAO_CURTA := "vNN"
python3 $T publicar --app arti120 --arquivo arti120.ahk --versao 3
python3 $T publicar --app vento_miolo --arquivo vento_miolo.py --versao 7         # reabre o painel do vento
# app novo, com várias peças (vai para {APPS}\nome = C:\Mossad\Apps\nome):
python3 $T publicar --app pomodoro --pasta ./pomodoro --versao 1 \
   --abrir '{PYTHONW} "{PASTA}\pomodoro.py"' --processo pomodoro.py --depois reabrir --atalho "Pomodoro|inicio"
```
- `--atalho "Nome"` cria atalho na área de trabalho na primeira instalação; `"Nome|inicio"` também abre com o Windows.
- `--depois reabrir` fecha o processo (`--processo` = trecho da linha de comando) e abre de novo; `abrir` sempre abre.
- Pastas conhecidas: {SOLDADO}, {VENTO}, {APP}, {TEMP}, {APPS}; outras entram pelo `config` (`"pastas": {"NOME": "C:\\..."}`).
- Antes de trocar: selo e SHA-256; .py compilado; .ahk testado com /Validate (soldado e arti120 só com o soldado parado; a v51, que não grava estado, só com o jogo fechado).
- A versão tem de subir. Nenhum arquivo pode ter chave (ntn_, sk-ant-, ghp_).

## Publicar no celular
```bash
python3 $T publicar --aparelho celular --apk Mentor.apk --app mentor --nome "Mentor" --notas "..."
```
Usa o `publica.py` do canal (precisa do aapt2: `bash ferramentas.sh`) e registra a versão na mesma tabela. O Instalador checa de hora em hora.

## Ler o que o PC mandou
```bash
python3 $T estado                          # versões instaladas, sinal de vida, erros
python3 $T envios [--tipo log_vento]
python3 $T ler --tipo log_claude
python3 $T ler --tipo fotos --saida /tmp/fotos
python3 $T pedir "log_vento,fotos=3,tela" --esperar 150
```
Itens: tudo, logs, log_claude, log_reserva, log_ciclo, log_vento, log_atualizador, posicoes, placar, moldes120, tiros120, soldado_vivo, soldado_estado, status_vento, fotos[=N], fotos_todas, tela, log_claude=KB, arquivo:{PASTA}\nome.txt.

## Recados (painel "Rocketo Atualizador" na área de trabalho do PC)
```bash
python3 $T recados
python3 $T responder --id <id> --texto "feito: ..."
```

## Combinado com o soldado (v52 em diante)
- Numpad + grava `enviar_agora.txt` na pasta do soldado; o Atualizador manda tudo, apaga o arquivo e grava `enviar_resultado.txt` (ok/erro, AAAAMMDDHHMMSS, texto até 60 letras).
- `%TEMP%\atualizador_vivo.txt` a cada 30 s. Religar: `Run 'C:\foxhole_re\atualizador\Atualizador.lnk'`.

## Ajustes sem reinstalar
`python3 $T config '{"intervalo_s": 60, "auto_min": 30}'`
Mudou o miolo (`fonte/atualizador.py`)? Suba `VERSAO = N`, publique com `--app atualizador` e rode `python3 $T instalador`.
