import os
import sys
import re
import io
import json
import glob
import time
import shutil
import zipfile
import threading
import subprocess
from flask import Flask, request, jsonify, send_from_directory, send_file
import gemini

app = Flask(__name__)
estado = {"rodando": False, "etapa": "", "feitos": 0, "total": 0,
          "inicio": 0, "produto": "", "erro": "", "log": ""}

# Aberturas e finais: o servidor distribui entre os roteiros, pra nunca repetir
ABERTURAS = [
    'a abertura de UM dos roteiros aprovados (uma história, contada até o fim)',
    '"Vi todo mundo comprando [nome] e tive que comprar também."',
    '"Quando eu vi o preço [nome] não me aguentei e tive que comprar."',
    'a abertura de OUTRO roteiro aprovado, diferente da usada antes (uma história, contada até o fim)',
    '"Confundiram a black friday com o fim do mundo e deixaram [nome] nesse preço."',
    '"Como que o fornecedor lucra vendendo [nome] por esse preço?"',
    '"Eu comprei [nome] e me arrependi. Me arrependi de não ter comprado antes."',
    '"Eu vou ficar rico vendendo [nome]. Tá tão barato que vale a pena comprar uns pra revender aqui na minha cidade."',
]
FINAIS = [
    '"Deixei o link no carrinho laranja, o estoque acaba rápido."',
    'o final próprio dos roteiros aprovados, se houver (ex.: os amigos que pagaram caro), terminando com a urgência da promoção',
    '"O link tá no carrinho laranja, mas corre, que com essa promoção tá saindo muito rápido."',
    '"O link tá no carrinho laranja, aproveita enquanto tá na promo, porque o estoque tá acabando."',
    '"Deixei o link no carrinho laranja, corre que essa promo não vai durar."',
    '"O link tá no carrinho laranja, aproveita a promoção, que o estoque tá acabando rápido."',
]

REGRAS_ROTEIRO = """Você escreve roteiros de narração para vídeos POV de TikTok Shop
(só aparecem as mãos e o produto), narrados em primeira pessoa por um rapaz jovem,
em português do Brasil, falando simples, como quem conta pra um amigo. Nada de linguagem de propaganda.

PRODUTO: {produto}
SOBRE O PRODUTO (informações, roteiros aprovados e o que NUNCA fazer):
{sobre}

PLANO (siga exatamente a abertura e o final indicados pra cada roteiro;
troque [nome] pelo nome do produto do jeito que uma pessoa fala, ex.: "essa mini caneleira"):
{plano}

COMO ESCREVER:
- Cada roteiro tem: a abertura indicada, um meio com as frases dos roteiros aprovados
  (o que o produto faz), e o final indicado. Cada parte aparece UMA vez só.
- O link do carrinho laranja aparece UMA vez só, no final.
- Não junte duas aberturas. Se a abertura for uma história, conte ela até o fim.
- Não invente características, materiais, medidas, números, quem usa ("profissionais", "tendência")
  nem histórias que não estejam acima.
- Nunca escreva a palavra "produto" no roteiro.
- Proibido: termos técnicos (anatômico, EVA, espessura, curvatura, ergonômico, design),
  exageros (absurdo, incrível, perfeito, máxima, show demais, um saco, cair pra trás)
  e frases com cara de IA (para tudo, olha isso, presta atenção, você precisa ver isso, repara).
- Nunca diga valores ou preços em números.
- Cada roteiro com 90 a 105 palavras.
- Palavras estrangeiras vão escritas do jeito que se fala (ex.: tri-mode vira "tri-môud").

Responda só com os {n} roteiros, na ordem do plano, separados por uma linha em branco,
sem números, sem aspas e sem títulos."""

def montar_plano(quantidade):
    linhas = []
    for i in range(quantidade):
        abertura = ABERTURAS[i % len(ABERTURAS)]
        final = FINAIS[i % len(FINAIS)]
        linhas.append(f"Roteiro {i + 1}: abertura = {abertura} | final = {final}")
    return "\n".join(linhas)

def limpar(nome):
    return re.sub(r"[^a-z0-9_-]", "", nome.strip().lower())

def lista_videos():
    videos = [os.path.basename(v) for v in glob.glob(f"prontos/{estado['produto']}_*.mp4")
              if os.path.getmtime(v) >= estado["inicio"]]
    videos.sort(key=lambda nome: int(re.findall(r"_(\d+)\.mp4", nome)[0]))
    return videos

def salvar_gravacoes(produto):
    pasta_produto = f"produtos/{produto}"
    os.makedirs(pasta_produto, exist_ok=True)
    for g in request.files.getlist("gravacoes"):
        if g.filename:
            g.save(os.path.join(pasta_produto, os.path.basename(g.filename)))
    return glob.glob(f"{pasta_produto}/*.mp4")

@app.route("/")
def pagina():
    return send_from_directory(".", "index.html")

@app.route("/produtos")
def produtos():
    os.makedirs("produtos", exist_ok=True)
    return jsonify(sorted(d for d in os.listdir("produtos")
                          if os.path.isdir(os.path.join("produtos", d))))

@app.route("/sobre/<produto>")
def sobre(produto):
    arquivo = f"produtos/{limpar(produto)}.txt"
    texto = open(arquivo, encoding="utf-8").read() if os.path.exists(arquivo) else ""
    return jsonify({"sobre": texto})

@app.route("/descrever", methods=["POST"])
def descrever():
    produto = limpar(request.form.get("produto", ""))
    if not produto:
        return jsonify({"erro": "Digite o nome do produto."}), 400
    videos = salvar_gravacoes(produto)
    if not videos:
        return jsonify({"erro": "Envie as gravações do produto primeiro."}), 400
    try:
        texto = gemini.descrever_produto(produto, videos)
    except Exception as e:
        return jsonify({"erro": f"A IA não respondeu: {e}"}), 502
    with open(f"produtos/{produto}.txt", "w", encoding="utf-8") as f:
        f.write(texto)
    return jsonify({"sobre": texto})

@app.route("/roteiros", methods=["POST"])
def roteiros():
    dados = request.get_json()
    produto = limpar(dados.get("produto", ""))
    sobre_produto = dados.get("sobre", "").strip()
    quantidade = max(1, min(20, int(dados.get("quantidade", 10))))
    if not produto or not sobre_produto:
        return jsonify({"erro": "Preencha o produto e o campo 'Sobre o produto'."}), 400
    os.makedirs("produtos", exist_ok=True)
    with open(f"produtos/{produto}.txt", "w", encoding="utf-8") as f:
        f.write(sobre_produto)
    prompt = REGRAS_ROTEIRO.format(produto=produto, sobre=sobre_produto,
                                   plano=montar_plano(quantidade), n=quantidade)
    try:
        texto = gemini.gerar_texto(prompt)
    except Exception as e:
        return jsonify({"erro": f"A IA não respondeu: {e}"}), 502
    blocos = [b.strip().strip('"') for b in re.split(r"\n\s*\n", texto) if b.strip()]
    return jsonify({"roteiros": "\n\n".join(blocos)})

def trabalhar(produto, lista_roteiros, tem_audios, voz, estilo):
    try:
        if not tem_audios:
            agora = time.time()
            for i, roteiro in enumerate(lista_roteiros, start=1):
                estado["etapa"] = f"Gerando as vozes ({i} de {len(lista_roteiros)})..."
                caminho = f"lote/audios/{i:02d}.wav"
                gemini.gerar_voz(roteiro, voz, estilo, caminho)
                os.utime(caminho, (agora + i, agora + i))
        estado["etapa"] = "Montando os vídeos..."
        ambiente = dict(os.environ, PYTHONIOENCODING="utf-8")
        processo = subprocess.Popen(
            [sys.executable, "-u", "gerar.py", produto],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", env=ambiente)
        for linha in processo.stdout:
            estado["log"] += linha
            if "Marcando" in linha:
                estado["etapa"] = "A IA está analisando as gravações..."
            elif "Gerando" in linha and "vídeos" in linha:
                estado["etapa"] = "Montando os vídeos..."
            if "✓" in linha or "✗" in linha:
                estado["feitos"] += 1
        processo.wait()
        if processo.returncode != 0:
            estado["erro"] = "Deu erro na montagem:\n" + estado["log"][-600:]
    except Exception as e:
        estado["erro"] = str(e)
    estado["rodando"] = False

@app.route("/gerar", methods=["POST"])
def gerar():
    if estado["rodando"]:
        return jsonify({"erro": "Já tem um lote rodando, espera terminar."}), 409

    produto = limpar(request.form.get("produto", ""))
    texto_roteiros = request.form.get("roteiros", "").strip()
    sobre_produto = request.form.get("sobre", "").strip()
    voz = request.form.get("voz", "Puck")
    estilo = request.form.get("estilo", "").strip()
    audios = [a for a in request.files.getlist("audios") if a.filename]
    datas = json.loads(request.form.get("datas_audios", "[]"))
    lista_roteiros = [r.strip() for r in re.split(r"\n\s*\n", texto_roteiros) if r.strip()]

    if not produto:
        return jsonify({"erro": "Escolha ou digite o nome do produto."}), 400
    if not lista_roteiros:
        return jsonify({"erro": "Gere ou cole os roteiros primeiro."}), 400
    if audios and len(audios) != len(lista_roteiros):
        return jsonify({"erro": f"São {len(lista_roteiros)} roteiros e {len(audios)} áudios. "
                                "Precisa ser igual, ou não envie áudios pra IA gerar as vozes."}), 400

    if not salvar_gravacoes(produto):
        return jsonify({"erro": "Esse produto ainda não tem gravação. Envie pelo menos um vídeo."}), 400
    if sobre_produto:
        with open(f"produtos/{produto}.txt", "w", encoding="utf-8") as f:
            f.write(sobre_produto)

    shutil.rmtree("lote/audios", ignore_errors=True)
    os.makedirs("lote/audios")
    if audios:
        if len(datas) != len(audios):
            datas = list(range(len(audios)))
        ordem = sorted(zip(datas, audios), key=lambda par: par[0])
        agora = time.time()
        for i, (_, audio) in enumerate(ordem, start=1):
            extensao = os.path.splitext(audio.filename)[1].lower()
            caminho = f"lote/audios/{i:02d}{extensao}"
            audio.save(caminho)
            os.utime(caminho, (agora + i, agora + i))
    with open("lote/roteiros.txt", "w", encoding="utf-8") as f:
        f.write("\n\n".join(lista_roteiros))

    estado.update(rodando=True, etapa="Começando...", feitos=0, total=len(lista_roteiros),
                  inicio=time.time(), produto=produto, erro="", log="")
    threading.Thread(target=trabalhar,
                     args=(produto, lista_roteiros, bool(audios), voz, estilo),
                     daemon=True).start()
    return jsonify({"ok": True})

@app.route("/status")
def status():
    return jsonify({"rodando": estado["rodando"], "etapa": estado["etapa"],
                    "feitos": estado["feitos"], "total": estado["total"],
                    "erro": estado["erro"], "videos": lista_videos()})

@app.route("/prontos/<nome>")
def video_pronto(nome):
    return send_from_directory("prontos", nome)

@app.route("/baixar-todos")
def baixar_todos():
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w") as zip_final:
        for nome in lista_videos():
            zip_final.write(os.path.join("prontos", nome), nome)
    memoria.seek(0)
    return send_file(memoria, mimetype="application/zip", as_attachment=True,
                     download_name=f"{estado['produto'] or 'videos'}.zip")

if __name__ == "__main__":
    print("Abra no navegador: http://localhost:5000")
    app.run(port=5000)