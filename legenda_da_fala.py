"""Legenda tirada da FALA do Reel, para quando a legenda do Instagram nao tem texto.

POR QUE ISSO EXISTE (01/12/2026)
--------------------------------
Desde 20/11/2026 o Diego posta os Reels com a legenda so "Siga o @vendanaobra"
(o Reel de teste tambem sai assim, pedido de 25/11). Os distribuidores do TikTok,
do Threads e do Pinterest pulavam Reel "sem legenda" — 23 videos ficaram so no
Instagram, nas tres redes. O texto que falta esta no proprio video: o Diego fala
o gancho nos primeiros segundos.

Caminho: baixa o video, tira o audio (ffmpeg, que o runner do GitHub ja tem),
transcreve no Whisper do Groq (gratis, mesma chave GROQ_API_KEY do titulo do
Short) e pede ao Groq uma legenda curta: 1a linha = gancho, 2-3 linhas de
ideia, sem numero que nao esteja na fala. Se o chat falhar, usa as primeiras
frases da transcricao. Sem chave ou sem fala aproveitavel, devolve None e o
distribuidor pula como antes.

O retorno tem o formato de uma legenda do Instagram (linhas de texto), para
entrar direto em montar_legenda / montar_texto / titulo_para_busca.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import tempfile
import urllib.request
import uuid

GROQ = "https://api.groq.com/openai/v1"
UA = "VendaNaObra-Distribuidor/1.0"  # sem UA proprio o Groq devolve 403 ao urllib

_cache: dict[str, str | None] = {}


def _chave() -> str:
    return os.environ.get("GROQ_API_KEY", "").strip()


def _transcrever(audio: pathlib.Path) -> str:
    limite = "----vno" + uuid.uuid4().hex
    partes = []
    for nome, valor in (("model", "whisper-large-v3-turbo"), ("language", "pt"),
                        ("response_format", "text"), ("temperature", "0")):
        partes.append(f'--{limite}\r\nContent-Disposition: form-data; name="{nome}"\r\n\r\n{valor}\r\n'.encode())
    partes.append(
        f'--{limite}\r\nContent-Disposition: form-data; name="file"; filename="{audio.name}"\r\n'
        f"Content-Type: {'video/mp4' if audio.suffix == '.mp4' else 'audio/mpeg'}\r\n\r\n".encode()
        + audio.read_bytes() + b"\r\n"
    )
    partes.append(f"--{limite}--\r\n".encode())
    req = urllib.request.Request(
        f"{GROQ}/audio/transcriptions", data=b"".join(partes),
        headers={"Authorization": f"Bearer {_chave()}", "User-Agent": UA,
                 "Content-Type": f"multipart/form-data; boundary={limite}"},
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read().decode("utf-8").strip()


def _escrever(fala: str) -> str | None:
    pedido = (
        "Abaixo está a transcrição de um vídeo curto do Diego Moraes, que ensina VENDAS "
        "para vendedores da construção civil (esquadrias, vidros, marcenaria, obra). "
        "Escreva a LEGENDA do vídeo para TikTok, em português correto.\n"
        "Formato: 1ª linha = o gancho, de preferência a fala literal do cliente entre aspas "
        "ou a frase mais forte do vídeo (até 90 caracteres); depois uma linha em branco e "
        "2 ou 3 frases curtas com a ideia central do vídeo.\n"
        "Regras: sem emoji, sem hashtag, sem link, sem @; não invente número, nome ou fato "
        "que não esteja na transcrição; não use 'Como' no começo; devolva só a legenda.\n\n"
        f"TRANSCRIÇÃO:\n{fala[:4000]}"
    )
    # groq/compound-mini saiu do Groq (404 em 01/12/2026). gpt-oss-120b com
    # include_reasoning=false devolve a resposta em `content`.
    corpo = json.dumps({"model": "openai/gpt-oss-120b", "reasoning_effort": "low",
                        "include_reasoning": False, "temperature": 0.3, "max_tokens": 1200,
                        "messages": [{"role": "user", "content": pedido}]}).encode("utf-8")
    req = urllib.request.Request(
        f"{GROQ}/chat/completions", data=corpo,
        headers={"Authorization": f"Bearer {_chave()}", "Content-Type": "application/json",
                 "User-Agent": UA},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        texto = json.load(r)["choices"][0]["message"]["content"].strip()
    texto = re.sub(r"#\w+", "", texto)
    texto = re.sub(r"https?://\S+", "", texto).strip()
    return texto if len(texto) >= 30 else None


def _extrair(fala: str) -> str:
    """Sem o chat: as primeiras frases da fala, como legenda simples."""
    frases = re.split(r"(?<=[.!?])\s+", fala)
    gancho = frases[0][:90]
    resto = ""
    for f in frases[1:]:
        if len(resto) + len(f) > 400:
            break
        resto = f"{resto} {f}".strip()
    return f"{gancho}\n\n{resto}".strip()


def legenda_da_fala(midia: dict) -> str | None:
    """Legenda escrita a partir do audio do Reel; None se nao houver como."""
    mid = midia["id"]
    if mid in _cache:
        return _cache[mid]
    _cache[mid] = None
    if not _chave() or not midia.get("media_url"):
        return None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            video = pathlib.Path(tmp) / "v.mp4"
            audio = pathlib.Path(tmp) / "a.mp3"
            urllib.request.urlretrieve(midia["media_url"], video)
            try:
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-vn",
                                "-ac", "1", "-ar", "16000", "-b:a", "48k", str(audio)], check=True)
            except FileNotFoundError:
                # O ubuntu-latest do GitHub nao traz mais o ffmpeg (01/12/2026). O Whisper
                # do Groq aceita mp4 direto ate 25 MB; Reel de 1 a 2 min cabe.
                if video.stat().st_size > 24_000_000:
                    raise
                audio = video
            fala = _transcrever(audio)
    except Exception as e:
        print(f"  (sem transcricao: {e})")
        return None
    if len(fala) < 40:
        print("  (fala curta demais para virar legenda)")
        return None
    try:
        texto = _escrever(fala)
    except Exception as e:
        print(f"  (Groq indisponivel para a legenda, usando a fala: {e})")
        texto = None
    _cache[mid] = texto or _extrair(fala)
    return _cache[mid]
