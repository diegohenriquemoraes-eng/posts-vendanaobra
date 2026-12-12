# Esteira "estilo Edits" do @vendanaobra (11/12/2026).
# O Diego sobe o video BRUTO pelo celular na pasta do Drive "Reels VNO - brutos (subir aqui)" e o resto e daqui:
#   editar   -> para cada bruto novo: transcreve (Groq), corta SO o comeco e o fim (nenhum corte no meio da fala),
#               escreve a frase-gatilho (a fala do cliente, em caixa-alta, poucas palavras) acima da cabeca,
#               entrega na pasta "Reels VNO - prontos" e reserva o proximo horario livre (4 por dia).
#   publicar -> publica pela Graph API o item cuja hora chegou, legenda "Siga o @vendanaobra".
#   ensaio   -> mostra a fila e o que sairia agora.
# Padrao copiado dos 66 Reels feitos no Edits entre 23/11 e 11/12/2026: fala comeca ~0,2 s depois do 1o quadro,
# o video acaba ~0,4 s depois da ultima palavra, pausas do meio ficam; frase em Instagram Sans Bold branca com
# contorno escuro fino, centrada a 17,5% da altura, ate ~84% da largura, uma linha se curta, duas equilibradas se nao.
import json, os, re, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
FILA = AQUI / "fila.json"            # escrita so pelo "editar"
PUBLICADOS = AQUI / "publicados.json"  # escrita so pelo "publicar" (arquivos separados: os dois rodam em paralelo)
LOG = AQUI / ("log_publicar.txt" if "publicar" in sys.argv[1:2] else "log.txt")
CONFIG = json.loads((AQUI / "config.json").read_text(encoding="utf-8"))
IG = "17841470188725651"
API = "https://graph.facebook.com/v24.0/"
HOSPEDE = os.environ.get("GITHUB_REPOSITORY", "diegohenriquemoraes-eng/posts-vendanaobra")
TAG = "reel-edits"
BRT = timezone(timedelta(hours=-3))
FONTE = RAIZ / "fontes" / "InstagramSans-Bold.ttf"
W, H = 1080, 1920


def agora():
    return datetime.now(BRT)


def log(*a):
    linha = f"[{agora():%d/%m %H:%M:%S}] " + " ".join(str(x) for x in a)
    print(linha, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(linha + "\n")


def ler(p, padrao):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else padrao


def gravar(p, dados):
    p.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- Drive
def drive_token():
    d = urllib.parse.urlencode({"client_id": os.environ["DRIVE_CLIENT_ID"], "client_secret": os.environ["DRIVE_CLIENT_SECRET"],
                                "refresh_token": os.environ["DRIVE_REFRESH"], "grant_type": "refresh_token"}).encode()
    return json.load(urllib.request.urlopen("https://oauth2.googleapis.com/token", d))["access_token"]


def drive_lista(at, pasta):
    q = urllib.parse.quote(f"'{pasta}' in parents and trashed=false and mimeType contains 'video/'")
    url = f"https://www.googleapis.com/drive/v3/files?q={q}&orderBy=createdTime&pageSize=100&fields=files(id,name,size,createdTime)"
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"Authorization": "Bearer " + at})))["files"]


def drive_baixar(at, fid, destino):
    req = urllib.request.Request(f"https://www.googleapis.com/drive/v3/files/{fid}?alt=media",
                                 headers={"Authorization": "Bearer " + at})
    with urllib.request.urlopen(req) as r, open(destino, "wb") as f:
        while True:
            b = r.read(8 << 20)
            if not b:
                break
            f.write(b)


def drive_subir(at, arq, nome, pasta):
    tam = os.path.getsize(arq)
    req = urllib.request.Request(
        "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&fields=id",
        data=json.dumps({"name": nome, "parents": [pasta]}).encode(), method="POST",
        headers={"Authorization": "Bearer " + at, "Content-Type": "application/json; charset=UTF-8",
                 "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(tam)})
    url = urllib.request.urlopen(req).headers["Location"]
    ini, pedaco = 0, 16 << 20
    with open(arq, "rb") as f:
        while True:
            f.seek(ini)
            dados = f.read(pedaco)
            fim = ini + len(dados) - 1
            try:
                return json.load(urllib.request.urlopen(urllib.request.Request(url, data=dados, method="PUT", headers={
                    "Content-Length": str(len(dados)), "Content-Range": f"bytes {ini}-{fim}/{tam}"}), timeout=180))["id"]
            except urllib.error.HTTPError as e:
                if e.code != 308:
                    raise
                ini = fim + 1


# ---------------------------------------------------------------- audio, fala e frase
def sh(*cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"{cmd[0]} falhou: {r.stderr[-800:]}")
    return r.stdout


def multipart(campos, arquivo):
    b = uuid.uuid4().hex
    corpo = b""
    for k, v in campos:
        corpo += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    corpo += (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="a.mp3"\r\n'
              f"Content-Type: audio/mpeg\r\n\r\n").encode() + Path(arquivo).read_bytes() + f"\r\n--{b}--\r\n".encode()
    return corpo, b


def transcrever(mp3):
    corpo, b = multipart([("model", "whisper-large-v3-turbo"), ("language", "pt"), ("response_format", "verbose_json"),
                          ("timestamp_granularities[]", "word"), ("temperature", "0")], mp3)
    for n in range(4):
        try:
            req = urllib.request.Request("https://api.groq.com/openai/v1/audio/transcriptions", data=corpo, method="POST",
                                         headers={"Authorization": "Bearer " + os.environ["GROQ_API_KEY"],
                                                  "Content-Type": f"multipart/form-data; boundary={b}", "User-Agent": "reel-edits"})
            return json.load(urllib.request.urlopen(req, timeout=300))
        except urllib.error.HTTPError as e:
            log("groq transcricao", e.code, e.read()[:200])
            time.sleep(20 * (n + 1))
    raise RuntimeError("transcricao falhou")


def energia(wav):
    """RMS em dB a cada 10 ms do wav mono 16 kHz."""
    import numpy as np
    x = np.frombuffer(Path(wav).read_bytes()[44:], dtype=np.int16).astype(np.float32) / 32768
    n = len(x) // 160
    q = x[: n * 160].reshape(n, 160)
    return 20 * np.log10(np.sqrt((q ** 2).mean(axis=1)) + 1e-6)


def pontas(palavras, db, dur):
    """Inicio e fim do corte: a voz medida na energia do audio, perto da 1a e da ultima palavra do Whisper."""
    import numpy as np
    lim = float(np.percentile(db, 90)) - 18
    voz = db >= lim

    def tem_voz(a, b):
        i, j = max(0, int(a * 100)), min(len(voz), int(b * 100) + 1)
        return voz[i:j].any()

    reais = [p for p in palavras if tem_voz(p["start"], p["end"])] or palavras   # descarta "palavra" inventada no silencio
    w0, w1 = reais[0]["start"], reais[-1]["end"]
    i0 = max(0, int((w0 - 0.4) * 100))
    on = next((k for k in range(i0, min(len(voz), int((w0 + 0.3) * 100))) if voz[k]), int(w0 * 100)) / 100
    j1 = min(len(voz) - 1, int((w1 + 0.6) * 100))
    off = next((k for k in range(j1, max(0, int((w1 - 0.3) * 100)), -1) if voz[k]), int(w1 * 100)) / 100
    ini = max(0.0, on - CONFIG["folga_inicio"])
    fim = min(dur, off + CONFIG["folga_fim"])
    return round(ini, 3), round(fim, 3)


def groq_chat(msgs):
    for modelo in ("openai/gpt-oss-120b", "llama-3.3-70b-versatile"):
        try:
            req = urllib.request.Request("https://api.groq.com/openai/v1/chat/completions", method="POST",
                                         data=json.dumps({"model": modelo, "messages": msgs, "temperature": 0,
                                                          "response_format": {"type": "json_object"}}).encode(),
                                         headers={"Authorization": "Bearer " + os.environ["GROQ_API_KEY"],
                                                  "Content-Type": "application/json", "User-Agent": "reel-edits"})
            r = json.load(urllib.request.urlopen(req, timeout=120))
            return json.loads(r["choices"][0]["message"]["content"])
        except Exception as e:
            log("groq chat", modelo, str(e)[:200])
    raise RuntimeError("frase: groq indisponivel")


def frase_gatilho(texto):
    exemplos = (AQUI / "frases_modelo.txt").read_text(encoding="utf-8").strip()
    sistema = (
        "Você escreve a frase-gatilho que fica fixa acima da cabeça do Diego nos Reels do @vendanaobra "
        "(vendas para empresas da construção civil). Na maioria das vezes, a frase é a FALA DO CLIENTE que o vídeo "
        "responde (objeção, pedido ou pergunta), escrita como o cliente fala; quando o vídeo não gira em torno de "
        "uma fala de cliente, é a ideia central em poucas palavras.\n"
        "Quando o Diego cita no vídeo o que o cliente diz (em geral logo na primeira frase), copie essa fala quase "
        "literalmente, enxugando só o que sobrar (ex.: fala 'Eu não entendi o que você colocou no orçamento' -> "
        "NÃO ENTENDI O QUE ESTÁ NO ORÇAMENTO). Nunca descreva a situação de fora ('ORÇAMENTO CONFUSO'): a frase é "
        "a voz do cliente.\n"
        "Regras: de 3 a 8 palavras; caixa-alta; sem ponto final; ponto de interrogação só se for pergunta; vírgula "
        "só onde a gramática pede; acentuação correta; nada de emoji, aspas ou travessão; use as palavras que "
        "aparecem na fala do vídeo sempre que possível.\n"
        "Frases já usadas pelo Diego (siga este estilo, não repita):\n" + exemplos +
        '\nResponda só com JSON: {"frase": "..."}')
    r = groq_chat([{"role": "system", "content": sistema}, {"role": "user", "content": "Transcrição do vídeo:\n" + texto}])
    f = re.sub(r"[\"“”«»—–]", "", str(r.get("frase", ""))).strip().rstrip(".").upper()
    f = re.sub(r"\s+", " ", f)
    if not (2 <= len(f.split()) <= 10):
        raise RuntimeError(f"frase fora do padrão: {f!r}")
    return f


# ---------------------------------------------------------------- desenho e render
def linhas_da_frase(frase):
    p = frase.split()
    if len(p) <= 4 and len(frase) <= 20:
        return [frase]
    # como nos Reels dele: a 1a linha igual ou mais larga que a 2a ("ME ENVIA A PROPOSTA / ATÉ AMANHÃ")
    cortes = [k for k in range(1, len(p)) if len(" ".join(p[:k])) >= len(" ".join(p[k:]))] or list(range(1, len(p)))
    melhor = min(cortes, key=lambda k: abs(len(" ".join(p[:k])) - len(" ".join(p[k:]))))
    return [" ".join(p[:melhor]), " ".join(p[melhor:])]


def desenhar(frase, destino):
    """Estilo "Clássico" com contorno do Instagram/Edits (12/12/2026, conferido em zoom contra os Reels dele):
    Instagram Sans Bold engrossada (traço branco de `engrossar` px) + contorno preto cheio de `contorno` px."""
    from PIL import Image, ImageDraw, ImageFont
    linhas = linhas_da_frase(frase)
    emb, cont = CONFIG["engrossar"], CONFIG["contorno"]
    larg_max = int(W * CONFIG["texto_largura"])
    tam = CONFIG["texto_tam_max"]
    while tam > 40:
        f = ImageFont.truetype(str(FONTE), tam)
        if max(f.getlength(l) for l in linhas) + 2 * emb <= larg_max:
            break
        tam -= 1
    f = ImageFont.truetype(str(FONTE), tam)
    passo = int(tam * 1.12)
    alt_bloco = passo * (len(linhas) - 1) + tam
    y0 = int(H * CONFIG["texto_y"] - alt_bloco / 2)
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    pos = [((W - f.getlength(l)) / 2, y0 + i * passo, l) for i, l in enumerate(linhas)]
    for x, y, l in pos:
        d.text((x, y), l, font=f, fill=(0, 0, 0, 255), stroke_width=emb + cont, stroke_fill=(0, 0, 0, 255))
    for x, y, l in pos:
        d.text((x, y), l, font=f, fill=(255, 255, 255, 255), stroke_width=emb, stroke_fill=(255, 255, 255, 255))
    im.save(destino)
    return tam, linhas


def filtro_cor(video):
    """iPhone grava em HDR (HLG/Dolby Vision): leva para SDR bt709 com a calibragem aprovada no editor-nuvem (25/11)."""
    out = sh("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=color_transfer,width,height:stream_side_data=rotation", "-of", "json", str(video))
    s = json.loads(out)["streams"][0]
    w, h = s["width"], s["height"]
    rot = next((abs(int(d.get("rotation", 0))) for d in s.get("side_data_list", []) if "rotation" in d), 0)
    if rot in (90, 270):
        w, h = h, w
    # escala para cobrir 1080x1920 e corta o que sobrar (o bruto do iPhone ja e 9:16)
    k = max(W / w, H / h)
    sw, sh_ = int(round(w * k / 2) * 2), int(round(h * k / 2) * 2)
    tr = s.get("color_transfer", "")
    if tr in ("arib-std-b67", "smpte2084"):
        cor = (f"zscale=w={sw}:h={sh_}:filter=lanczos:tin={tr}:min=bt2020nc:pin=bt2020:rin=tv:t=linear:npl=90,"
               "format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=linear:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
    else:
        cor = f"scale={sw}:{sh_}:flags=lanczos,format=yuv420p"
    return f"{cor},crop={W}:{H}"


def editar_um(at, b, pasta_tmp):
    bruto = pasta_tmp / ("bruto" + Path(b["name"]).suffix.lower())
    drive_baixar(at, b["id"], bruto)
    dur = float(sh("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(bruto)).strip())
    wav, mp3 = pasta_tmp / "a.wav", pasta_tmp / "a.mp3"
    sh("ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(bruto), "-vn", "-ac", "1", "-ar", "16000", str(wav))
    sh("ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(wav), "-b:a", "48k", str(mp3))
    tr = transcrever(mp3)
    palavras = tr.get("words") or []
    if not palavras:
        raise RuntimeError("sem fala no video")
    ini, fim = pontas(palavras, energia(wav), dur)
    texto = tr.get("text", "").strip()
    frase = frase_gatilho(texto)
    png = pasta_tmp / "frase.png"
    tam, linhas = desenhar(frase, png)
    saida = pasta_tmp / "pronto.mp4"
    sh("ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{ini}", "-to", f"{fim}", "-i", str(bruto), "-i", str(png),
       "-filter_complex", f"[0:v]{filtro_cor(bruto)},setsar=1[v];[v][1:v]overlay=0:0:format=auto,format=yuv420p[o]",
       "-map", "[o]", "-map", "0:a:0", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "9M", "-bufsize", "18M", "-r", "30",
       "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
       "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(saida))
    return {"ini": ini, "fim": fim, "dur_bruto": round(dur, 2), "frase": frase, "linhas": linhas, "tam": tam,
            "texto": texto, "saida": saida}


# ---------------------------------------------------------------- horarios
def proximo_horario(fila):
    ocupados = {(x["data"], x["hora"]) for x in fila if x.get("data")}
    minimo = agora() + timedelta(minutes=CONFIG["antecedencia_min"])
    dia = minimo.date()
    for _ in range(400):
        for hh in CONFIG["horarios"]:
            t = datetime.strptime(f"{dia} {hh}", "%Y-%m-%d %H:%M").replace(tzinfo=BRT)
            if t >= minimo and (str(dia), hh) not in ocupados:
                return str(dia), hh
        dia += timedelta(days=1)
    raise RuntimeError("sem horario livre")


def cmd_editar():
    fila = ler(FILA, [])
    vistos = {x["bruto_id"]: x for x in fila}
    at = drive_token()
    novos = [b for b in drive_lista(at, CONFIG["pasta_brutos"])
             if b["id"] not in vistos or (vistos[b["id"]].get("estado") == "erro" and vistos[b["id"]].get("tentativas", 0) < 3)]
    if not novos:
        log("editar: nenhum bruto novo")
        return
    for b in novos[: CONFIG["max_por_rodada"]]:
        item = vistos.get(b["id"]) or {"bruto_id": b["id"], "bruto_nome": b["name"]}
        if item not in fila:
            fila.append(item)
        t0 = time.time()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                r = editar_um(at, b, Path(tmp))
                data, hora = item.get("data"), item.get("hora")
                if not data:
                    data, hora = proximo_horario(fila)
                nome = f"{data} {hora.replace(':', 'h')} - {r['frase'].replace('?', '').replace('/', ' ')}.mp4"
                at = drive_token()
                pid = drive_subir(at, r["saida"], nome, CONFIG["pasta_prontos"])
            item.update({k: v for k, v in r.items() if k != "saida"})
            item.update(pronto_id=pid, pronto_nome=nome, data=data, hora=hora, estado="na_fila",
                        editado=agora().strftime("%d/%m %H:%M"))
            item.pop("erro", None)
            log(f"editado em {time.time() - t0:.0f} s:", b["name"], "->", data, hora, "|", r["frase"],
                f"| corte {r['ini']}-{r['fim']} de {r['dur_bruto']} s")
        except Exception as e:
            item.update(estado="erro", erro=str(e)[:300], tentativas=item.get("tentativas", 0) + 1)
            log("ERRO ao editar", b["name"], str(e)[:300])
        gravar(FILA, fila)


# ---------------------------------------------------------------- publicar
def token_ig():
    return os.environ["IG_PUBLICAR_TOKEN"].strip()


def chamada(url, dados=None, espera=180):
    try:
        return json.load(urllib.request.urlopen(urllib.request.Request(url, data=dados), timeout=espera))
    except urllib.error.HTTPError as e:
        return {"erro_http": e.code, "corpo": e.read().decode(errors="replace")[:500]}
    except Exception as e:
        return {"erro": str(e)[:300]}


def gh(*args):
    return subprocess.run(["gh", *args], capture_output=True, text=True)


def devido(fila, pub):
    hoje, hora = agora().strftime("%Y-%m-%d"), (agora() + timedelta(minutes=45)).strftime("%H:%M")
    ontem = (agora() - timedelta(hours=CONFIG["atraso_max_h"])).strftime("%Y-%m-%d %H:%M")
    for x in sorted(fila, key=lambda x: (x.get("data", ""), x.get("hora", ""))):
        if x.get("estado") != "na_fila" or x["bruto_id"] in pub:
            continue
        if f"{x['data']} {x['hora']}" < ontem:
            continue   # passou muito da hora (robo parado): nao despeja atrasado
        if x["data"] < hoje or (x["data"] == hoje and x["hora"] <= hora):
            return x
    return None


def cmd_publicar(ensaio=False):
    fila, pub = ler(FILA, []), ler(PUBLICADOS, {})
    if ensaio:
        for x in fila:
            print(x.get("data"), x.get("hora"), x.get("estado"), pub.get(x["bruto_id"], {}).get("estado", ""), "|", x.get("frase"), x.get("erro", ""))
        print("devido agora:", (devido(fila, pub) or {}).get("pronto_nome"))
        return
    item = devido(fila, pub)
    if not item:
        log("publicar: nada devido agora")
        return
    if any(v.get("estado") in ("publicando", "falhou") for v in pub.values()):
        log("ATENCAO: uma publicacao anterior parou no meio; conferir no Instagram e limpar publicados.json")
        return
    tok, at = token_ig(), drive_token()
    vid = AQUI / f"re-{item['bruto_id'][:10]}.mp4"
    drive_baixar(at, item["pronto_id"], vid)
    if gh("release", "view", TAG, "-R", HOSPEDE).returncode:
        gh("release", "create", TAG, "-R", HOSPEDE, "--title", "Reel estilo Edits (temporario)",
           "--notes", "Arquivos temporarios para a Graph API do Instagram; apagados depois da publicacao.")
    r = gh("release", "upload", TAG, str(vid), "-R", HOSPEDE, "--clobber")
    if r.returncode:
        raise SystemExit(f"upload do asset falhou: {r.stderr[:300]}")
    url_v = f"https://github.com/{HOSPEDE}/releases/download/{TAG}/{vid.name}"
    try:
        r = chamada(API + IG + "/media", urllib.parse.urlencode({
            "media_type": "REELS", "video_url": url_v, "caption": CONFIG["legenda"], "share_to_feed": "true",
            "access_token": tok}).encode())
        if "id" not in r:
            log("container recusado:", r)
            return
        cid = r["id"]
        for _ in range(60):
            time.sleep(10)
            s = chamada(API + cid + "?" + urllib.parse.urlencode({"fields": "status_code,status", "access_token": tok}))
            if s.get("status_code") in ("FINISHED", "ERROR", "EXPIRED"):
                break
        if s.get("status_code") != "FINISHED":
            log("container nao ficou pronto:", s)
            return
        alvo = datetime.strptime(item["data"] + " " + item["hora"], "%Y-%m-%d %H:%M").replace(tzinfo=BRT)
        falta = (alvo - agora()).total_seconds()
        if falta > 0:
            log(f"container pronto; esperando {falta:.0f} s ate {item['hora']}")
            time.sleep(falta)
        pub[item["bruto_id"]] = {"estado": "publicando"}
        gravar(PUBLICADOS, pub)
        p = {}
        for n in range(3):
            p = chamada(API + IG + "/media_publish", urllib.parse.urlencode({"creation_id": cid, "access_token": tok}).encode())
            if "id" in p:
                break
            log("media_publish tentativa", n + 1, p)
            time.sleep(20)
        if "id" not in p:
            pub[item["bruto_id"]] = {"estado": "falhou", "resposta": str(p)[:300]}
            gravar(PUBLICADOS, pub)
            return
        m = chamada(API + p["id"] + "?" + urllib.parse.urlencode({"fields": "permalink", "access_token": tok}))
        pub[item["bruto_id"]] = {"estado": "publicado", "media_id": p["id"], "permalink": m.get("permalink"),
                                 "quando": agora().strftime("%d/%m %H:%M"), "frase": item["frase"]}
        gravar(PUBLICADOS, pub)
        log("PUBLICADO", item["pronto_nome"], m.get("permalink"))
    finally:
        gh("release", "delete-asset", TAG, vid.name, "-R", HOSPEDE, "--yes")


if __name__ == "__main__":
    modo = sys.argv[1] if len(sys.argv) > 1 else "ensaio"
    if modo == "editar":
        cmd_editar()
    elif modo == "testar":   # testar <id do Drive>: edita e entrega na pasta de prontos como TESTE, sem entrar na fila
        at = drive_token()
        m = json.load(urllib.request.urlopen(urllib.request.Request(
            f"https://www.googleapis.com/drive/v3/files/{sys.argv[2]}?fields=id,name", headers={"Authorization": "Bearer " + at})))
        with tempfile.TemporaryDirectory() as tmp:
            r = editar_um(at, m, Path(tmp))
            pid = drive_subir(drive_token(), r["saida"], f"TESTE - {r['frase'].replace('?', '')}.mp4", CONFIG["pasta_prontos"])
        log("TESTE", m["name"], "->", pid, "|", r["frase"], f"| corte {r['ini']}-{r['fim']} de {r['dur_bruto']} s", "|", r["texto"][:300])
    elif modo == "publicar":
        cmd_publicar()
    else:
        cmd_publicar(ensaio=True)
