# Plataforma de Vídeos para TikTok Shop

Plataforma que automatiza a produção de vídeos narrados de produtos para TikTok Shop.
A partir das gravações do produto, ela gera os roteiros, as narrações e monta os vídeos
prontos para postar, em lote.

Criei para resolver um problema real: eu produzia esses vídeos à mão como afiliado
e levava horas para cada lote. Com a plataforma, um lote de 10 vídeos sai em minutos.

## Demonstração

![Produto, descrição e roteiros gerados pela IA](tela-1.png)

![Vídeos gerados prontos para download](tela-2.png)

## Como funciona

1. **Cadastro do produto:** envio das gravações reais do produto.
2. **Descrição com IA:** o Gemini analisa os frames das gravações e descreve o produto.
3. **Roteiros com IA:** gerados a partir de regras de copy e roteiros aprovados.
   O servidor distribui ganchos e chamadas para ação para que os roteiros não se repitam.
4. **Narração:** texto para fala pela API do Gemini (ou áudios enviados manualmente).
5. **Marcação de cenas:** a IA analisa as gravações e cria as cenas e regras
   (qual cena mostrar para cada palavra da narração), evitando trechos ruins.
6. **Montagem:** corte automático das pausas da narração, escolha das cenas por palavra-chave
   e montagem do vídeo vertical 1080x1920 com FFmpeg.
7. **Download:** os vídeos do lote saem num arquivo .zip.

## Tecnologias

- **Python**: processamento e servidor
- **Flask**: servidor web e API
- **FFmpeg**: corte de áudio, detecção de silêncio e montagem de vídeo
- **API do Gemini**: visão computacional (análise de frames), geração de texto e de voz
- **HTML, CSS e JavaScript**: interface web

## Estrutura

| Arquivo | Função |
|---|---|
| `servidor.py` | Servidor Flask: recebe os pedidos da página e coordena o lote |
| `gemini.py` | Comunicação com a API do Gemini (texto, voz e imagens) |
| `marcar_cenas.py` | Analisa as gravações e cria as cenas do produto |
| `gerar.py` | Corta pausas, escolhe as cenas e monta os vídeos |
| `index.html` | Interface web |

## Como rodar

Pré-requisitos: Python 3, FFmpeg e uma chave da API do Gemini.

```
pip install -r requirements.txt
setx GEMINI_API_KEY "sua_chave"
python servidor.py
```

Abra http://localhost:5000 no navegador.

## Próximos passos

- Back-end em Java com Spring Boot e banco de dados PostgreSQL
- Contas de usuário
- Sincronia por palavra com Whisper
