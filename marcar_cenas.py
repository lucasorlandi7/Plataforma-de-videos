import subprocess
import os
import sys
import json
import base64
import glob
import re
import shutil
import tempfile
import time
import urllib.request
import urllib.error

# ===== QUAL PRODUTO? (python marcar_cenas.py difusor) =====
if len(sys.argv) < 2:
    print("Use assim: python marcar_cenas.py nome_do_produto")
    sys.exit(1)
produto = sys.argv[1]
pasta = f"produtos/{produto}"
saida_json = f"produtos/{produto}.json"
MODELOS = ["gemini-flash-latest", "gemini-3.5-flash-lite"]   # tenta na ordem

chave = os.environ.get("GEMINI_API_KEY")
if not chave:
    print("Não achei a GEMINI_API_KEY. Rode o setx e reabra o VS Code.")
    sys.exit(1)

videos = sorted(glob.glob(f"{pasta}/*.mp4"))
if not videos:
    print(f"Não achei vídeos .mp4 na pasta {pasta}.")
    sys.exit(1)

# ===== 1. INSTRUÇÕES PRA IA =====
roteiros = ""
if os.path.exists("lote/roteiros.txt"):
    texto = open("lote/roteiros.txt", encoding="utf-8").read()[:3000]
    roteiros = ("\nEstes são roteiros que serão narrados. Use as palavras deles "
                "nas regras:\n" + texto + "\n")

observacoes = ""
if os.path.exists(f"produtos/{produto}.txt"):
    observacoes = ("\nOBSERVAÇÕES IMPORTANTES SOBRE ESTE PRODUTO (siga à risca):\n"
                   + open(f"produtos/{produto}.txt", encoding="utf-8").read() + "\n")

instrucoes = f"""Você vai montar a configuração de cenas para vídeos de TikTok Shop
(formato POV, só mãos e produto) do produto "{produto}".
Abaixo estão frames das gravações, 1 frame por segundo, cada um com o arquivo e o segundo.

Tarefa:
1. Divida as gravações em 6 a 12 CENAS diferentes, usando TODAS as gravações enviadas.
   Cada cena é um trecho contínuo de 1.5 a 6 segundos que mostra UMA ação ou visual claro.
   Prefira cenas variadas: produto na mesa, na mão, em uso, de ângulos diferentes.
2. Evite trechos tremidos, borrados, de transição, com o produto saindo do quadro,
   ou que mostrem o produto de um jeito que pareça defeito (dobrando, amassando, deformado).
   Confira TODOS os frames de cada cena: se um único frame for ruim, encurte ou descarte a cena.
3. Dê a cada cena um nome curto, em minúsculas, sem acento, com _ (ex.: na_mesa, na_meia).
4. Crie REGRAS ligando palavras da narração a uma cena: cada regra é
   [expressão regular em minúsculas, nome_da_cena]. Use palavras em português que um narrador
   usaria ao falar daquela ação. A PRIMEIRA regra deve ser "link|carrinho|promo|estoque",
   apontando para a cena mais bonita do produto. Regras mais específicas vêm antes das gerais.
   Não crie regras para frases genéricas: elas vão usar as outras cenas automaticamente.
5. Escolha uma cena_padrao: a melhor cena geral do produto.
{observacoes}{roteiros}
Responda SOMENTE com JSON neste formato:
{{"cenas": {{"nome": ["arquivo", inicio_em_segundos, duracao_em_segundos]}},
 "regras": [["regex", "nome"]], "cena_padrao": "nome"}}
Use exatamente os nomes de arquivo informados."""

# ===== 2. TIRAR OS FRAMES DE CADA VÍDEO =====
def duracao(arq):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", arq], capture_output=True, text=True)
    return float(r.stdout)

partes = [{"text": instrucoes}]
duracoes = {}
temp = tempfile.mkdtemp()
total_frames = 0
for n, video in enumerate(videos):
    caminho = video.replace("\\", "/")
    duracoes[caminho] = duracao(video)
    padrao = os.path.join(temp, f"{n}_%04d.jpg")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", video,
                    "-vf", "fps=1,scale=320:-2", "-q:v", "5", padrao])
    frames = sorted(glob.glob(os.path.join(temp, f"{n}_*.jpg")))
    partes.append({"text": f"=== VÍDEO: {caminho} (duração {duracoes[caminho]:.1f}s) ==="})
    for t, frame in enumerate(frames):
        dados = base64.b64encode(open(frame, "rb").read()).decode()
        partes.append({"text": f"{caminho} t={t}s"})
        partes.append({"inline_data": {"mime_type": "image/jpeg", "data": dados}})
    total_frames += len(frames)
shutil.rmtree(temp)

# ===== 3. MANDAR PRO GEMINI (com novas tentativas) =====
def pedir(modelo):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"
    corpo = {"contents": [{"parts": partes}],
             "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2}}
    req = urllib.request.Request(url, data=json.dumps(corpo).encode("utf-8"),
                                 headers={"Content-Type": "application/json",
                                          "x-goog-api-key": chave})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())

resposta = None
for tentativa in range(1, 4):
    for modelo in MODELOS:
        try:
            print(f"Mandando {total_frames} frames para o {modelo}... (pode levar 1 minuto)")
            resposta = pedir(modelo)
            break
        except urllib.error.HTTPError as e:
            print(f"  {modelo} recusou ({e.code}): {e.read().decode()[:150]}")
    if resposta is not None:
        break
    if tentativa < 3:
        print(f"Tentativa {tentativa} falhou. Esperando 30 segundos pra tentar de novo...")
        time.sleep(30)
if resposta is None:
    print("Nenhum modelo respondeu. Tente de novo mais tarde.")
    sys.exit(1)

texto = "".join(p.get("text", "") for p in resposta["candidates"][0]["content"]["parts"])
config = json.loads(texto)

# ===== 4. CONFERIR O QUE A IA RESPONDEU =====
cenas = {}
for nome, (arq, inicio, dur) in config["cenas"].items():
    arq = arq.replace("\\", "/")
    if arq not in duracoes:
        print(f"  ignorando cena {nome}: arquivo {arq} não existe")
        continue
    inicio = max(0.0, float(inicio))
    dur = min(float(dur), duracoes[arq] - inicio - 0.1)
    if dur >= 0.8:
        cenas[nome] = [arq, round(inicio, 2), round(dur, 2)]

regras = []
for padrao_regra, nome in config["regras"]:
    try:
        re.compile(padrao_regra)
        if nome in cenas:
            regras.append([padrao_regra.lower(), nome])
    except re.error:
        print(f"  ignorando regra inválida: {padrao_regra}")

cena_padrao = config.get("cena_padrao")
if cena_padrao not in cenas:
    cena_padrao = next(iter(cenas))

final = {"cenas": cenas, "regras": regras, "cena_padrao": cena_padrao}
with open(saida_json, "w", encoding="utf-8") as f:
    json.dump(final, f, ensure_ascii=False, indent=2)

print(f"\nPronto! {len(cenas)} cenas e {len(regras)} regras salvas em {saida_json}:")
for nome, (arq, inicio, dur) in cenas.items():
    print(f"  {nome:20s} {os.path.basename(arq)}  {inicio}s por {dur}s")