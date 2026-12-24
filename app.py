import io, math, struct, wave
import xml.etree.ElementTree as ET
import streamlit as st

NAMES = {"C": "Do", "D": "Re", "E": "Mi", "F": "Fa", "G": "Sol", "A": "La", "B": "Si"}
SEMI = {"C": -9, "D": -7, "E": -5, "F": -4, "G": -2, "A": 0, "B": 2}  # La4'e göre

def koma(n):
    return round(n["alter"] * 53 / 12)

def name(n):
    k = koma(n)
    mark = f" ({abs(k)} koma {'bemol' if k < 0 else 'diyez'})" if k else ""
    return f"{NAMES[n['step']]}{n['octave']}{mark}"

def parse(data):
    root = ET.fromstring(data)
    div = int(root.findtext(".//divisions", "1"))
    meter = f"{root.findtext('.//beats', '?')}/{root.findtext('.//beat-type', '?')}"
    tempo = root.find(".//sound[@tempo]")
    tempo = float(tempo.get("tempo")) if tempo is not None else 90.0
    syllables, phrases, phrase, scale = [], [], [], {}
    current, slur = None, False
    for m in root.find("part").findall("measure"):
        vocal = m.find("note/lyric") is not None  # sözsüz ölçü = saz
        if not slur or not vocal:
            current = None
        for note in m.findall("note"):
            p = note.find("pitch")
            if not vocal or p is None:
                continue
            n = {"step": p.findtext("step"), "octave": int(p.findtext("octave")),
                 "alter": float(p.findtext("alter", "0")),
                 "beats": int(note.findtext("duration", "0")) / div or 0.125}
            scale[(SEMI[n["step"]] + 12 * (n["octave"] - 4) + n["alter"])] = name(n)
            text = note.findtext("lyric/text")
            if text:
                current = {"text": text, "measure": m.get("number"), "notes": []}
                syllables.append(current)
                phrase.append(current)
            if current:
                current["notes"].append(n)
            for s in note.findall("notations/slur"):
                slur = s.get("type") == "start"
        end = m.find("barline/repeat[@direction='backward']") is not None
        if end and phrase:
            phrases.append(phrase)
            phrase = []
    if phrase:
        phrases.append(phrase)
    return meter, tempo, syllables, phrases, [scale[k] for k in sorted(scale)]

def audio(notes, speed, shift, drone):
    """Yaklaşık perde sesi; koma farkı frekansa yansır."""
    rate, out = 22050, []
    la = 440 * 2 ** (shift / 12)
    for n in notes:
        f = la * 2 ** ((SEMI[n["step"]] + 12 * (n["octave"] - 4) + n["alter"]) / 12)
        size = int(rate * n["beats"] * 60 / speed)
        for i in range(size):
            t = i / rate
            env = min(1, i / 300, (size - i) / 300)
            v = math.sin(2 * math.pi * f * t) + 0.3 * math.sin(4 * math.pi * f * t)
            d = math.sin(2 * math.pi * la / 2 * len(out) / rate) if drone else 0
            out.append(int(32767 * (0.4 * env * v + 0.12 * d) / 1.3))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack(f"<{len(out)}h", *out))
    return buf.getvalue()

def line(notes):
    return " – ".join(name(n) for n in notes)

def main():
    st.title("Türküden Ses Alıştırmaları")
    file = st.file_uploader("MusicXML dosyası", type=["musicxml", "xml"])
    if not file:
        return
    meter, tempo, syllables, phrases, scale = parse(file.getvalue())
    if not syllables:
        st.error("Dosyada söz bulunamadı.")
        return
    speed = st.slider("Hız (dörtlük/dakika)", 30, 160, int(tempo * 0.6))
    shift = st.slider("Aktarım (yarım ses)", -12, 6, 0)
    drone = st.checkbox("La dem sesi (karar farklıysa kapatın)", True)

    def play(notes):
        st.write(line(notes))
        st.audio(audio(notes, speed, shift, drone), format="audio/wav")

    st.header("1. Isınma")
    st.write("Dudak titreterek, sonra “a” ile diziyi zorlamadan inip çıkın.")
    st.write(" – ".join(scale + scale[::-1][1:]))

    st.header("2. Usulle söz okuma")
    hint = " Vuruş: 2+2+2+3." if meter == "9/8" else ""
    st.write(f"Usul {meter}.{hint} Sözü ezgisiz, vurarak okuyun.")
    for i, p in enumerate(phrases, 1):
        st.write(f"{i}. " + " · ".join(s["text"] for s in p))

    st.header("3. Komalı perdeler")
    pairs = {}
    for s in syllables:
        ns = s["notes"]
        for i, n in enumerate(ns):
            if koma(n):
                part = ns[max(0, i - 1): i + 2]
                if len(part) > 1:
                    pairs[line(part)] = part
    st.write("Önce dinleyin, sonra yavaşça söyleyin.")
    for part in list(pairs.values())[:4]:
        play(part)

    st.header("4. Melizma")
    seen = {}
    for s in syllables:
        if len(s["notes"]) >= 3:
            seen.setdefault(line(s["notes"]), s)
    for s in seen.values():
        with st.expander(f"“{s['text']}” hecesi, ölçü {s['measure']}"):
            st.write("Önce “a” ile, sonra heceyle söyleyin.")
            play(s["notes"])

    st.header("5. Cümle ve nefes")
    st.write("Cümle başında nefes alın; kelimeyi bölmeden bitirmeyi deneyin.")
    for i, p in enumerate(phrases, 1):
        with st.expander(f"Cümle {i}: " + " ".join(s["text"] for s in p)):
            play([n for s in p for n in s["notes"]])

    st.header("6. Bütün söz bölümü")
    st.write("Yavaştan başlayıp asıl hıza çıkın.")
    st.audio(audio([n for s in syllables for n in s["notes"]], speed, shift, drone), format="audio/wav")

if __name__ == "__main__":
    main()
