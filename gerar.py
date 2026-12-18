import subprocess
import re
import os
import sys
import json
import glob

# ===== QUAL PRODUTO? (python gerar.py difusor) =====
if len(sys.argv) < 2:
    print("Use assim: python gerar.py nome_do_produto")
    sys.exit(1)
produto = sys.argv[1]
arquivo_config = f"produtos/{produto}.json"
pasta_produto = f"produtos/{produto}"
pasta_audios = "lote/audios"
arquivo_roteiros = "lote/roteiros.txt"
pasta_prontos = "prontos"

# ===== 0. MARCAR AS CENAS SOZINHO SE PRECISAR =====
videos_produto = glob.glob(f"{pasta_produto}/*.mp4")
if not videos_produto:
    print(f"Coloque as gravações do produto na pasta {pasta_produto}.")
    sys.exit(1)
precisa_marcar = (not os.path.exists(arquivo_config) or
                  any(os.path.getmtime(v) > os.path.getmtime(arquivo_config)
                      for v in videos_produto))
if precisa_marcar:
    print("Gravação nova encontrada. Marcando as cenas com a IA...\n")
    if subprocess.run([sys.executable, "marcar_cenas.py", produto]).returncode != 0:
        print("Não consegui marcar as cenas.")
        sys.exit(1)
    print()

for arq in [pasta_audios, arquivo_roteiros]:
    if not os.path.exists(arq):
        print(f"Não achei {arq}.")
        sys.exit(1)

config = json.load(open(arquivo_config, encoding="utf-8"))
cenas = config["cenas"]
regras = config["regras"]
cena_padrao = config["cena_padrao"]

for nome, (arq_video, _, _) in cenas.items():
    if not os.path.exists(arq_video):
        print(f"A cena '{nome}' usa o vídeo {arq_video}, que não está na pasta.")
        sys.exit(1)

# ===== 1. CORTAR AS PAUSAS =====
def cortar_pausas(entrada, saida_audio):
    r = subprocess.run(["ffmpeg", "-i", entrada, "-af",
                        "silencedetect=noise=-32dB:d=0.15", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    inicios = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r)]
    fins = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r)]
    h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r).groups()
    duracao = int(h) * 3600 + int(m) * 60 + float(s)
    falas, t = [], 0
    for ini, fim in zip(inicios, fins + [duracao]):
        if ini > t:
            falas.append((max(0, t - 0.03), ini + 0.03))
        t = fim
    if t < duracao:
        falas.append((max(0, t - 0.03), duracao))
    partes = [f"[0:a]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS[p{i}]"
              for i, (a, b) in enumerate(falas)]
    juntar = "".join(f"[p{i}]" for i in range(len(falas)))
    juntar += f"concat=n={len(falas)}:v=0:a=1[s]"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", entrada, "-filter_complex",
                    ";".join(partes + [juntar]), "-map", "[s]", saida_audio])
    divisas, acumulado = [0], 0
    for a, b in falas:
        acumulado += b - a
        divisas.append(acumulado)
    return divisas

# ===== 2. DESCOBRIR QUANDO CADA FRASE COMEÇA =====
def silabas(texto):
    return max(1, len(re.findall(r"[aeiouáéíóúâêôãõà]+", texto.lower())))

def tempos_das_frases(texto, divisas):
    frases = [f for f in re.split(r"(?<=[,.:?!])\s+", texto) if f]
    total_tempo = divisas[-1]
    total_silabas = sum(silabas(f) for f in frases)
    tempos, t = [0.0], 0.0
    for f in frases[:-1]:
        t += total_tempo * silabas(f) / total_silabas
        mais_perto = min(divisas, key=lambda d: abs(d - t))
        tempos.append(mais_perto if abs(mais_perto - t) < 0.35 else t)
    tempos.append(total_tempo)
    return frases, tempos

# ===== 3. ESCOLHER A CENA DE CADA FRASE =====
def escolher_cena(frase):
    for padrao, cena in regras:
        if re.search(padrao, frase.lower()):
            return cena
    return None   # nenhuma regra combinou: o gerar_video escolhe uma cena pouco usada

# ===== 4. MONTAR O VÍDEO =====
def montar(pedacos, audio, saida_video):
    entradas, filtros = [], []
    for i, (arq_video, inicio, dur) in enumerate(pedacos):
        entradas += ["-ss", f"{inicio:.3f}", "-t", f"{dur:.3f}", "-i", arq_video]
        filtros.append(f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=increase,"
                       f"crop=1080:1920,setsar=1,fps=30[v{i}]")
    n = len(pedacos)
    juntar = "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[img]"
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-y"] + entradas + ["-i", audio,
         "-filter_complex", ";".join(filtros + [juntar]),
         "-map", "[img]", "-map", f"{n}:a", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "20", "-c:a", "aac", "-shortest", saida_video]).returncode

# ===== 5. GERAR UM VÍDEO (junta as etapas 1 a 4) =====
def gerar_video(numero, audio, texto, saida_video):
    audio_limpo = f"{pasta_prontos}/audio_limpo_{numero}.wav"
    divisas = cortar_pausas(audio, audio_limpo)
    frases, tempos = tempos_das_frases(texto, divisas)
    pedacos = []
    usado = {nome: (numero * 1.3) % max(0.1, dur - 1.0)
             for nome, (_, _, dur) in cenas.items()}
    vezes = {nome: 0 for nome in cenas}

    def menos_usada(evitar):
        opcoes = [n for n in cenas if n != evitar and cenas[n][2] - usado[n] >= 0.8]
        if not opcoes:   # todas as cenas já foram usadas: começa a rodada de novo
            for n in cenas:
                usado[n] = 0.0
            opcoes = [n for n in cenas if n != evitar] or list(cenas)
        return min(opcoes, key=lambda n: (vezes[n], usado[n]))

    anterior = None
    for i, frase in enumerate(frases):
        nome = escolher_cena(frase) or menos_usada(anterior)
        falta = tempos[i + 1] - tempos[i]
        while falta > 0.01:
            arq_video, inicio_cena, dur_cena = cenas[nome]
            if dur_cena - usado[nome] < 0.8:   # essa cena acabou: troca por outra
                nome = menos_usada(nome)
                continue
            pedaco = min(falta, dur_cena - usado[nome])
            pedacos.append((arq_video, inicio_cena + usado[nome], pedaco))
            usado[nome] += pedaco
            vezes[nome] += 1
            falta -= pedaco
            anterior = nome
    ultimo = pedacos[-1]
    pedacos[-1] = (ultimo[0], ultimo[1], ultimo[2] + 0.1)
    resultado = montar(pedacos, audio_limpo, saida_video)
    os.remove(audio_limpo)
    return resultado

# ===== PROGRAMA PRINCIPAL: O LOTE =====
texto = open(arquivo_roteiros, encoding="utf-8").read()
roteiros = [r.strip().strip('"') for r in re.split(r"\n\s*\n", texto) if r.strip()]

audios = [os.path.join(pasta_audios, a) for a in os.listdir(pasta_audios)
          if a.lower().endswith((".wav", ".mp3"))]
audios.sort(key=os.path.getmtime)

if len(audios) != len(roteiros):
    print(f"Atenção: {len(roteiros)} roteiros e {len(audios)} áudios. Precisa ser igual.")
    sys.exit(1)

os.makedirs(pasta_prontos, exist_ok=True)
print(f"Gerando {len(roteiros)} vídeos de {produto}...\n")

for numero, (audio, roteiro) in enumerate(zip(audios, roteiros), start=1):
    saida = f"{pasta_prontos}/{produto}_{numero}.mp4"
    print(f"[{numero}] {os.path.basename(audio)}  →  \"{roteiro[:50]}...\"")
    if gerar_video(numero, audio, roteiro, saida) == 0:
        print(f"    ✓ {saida}")
    else:
        print(f"    ✗ erro nesse vídeo")

print("\nLote terminado!")