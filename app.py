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
                current = {"text": text, "measure": m.get("number"), "notes": []}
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

def pluck(f, size, rate):
    """Karplus-Strong tel modeli; kesirli gecikme koma perdesini korur."""
    rnd = random.Random(int(f * 100))
    d = rate / f - 0.5
    di, fr = int(d), d - int(d)
    start = di + 2
    noise = [rnd.uniform(-1, 1) for _ in range(start)]
    mean = sum(noise) / start
    y = [v - mean for v in noise] + [0.0] * size
    damp = 0.996
    for i in range(start, start + size):
        x0 = y[i - di] * (1 - fr) + y[i - di - 1] * fr
        x1 = y[i - di - 1] * (1 - fr) + y[i - di - 2] * fr
        y[i] = damp * 0.5 * (x0 + x1)
    return y[start:]

def load_sample(data):
    """Kaydedilen tek bağlama vuruşunu okur ve perdesini bulur."""
    with wave.open(io.BytesIO(data)) as w:
        if w.getsampwidth() != 2:
            raise ValueError("16 bit WAV gerekli")
        ch, rate = w.getnchannels(), w.getframerate()
        raw = w.readframes(w.getnframes())
    x = [v / 32768 for v in struct.unpack(f"<{len(raw)//2}h", raw)][::ch]
    peak = max(map(abs, x), default=0)
    if peak < 0.02:
        raise ValueError("kayıt çok sessiz")
    start = next(i for i, v in enumerate(x) if abs(v) > 0.15 * peak)
    x = [v * 0.8 / peak for v in x[start:start + rate * 3]]
    seg = x[int(rate * 0.05):int(rate * 0.05) + 2048]
    lo, hi = int(rate / 700), int(rate / 80)
    if len(seg) <= hi * 2:
        raise ValueError("kayıt çok kısa")
    def corr(lag):
        a, b = seg[:-lag], seg[lag:]
        e = math.sqrt(sum(v * v for v in a) * sum(v * v for v in b)) or 1
        return sum(p * q for p, q in zip(a, b)) / e
    c = {lag: corr(lag) for lag in range(lo, hi + 1)}
    best = max(c.values())
    lag = next(l for l in range(lo + 1, hi) if c[l] > 0.9 * best and c[l] >= c[l - 1] and c[l] >= c[l + 1])
    l, m, r = c[lag - 1], c[lag], c[lag + 1]
    exact = lag + 0.5 * (l - r) / ((l - 2 * m + r) or -1)
    return x, rate, rate / exact

def from_sample(sample, f, size, rate):
    x, sr, f0 = sample
    step, out = f / f0 * sr / rate, [0.0] * size
    for i in range(size):
        p = i * step
        j = int(p)
        if j + 1 >= len(x):
            break
        out[i] = x[j] + (x[j + 1] - x[j]) * (p - j)
    return out

def norm(t):
    t = t.replace("I", "ı").replace("İ", "i").lower()
    return "".join(c for c in t.translate(str.maketrans("âîû", "aiu")) if c.isalpha())

def align(text, syllables):
    """Yazılan dizeleri notadaki hecelerle harf harf eşleştirir."""
    heard, owner = "", []
    for k, syl in enumerate(syllables):
        heard += norm(syl["text"])
        owner += [k] * len(norm(syl["text"]))
    lines = [[w for w in row.split() if norm(w)] for row in text.splitlines()]
    lines = [row for row in lines if row]
    typed = "".join(norm(w) for row in lines for w in row)
    at = {}
    for b in difflib.SequenceMatcher(None, typed, heard, autojunk=False).get_matching_blocks():
        for i in range(b.size):
            at[b.a + i] = owner[b.b + i]
    pos, result = 0, []
    for row in lines:
        words = []
        for w in row:
            ks = [at[i] for i in range(pos, pos + len(norm(w))) if i in at]
            pos += len(norm(w))
            if ks:
                words.append((w, min(ks), max(ks)))
        if words:
            result.append(words)
    return result, len(at) / max(len(typed), len(heard), 1)

def audio(notes, speed, shift, drone, sample=None):
    """Yapay bağlama benzeri tını; koma farkı frekansa yansır."""
    rate, out = 22050, []
    la = 440 * 2 ** (shift / 12)
    for n in notes:
        f = la * 2 ** ((SEMI[n["step"]] + 12 * (n["octave"] - 4) + n["alter"]) / 12)
        size = int(rate * n["beats"] * 60 / speed)
        if sample:
            a = b = from_sample(sample, f, size, rate)
        else:
            a, b = pluck(f, size, rate), pluck(f * 1.0015, size, rate)
        for i in range(size):
            fade = min(1, (size - i) / 200)
            d = math.sin(2 * math.pi * la / 2 * len(out) / rate) if drone else 0
            v = 0.38 * fade * (a[i] + b[i]) + 0.08 * d
            out.append(int(32767 * max(-1, min(1, v))))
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

def player(notes, speed, shift, drone, sample=None):
    svg, times = staff(notes, speed)
    src = base64.b64encode(audio(notes, speed, shift, drone, sample)).decode()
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

def main():
    st.title("Türküden Ses Alıştırmaları")
    file = st.file_uploader("MusicXML dosyası", type=["musicxml", "xml"])
    if not file:
        return
    meter, tempo, syllables, _, scale = parse(file.getvalue())
    if not syllables:
        st.error("Dosyada söz bulunamadı.")
        return
    text = st.text_area("Sözler (her satıra bir dize)", key=file.name, height=170)
    speed = st.slider("Hız (dörtlük/dakika)", 30, 160, int(tempo * 0.6))
    shift = st.slider("Aktarım (yarım ses)", -12, 6, 0)
    drone = st.checkbox("La dem sesi", False)

    sample = None
    with st.expander("Kendi bağlamanızın sesini kullanın"):
        st.write("Sessiz ortamda La perdesine bir kez vurup sesi 2-3 saniye uzatın.")
        rec = st.audio_input("Kayıt") if hasattr(st, "audio_input") else None
        rec = rec or st.file_uploader("veya WAV yükleyin", type=["wav"])
        if rec:
            try:
                sample = load_sample(rec.getvalue())
                st.success(f"Algılanan perde: {sample[2]:.1f} Hz")
            except Exception as e:
                st.error(f"Kayıt kullanılamadı: {e}")

    lines, score = align(text, syllables)
    if not lines:
        st.info("Kelime ve cümle alıştırmaları için sözleri dize dize yazın.")
        return
    if score < 0.85:
        st.warning("Yazılan sözler notadaki hecelerle tam uyuşmuyor. Kontrol edin.")

    def notes(a, b):
        return [n for s in syllables[a:b + 1] for n in s["notes"]]

    steps = []
    for i, words in enumerate(lines, 1):
        for w, a, b in words:
            steps.append((f"Dize {i} · Kelime: {w}", a, b))
        steps.append((f"Dize {i} · Cümle: " + " ".join(w for w, _, _ in words), words[0][1], words[-1][2]))
        if i % 2 == 0:
            prev = lines[i - 2]
            steps.append((f"Dize {i-1}-{i} birlikte", prev[0][1], words[-1][2]))
    steps.append(("Bütün söz bölümü", 0, len(syllables) - 1))

    st.header("Kelimeden cümleye")
    k = st.selectbox("Adım", range(len(steps)), format_func=lambda i: f"{i+1}/{len(steps)} {steps[i][0]}")
    title, a, b = steps[k]
    st.write("Önce dinleyin, sonra “a” ile, en son sözle söyleyin.")
    if meter == "9/8":
        st.caption("Usul 9/8: 2+2+2+3")
    st.caption(line(notes(a, b)))
    player(notes(a, b), speed, shift, drone, sample)

if __name__ == "__main__":
    main()
