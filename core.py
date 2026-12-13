"""Logica aplicatiei: descarcare, transcriere, rezumat AI si baza de date."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path

import yt_dlp

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "date"
VIDEO_DIR = DATA_DIR / "videoclipuri"
TMP_DIR = DATA_DIR / "temporar"
DB_PATH = DATA_DIR / "biblioteca.db"
CONFIG_PATH = DATA_DIR / "setari.json"

for d in (DATA_DIR, VIDEO_DIR, TMP_DIR):
    d.mkdir(parents=True, exist_ok=True)


def ffmpeg_path() -> str | None:
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


# ---------------------------------------------------------------- setari
def load_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"anthropic_key": "", "whisper_model": "small"}


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------- actualizare
UPDATE_REPO = "arafura-store/rezumator"
UPDATE_FILES = ["app.py", "core.py", "requirements.txt", "PORNESTE.bat", "CITESTE-MA.txt", "VERSION"]


def local_version() -> str:
    f = BASE_DIR / "VERSION"
    return f.read_text().strip() if f.exists() else "0"


def _ver(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v)) or (0,)


def remote_version() -> str:
    import urllib.request

    url = f"https://raw.githubusercontent.com/{UPDATE_REPO}/main/VERSION"
    with urllib.request.urlopen(url, timeout=20) as r:
        return r.read().decode().strip()


def update_available() -> tuple[bool, str]:
    if not UPDATE_REPO:
        return False, local_version()
    rv = remote_version()
    return _ver(rv) > _ver(local_version()), rv


def apply_update() -> str:
    """Descarca ultima versiune si inlocuieste doar fisierele aplicatiei.
    Folderul "date" (biblioteca, cheia, videoclipurile) si .venv raman neatinse."""
    import io
    import subprocess
    import sys
    import urllib.request
    import zipfile

    url = f"https://codeload.github.com/{UPDATE_REPO}/zip/refs/heads/main"
    with urllib.request.urlopen(url, timeout=60) as r:
        data = r.read()
    old_req = (BASE_DIR / "requirements.txt").read_bytes() if (BASE_DIR / "requirements.txt").exists() else b""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            parts = name.split("/", 1)
            if len(parts) == 2 and parts[1] in UPDATE_FILES:
                (BASE_DIR / parts[1]).write_bytes(z.read(name))
    if (BASE_DIR / "requirements.txt").read_bytes() != old_req:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r",
                        str(BASE_DIR / "requirements.txt")], check=False)
    return local_version()


# ---------------------------------------------------------------- baza de date
def db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute(
        """CREATE TABLE IF NOT EXISTS videoclipuri (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT UNIQUE,
            platforma TEXT,
            titlu TEXT,
            autor TEXT,
            durata INTEGER,
            tema TEXT,
            cuvinte_cheie TEXT,
            rezumat TEXT,
            transcriere TEXT,
            fisier_video TEXT,
            adaugat TEXT
        )"""
    )
    return con


def save_item(info: dict, transcript: str, summary: dict, video_file: str | None) -> int:
    kws = [k.strip().lower() for k in summary.get("cuvinte_cheie", []) if k.strip()]
    with db() as con:
        con.execute(
            """INSERT INTO videoclipuri (url, platforma, titlu, autor, durata, tema, cuvinte_cheie,
                   rezumat, transcriere, fisier_video, adaugat)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(url) DO UPDATE SET titlu=excluded.titlu, autor=excluded.autor,
                   tema=excluded.tema, cuvinte_cheie=excluded.cuvinte_cheie,
                   rezumat=excluded.rezumat, transcriere=excluded.transcriere,
                   fisier_video=COALESCE(excluded.fisier_video, videoclipuri.fisier_video)""",
            (
                info.get("webpage_url") or info.get("url"),
                platform_of(info.get("webpage_url") or ""),
                info.get("title"),
                info.get("uploader") or info.get("channel"),
                int(info.get("duration") or 0),
                (summary.get("tema") or "").strip().lower(),
                ", ".join(kws),
                json.dumps(summary, ensure_ascii=False),
                transcript,
                video_file,
                datetime.now().strftime("%Y-%m-%d %H:%M"),
            ),
        )
        row = con.execute("SELECT id FROM videoclipuri WHERE url=?",
                          (info.get("webpage_url") or info.get("url"),)).fetchone()
    return row["id"]


def list_items(text: str = "", teme: list[str] | None = None, cuvinte: list[str] | None = None):
    sql = "SELECT * FROM videoclipuri WHERE 1=1"
    args: list = []
    if text:
        sql += " AND (titlu LIKE ? OR cuvinte_cheie LIKE ? OR rezumat LIKE ? OR tema LIKE ?)"
        args += [f"%{text}%"] * 4
    if teme:
        sql += " AND tema IN (%s)" % ",".join("?" * len(teme))
        args += teme
    for c in cuvinte or []:
        sql += " AND (', ' || cuvinte_cheie || ',') LIKE ?"
        args.append(f"%, {c},%")
    sql += " ORDER BY id DESC"
    with db() as con:
        return [dict(r) for r in con.execute(sql, args).fetchall()]


def all_topics_and_keywords() -> tuple[list[str], list[str]]:
    with db() as con:
        rows = con.execute("SELECT tema, cuvinte_cheie FROM videoclipuri").fetchall()
    teme = sorted({r["tema"] for r in rows if r["tema"]})
    kws = sorted({k.strip() for r in rows for k in (r["cuvinte_cheie"] or "").split(",") if k.strip()})
    return teme, kws


def delete_item(item_id: int) -> None:
    with db() as con:
        row = con.execute("SELECT fisier_video FROM videoclipuri WHERE id=?", (item_id,)).fetchone()
        if row and row["fisier_video"]:
            Path(row["fisier_video"]).unlink(missing_ok=True)
        con.execute("DELETE FROM videoclipuri WHERE id=?", (item_id,))


# ---------------------------------------------------------------- YouTube / TikTok
def platform_of(url: str) -> str:
    u = url.lower()
    if "tiktok" in u:
        return "TikTok"
    if "youtu" in u:
        return "YouTube"
    return "Altul"


def _base_opts() -> dict:
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True}
    ff = ffmpeg_path()
    if ff:
        opts["ffmpeg_location"] = ff
    return opts


def search_youtube(query: str, n: int = 10) -> list[dict]:
    opts = _base_opts() | {"extract_flat": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        res = ydl.extract_info(f"ytsearch{n}:{query}", download=False)
    out = []
    for e in res.get("entries") or []:
        out.append({
            "titlu": e.get("title"),
            "url": e.get("url") if str(e.get("url", "")).startswith("http")
            else f"https://www.youtube.com/watch?v={e.get('id')}",
            "autor": e.get("channel") or e.get("uploader"),
            "durata": int(e.get("duration") or 0),
            "vizualizari": e.get("view_count"),
        })
    return out


def normalize_channel_url(url: str, kind: str = "videos") -> str:
    """Transforma linkul unui canal YouTube in lista lui de videoclipuri (/videos sau /shorts)."""
    u = url.strip().rstrip("/")
    if "youtu" in u.lower() and "watch?" not in u and "/playlist" not in u:
        for suffix in ("/videos", "/shorts", "/streams", "/featured", "/about"):
            if u.endswith(suffix):
                u = u[: -len(suffix)]
        if not re.search(r"youtube\.com/(@|channel/|c/|user/)", u):
            # ex: "@IonutIustin" sau doar numele
            handle = u.split("/")[-1]
            u = f"https://www.youtube.com/{handle if handle.startswith('@') else '@' + handle}"
        u += f"/{kind}"
    elif u.startswith("@"):
        u = f"https://www.youtube.com/{u}/{kind}"
    return u


def list_channel(url: str, n: int = 30, kind: str = "videos") -> list[dict]:
    """Ultimele n videoclipuri de pe un canal YouTube sau profil TikTok (fara descarcare)."""
    target = normalize_channel_url(url, kind)
    opts = _base_opts() | {"extract_flat": True, "noplaylist": False, "playlistend": int(n)}
    with yt_dlp.YoutubeDL(opts) as ydl:
        res = ydl.extract_info(target, download=False)
    out = []
    for e in (res.get("entries") or [])[: int(n)]:
        if not e:
            continue
        link = e.get("url") or e.get("webpage_url") or ""
        if not str(link).startswith("http"):
            link = (f"https://www.youtube.com/watch?v={e.get('id')}" if platform_of(target) == "YouTube"
                    else e.get("webpage_url") or link)
        out.append({
            "titlu": e.get("title") or e.get("description") or e.get("id"),
            "url": link,
            "autor": e.get("channel") or e.get("uploader") or res.get("uploader") or res.get("title"),
            "durata": int(e.get("duration") or 0),
            "vizualizari": e.get("view_count"),
        })
    return out


def known_urls() -> set[str]:
    with db() as con:
        return {r["url"] for r in con.execute("SELECT url FROM videoclipuri").fetchall()}


def get_info(url: str) -> dict:
    with yt_dlp.YoutubeDL(_base_opts()) as ydl:
        return ydl.extract_info(url, download=False)


def download_video(url: str) -> str:
    """Descarca videoclipul (mp4) in folderul date/videoclipuri. Intoarce calea fisierului."""
    opts = _base_opts() | {
        "outtmpl": str(VIDEO_DIR / "%(title).80s [%(id)s].%(ext)s"),
        "format": "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b",
        "merge_output_format": "mp4",
    }
    if not ffmpeg_path():
        opts["format"] = "b[ext=mp4]/b"
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        path = ydl.prepare_filename(info)
    p = Path(path)
    if not p.exists():
        mp4 = p.with_suffix(".mp4")
        if mp4.exists():
            p = mp4
    return str(p)


def _vtt_to_text(vtt: str) -> str:
    lines, last = [], None
    for line in vtt.splitlines():
        line = line.strip()
        if not line or line == "WEBVTT" or "-->" in line or line.isdigit():
            continue
        if line.startswith(("Kind:", "Language:", "NOTE")):
            continue
        line = re.sub(r"<[^>]+>", "", line).strip()
        if line and line != last:
            lines.append(line)
            last = line
    return " ".join(lines)


def get_subtitles(url: str, info: dict) -> str | None:
    """Incearca subtitrarile existente (manuale sau automate) in ro/en."""
    subs = info.get("subtitles") or {}
    auto = info.get("automatic_captions") or {}
    orig = info.get("language")
    for source, auto_flag in ((subs, False), (auto, True)):
        langs = [l for l in ([orig] if orig else []) + ["ro", "en"] if l]
        chosen = next((l for l in langs if l in source), None)
        if not chosen and source and not auto_flag:
            chosen = next(iter(source))
        if not chosen:
            continue
        for f in TMP_DIR.glob("sub*"):
            f.unlink(missing_ok=True)
        opts = _base_opts() | {
            "skip_download": True,
            "writesubtitles": not auto_flag,
            "writeautomaticsub": auto_flag,
            "subtitleslangs": [chosen],
            "subtitlesformat": "vtt/best",
            "outtmpl": str(TMP_DIR / "sub"),
        }
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
        except Exception:
            continue
        files = list(TMP_DIR.glob("sub*.vtt"))
        if files:
            text = _vtt_to_text(files[0].read_text(encoding="utf-8", errors="ignore"))
            if len(text) > 50:
                return text
    return None


_whisper_cache: dict = {}


def transcribe_audio(url: str, model_size: str = "small", progress=None) -> str:
    """Descarca doar sunetul si il transcrie local cu Whisper (gratuit, dar mai lent)."""
    for f in TMP_DIR.glob("audio*"):
        f.unlink(missing_ok=True)
    opts = _base_opts() | {"format": "ba/b", "outtmpl": str(TMP_DIR / "audio.%(ext)s")}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        audio = ydl.prepare_filename(info)
    from faster_whisper import WhisperModel

    if model_size not in _whisper_cache:
        _whisper_cache[model_size] = WhisperModel(model_size, device="cpu", compute_type="int8")
    model = _whisper_cache[model_size]
    segments, meta = model.transcribe(audio, vad_filter=True)
    parts = []
    total = meta.duration or 1
    for s in segments:
        parts.append(s.text.strip())
        if progress:
            progress(min(s.end / total, 1.0))
    Path(audio).unlink(missing_ok=True)
    return " ".join(parts)


# ---------------------------------------------------------------- rezumat AI
SYSTEM_PROMPT = """Esti un asistent care transforma transcrierea unui videoclip intr-un material de studiu \
in limba romana, pentru un om fara cunostinte tehnice.
Raspunde DOAR cu un obiect JSON valid, fara alt text, cu exact aceste chei:
{
  "titlu": "un titlu scurt si clar in romana",
  "tema": "o singura tema generala, 1-3 cuvinte, litere mici (ex: dieta diabet, gadgeturi, marketing online)",
  "cuvinte_cheie": ["5-10 cuvinte cheie scurte, litere mici, in romana"],
  "rezumat": "2-4 propozitii cu esenta videoclipului",
  "idei_principale": ["ideile principale, fiecare o propozitie simpla"],
  "minitutorial": {
    "titlu": "Cum sa ... (ce invata omul)",
    "pasi": ["pasi numerotati logic, explicati foarte simplu, ca pentru un incepator"]
  },
  "idei_de_continut": ["3-5 idei de postari ORIGINALE inspirate din subiect, rescrise cu cuvintele noastre"]
}
Daca videoclipul nu contine ceva de invatat pas cu pas, fa minitutorialul despre cum aplici ideile in practica.
Nu inventa informatii care nu apar in transcriere (la idei_de_continut poti fi creativ)."""


def _parse_json(text: str) -> dict:
    text = text.strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("AI-ul nu a raspuns in formatul asteptat. Incearca din nou.")
    return json.loads(m.group(0))


def summarize(transcript: str, title: str, cfg: dict) -> dict:
    user_msg = f"Titlul videoclipului: {title}\n\nTranscriere:\n{transcript}"
    import anthropic

    key = cfg.get("anthropic_key") or None
    client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
    with client.beta.messages.stream(
        model="claude-opus-5-5",
        max_tokens=16000,
        thinking={"type": "adaptive"},
        output_config={"effort": "low"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_msg}],
    ) as stream:
        msg = stream.get_final_message()
    if msg.stop_reason == "refusal":
        raise ValueError("AI-ul a refuzat sa rezume acest videoclip.")
    text = "".join(b.text for b in msg.content if b.type == "text")
    return _parse_json(text)


def summary_to_markdown(item: dict) -> str:
    s = json.loads(item["rezumat"])
    md = [f"# {s.get('titlu') or item['titlu']}", "",
          f"Sursa: {item['url']}  ", f"Tema: {item.get('tema','')}  ",
          f"Cuvinte cheie: {item.get('cuvinte_cheie','')}", "",
          "## Pe scurt", s.get("rezumat", ""), "", "## Idei principale"]
    md += [f"- {i}" for i in s.get("idei_principale", [])]
    t = s.get("minitutorial") or {}
    md += ["", f"## Minitutorial: {t.get('titlu','')}"]
    md += [f"{n}. {p}" for n, p in enumerate(t.get("pasi", []), 1)]
    if s.get("idei_de_continut"):
        md += ["", "## Idei de postari originale"]
        md += [f"- {i}" for i in s["idei_de_continut"]]
    return "\n".join(md)
