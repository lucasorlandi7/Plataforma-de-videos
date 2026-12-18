import os
import re
import json
import time
import wave
import glob
import base64
import shutil
import tempfile
import subprocess
import urllib.request
import urllib.error

URL = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
MODELOS_TEXTO = ["gemini-flash-latest", "gemini-3.5-flash-lite"]
MODELOS_VOZ = ["gemini-3.1-flash-tts-preview", "gemini-3.8-flash-lite-tts", "gemini-3.8-flash-tts"]

def _chave():
    chave = os.environ.get("GEMINI_API_KEY")
    if not chave:
        raise RuntimeError("Não achei a GEMINI_API_KEY. Rode o setx e reabra o VS Code.")
    return chave

def _chamar(modelo, corpo):
    req = urllib.request.Request(URL.format(modelo), data=json.dumps(corpo).encode("utf-8"),
                                 headers={"Content-Type": "application/json",
                                          "x-goog-api-key": _chave()})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())

def _tentar(modelos, montar_corpo):
    """Tenta cada modelo; se todos recusarem, espera 30s e tenta de novo (até 3 rodadas)."""
    ultimo_erro = ""
    for rodada in range(3):
        for modelo in modelos:
            try:
                return _chamar(modelo, montar_corpo(modelo))
            except urllib.error.HTTPError as e:
                ultimo_erro = f"{modelo} recusou ({e.code}): {e.read().decode()[:200]}"
                print(ultimo_erro)
        if rodada < 2:
            time.sleep(30)
    raise RuntimeError(ultimo_erro)

def gerar_texto(prompt):
    resposta = _tentar(MODELOS_TEXTO, lambda modelo: {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.9}})
    return "".join(p.get("text", "") for p in resposta["candidates"][0]["content"]["parts"])

def gerar_voz(texto, voz, estilo, caminho):
    def corpo(modelo):
        fala = texto if "3.8" in modelo else f"{estilo}\nLeia o texto a seguir:\n{texto}"
        return {"contents": [{"parts": [{"text": fala}]}],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voz}}}}}
    resposta = _tentar(MODELOS_VOZ, corpo)
    parte = next(p for p in resposta["candidates"][0]["content"]["parts"] if "inlineData" in p)
    audio = base64.b64decode(parte["inlineData"]["data"])
    taxa = 24000
    achou = re.search(r"rate=(\d+)", parte["inlineData"].get("mimeType", ""))
    if achou:
        taxa = int(achou.group(1))
    with wave.open(caminho, "wb") as w:   # a API manda o som "cru"; aqui vira .wav
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(taxa)
        w.writeframes(audio)

def descrever_produto(produto, videos):
    temp = tempfile.mkdtemp()
    partes = [{"text": f"""Estas são gravações POV (só mãos e produto) do produto "{produto}",
que vai ser vendido no TikTok Shop. Olhando SÓ o que aparece nos frames, escreva em português do Brasil,
com palavras simples do dia a dia:

1. O que é o produto e pra que serve, em 1 frase curta.
2. O que aparece nas gravações: uma lista curta de ações e cenas (ex.: "colocando água", "na mesa", "na mão").
3. NUNCA: uma lista do que não deve ser mostrado ou dito, se algo nos frames puder parecer defeito
   (ex.: produto dobrando, amassado, apagado quando devia estar aceso).

Proibido: elogios, linguagem de propaganda, termos técnicos, materiais, medidas,
quem usa o produto ("profissionais", "tendência", "febre") e qualquer coisa que não dê pra ver nos frames.
Escreva só os 3 itens, sem título e sem introdução."""}]
    for n, video in enumerate(videos):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", video,
                        "-vf", "fps=0.5,scale=320:-2", "-q:v", "5",
                        f"{temp}/{n}_%04d.jpg"])
    for frame in sorted(glob.glob(f"{temp}/*.jpg"))[:60]:
        dados = base64.b64encode(open(frame, "rb").read()).decode()
        partes.append({"inline_data": {"mime_type": "image/jpeg", "data": dados}})
    shutil.rmtree(temp)
    resposta = _tentar(MODELOS_TEXTO, lambda modelo: {
        "contents": [{"parts": partes}],
        "generationConfig": {"temperature": 0.3}})
    return "".join(p.get("text", "") for p in resposta["candidates"][0]["content"]["parts"]).strip()