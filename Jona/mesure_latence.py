# -*- coding: utf-8 -*-
"""Mesure reelle (API OpenAI) du delai relache du bouton -> debut de la voix, chemin complet de Jona :
fin de prise de son, nettoyage, transcription, contexte de course, modele en flux, voix en flux.
Son de ce processus coupe (volume 0) : rien n'est entendu."""
import array, io, os, random, statistics, sys, time, wave

sys.path.insert(0, r"C:\Users\marti\Documents\SimulatorController-Outils\Jona")
import jona_core as J
import tests_jona as TJ
import tests_scenarios as S

N_GAP = (6, 18)   # silence radio entre deux questions (s)
QUESTIONS = [
    "Jona, j'ai combien d'avance sur celui derrière ?",
    "Est-ce que mon carburant tient jusqu'au bout ?",
    "C'est qui devant moi, et il roule comment ?",
    "Mes pneus sont dans la bonne fenêtre ?",
    "Il reste combien de tours ?",
    "Pourquoi je perds du temps dans le dernier secteur ?",
    "Urgent, j'ai plus de freins !",
    "Franchement, je fais une bonne course ?",
    "Celui devant, je peux l'avoir avant la fin ?",
    "Je dois m'arrêter au stand ou pas ?",
]

ai = J.OpenAI(J.load_api_key())


def question_wav(text):
    """Question dite par une voix de synthese, convertie comme le micro (16 kHz), avec 0,4 s de pre-ecoute."""
    pcm = array.array("h", ai.speech_pcm(text, "alloy", "neutre", 1.0, "consigne"))
    xs = [v / 32768.0 for v in pcm]
    for f in (J._Biquad("lp", 7000), J._Biquad("lp", 7000)):       # anti-repliement avant 24 -> 16 kHz
        xs = f.run(xs)
    n = int(len(xs) / 1.5) - 1
    out = array.array("h", (int(max(-32767, min(32767, 32768 * (xs[int(i * 1.5)] * (1 - (i * 1.5) % 1) + xs[int(i * 1.5) + 1] * ((i * 1.5) % 1)))))
                            for i in range(n)))
    noise = array.array("h", (random.randint(-60, 60) for _ in range(int(16000 * 0.4))))
    return noise + out + noise[:3200], len(out) / 16000


print("preparation des questions audio...")
audios = [question_wav(q) for q in QUESTIONS]

sim = S.Sim2()
sim.run_to_race(60)
J.time.time = TJ.REAL_TIME
prof = J.Profile(os.path.join(TJ.TMP, "p_bench.json"))
prof.set("volume", 0)
voice = J.Voice(ai, prof)            # vrai lecteur en flux (waveOut), volume 0
eng = sim.e
eng.ai, eng.voice = ai, voice
eng.pool = J.ThreadPoolExecutor(max_workers=4)
mic_like = type("M", (), {"RATE": 16000})()
print("lecteur :", type(voice.player).__name__, "| flux :", voice.streaming)
time.sleep(3)   # accuses de reception en cache

rows = []
for i, (q, (a, speak_s)) in enumerate(zip(QUESTIONS, audios)):
    gap = random.uniform(*N_GAP) if i else 2
    time.sleep(gap)
    # appui : la voix se tait, connexions ouvertes pendant que le pilote parle
    voice.pilot_press()
    eng.prepare()
    time.sleep(speak_s + 0.3)
    # relache
    n_before = len(voice.metrics)
    t_rel = time.time()
    time.sleep(0.12)
    trimmed = J.Microphone.trim(mic_like, a)
    bio = io.BytesIO()
    with wave.open(bio, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(trimmed.tobytes())
    voice.pilot_release(expect_answer=True)
    t0 = time.time()
    eng.handle_speech(bio.getvalue(), eng.stt_prompt(), voice.take_interrupted(), t_rel)
    stt_ms = 0
    text = eng.history[-1][0] if eng.history else "?"
    TJ.wait(lambda: len(voice.metrics) > n_before, 8)
    m = voice.metrics[-1] if len(voice.metrics) > n_before else None
    TJ.wait(lambda: voice.current is None and not voice.player.playing(), 20)
    meta = (m or {}).get("meta", {})
    row = {"q": q, "stt": stt_ms, "lat": m["lat_ms"] if m else None, "tts": m["gen_ms"] if m else None,
           "model": meta.get("modele"), "mot": meta.get("1er_mot_ms"), "phrase": meta.get("1re_phrase_ms"),
           "avant": meta.get("avant_modele_ms"), "said": list(voice.said)[-1] if voice.said else "", "stt_txt": text,
           "gap": gap}
    rows.append(row)
    print(f"\n[{i + 1}] {q}\n    entendu : {text}\n    relache->voix {row['lat']} ms | "
          f"avant modele {row['avant']} | modele {row['model']} : 1er mot {row['mot']}, 1re phrase {row['phrase']} | "
          f"voix {row['tts']} | silence avant : {gap:.0f} s\n    Jona : {row['said']}")

lats = [r["lat"] for r in rows if r["lat"]]
print("\n=== BILAN ===")
print(f"relache -> debut de la voix : mediane {statistics.median(lats):.0f} ms, min {min(lats)}, max {max(lats)}, "
      f"<= 2000 ms : {sum(1 for x in lats if x <= 2000)}/{len(lats)}, <= 2300 ms : {sum(1 for x in lats if x <= 2300)}/{len(lats)}")
for k in ("avant", "mot", "phrase", "tts"):
    vals = [r[k] for r in rows if r[k] is not None]
    print(f"  {k:7s} mediane {statistics.median(vals):.0f} ms (max {max(vals):.0f})")
print("  modeles choisis :", {m: sum(1 for r in rows if r['model'] == m) for m in set(r['model'] for r in rows)})
print("  delais appris :", {k: round(v, 2) for k, v in eng.model_first.items()}, "voix", round(voice.tts_first, 2))

log_txt = open(J.LOG_FILE, encoding="utf-8").read()
print("  transcriptions corrigees par le modele precis :", log_txt.count("transcription corrigee") + log_txt.count("precise retenue"),
      "| differences apres coup :", log_txt.count("deja dite"))

print("\n=== ANCIENNE METHODE (meme contexte, pour comparer) ===")
old = []
for q, (a, _) in list(zip(QUESTIONS, audios))[:5]:
    bio = io.BytesIO()
    with wave.open(bio, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(a.tobytes())
    ai.preconnect()
    time.sleep(1)
    t = time.time()
    time.sleep(0.2)
    txt = ai.transcribe(bio.getvalue(), eng.stt_prompt(), "gpt-4o-transcribe", "stt")
    msgs = eng.messages(eng.snapshot(), None) + [{"role": "user", "content": txt}]
    rep = ai.chat(msgs, max_tokens=120, model="gpt-4.1-mini")
    J.radio_fx(ai.speech_pcm(rep, "ash", "complice", 1.2, "consigne"), 4)
    old.append((time.time() - t) * 1000)
    print(f"  {q} -> {old[-1]:.0f} ms")
print(f"  ancienne methode : mediane {statistics.median(old):.0f} ms")
