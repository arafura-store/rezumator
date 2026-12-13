"""Rezumator video - aplicatie locala (se deschide in browser)."""
import json
from pathlib import Path

import streamlit as st

import core

st.set_page_config(page_title="Rezumator video", page_icon="🎬", layout="wide")

cfg = core.load_config()

# ---------------------------------------------------------------- bara laterala: setari
with st.sidebar:
    st.header("⚙️ Setări")
    key = st.text_input("Cheia Claude (API key)", value=cfg.get("anthropic_key", ""), type="password",
                        help="O iei de pe console.anthropic.com → API Keys. Începe cu sk-ant-")
    wm = st.selectbox("Calitate transcriere (când video nu are subtitrare)",
                      ["base", "small", "medium"],
                      index=["base", "small", "medium"].index(cfg.get("whisper_model", "small")),
                      help="base = rapid, medium = cel mai precis dar lent")
    if st.button("💾 Salvează setările"):
        cfg.update({"anthropic_key": key.strip(), "whisper_model": wm})
        core.save_config(cfg)
        st.success("Salvat!")
    st.divider()
    st.caption(f"Versiunea {core.local_version()}")
    if st.button("🔄 Actualizează aplicația"):
        try:
            with st.spinner("Verific dacă e o versiune nouă..."):
                are, rv = core.update_available()
            if not core.UPDATE_REPO:
                st.info("Actualizarea automată nu e configurată încă.")
            elif not are:
                st.success("Ai deja ultima versiune.")
            else:
                with st.spinner(f"Descarc versiunea {rv}..."):
                    core.apply_update()
                st.success(f"Am instalat versiunea {rv}. Închide fereastra neagră și pornește din nou "
                           "PORNESTE.bat. Biblioteca și cheia ta au rămas.")
        except Exception as e:
            st.error(f"Actualizarea nu a mers: {e}")
    st.caption(f"Videoclipurile descărcate sunt în:\n{core.VIDEO_DIR}")
    st.caption("Folosește pentru cercetare personală. Nu reposta videoclipurile altora; "
               "ideile rescrise de tine sunt în regulă.")

st.title("🎬 Rezumator video YouTube / TikTok")

tab_add, tab_chan, tab_search, tab_lib = st.tabs(
    ["➕ Adaugă videoclip", "👤 Tot canalul unui autor", "🔎 Caută pe YouTube", "📚 Biblioteca mea"])


def process(url: str, want_video: bool):
    cfg_now = core.load_config()
    if not cfg_now.get("anthropic_key"):
        st.error("Pune mai întâi cheia Claude în Setări (stânga) și apasă Salvează.")
        return
    with st.status("Lucrez...", expanded=True) as status:
        try:
            st.write("📥 Citesc informațiile videoclipului...")
            info = core.get_info(url)
            st.write(f"**{info.get('title')}**")
            video_file = None
            if want_video:
                st.write("💾 Descarc videoclipul...")
                video_file = core.download_video(url)
            st.write("📝 Caut subtitrarea...")
            text = core.get_subtitles(url, info)
            if not text:
                st.write("🎧 Nu are subtitrare. Ascult sunetul și îl transcriu (poate dura câteva minute)...")
                bar = st.progress(0.0)
                text = core.transcribe_audio(url, cfg_now.get("whisper_model", "small"),
                                             progress=lambda p: bar.progress(p))
            if not text or len(text) < 20:
                status.update(label="Nu am găsit vorbire în videoclip.", state="error")
                return
            st.write("🤖 Claude face rezumatul și minitutorialul...")
            summary = core.summarize(text, info.get("title", ""), cfg_now)
            core.save_item(info, text, summary, video_file)
            status.update(label="Gata! L-am salvat în bibliotecă.", state="complete")
        except Exception as e:  # mesaj simplu pentru utilizator
            status.update(label="A apărut o eroare", state="error")
            st.error(f"{type(e).__name__}: {e}")
            return
    show_summary(summary)


def show_summary(s: dict):
    st.subheader(s.get("titlu", ""))
    st.caption(f"Temă: **{s.get('tema','')}**  ·  Cuvinte cheie: {', '.join(s.get('cuvinte_cheie', []))}")
    st.markdown(f"**Pe scurt:** {s.get('rezumat','')}")
    st.markdown("#### 💡 Idei principale")
    for i in s.get("idei_principale", []):
        st.markdown(f"- {i}")
    t = s.get("minitutorial") or {}
    st.markdown(f"#### 🧭 Minitutorial: {t.get('titlu','')}")
    for n, p in enumerate(t.get("pasi", []), 1):
        st.markdown(f"{n}. {p}")
    if s.get("idei_de_continut"):
        st.markdown("#### ✍️ Idei de postări originale")
        for i in s["idei_de_continut"]:
            st.markdown(f"- {i}")


def pick_and_run(rez: list[dict], prefix: str):
    """Lista cu bife + buton de analiza. Cele deja analizate sunt marcate."""
    deja = core.known_urls()
    noi = [r for r in rez if r["url"] not in deja]
    c1, c2 = st.columns(2)
    if c1.button("☑️ Bifează toate cele noi", key=f"{prefix}_all"):
        for i, r in enumerate(rez):
            st.session_state[f"{prefix}{i}"] = r["url"] not in deja
    if c2.button("⬜ Debifează tot", key=f"{prefix}_none"):
        for i in range(len(rez)):
            st.session_state[f"{prefix}{i}"] = False
    st.caption(f"{len(rez)} videoclipuri găsite, din care {len(rez) - len(noi)} deja analizate (✅).")
    alese = []
    for i, r in enumerate(rez):
        mins = f"{r['durata'] // 60}:{r['durata'] % 60:02d}" if r["durata"] else "?"
        views = f" · {r['vizualizari']:,} vizualizări" if r.get("vizualizari") else ""
        mark = "✅ " if r["url"] in deja else ""
        if st.checkbox(f"{mark}{r['titlu']}  —  {r['autor'] or ''} · {mins}{views}", key=f"{prefix}{i}"):
            alese.append(r["url"])
    want = st.checkbox("Descarcă și videoclipurile", value=False, key=f"{prefix}_dv")
    if st.button(f"▶️ Analizează cele {len(alese)} alese", type="primary", disabled=not alese,
                 key=f"{prefix}_go"):
        prog = st.progress(0.0, text="Încep...")
        for k, u in enumerate(alese, 1):
            prog.progress((k - 1) / len(alese), text=f"Videoclipul {k} din {len(alese)}")
            process(u, want)
            st.divider()
        prog.progress(1.0, text=f"Gata, {len(alese)} videoclipuri analizate. Le găsești în Biblioteca mea.")


# ---------------------------------------------------------------- tab 1: link
with tab_add:
    st.write("Lipește unul sau mai multe linkuri (câte unul pe rând) de pe YouTube sau TikTok.")
    urls = st.text_area("Linkuri", placeholder="https://www.youtube.com/watch?v=...\nhttps://www.tiktok.com/@cont/video/...")
    want_video = st.checkbox("Descarcă și videoclipul pe calculator", value=False)
    if st.button("▶️ Analizează", type="primary"):
        for u in [x.strip() for x in urls.splitlines() if x.strip()]:
            process(u, want_video)
            st.divider()

# ---------------------------------------------------------------- tab 2: cautare
with tab_search:
    st.write("Scrie un subiect, iar eu îți arăt videoclipuri de pe YouTube. "
             "(Pentru TikTok, copiază linkul din aplicație și pune-l la „Adaugă videoclip”.)")
    c1, c2 = st.columns([4, 1])
    q = c1.text_input("Subiect", placeholder="ex: rețete pentru diabetici")
    n = c2.number_input("Câte", 3, 30, 10)
    if st.button("🔎 Caută"):
        try:
            st.session_state["rezultate"] = core.search_youtube(q, int(n))
        except Exception as e:
            st.error(f"Căutarea nu a mers: {e}")
    rez = st.session_state.get("rezultate", [])
    if rez:
        pick_and_run(rez, "r")


# ---------------------------------------------------------------- tab: canal
with tab_chan:
    st.write("Lipește linkul canalului de YouTube (ex: https://www.youtube.com/@NumeCanal) "
             "sau al profilului de TikTok (ex: https://www.tiktok.com/@nume). "
             "Îți arăt ultimele lui videoclipuri și le analizezi pe toate odată.")
    ch = st.text_input("Link canal / profil", key="ch_url")
    c1, c2 = st.columns(2)
    nr = c1.number_input("Câte videoclipuri (cele mai noi)", 5, 500, 30, key="ch_n")
    tip = c2.radio("Pe YouTube, ce iau", ["Videoclipuri", "Shorts"], horizontal=True, key="ch_kind")
    if st.button("📋 Arată videoclipurile", key="ch_list"):
        try:
            with st.spinner("Citesc lista de videoclipuri..."):
                st.session_state["canal"] = core.list_channel(
                    ch, int(nr), "shorts" if tip == "Shorts" else "videos")
            if not st.session_state["canal"]:
                st.warning("Nu am găsit videoclipuri. Verifică linkul.")
        except Exception as e:
            msg = str(e)
            if "tiktok" in ch.lower():
                st.error("TikTok blochează uneori citirea profilurilor întregi. Încearcă din nou peste "
                         "câteva minute, sau copiază linkurile clipurilor și pune-le la „Adaugă videoclip”.\n\n"
                         f"Detalii: {msg}")
            else:
                st.error(f"Nu am putut citi canalul. Verifică linkul.\n\nDetalii: {msg}")
    if st.session_state.get("canal"):
        pick_and_run(st.session_state["canal"], "c")

# ---------------------------------------------------------------- tab 3: biblioteca
with tab_lib:
    teme, kws = core.all_topics_and_keywords()
    c1, c2, c3 = st.columns(3)
    text = c1.text_input("Caută după cuvânt", key="lib_text")
    sel_teme = c2.multiselect("Temă", teme)
    sel_kws = c3.multiselect("Cuvinte cheie", kws)
    items = core.list_items(text.strip(), sel_teme, sel_kws)
    st.caption(f"{len(items)} rezumate găsite")
    if items:
        export = "\n\n---\n\n".join(core.summary_to_markdown(it) for it in items)
        st.download_button("⬇️ Descarcă rezumatele afișate (text)", export,
                           file_name="rezumate.md", mime="text/markdown")
    for it in items:
        s = json.loads(it["rezumat"])
        with st.expander(f"[{it['platforma']}] {s.get('titlu') or it['titlu']}  ·  {it['tema']}"):
            st.caption(f"Original: [{it['titlu']}]({it['url']}) · {it['autor'] or ''} · adăugat {it['adaugat']}")
            show_summary(s)
            if it.get("fisier_video") and Path(it["fisier_video"]).exists():
                st.caption(f"🎞️ Video salvat: {it['fisier_video']}")
            with st.popover("Transcrierea completă"):
                st.write(it["transcriere"])
            if st.button("🗑️ Șterge", key=f"del{it['id']}"):
                core.delete_item(it["id"])
                st.rerun()
