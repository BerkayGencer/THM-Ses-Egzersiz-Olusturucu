import base64, difflib, html, io, json, math, random, struct, wave
import xml.etree.ElementTree as ET
import streamlit as st
import streamlit.components.v1 as components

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
                current = {"syl": note.findtext("lyric/syllabic", "single"), "text": text, "measure": m.get("number"), "notes": []}
                syllables.append(current)
                phrase.append(current)
            if current:
                n["text"] = text or ""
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

def staff(notes, speed):
    """Porte çizimi (SVG) ve her notanın başlangıç saniyesi."""
    order, parts, times, t = "CDEFGAB", [], [], 0.0
    width = 70 + 46 * len(notes)
    for y in range(50, 100, 10):
        parts.append(f'<line x1="5" x2="{width}" y1="{y}" y2="{y}" stroke="#999"/>')
    parts.append('<text x="8" y="92" font-size="52">&#119070;</text>')
    for i, n in enumerate(notes):
        x = 70 + 46 * i
        pos = order.index(n["step"]) + 7 * (n["octave"] - 4) - 2  # 0 = alt çizgi (Mi4)
        y = 90 - 5 * pos
        g = [f'<g class="n" id="n{i}">']
        for p in list(range(-2, pos - 1, -2)) + list(range(10, pos + 1, 2)):
            g.append(f'<line x1="{x-10}" x2="{x+10}" y1="{90-5*p}" y2="{90-5*p}" stroke="#999"/>')
        hollow = n["beats"] >= 2
        g.append(f'<ellipse cx="{x}" cy="{y}" rx="6" ry="4.5" stroke="currentColor" stroke-width="1.5" fill="{"none" if hollow else "currentColor"}"/>')
        up = pos < 4
        sx, end = (x + 6, y - 30) if up else (x - 6, y + 30)
        if n["beats"] < 4:
            g.append(f'<line x1="{sx}" x2="{sx}" y1="{y}" y2="{end}" stroke="currentColor" stroke-width="1.5"/>')
        flags = 2 if n["beats"] <= 0.25 else 1 if n["beats"] < 1 else 0
        for k in range(flags):
            fy = end + (7 * k if up else -7 * k)
            g.append(f'<line x1="{sx}" x2="{sx+9}" y1="{fy}" y2="{fy + (10 if up else -10)}" stroke="currentColor" stroke-width="2"/>')
        if n["beats"] in (0.75, 1.5, 3):
            g.append(f'<circle cx="{x+11}" cy="{y-2}" r="2" fill="currentColor"/>')
        k = koma(n)
        if k:
            mark = ("&#9837;" if k < 0 else "&#9839;") + str(abs(k))
            g.append(f'<text x="{x-21}" y="{y+4}" font-size="11">{mark}</text>')
        g.append(f'<text x="{x}" y="150" font-size="14" text-anchor="middle">{html.escape(n.get("text", ""))}</text></g>')
        parts.append("".join(g))
        times.append(round(t, 3))
        t += n["beats"] * 60 / speed
    svg = f'<svg width="{width+10}" height="165" viewBox="0 0 {width+10} 165">{"".join(parts)}</svg>'
    return svg, times

def player(notes, speed, shift, drone):
    svg, times = staff(notes, speed)
    src = base64.b64encode(audio(notes, speed, shift, drone)).decode()
    page = f"""<div style="background:#fff;color:#111;border-radius:8px;font-family:sans-serif">
<div id="box" style="overflow-x:auto">{svg}</div>
<audio id="a" controls style="width:100%" src="data:audio/wav;base64,{src}"></audio></div>
<script>
const times={json.dumps(times)}, a=document.getElementById("a"), box=document.getElementById("box");
let last=-1;
function tick(){{
  let i=-1;
  if(!a.ended && (a.currentTime>0 || !a.paused)) while(i+1<times.length && times[i+1]<=a.currentTime) i++;
  if(i!==last){{
    document.querySelectorAll(".n").forEach((g,j)=>g.style.color=g.style.fill=j===i?"#d6336c":"");
    if(i>=0) box.scrollLeft=70+46*i-box.clientWidth/2;
    last=i;
  }}
  requestAnimationFrame(tick);
}}
tick();
</script>"""
    if hasattr(st, "iframe"):
        st.iframe(page, height=250)
    else:
        components.html(page, height=250)

def line(notes):
    return " – ".join(name(n) for n in notes)

def split_words(syllables):
    """Notadaki syllabic işaretlerinden kelimeleri kurar."""
    words, cur = [], []
    for s in syllables:
        cur.append(s)
        if s["syl"] in ("single", "end"):
            words.append(cur)
            cur = []
    return words + ([cur] if cur else [])

def split_sentences(phrases):
    """Her tekrar bölümünü ikişer ölçülük cümlelere ayırır."""
    result = []
    for p in phrases:
        bars = list(dict.fromkeys(s["measure"] for s in p))
        for i in range(0, len(bars), 2):
            result.append([s for s in p if s["measure"] in bars[i:i + 2]])
    return result

def scale_steps(scale_notes, last):
    one = lambda n, beats=1: dict(n, beats=beats, text=NAMES[n["step"]])
    k = next(i for i, n in enumerate(scale_notes) if name(n) == name(last))
    up = list(range(k, len(scale_notes)))
    path = up + up[::-1][1:] + list(range(k - 1, -1, -1)) + list(range(1, k + 1))
    steps = [("Dizi: karardan çıkış ve iniş", [one(scale_notes[i]) for i in path])]
    thirds = [one(scale_notes[j], 0.5) for i in range(k, len(scale_notes) - 2) for j in (i, i + 1, i + 2)]
    if thirds:
        steps.append(("Dizi: üçlü kalıplar", thirds + [one(scale_notes[k], 2)]))
    for i, n in enumerate(scale_notes):
        if koma(n) and 0 < i < len(scale_notes) - 1:
            steps.append((f"Dizi: komalı perde {name(n)}", [one(scale_notes[j], 2) for j in (i - 1, i, i + 1, i, i - 1)]))
    return steps

def main():
    st.title("Türküden Ses Alıştırmaları")
    file = st.file_uploader("MusicXML dosyası", type=["musicxml", "xml"])
    if not file:
        return
    meter, tempo, syllables, phrases, _ = parse(file.getvalue())
    if not syllables:
        st.error("Dosyada söz bulunamadı.")
        return
    speed = st.slider("Hız (dörtlük/dakika)", 30, 160, int(tempo * 0.6))
    shift = st.slider("Aktarım (yarım ses)", -12, 6, 0)
    drone = st.checkbox("La dem sesi", True)

    every = [n for s in syllables for n in s["notes"]]
    pitches = {name(n): n for n in every}
    scale_notes = sorted(pitches.values(), key=lambda n: SEMI[n["step"]] + 12 * n["octave"] + n["alter"])
    notes = lambda part: [n for s in part for n in s["notes"]]
    label = lambda part: "".join(s["text"] for s in part)

    marked = any(s["syl"] != "single" for s in syllables)
    if marked:
        words = [(label(w), notes(w)) for w in split_words(syllables)]
    else:
        st.warning("Bu notada kelime sınırı işaretli değil; kelime yerine ölçülük söz grupları gösteriliyor.")
        bars = dict.fromkeys(s["measure"] for s in syllables)
        words = [(" ".join(s["text"] for s in syllables if s["measure"] == m), notes([s for s in syllables if s["measure"] == m])) for m in bars]
    sentences = split_sentences(phrases)

    def text_of(part):
        if marked:
            return " ".join(label(w) for w in split_words(part))
        return " ".join(s["text"] for s in part)

    pairs = [sentences[i] + sentences[i + 1] for i in range(0, len(sentences) - 1, 2)]
    stages = {
        "1. Ses dizisi": scale_steps(scale_notes, every[-1]),
        "2. Kelimeler": words,
        "3. Cümleler": [(text_of(p), notes(p)) for p in sentences] + [(text_of(p), notes(p)) for p in pairs],
        "4. Eserin bütünü": [("Bütün söz bölümü", every)],
    }
    stage = st.radio("Aşama", list(stages))
    steps = stages[stage]
    k = st.selectbox("Alıştırma", range(len(steps)), format_func=lambda i: f"{i+1}/{len(steps)} {steps[i][0]}", key=stage)
    part = steps[k][1]
    st.write("Önce dinleyin, sonra “a” ile, en son sözle söyleyin.")
    st.caption(line(part))
    player(part, speed, shift, drone)

if __name__ == "__main__":
    main()
