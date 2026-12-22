#!/usr/bin/env python3
"""Todo dia: o vídeo mais novo do canal (ou o anterior que ainda não saiu) vira um Short
"mostra o original, depois comenta", publicado nos canais e no grupo do Telegram.

  diario.py            faz (ou retoma) a edição do dia
  diario.py --status   o que está feito
  diario.py --so-video para antes de publicar

Cada etapa só roda se a saída dela ainda não existe: rodar de novo retoma de onde parou.
"""
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

AQUI = Path(__file__).resolve().parent
HOME = Path.home()
CFG = json.loads((AQUI / "config.json").read_text())
ESTADO = AQUI / "estado.json"
RC = HOME / "projetos/reelcomenta"
ESPERA_COTA = HOME / "projetos/explicavideos/bot/claude-espera-cota.sh"
TG = HOME / "projetos/telegramtopicosindex"
PAUSA_LISTA = 60


class Falha(Exception):
    pass


def log(*a):
    print(f"{datetime.now():%F %T}", *a, flush=True)


def ler_estado():
    if ESTADO.exists():
        return json.loads(ESTADO.read_text())
    return {"usados": [], "atual": None, "feitos": [], "topico": None}


def gravar(e):
    tmp = ESTADO.with_suffix(".tmp")
    tmp.write_text(json.dumps(e, ensure_ascii=False, indent=1))
    tmp.replace(ESTADO)


def rodar(cmd, cwd=None, timeout=3600, saida=False):
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, timeout=timeout, capture_output=True, text=True)
    if r.returncode:
        raise Falha(f"{' '.join(str(c) for c in cmd[:3])}: {(r.stderr or r.stdout).strip()[-500:]}")
    return r.stdout if saida else None


# ---------------------------------------------------------------- escolher o vídeo
def listar_canal():
    """mais novo primeiro; a listagem do TikTok falha às vezes, então guarda a última boa."""
    cache = AQUI / "canal.txt"
    ytdlp = shutil.which("yt-dlp") or str(HOME / ".local/bin/yt-dlp")
    cid = (AQUI / "channel_id.txt").read_text().strip()
    fontes = [f"https://www.tiktok.com/@{CFG['perfil']}", f"tiktokuser:{cid}"]
    for tentativa in range(6):
        try:
            out = rodar([ytdlp, "--no-warnings", "--flat-playlist", "--playlist-end", "300", "--print",
                         "%(id)s|%(upload_date,timestamp)s", fontes[tentativa % 2]], timeout=300, saida=True)
            if re.search(r"^\d+\|", out, re.M):
                # junta com o que já se sabia: uma listagem parcial não apaga os antigos
                antigas = cache.read_text().splitlines() if cache.exists() else []
                linhas = {l.split("|")[0]: l for l in antigas + out.splitlines() if re.match(r"\d+\|", l)}
                cache.write_text("\n".join(linhas[i] for i in sorted(linhas, key=int, reverse=True)) + "\n")
                break
        except (Falha, subprocess.TimeoutExpired, OSError) as err:
            log(f"listagem falhou ({tentativa + 1}/6):", str(err)[-150:])
        time.sleep(PAUSA_LISTA)
    if not cache.exists():
        raise Falha("sem listagem do canal")
    return [l.split("|")[0] for l in cache.read_text().splitlines() if re.match(r"\d+\|", l)]


def escolher(ids, usados):
    return next((i for i in ids if i not in set(usados)), None)


# ---------------------------------------------------------------- agentes (assinatura)
def claude(prompt, saida):
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")}
    r = subprocess.run(["bash", str(ESPERA_COTA), str(saida), "--model", CFG["modelo"],
                        "--allowedTools", "Read,Write,Edit,WebSearch,WebFetch", "--disallowedTools", "Bash,Agent"],
                       input=prompt, text=True, env=env, cwd=AQUI, timeout=13 * 3600)
    linhas = Path(saida).read_text().strip().splitlines() if Path(saida).exists() else []
    if r.returncode or not linhas or not linhas[-1].startswith("RESULT:"):
        raise Falha(f"claude não respondeu RESULT ({saida})")
    return linhas[-1][7:].strip()


def escrever_roteiro(p, correcao=""):
    prompt = (AQUI / "prompts/roteiro.md").read_text().replace("{{pasta}}", str(p)).replace(
        "{{data}}", f"{date.today():%d/%m/%Y}").replace("{{correcao}}", correcao or "(nenhuma)")
    claude(prompt, p / "roteiro.resposta.txt")
    for nome in ("roteiro.yaml", "post.json"):
        if not (p / nome).exists():
            raise Falha(f"o agente não gravou {nome}")


def revisar(p, prompt_nome, saida):
    return claude((AQUI / f"prompts/{prompt_nome}").read_text().replace("{{pasta}}", str(p)), p / saida)


# ---------------------------------------------------------------- montagem
def duracao(v):
    return float(rodar(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", v], saida=True))


def abertura_real(p):
    """primeiros segundos: o vídeo original, com o som dele, antes de qualquer comentário."""
    original, comentado, final = p / "ref/reel.mp4", p / "video.mp4", p / "final.mp4"
    n = min(float(CFG["segundos_original"]), duracao(original))
    faixa = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    d = ImageDraw.Draw(faixa)
    fonte = HOME / ".local/share/fonts/Anton-Regular.ttf"
    fonte = fonte if fonte.exists() else Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    d.rounded_rectangle((60, 1560, 1020, 1800), 28, fill=(11, 15, 20, 225))
    d.text((540, 1630), "PRIMEIRO, O VÍDEO ORIGINAL", font=ImageFont.truetype(str(fonte), 68), fill="white", anchor="mm")
    d.text((540, 1735), "depois eu comento", font=ImageFont.truetype(str(fonte), 54), fill=(226, 162, 59), anchor="mm")
    png = p / "build/faixa.png"
    faixa.save(png)
    tem_som = bool(rodar(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                          "-of", "csv=p=0", original], saida=True).strip())
    som = ["-i", original] if tem_som else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    norm = "aresample=48000,aformat=channel_layouts=stereo"
    fc = (f"[0:v]scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,"
          f"setsar=1,fps=30,trim=0:{n:.3f}[a];[a][1:v]overlay=0:0,format=yuv420p[v0];"
          f"[2:a]{norm},atrim=0:{n:.3f},apad=whole_dur={n:.3f}[a0];"
          f"[3:v]setsar=1,fps=30,format=yuv420p[v1];[3:a]{norm}[a1];"
          f"[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][c];[c]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[au]")
    tmp = p / "final.part.mp4"
    rodar(["ffmpeg", "-v", "error", "-y", "-i", original, "-i", png, *som, "-i", comentado, "-filter_complex", fc,
           "-map", "[v]", "-map", "[au]", "-c:v", "libx264", "-crf", "21", "-preset", "medium", "-c:a", "aac",
           "-b:a", "192k", "-movflags", "+faststart", tmp])
    tmp.replace(final)
    if duracao(final) > 179:
        raise Falha("vídeo passou de 3 min: não serve como Short")
    rodar(["ffmpeg", "-v", "error", "-y", "-i", final, "-vf", f"fps={12 / duracao(final)},scale=270:-1,tile=6x2",
           "-frames:v", "1", p / "folha-final.jpg"])


# ---------------------------------------------------------------- publicação
def publicar_youtube(p, atual, post):
    for canal in CFG["canais"]:
        if canal in atual["urls"]:
            continue
        desc = post["descricao"].strip() + f"\n\nVídeo original comentado: {atual['link']}\nCursos gratuitos: https://arckhe"
        out = rodar(["yt-pubx", "publicar", p / "final.mp4", "--canal", canal, "--title", post["titulo"][:95],
                     "--description", desc, "--tags", ",".join(post["tags"]), "--sem-thumb", "--sem-legenda",
                     "--privacy", "public", "--avulso-ok"], timeout=1800, saida=True)
        m = re.search(r"^URL: (\S+)", out, re.M)
        if not m:
            raise Falha(f"yt-pubx {canal} não devolveu URL: {out[-300:]}")
        atual["urls"][canal] = m.group(1)
        yield canal, m.group(1)


def sessao_ocupada():
    s = TG / "telegram_session.session"
    return subprocess.run(["lsof", str(s)], capture_output=True).returncode == 0


def publicar_telegram(p, atual, post, e):
    if atual.get("telegram"):
        return
    agora = datetime.now()
    if agora.hour == 23 and 15 <= agora.minute <= 56 or sessao_ocupada():
        raise Falha("sessão do Telegram ocupada; rode de novo mais tarde")
    video, thumb = p / "telegram.mp4", p / "telegram.jpg"
    shutil.copy(p / "final.mp4", video)
    rodar(["ffmpeg", "-v", "error", "-y", "-ss", "1", "-i", video, "-frames:v", "1", "-vf", "scale=180:320", thumb])
    links = "\n".join(f"▶️ {u}" for u in atual["urls"].values())
    txt = p / "telegram.md"
    txt.write_text(f"{post['telegram'].strip()}\n\n[[img:{video}]]\n\n{links}\n")
    cmd = [TG / "venv/bin/python", "postar_topico.py", "--grupo", CFG["grupo"], "--texto", txt,
           "--fonte", "📟 Pesquisa feita no terminal (Claude Code)", "--enviar"]
    if e.get("topico"):
        cmd += ["--titulo", post["titulo"][:128], "--topico", str(e["topico"])]
    else:
        cmd += ["--titulo", CFG["titulo_topico"]]
    atual["telegram"] = "tentado"  # se cair no meio, não repete sozinho
    gravar(e)
    out = rodar(cmd, cwd=TG, timeout=1200, saida=True)
    m = re.search(r"tópico criado: https://t\.me/c/\d+/(\d+)", out)
    if not e.get("topico") and m:
        e["topico"] = int(m.group(1))
    atual["telegram"] = "enviado"
    log("telegram:", out.strip()[-300:])


def avisar(texto):
    sys.path.insert(0, str(HOME / "projetos/cardshorts"))
    try:
        import cardshorts as cs
        env = cs.CFG
        token = cs.env_val(env["telegram_env"], "TELEGRAM_BOT_TOKEN_V3")
        chat = cs.env_val(env["telegram_env"], "ALLOWED_CHAT_ID") or cs.env_val(env["telegram_chat_env"], "ALLOWED_CHAT_ID")
        urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage",
                               urllib.parse.urlencode({"chat_id": chat, "text": texto[:3500]}).encode(), timeout=30)
    except Exception as err:  # o aviso não pode derrubar o resto
        log("não avisei:", type(err).__name__)


# ---------------------------------------------------------------- fluxo
def edicao(so_video=False):
    e = ler_estado()
    atual = e["atual"]
    if not atual:
        if any(f["data"] == str(date.today()) for f in e["feitos"]):
            log("a edição de hoje já saiu")
            return
        vid = escolher(listar_canal(), e["usados"])
        if not vid:
            raise Falha("não sobrou vídeo sem usar")
        atual = e["atual"] = {"id": vid, "link": f"https://www.tiktok.com/@{CFG['perfil']}/video/{vid}",
                              "pasta": str(RC / f"edicoes/{date.today()}-cc-{vid}"), "urls": {}}
        gravar(e)
    p = Path(atual["pasta"])
    log("edição", atual["id"], p.name)
    py = ["python3", "reelcomenta.py"]
    if not (p / "ref/reel.mp4").exists():
        rodar([*py, "novo", atual["link"], "--id", f"cc-{atual['id']}"], cwd=RC, timeout=900)
    if not (p / "avatar/video_id.txt").exists():
        if not (p / "post.json").exists():
            escrever_roteiro(p)
        veredito = revisar(p, "revisor-roteiro.md", "revisor-roteiro.txt")
        if not veredito.startswith("APROVADO"):
            escrever_roteiro(p, veredito)
            veredito = revisar(p, "revisor-roteiro.md", "revisor-roteiro.txt")
            if not veredito.startswith("APROVADO"):
                raise Falha(f"roteiro reprovado duas vezes: {veredito}")
        rodar([*py, "previa", p], cwd=RC)
        (p / "avatar").mkdir(exist_ok=True)
        (p / "avatar/APROVADO_HEYGEN").write_text(
            "Pedido do Nei (Telegram v3, job 226168, 20/12/2026): vídeo diário mostrando o original e comentando, "
            "lives1 e lives3. Regra de 12/11/2026: avatar no estúdio HeyGen pela assinatura.\n")
    if not (p / "avatar/avatar.mp4").exists():
        rodar([*py, "avatar", p], cwd=RC, timeout=5 * 3600)
    if not (p / "video.mp4").exists():
        try:
            rodar([*py, "montar", p], cwd=RC)
        except Falha as err:  # âncora que a transcrição escreveu diferente (ex.: "14" no lugar de "catorze")
            if "âncora" not in str(err):
                raise
            raise Falha(f"{err} Confira build/palavras.json e troque a âncora no roteiro.yaml; depois rode diario.py") from err
    if not (p / "final.mp4").exists():
        abertura_real(p)
    veredito = revisar(p, "revisor-quadros.md", "revisor-quadros.txt")
    if not veredito.startswith("APROVADO"):
        raise Falha(f"quadros reprovados: {veredito} ({p})")
    if so_video:
        log("pronto, sem publicar:", p / "final.mp4")
        return
    post = json.loads((p / "post.json").read_text())
    for canal, url in publicar_youtube(p, atual, post):
        log("youtube", canal, url)
        gravar(e)
    publicar_telegram(p, atual, post, e)
    e["usados"].append(atual["id"])
    e["feitos"].append({"data": str(date.today()), "id": atual["id"], "urls": atual["urls"]})
    e["atual"] = None
    gravar(e)
    avisar(f"Câmera comentada no ar ({date.today():%d/%m}):\n" + "\n".join(atual["urls"].values()))


def main(a):
    if "--status" in a:
        print(json.dumps(ler_estado(), ensure_ascii=False, indent=1))
        return
    trava = open(AQUI / ".trava", "w")
    try:
        fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("já tem uma edição rodando")
        return
    try:
        edicao("--so-video" in a)
    except (Falha, subprocess.TimeoutExpired) as err:
        log("FALHOU:", err)
        avisar(f"Câmera comentada parou: {err}"[:900] + f"\nRetomar: python3 {AQUI}/diario.py")
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
