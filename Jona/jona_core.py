# -*- coding: utf-8 -*-
"""
Moteur de l'ingenieur radio pour Assetto Corsa (classique).
Telemetrie (jona_telemetry) -> agents d'analyse (jona_agents) -> decisions de Jona (machine d'etats
course / incident / reprise, priorites) -> file radio (validite, purge, interruption) -> voix OpenAI.
Bibliotheque standard + API Windows uniquement.
"""

import array, collections, ctypes, datetime, hashlib, io, json, math, os, random, re, statistics
import socket, subprocess, sys, threading, time, traceback, urllib.request, uuid, wave, winsound
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes

import jona_phrases as PH
import jona_telemetry as T
import jona_agents as A

HOME = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HOME, "cache")
LOG_FILE = os.path.join(HOME, "jona.log")
RADIO_FILE = os.path.join(HOME, "radio.log")
PROFILE_FILE = os.path.join(HOME, "profil.json")
RECENT_FILE = os.path.join(HOME, "phrases_recentes.json")
TRACK_FILE = os.path.join(HOME, "donnees_circuits.json")
DAY_FILE = os.path.join(HOME, "memoire_du_jour.json")   # ce que le pilote a dit aujourd'hui (garde si Jona redemarre)
DAY_KEEP_H = 12                                          # remise a zero apres 12 h sans Jona (une course de nuit reste entiere)
SESSION_NAMES = {0: "essais", 1: "qualification", 2: "course", 3: "hotlap", 4: "time attack"}
RACE_TIME_CALLS = (180, 120, 60, 30, 15, 10, 5)      # minutes restantes annoncees en course au temps
QUALI_TIME_CALLS = (10, 5)
os.makedirs(CACHE_DIR, exist_ok=True)
RATE = 24000
FX_VERSION = "fx4"

# Structures de la memoire partagee (definies dans jona_telemetry)
Physics, PhysicsExt, Graphics, Static, Veh, Cars, SharedMap = T.Physics, T.PhysicsExt, T.Graphics, T.Static, T.Veh, T.Cars, T.SharedMap

# Transcription : le modele rapide sert a repondre tout de suite ; le modele precis tourne en parallele et sert de
# verification (si les deux ont compris des choses differentes, la reponse est relancee avant que la voix ne parte).
CFG = {"joystick_id": 0, "ptt_button": 4, "chat_model": "gpt-4.1-mini", "stt_model": "gpt-4o-mini-transcribe",
       "stt_check_model": "gpt-4o-transcribe", "tts_model": "gpt-4o-mini-tts", "radio_fx": True}
STYLE_SPEED = {"urgent": 1.12, "consigne": 1.0, "explication": 0.9}
# Reponses au pilote : delai vise entre le relachement du bouton et le debut de la voix. Dans ce temps, on prend le
# modele le plus rigoureux qui tient, d'apres les delais mesures en direct (moyennes glissantes).
ANSWER_BUDGET = {"normal": 2.0, "urgent": 1.6}
ANSWER_MODELS = ["gpt-5.4-mini", "gpt-4.1", "gpt-4o"]                # du plus rigoureux au plus rapide
MODEL_FIRST = {"gpt-5.4-mini": 0.85, "gpt-4.1": 0.70, "gpt-4o": 0.65}  # 1re phrase prete (s), valeurs de depart
_log_lock = threading.Lock()


def log(*parts):
    line = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3] + " " + " ".join(str(p) for p in parts)
    line = re.sub(r"sk-[A-Za-z0-9_\-]{10,}", "sk-***", line)
    with _log_lock:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def radio(who, text):
    with _log_lock:
        with open(RADIO_FILE, "a", encoding="utf-8") as f:
            f.write(datetime.datetime.now().strftime("%H:%M:%S ") + f"{who}: {text}\n")


def load_api_key():
    if os.environ.get("OPENAI_API_KEY"):
        return os.environ["OPENAI_API_KEY"].strip()
    cfg = os.path.join(os.path.expanduser("~"), "Documents", "Simulator Controller", "Config", "Simulator Configuration.ini")
    with open(cfg, "rb") as f:
        raw = f.read()
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8", "ignore")
    m = re.search(r"(sk-[A-Za-z0-9_\-]{20,})", text)
    if not m:
        raise RuntimeError("Cle OpenAI introuvable dans la configuration de Simulator Controller")
    return m.group(1)


# ============================================================================ profil
class Profile:
    DEFAULT = {"engineer_name": "Jona", "personal_context": "", "volume": 100, "amp_db": 4, "speech_speed": 1.2,
               "voice": "ash", "launch_cm": True, "pit_fuel_semantics": None,
               # musique (Spotify) : le jeton n'est jamais ici (fichier chiffre a part)
               "spotify_client_id": "", "spotify_device": None, "music_offers": True, "music_duck_pct": 30,
               "music_refused_at": 0,
               # baisse automatique pendant la radio : desactivee (retour du pilote : le volume reste a lui)
               "music_duck": False, "music_crit_pause": True,
               # pneus : conseiller le changement si l'usure brute du jeu passerait sous ce seuil avant l'arret suivant
               "tyre_min_wear": 94.0}

    def __init__(self, path=PROFILE_FILE):
        self.path, self.data, self.lock = path, dict(self.DEFAULT), threading.Lock()
        self.load()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                self.data.update(json.load(f))
        except FileNotFoundError:
            pass
        except Exception as e:
            log("profil illisible:", e)

    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)

    def get(self, k):
        return self.data.get(k, self.DEFAULT.get(k))

    def set(self, k, v):
        self.data[k] = v


# ============================================================================ OpenAI
EMO_INSTR = {"neutre": "pose et precis", "joie": "enjoue et satisfait, le sourire dans la voix",
             "complice": "complice et chaleureux", "surprise": "breve surprise sur l'exclamation, puis aussitot pose et clair",
             "calme": "calme et rassurant", "ferme": "ferme et net, sans hesitation", "decu": "un peu decu mais encourageant"}
STYLE_INSTR = {"urgent": "Message urgent : attaque directe, articulation nette, aucune pause inutile.",
               "consigne": "Consigne de course : debit soutenu, phrase claire, courte pause aux virgules.",
               "explication": "Explication : debit un peu plus pose, pauses naturelles entre les idees."}


class _Chan:
    def __init__(self):
        self.c, self.lock, self.used = None, threading.Lock(), 0.0


class OpenAI:
    """Connexions HTTPS maintenues ouvertes (une par usage) : evite la poignee de main TLS a chaque requete.
    Reponses du modele et voix disponibles en flux."""
    HOST = "api.openai.com"
    IDLE = 45.0   # au-dela, on rouvre (le serveur peut fermer une connexion inactive)

    def __init__(self, key):
        import http.client, ssl
        self.http, self.key, self.ctx = http.client, key, ssl.create_default_context()
        self.chans = collections.defaultdict(_Chan)

    # ------------------------------------------------------------ connexions
    def _conn(self, ch, timeout):
        if ch.c is not None and time.time() - ch.used > self.IDLE:
            try:
                ch.c.close()
            except Exception:
                pass
            ch.c = None
        if ch.c is None:
            ch.c = self.http.HTTPSConnection(self.HOST, timeout=timeout, context=self.ctx)
        ch.c.timeout = timeout
        if ch.c.sock is not None:
            ch.c.sock.settimeout(timeout)
        return ch.c

    def preconnect(self, names=("stt", "stt2", "chat", "chat2", "tts", "tts2", "tts3"), fresh=15.0):
        """Ouvre (ou renouvelle) les connexions pendant que le pilote parle : une connexion inactive depuis plus de
        'fresh' secondes a pu etre fermee par le serveur, on la rouvre avant d'en avoir besoin."""
        def pre(n):
            ch = self.chans[n]
            if not ch.lock.acquire(timeout=0.01):
                return
            try:
                if ch.c is not None and time.time() - ch.used > fresh:
                    try:
                        ch.c.close()
                    except Exception:
                        pass
                    ch.c = None
                c = self._conn(ch, 20)
                if c.sock is None:
                    c.connect()
                    ch.used = time.time()
            except Exception:
                ch.c = None
            finally:
                ch.lock.release()
        for n in names:
            threading.Thread(target=pre, args=(n,), daemon=True).start()

    def _request(self, name, path, body, ctype, timeout):
        ch = self.chans[name]
        ch.lock.acquire()
        try:
            for attempt in (0, 1):
                c = self._conn(ch, timeout)
                try:
                    c.request("POST", path, body=body, headers={"Authorization": "Bearer " + self.key, "Content-Type": ctype})
                    return ch, c.getresponse()
                except (self.http.HTTPException, OSError):
                    try:
                        c.close()
                    except Exception:
                        pass
                    ch.c = None
                    if attempt:
                        raise
        except BaseException:
            ch.lock.release()
            raise

    def post(self, name, path, body, ctype, timeout=20):
        ch, r = self._request(name, path, body, ctype, timeout)
        try:
            data = r.read()
            ch.used = time.time()
            if r.status != 200:
                raise RuntimeError(f"HTTP {r.status} : {data[:200]!r}")
            return data
        finally:
            ch.lock.release()

    def stream(self, name, path, body, ctype, timeout=20):
        """Generateur : fournit la reponse ouverte ; si l'appelant s'arrete en route, la connexion est fermee proprement."""
        ch, r = self._request(name, path, body, ctype, timeout)
        complete = False
        try:
            if r.status != 200:
                raise RuntimeError(f"HTTP {r.status} : {r.read()[:200]!r}")
            yield r
            complete = True
        finally:
            if complete:
                try:
                    r.read()
                except Exception:
                    complete = False
            if complete:
                ch.used = time.time()
            else:
                try:
                    r.close()
                    ch.c.close()
                except Exception:
                    pass
                ch.c = None
            ch.lock.release()

    # ------------------------------------------------------------ modele de langage
    @staticmethod
    def _chat_body(model, messages, max_tokens, temperature, stream):
        body = {"model": model, "messages": messages, "stream": stream}
        if model.startswith(("gpt-5", "o")):
            body.update({"max_completion_tokens": max_tokens + 60, "reasoning_effort": "none" if model.startswith("gpt-5.") else "minimal"})
        else:
            body.update({"max_tokens": max_tokens, "temperature": temperature})
        return json.dumps(body).encode("utf-8")

    def chat(self, messages, max_tokens=80, temperature=0.85, timeout=8, model=None):
        model = model or CFG["chat_model"]
        data = self.post("chat_bg", "/v1/chat/completions", self._chat_body(model, messages, max_tokens, temperature, False),
                         "application/json", timeout)
        ch = json.loads(data)["choices"][0]
        text = (ch["message"].get("content") or "").strip()
        if ch.get("finish_reason") == "length":  # jamais de phrase coupee a la radio
            cut = max(text.rfind("."), text.rfind("!"), text.rfind("?"))
            if cut > 20:
                text = text[: cut + 1]
        return text

    def chat_stream(self, messages, model, max_tokens=120, temperature=0.85, timeout=8, info=None, channel="chat"):
        """Generateur de morceaux de texte au fil de l'eau. info['finish'] recoit la raison de fin ('length' = coupe)."""
        for r in self.stream(channel, "/v1/chat/completions", self._chat_body(model, messages, max_tokens, temperature, True),
                             "application/json", timeout):
            for line in r:
                line = line.decode("utf-8", "ignore").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    return
                d = json.loads(payload)
                if d.get("choices"):
                    c0 = d["choices"][0]
                    if info is not None and c0.get("finish_reason"):
                        info["finish"] = c0["finish_reason"]
                    delta = c0.get("delta", {}).get("content")
                    if delta:
                        yield delta

    # ------------------------------------------------------------ voix
    def transcribe(self, wav_bytes, prompt, model=None, channel="stt"):
        b = uuid.uuid4().hex
        parts = [f'--{b}\r\nContent-Disposition: form-data; name="{n}"\r\n\r\n{v}\r\n'.encode("utf-8")
                 for n, v in (("model", model or CFG["stt_model"]), ("language", "fr"), ("prompt", prompt))]
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="radio.wav"\r\n'
                     f'Content-Type: audio/wav\r\n\r\n'.encode("utf-8") + wav_bytes + b"\r\n")
        parts.append(f"--{b}--\r\n".encode("utf-8"))
        data = self.post(channel, "/v1/audio/transcriptions", b"".join(parts), f"multipart/form-data; boundary={b}", 20)
        return json.loads(data).get("text", "").strip()

    @staticmethod
    def _tts_body(text, voice, emotion, speed, style):
        """Debit via le parametre natif 'speed' du moteur (pas d'acceleration d'enregistrement, hauteur preservee)."""
        instr = (f"Ingenieur de course francais a la radio pendant une course. Ton {EMO_INSTR.get(emotion, EMO_INSTR['neutre'])}. "
                 f"{STYLE_INSTR.get(style, STYLE_INSTR['consigne'])} Accent de France, francais naturel.")
        return json.dumps({"model": CFG["tts_model"], "voice": voice, "input": text, "response_format": "pcm",
                           "speed": round(max(0.7, min(2.0, speed)), 2), "instructions": instr}).encode("utf-8")

    def speech_pcm(self, text, voice, emotion, speed=1.2, style="consigne"):
        return self.post("tts_bg", "/v1/audio/speech", self._tts_body(text, voice, emotion, speed, style), "application/json", 20)

    def speech_stream(self, text, voice, emotion, speed=1.2, style="consigne", channel="tts", timeout=20):
        """Generateur de morceaux audio PCM 24 kHz : la lecture peut commencer avant la fin de la synthese."""
        for r in self.stream(channel, "/v1/audio/speech", self._tts_body(text, voice, emotion, speed, style), "application/json",
                             timeout):
            while True:
                chunk = r.read1(4800)
                if not chunk:
                    return
                yield chunk


# ============================================================================ audio
def _biquad(xs, kind, f0, q=0.707):
    w0 = 2 * math.pi * f0 / RATE
    cw, alpha = math.cos(w0), math.sin(w0) / (2 * q)
    if kind == "lp":
        b0, b1, b2 = (1 - cw) / 2, 1 - cw, (1 - cw) / 2
    else:
        b0, b1, b2 = (1 + cw) / 2, -(1 + cw), (1 + cw) / 2
    a0, a1, a2 = 1 + alpha, -2 * cw, 1 - alpha
    b0, b1, b2, a1, a2 = b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0
    out, x1, x2, y1, y2 = [], 0.0, 0.0, 0.0, 0.0
    ap = out.append
    for x in xs:
        y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1, y2, y1 = x1, x, y1, y
        ap(y)
    return out


def _tone(freqs, dur, amp=0.32):
    n = int(RATE * dur)
    out = []
    for f in freqs:
        out += [amp * math.sin(2 * math.pi * f * i / RATE) * min(1, i / 60, (n - i) / 60) for i in range(n)]
    return out


def _noise(dur, amp):
    n = int(RATE * dur)
    return [amp * (random.random() * 2 - 1) * (1 - i / n) for i in range(n)]


def _limit(x, knee=0.65, ceil=0.97):
    a = abs(x)
    if a <= knee:
        return x
    y = knee + (ceil - knee) * math.tanh((a - knee) / (ceil - knee))
    return y if x > 0 else -y


def _to_wav(samples, path):
    a = array.array("h", (max(-32767, min(32767, int(s * 32767))) for s in samples))
    tmp = path + ".tmp"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(a.tobytes())
    os.replace(tmp, path)


def radio_fx(pcm_bytes, amp_db=0.0):
    """Coupe les silences, filtre radio, normalise (~ -13 dBFS) + amplification reglable, limiteur anti-saturation."""
    a = array.array("h", pcm_bytes[: len(pcm_bytes) // 2 * 2])
    xs = [v / 32768.0 for v in a]
    start = next((i for i, v in enumerate(xs) if abs(v) > 0.02), 0)
    end = len(xs) - next((i for i, v in enumerate(reversed(xs)) if abs(v) > 0.02), 0)
    xs = xs[max(0, start - int(RATE * 0.02)): min(len(xs), end + int(RATE * 0.05))]
    if CFG["radio_fx"]:
        xs = _biquad(_biquad(_biquad(xs, "hp", 320), "hp", 320), "lp", 3600)
    voiced = [v for v in xs if abs(v) > 0.01] or xs or [0.0]
    rms = math.sqrt(sum(v * v for v in voiced) / len(voiced)) or 1e-4
    target = min(0.45, 0.22 * 10 ** (max(0.0, min(6.0, amp_db)) / 20))  # au-dela de +6 dB : distorsion, pas de gain utile
    gain = max(0.5, min(16.0, target / rms))
    xs = [_limit(v * gain) for v in xs]
    if CFG["radio_fx"]:
        xs = [v + (random.random() * 2 - 1) * 0.008 for v in xs]
        return _tone([1250], 0.06, 0.3) + [0.0] * int(RATE * 0.025) + xs + _noise(0.1, 0.22)
    return xs


class _Biquad:
    """Filtre avec memoire d'etat : permet de traiter l'audio morceau par morceau."""

    def __init__(self, kind, f0, q=0.707):
        w0 = 2 * math.pi * f0 / RATE
        cw, alpha = math.cos(w0), math.sin(w0) / (2 * q)
        if kind == "lp":
            b0, b1, b2 = (1 - cw) / 2, 1 - cw, (1 - cw) / 2
        else:
            b0, b1, b2 = (1 + cw) / 2, -(1 + cw), (1 + cw) / 2
        a0, a1, a2 = 1 + alpha, -2 * cw, 1 - alpha
        self.k = (b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0)
        self.s = [0.0, 0.0, 0.0, 0.0]

    def run(self, xs):
        b0, b1, b2, a1, a2 = self.k
        x1, x2, y1, y2 = self.s
        out = []
        ap = out.append
        for x in xs:
            y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
            x2, x1, y2, y1 = x1, x, y1, y
            ap(y)
        self.s = [x1, x2, y1, y2]
        return out


class StreamFX:
    """Effet radio en flux. Gain fixe calibre sur le niveau habituel de la synthese (~ -22 dBFS) + amplification
    reglable, puis limiteur : meme rendu que la voix mise en cache, sans attendre la fin de la phrase."""
    RAW_RMS = 0.075

    def __init__(self, amp_db=0.0, trim_lead=False):
        self.filters = [_Biquad("hp", 320), _Biquad("hp", 320), _Biquad("lp", 3600)] if CFG["radio_fx"] else []
        target = min(0.45, 0.22 * 10 ** (max(0.0, min(6.0, amp_db)) / 20))
        self.gain = min(8.0, target / self.RAW_RMS)
        self.rest = b""
        self.lead = int(RATE * 0.5) if trim_lead else 0   # silence de debut de synthese retire (max 0,5 s)

    @staticmethod
    def pack(samples):
        return array.array("h", (max(-32767, min(32767, int(s * 32767))) for s in samples)).tobytes()

    def intro(self):
        return self.pack(_tone([1250], 0.06, 0.3) + [0.0] * int(RATE * 0.025)) if CFG["radio_fx"] else b""

    def outro(self):
        return self.pack(_noise(0.1, 0.22)) if CFG["radio_fx"] else b""

    def process(self, pcm):
        pcm = self.rest + pcm
        n = len(pcm) // 2 * 2
        self.rest = pcm[n:]
        xs = [v / 32768.0 for v in array.array("h", pcm[:n])]
        if self.lead > 0:
            i = next((k for k, v in enumerate(xs) if abs(v) > 0.02), None)
            if i is None and len(xs) < self.lead:
                self.lead -= len(xs)
                return b""
            i = len(xs) if i is None else i
            xs = xs[max(0, min(i, self.lead) - int(RATE * 0.02)):]
            self.lead = 0
        for f in self.filters:
            xs = f.run(xs)
        g = self.gain
        noise = 0.008 if CFG["radio_fx"] else 0.0
        return self.pack(_limit(v * g) + (random.random() * 2 - 1) * noise for v in xs)


class WinPlayer:
    """Lecture via winsound ; volume de l'application regle en direct (agit aussi sur le son en cours)."""

    def __init__(self):
        self.winmm = ctypes.WinDLL("winmm")

    def play(self, path):
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)

    def stop(self):
        winsound.PlaySound(None, 0)

    def set_volume(self, frac):
        v = int(max(0.0, min(1.0, frac)) * 0xFFFF)
        return self.winmm.waveOutSetVolume(None, v | (v << 16))

    def get_volume(self):
        v = ctypes.c_uint32()
        self.winmm.waveOutGetVolume(None, ctypes.byref(v))
        return (v.value & 0xFFFF) / 0xFFFF


# ============================================================================ phrases (anti-repetition)
class Phrases:
    def __init__(self, path=RECENT_FILE):
        self.path, self.lock = path, threading.Lock()
        self.used, self.last = {}, {}
        try:
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
            self.used, self.last = d.get("used", {}), d.get("last", {})
        except Exception:
            pass

    def _save(self):
        try:
            cut = sorted(self.used.items(), key=lambda kv: kv[1])[-900:]
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"used": dict(cut), "last": self.last}, f, ensure_ascii=False)
        except Exception:
            pass

    def pick_tpl(self, cat, gentle=False, record=True, **kw):
        now = time.time()
        pool = PH.C[cat]
        with self.lock:
            cands = [p for p in pool if not (gentle and p.startswith("~"))] or pool
            fresh = [p for p in cands if now - self.used.get(p, 0) > 1800]
            if not fresh:
                fresh = sorted(cands, key=lambda p: self.used.get(p, 0))[: max(2, len(cands) // 3)]
            fw = (self.last.get(cat) or "").lstrip("~").split(" ")[0]
            alt = [p for p in fresh if p.lstrip("~").split(" ")[0] != fw] or fresh
            p = random.choice(alt)
        if record:
            self.mark(cat, p)
        return SINGULAR.sub(r"1 \1", p.lstrip("~").format(**kw)), PH.EMOTION.get(cat, "neutre"), p

    def mark(self, cat, tpl):
        with self.lock:
            self.used[tpl] = time.time()
            self.last[cat] = tpl
            self._save()

    def pick(self, cat, gentle=False, **kw):
        t, e, _ = self.pick_tpl(cat, gentle, True, **kw)
        return t, e

    def sample(self, n=10, cats=None):
        pools = [(c, p) for c, v in PH.C.items() if (cats is None or c in cats) for p in v if "{" not in p]
        return [p.lstrip("~") for _, p in random.sample(pools, min(n, len(pools)))]


# ============================================================================ file radio
class Msg:
    __slots__ = ("text", "pri", "kind", "emotion", "valid", "t_detect", "created", "epoch", "topic", "style", "source", "meta")

    def __init__(self, text, pri, kind, emotion, valid, t_detect, epoch, topic, style, source=None, meta=None):
        self.text, self.pri, self.kind, self.emotion, self.valid = text, pri, kind, emotion, valid
        self.t_detect, self.created, self.epoch, self.topic, self.style = t_detect or time.time(), time.time(), epoch, topic, style
        self.source, self.meta = source, meta or {}


class AnswerStream:
    """Morceaux de reponse produits au fil de l'eau par le modele, consommes par la voix."""

    def __init__(self):
        import queue
        self._q, self._empty = queue.Queue(), queue.Empty
        self.closed = False
        self.cancelled = False    # la voix a ete coupee : inutile de continuer a ecrire
        self.started = False      # le premier son de la reponse est parti
        self._lock = threading.Lock()

    def try_start(self):
        with self._lock:
            if self.cancelled:
                return False
            self.started = True
            return True

    def cancel_if_silent(self):
        """Annule la reponse seulement si rien n'a encore ete dit."""
        with self._lock:
            if self.started:
                return False
            self.cancelled = True
            return True

    def put(self, seg):
        self._q.put(seg)

    def close(self):
        self.closed = True

    def get(self, timeout):
        try:
            return self._q.get(timeout=timeout)
        except self._empty:
            return None

    def empty(self):
        return self._q.empty()


ACKS = ["Reçu, je regarde.", "Bien reçu, une seconde.", "Copié, je vérifie."]
ACK_AFTER = 2.6   # secondes : au-dela, on accuse reception pour ne pas laisser un blanc radio


# ============================================================================ voix de secours (sans internet)
SAPI_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding $false
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'fr*' } | Select-Object -First 1
if ($v) { $s.SelectVoice($v.VoiceInfo.Name); $n = $v.VoiceInfo.Name } else { $n = 'defaut' }
$s.Rate = 2
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(24000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
[Console]::Out.WriteLine('pret ' + $n)
[Console]::Out.Flush()
while ($true) {
  $l = [Console]::In.ReadLine()
  if ($l -eq $null) { break }
  $parts = $l.Split([char]9, 2)
  try { $s.SetOutputToWaveFile($parts[0], $fmt); $s.Speak($parts[1]); $s.SetOutputToNull(); [Console]::Out.WriteLine('ok') }
  catch { [Console]::Out.WriteLine('err') }
  [Console]::Out.Flush()
}
"""


SINGULAR = re.compile(r"(?<![\d,])1 (arrêt|place|litre|voiture)s\b")       # « 1 arrêts » -> « 1 arrêt »


class BackupVoice:
    """Voix Windows francaise (hors ligne), utilisee seulement quand la voix en ligne ne repond pas (coupure internet) :
    les appels au stand, le carburant et les dangers continuent d'arriver. Un seul processus garde la voix chargee."""

    def __init__(self):
        self.proc, self.lock, self.name = None, threading.Lock(), None

    def _readline(self, timeout):
        box = []
        t = threading.Thread(target=lambda: box.append(self.proc.stdout.readline()), daemon=True)
        t.start()
        t.join(timeout)
        if not box:
            self._kill()                         # bloque : on repartira d'un processus neuf
            return None
        return box[0].decode("utf-8", "ignore").strip()

    def _kill(self):
        try:
            if self.proc is not None:
                self.proc.kill()
        except Exception:
            pass
        self.proc = None

    def _start(self):
        import base64
        enc = base64.b64encode(SAPI_PS.encode("utf-16-le")).decode("ascii")
        self.proc = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     creationflags=0x08000000)
        line = self._readline(20)
        if not line or not line.startswith("pret"):
            self._kill()
            raise RuntimeError("voix Windows indisponible")
        self.name = line[5:]
        log("voix de secours prete :", self.name)

    def _alive(self):
        return self.proc is not None and self.proc.poll() is None

    def warm(self):
        """Charge la voix en arriere-plan (environ 2 s) des la premiere coupure, avant d'en avoir besoin."""
        def job():
            with self.lock:
                if not self._alive():
                    try:
                        self._start()
                    except Exception as e:
                        log("voix de secours :", e)
        threading.Thread(target=job, daemon=True).start()

    def wav(self, text, path):
        """Ecrit le texte dit par la voix Windows dans path (wav 24 kHz mono). True si reussi."""
        with self.lock:
            if not self._alive():
                self._start()
            clean = re.sub(r"[\t\r\n]+", " ", text).strip()
            self.proc.stdin.write(f"{path}\t{clean}\n".encode("utf-8"))
            self.proc.stdin.flush()
            return self._readline(15) == "ok" and os.path.exists(path)

    def close(self):
        with self.lock:
            self._kill()


class Voice:
    """Priorites : 0 urgent, 3 reponse au pilote, 1 evenement, 2 commentaire (dans cet ordre)."""
    STALE = {0: 3.5, 1: 6.0, 2: 12.0, 3: 25.0}
    ORDER = {0: 0, 3: 1, 1: 2, 2: 3}

    def __init__(self, ai, profile, player=None):
        if player is None:
            try:
                player = StreamPlayer()
            except Exception as e:
                log("lecture en flux indisponible, lecture classique :", e)
                player = WinPlayer()
        self.ai, self.profile, self.player = ai, profile, player
        self.streaming = hasattr(player, "write")
        self.q, self.cv = [], threading.Condition()
        self.epoch, self.current, self.play_start, self.play_dur, self._stopped = 0, None, 0.0, 0.0, False
        self.hold, self.mute_level, self.ui_muted, self.awaiting_until = False, 0, False, 0.0
        self.interrupted = None
        self.metrics = collections.deque(maxlen=60)
        self.said = collections.deque(maxlen=12)
        self.spec_q = collections.deque(maxlen=30)
        self.tts_first = 0.6          # delai moyen mesure avant le 1er son de synthese (s)
        self.backup, self.net_bad_until, self._tts_err = BackupVoice(), 0.0, False
        self.quiet_gate = None        # branche par l'ingenieur : vrai pendant (et juste avant) un freinage
        self.spec_q.extend((a, "neutre", "consigne") for a in ACKS)
        self.sfx ={"on": os.path.join(CACHE_DIR, "ptt_on.wav"), "off": os.path.join(CACHE_DIR, "ptt_off.wav")}
        _to_wav(_noise(0.03, 0.15) + _tone([900, 1400], 0.05, 0.45), self.sfx["on"])
        _to_wav(_tone([1400, 900], 0.05, 0.45) + _noise(0.12, 0.3), self.sfx["off"])
        self.apply_volume()
        threading.Thread(target=self._run, daemon=True).start()
        threading.Thread(target=self._spec_worker, daemon=True).start()

    @property
    def silenced(self):
        return self.mute_level > 0

    @silenced.setter
    def silenced(self, on):
        self.mute_level = 2 if on else 0

    def apply_volume(self):
        vol = 0 if self.ui_muted else self.profile.get("volume") / 100.0
        self.player.set_volume(vol)

    def say(self, text, pri=1, kind=None, emotion="neutre", valid=None, t_detect=None, topic=None, style=None, source=None, meta=None):
        if not text and source is None:
            return
        if muted_out(self.mute_level, pri, kind):
            return
        if style is None:
            style = "urgent" if pri == 0 else ("explication" if (pri == 3 and len(text) > 110) else "consigne")
        m = Msg(text, pri, kind, emotion, valid, t_detect, self.epoch, topic, style, source, meta)
        with self.cv:
            if kind:
                self._drop_locked(lambda x: x.kind == kind)
            self.q.append(m)
            if pri == 0 and self.current is not None and self.current.pri != 0:
                self._stop_locked("preemption")
            self.cv.notify_all()

    def purge(self, kinds, stop_current=True):
        with self.cv:
            before = len(self.q)
            self._drop_locked(lambda x: x.kind in kinds or (x.kind or "").split(":")[0] in kinds)
            cur = self.current
            if stop_current and cur is not None and (cur.kind in kinds or (cur.kind or "").split(":")[0] in kinds):
                self._stop_locked("purge")
            if before != len(self.q):
                log(f"purge {kinds}: {before - len(self.q)} message(s) annule(s)")

    def pilot_press(self):
        with self.cv:
            self.hold = True
            self.epoch += 1
            cur = self.current
            if cur is not None:
                prog = (time.time() - self.play_start) / max(self.play_dur, 0.1)
                self.interrupted = {"msg": cur, "t": time.time(), "progress": prog}
            else:
                self.interrupted = None
            self._drop_locked(lambda x: True)
            self._stop_locked("pilote")

    def pilot_release(self, expect_answer):
        with self.cv:
            self.hold = False
            self.awaiting_until = time.time() + 10 if expect_answer else 0
            self.cv.notify_all()

    def answer_ready(self):
        self.awaiting_until = 0

    def take_interrupted(self):
        it, self.interrupted = self.interrupted, None
        if not it:
            return None
        m = it["msg"]
        if time.time() - it["t"] > 20 or it["progress"] > 0.85 or m.kind in ("test",):
            return None
        if m.valid and not m.valid():
            return None
        return {"text": m.text, "topic": m.topic or "ce point", "kind": m.kind, "pri": m.pri}

    def sound(self, name):
        winsound.PlaySound(self.sfx[name], winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)

    def speaking(self):
        return self.current is not None

    def prewarm(self, texts):
        for item in texts:
            self.spec_q.append(item)

    def _drop_locked(self, cond):
        """Retire des messages en attente ; une reponse en cours d'ecriture est prevenue pour s'arreter."""
        keep = []
        for x in self.q:
            if cond(x):
                if x.source is not None:
                    x.source.cancelled = True
            else:
                keep.append(x)
        self.q = keep

    def _stop_locked(self, reason):
        if self.current is not None:
            log(f"coupure ({reason}) : {self.current.text}")
            if self.current.source is not None:
                self.current.source.cancelled = True
        self.player.stop()
        self._stopped = True
        self.current = None

    def _expired(self, m):
        return time.time() - m.created > self.STALE[m.pri] or (m.valid is not None and not m.valid())

    def render_params(self, style):
        speed = float(self.profile.get("speech_speed")) * STYLE_SPEED.get(style, 1.0)
        return round(max(0.7, min(2.0, speed)), 2), float(self.profile.get("amp_db"))

    def cache_path(self, text, emotion="neutre", style="consigne"):
        voice = self.profile.get("voice")
        speed, amp = self.render_params(style)
        h = hashlib.sha1(f"{voice}|{speed}|{amp}|{CFG['radio_fx']}|{FX_VERSION}|{emotion}|{style}|{text}".encode("utf-8")).hexdigest()
        path = os.path.join(CACHE_DIR, h + ".wav")
        return path, os.path.exists(path)

    def audio_file(self, text, emotion="neutre", style="consigne"):
        voice = self.profile.get("voice")
        speed, amp = self.render_params(style)
        path, cached = self.cache_path(text, emotion, style)
        if not cached:
            _to_wav(radio_fx(self.ai.speech_pcm(text, voice, emotion, speed, style), amp), path)
        with wave.open(path, "rb") as w:
            return path, w.getnframes() / w.getframerate(), cached

    def _spec_worker(self):
        while True:
            if self.spec_q:
                item = self.spec_q.popleft()
                t, e = item[0], item[1]
                st = item[2] if len(item) > 2 else "consigne"
                try:
                    self.audio_file(t, e, st)
                except Exception as ex:
                    log("prechauffage:", ex)
            else:
                time.sleep(0.2)

    def _run(self):
        while True:
            with self.cv:
                while True:
                    now = time.time()
                    if not self.hold:
                        cands = [m for m in self.q if not (now < self.awaiting_until and m.pri not in (0, 3))]
                        if cands:
                            break
                    self.cv.wait(0.05)
                cands.sort(key=lambda m: (self.ORDER[m.pri], m.created))
                m = cands[0]
                self.q.remove(m)
            if m.epoch != self.epoch or (m.source is None and self._expired(m)):
                log(f"abandonne (perime/invalide) : {m.text}")
                if m.source is not None:
                    m.source.cancelled = True
                continue
            if m.source is not None:
                self._play_answer(m)
                continue
            if m.pri in (1, 2) and self.quiet_gate is not None and self._hold_for_gate(m) is None:
                with self.cv:
                    self.q.append(m)              # un message urgent ou une reponse passe avant
                continue
            in_cache = self.cache_path(m.text, m.emotion, m.style)[1]
            if not in_cache and time.time() < self.net_bad_until:
                self._backup_msg(m)                     # pas d'internet : voix Windows (phrases deja en cache : vraie voix)
                continue
            if self.streaming and not in_cache:
                self._stream_msg(m)
                continue
            t0 = time.time()
            try:
                path, dur, cached = self.audio_file(m.text, m.emotion, m.style)
            except Exception as e:
                log("TTS erreur:", e)
                self.net_failed()
                self._backup_msg(m)
                continue
            gen = time.time() - t0
            with self.cv:
                if m.epoch != self.epoch or self.hold or self._expired(m):
                    log(f"abandonne apres synthese : {m.text}")
                    continue
                if m.pri != 0 and any(self.ORDER[x.pri] < self.ORDER[m.pri] for x in self.q):
                    self.q.append(m)
                    continue
                self.current, self.play_start, self.play_dur, self._stopped = m, time.time(), dur, False
                self.player.play(path)
            lat = self.play_start - m.t_detect
            self.metrics.append({"kind": m.kind, "text": m.text, "lat_ms": int(lat * 1000), "gen_ms": int(gen * 1000),
                                 "cache": cached, "t": self.play_start, "style": m.style})
            log(f"VOIX {m.kind} p{m.pri} {m.style} detection->voix {lat * 1000:.0f} ms (synthese {gen * 1000:.0f} ms, "
                f"{'cache' if cached else 'genere'}) : {m.text}")
            radio("Ingé", m.text)
            self.said.append(m.text)
            while not self._stopped and (time.time() < self.play_start + dur if not self.streaming else self.player.playing()):
                time.sleep(0.02)
            with self.cv:
                if self.current is m:
                    self.current = None

    GATE_MAX = {1: 4.0, 2: 6.0}

    def _hold_for_gate(self, m):
        """Attend la fin du freinage (au plus 4 s, ou 6 s pour un commentaire). None si un message urgent arrive."""
        t0 = time.time()
        while time.time() - t0 < self.GATE_MAX[m.pri]:
            try:
                bad = self.quiet_gate()
            except Exception:
                bad = False
            if not bad:
                break
            with self.cv:
                if any(x.pri in (0, 3) for x in self.q) or m.epoch != self.epoch:
                    m.created += time.time() - t0
                    return None
            time.sleep(0.04)
        held = time.time() - t0
        if held > 0.08:
            m.created += held                     # l'attente ne compte pas pour la peremption du message
            log(f"attendu {held:.1f} s (freinage) : {m.text}")
        return held

    # ---------------------------------------------------------------- lecture en flux
    def _aborted(self, m):
        return self._stopped or m.epoch != self.epoch or (m.source is not None and m.source.cancelled)

    def _speak_stream(self, m, text, first, last, cache_file=None):
        """Synthese en flux d'un morceau de texte, jouee au fur et a mesure. Renvoie True si termine sans coupure."""
        speed, amp = self.render_params(m.style)
        fx = StreamFX(amp, trim_lead=True)
        keep = [] if cache_file else None
        t0, got = time.time(), False
        self._tts_err = False
        kw = {} if m.kind in ("answer", "test") else {"timeout": 7}     # annonce : pas 20 s d'attente si le reseau ne repond plus
        gen = self.ai.speech_stream(text, self.profile.get("voice"), m.emotion, speed, m.style,
                                    channel="tts" if m.kind == "answer" else "tts_ev", **kw)
        try:
            for chunk in gen:
                if self._aborted(m):
                    return False
                out = fx.process(chunk)
                if not out:
                    continue
                if not got:
                    got = True
                    if first:
                        b = fx.intro()
                        self.player.write(b)
                        if keep is not None:
                            keep.append(b)
                        self.player.write(out)
                        self._first_audio(m, text, t0)
                    else:
                        self.player.write(out)
                else:
                    self.player.write(out)
                if keep is not None:
                    keep.append(out)
            if last:
                b = fx.outro()
                self.player.write(b)
                if keep is not None:
                    keep.append(b)
        except Exception as e:
            log("TTS flux erreur:", e)
            self._tts_err = not got                 # rien n'a ete dit : on peut le redire avec la voix de secours
            return False
        finally:
            gen.close()
        if keep is not None and not self._aborted(m):
            data = b"".join(keep)
            tmp = cache_file + ".tmp"
            with wave.open(tmp, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes(data)
            os.replace(tmp, cache_file)
        return True

    def _wait_end(self, m):
        while not self._aborted(m) and self.player.playing():
            time.sleep(0.02)
        with self.cv:
            if self.current is m:
                self.current = None

    def _stream_msg(self, m):
        with self.cv:
            if m.epoch != self.epoch or self.hold or self._expired(m):
                return
            if m.pri != 0 and any(self.ORDER[x.pri] < self.ORDER[m.pri] for x in self.q):
                self.q.append(m)
                return
            self.current, self._stopped = m, False
            self.play_start, self.play_dur = time.time(), max(1.0, len(m.text) * 0.065)
        path = self.cache_path(m.text, m.emotion, m.style)[0] if m.kind not in ("answer", "test") else None
        if self._speak_stream(m, m.text, True, True, path):
            radio("Ingé", m.text)
            self.said.append(m.text)
        elif self._tts_err and not self._aborted(m):
            with self.cv:
                if self.current is m:
                    self.current = None
            self.net_failed()
            self._backup_msg(m)
            return
        self._wait_end(m)

    # ---------------------------------------------------------------- voix de secours
    def net_failed(self):
        first = time.time() >= self.net_bad_until
        self.net_bad_until = time.time() + 30
        if first:
            log("voix en ligne injoignable : voix de secours Windows jusqu'au retour de la connexion")
            self.backup.warm()
            threading.Thread(target=self._probe_net, daemon=True).start()

    def _probe_net(self):
        while time.time() < self.net_bad_until:
            time.sleep(5)
            try:
                socket.create_connection((OpenAI.HOST, 443), timeout=2).close()
                self.net_bad_until = 0.0
                log("connexion retrouvee : voix normale")
                return
            except OSError:
                self.net_bad_until = max(self.net_bad_until, time.time() + 15)

    def _backup_msg(self, m):
        path = os.path.join(CACHE_DIR, "secours_" + hashlib.sha1(m.text.encode("utf-8")).hexdigest()[:20] + ".wav")
        try:
            if not os.path.exists(path):
                raw = path + ".brut.wav"
                if not self.backup.wav(m.text, raw):
                    raise RuntimeError("synthese Windows echouee")
                with wave.open(raw, "rb") as w:
                    pcm = w.readframes(w.getnframes())
                os.remove(raw)
                _to_wav(radio_fx(pcm, float(self.profile.get("amp_db"))), path)
            with wave.open(path, "rb") as w:
                dur = w.getnframes() / w.getframerate()
        except Exception as e:
            log("voix de secours indisponible :", e)
            return
        # un appel au stand ou un rappel reste utile plus longtemps qu'un commentaire
        keep = 60 if (m.kind or "").startswith(("pit", "reminder", "net", "danger", "flag")) else self.STALE[m.pri] * 2
        with self.cv:
            if m.epoch != self.epoch or self.hold or time.time() - m.created > keep or (m.valid is not None and not m.valid()):
                log(f"abandonne (secours, perime) : {m.text}")
                return
            self.current, self.play_start, self.play_dur, self._stopped = m, time.time(), dur, False
            self.player.play(path)
        log(f"VOIX {m.kind} p{m.pri} SECOURS (voix Windows, pas d'internet) : {m.text}")
        radio("Ingé", m.text)
        self.said.append(m.text)
        while not self._stopped and (time.time() < self.play_start + dur if not self.streaming else self.player.playing()):
            time.sleep(0.02)
        with self.cv:
            if self.current is m:
                self.current = None

    def _ack_if_slow(self, m, state):
        """Au-dela de ACK_AFTER sans son, un accuse de reception (deja en cache) evite le blanc radio."""
        if state["acked"] or time.time() - m.t_detect <= ACK_AFTER:
            return
        state["acked"] = True
        path, ok = self.cache_path(random.choice(ACKS), "neutre", "consigne")
        if ok:
            self.player.play(path)
            log("accuse de reception (reponse lente)")

    def _first_audio(self, m, text, t_seg):
        now = time.time()
        self.play_start = now
        lat, tts = now - m.t_detect, now - t_seg
        self.tts_first = 0.7 * self.tts_first + 0.3 * tts
        meta = " ".join(f"{k}={v}" for k, v in m.meta.items())
        self.metrics.append({"kind": m.kind, "text": text, "lat_ms": int(lat * 1000), "gen_ms": int(tts * 1000),
                             "cache": False, "t": now, "style": m.style, "meta": dict(m.meta)})
        what = "relache->voix" if m.source is not None else "detection->voix"
        log(f"VOIX {m.kind} p{m.pri} {m.style} {what} {lat * 1000:.0f} ms (synthese en flux {tts * 1000:.0f} ms) {meta} : {text}")

    def _play_answer(self, m):
        """Reponse au pilote : chaque morceau est synthetise des qu'il est ecrit par le modele (en parallele de la
        lecture du morceau precedent), et joue sans attendre la fin de la synthese."""
        with self.cv:
            if m.epoch != self.epoch or self.hold:
                m.source.cancelled = True
                return
            self.current, self._stopped = m, False
            self.play_start, self.play_dur = time.time(), 6.0
        if not self.streaming:
            return self._play_answer_files(m)
        speed, amp = self.render_params(m.style)
        fx = StreamFX(amp, trim_lead=True)
        fetchers, idx, spoken, started, state = [], 0, [], False, {"acked": False}
        while not self._aborted(m):
            seg = m.source.get(0 if idx < len(fetchers) else 0.03)
            if seg:
                args = (self.ai, seg, self.profile.get("voice"), m.emotion, speed, m.style)
                if not fetchers:
                    fetchers.append(_HedgedTTS(*args))
                else:
                    fetchers.append(_TTSFetch(*args, ("tts3", "tts4")[len(fetchers) % 2]))
                continue
            if idx >= len(fetchers):
                if m.source.closed and m.source.empty():
                    break
                if not started:
                    self._ack_if_slow(m, state)
                continue
            f = fetchers[idx]
            chunk = f.get(0.02)
            if chunk is _TTSFetch.WAIT:
                if not started:
                    self._ack_if_slow(m, state)
                continue
            if chunk is None:                       # morceau termine
                if f.ok:
                    spoken.append(f.text)
                    m.text = " ".join(spoken)
                    self.play_dur = max(1.0, len(m.text) * 0.065)
                else:
                    log("TTS flux erreur:", f.err)
                idx += 1
                continue
            out = fx.process(chunk)
            if not out:
                continue
            if not started:
                if not m.source.try_start():        # reponse annulee juste avant de parler
                    break
                started = True
                self.player.write(fx.intro())
                self.player.write(out)
                self._first_audio(m, f.text, f.t0)
            else:
                self.player.write(out)
        for f in fetchers:
            f.cancel = True
        if started and not self._aborted(m):
            self.player.write(fx.outro())
        if spoken:
            radio("Ingé", m.text)
            self.said.append(m.text)
        self._wait_end(m)

    def _play_answer_files(self, m):
        """Meme logique avec un lecteur sans flux (tests) : un fichier par morceau."""
        spoken, state = [], {"acked": False}
        while not self._aborted(m):
            seg = m.source.get(0.03)
            if seg is None:
                if m.source.closed and m.source.empty():
                    break
                if not spoken:
                    self._ack_if_slow(m, state)
                continue
            t0 = time.time()
            try:
                path, dur, _ = self.audio_file(seg, m.emotion, m.style)
            except Exception as e:
                log("TTS erreur:", e)
                continue
            if self._aborted(m) or (not spoken and not m.source.try_start()):
                break
            self.player.play(path)
            if not spoken:
                self._first_audio(m, seg, t0)
            spoken.append(seg)
            m.text = " ".join(spoken)
            end = time.time() + dur
            while not self._aborted(m) and time.time() < end:
                time.sleep(0.02)
        if spoken:
            radio("Ingé", m.text)
            self.said.append(m.text)
        with self.cv:
            if self.current is m:
                self.current = None


class _TTSFetch:
    """Synthese d'un morceau lancee immediatement dans son propre fil ; l'audio est lu dans l'ordre par la voix."""
    WAIT = object()

    def __init__(self, ai, text, voice, emotion, speed, style, channel):
        import queue
        self.text, self.q, self._empty = text, queue.Queue(), queue.Empty
        self.cancel, self.ok, self.err, self.t0 = False, False, None, time.time()
        args = (ai, text, voice, emotion, speed, style, channel)
        threading.Thread(target=self._run, args=args, daemon=True).start()

    def _run(self, ai, text, voice, emotion, speed, style, channel):
        gen = None
        try:
            gen = ai.speech_stream(text, voice, emotion, speed, style, channel=channel)
            for chunk in gen:
                if self.cancel:
                    return
                self.q.put(chunk)
            self.ok = True
        except Exception as e:
            self.err = e
        finally:
            if gen is not None:
                gen.close()
            self.q.put(None)

    def get(self, timeout):
        try:
            return self.q.get(timeout=timeout)
        except self._empty:
            return self.WAIT


class _ChatRun:
    """Une demande au modele, lue en flux dans son propre fil."""
    WAIT = _TTSFetch.WAIT

    def __init__(self, ai, msgs, model, max_tok, channel):
        import queue
        self.q, self._empty, self.info = queue.Queue(), queue.Empty, {}
        self.model, self.cancel, self.err, self.ended = model, False, None, False
        threading.Thread(target=self._run, args=(ai, msgs, model, max_tok, channel), daemon=True).start()

    def _run(self, ai, msgs, model, max_tok, channel):
        gen = None
        try:
            gen = ai.chat_stream(msgs, model, max_tokens=max_tok, temperature=0.85, timeout=8, info=self.info, channel=channel)
            for d in gen:
                if self.cancel:
                    return
                self.q.put(d)
        except Exception as e:
            self.err = e
        finally:
            if gen is not None:
                gen.close()
            self.q.put(None)

    def get(self, timeout):
        try:
            return self.q.get(timeout=timeout)
        except self._empty:
            return self.WAIT


class _HedgedTTS:
    """1er morceau d'une reponse : la meme synthese est demandee sur deux connexions en parallele et on garde
    celle dont la voix arrive la premiere (le delai du serveur varie beaucoup d'une requete a l'autre)."""
    WAIT = _TTSFetch.WAIT

    def __init__(self, ai, text, voice, emotion, speed, style, channels=("tts", "tts2")):
        self.fs = [_TTSFetch(ai, text, voice, emotion, speed, style, ch) for ch in channels]
        self.bufs, self.done = [[] for _ in self.fs], [False for _ in self.fs]
        self.text, self.t0, self.chosen, self.pending = text, time.time(), None, []

    @property
    def ok(self):
        return bool(self.chosen and self.chosen.ok)

    @property
    def err(self):
        return (self.chosen or self.fs[0]).err

    @property
    def cancel(self):
        return all(f.cancel for f in self.fs)

    @cancel.setter
    def cancel(self, value):
        for f in self.fs:
            f.cancel = value

    def _choose(self, i):
        self.chosen, self.pending = self.fs[i], self.bufs[i]
        for j, f in enumerate(self.fs):
            if j != i:
                f.cancel = True
        log(f"voix : connexion {i + 1} retenue ({(time.time() - self.t0) * 1000:.0f} ms)")

    def get(self, timeout):
        if self.chosen is not None:
            return self.pending.pop(0) if self.pending else self.chosen.get(timeout)
        end = time.time() + timeout
        while True:
            for i, f in enumerate(self.fs):
                if self.done[i]:
                    continue
                c = f.get(0)
                if c is self.WAIT:
                    continue
                if c is None:
                    self.done[i] = True
                    continue
                self.bufs[i].append(c)
                a = array.array("h", c[: len(c) // 2 * 2])
                if any(abs(x) > 650 for x in a):
                    self._choose(i)
                    return self.pending.pop(0)
            if all(self.done):                      # aucune voix nette : on prend ce qui a reussi
                self._choose(next((i for i, f in enumerate(self.fs) if f.ok), 0))
                return self.pending.pop(0) if self.pending else None
            if time.time() >= end:
                return self.WAIT
            time.sleep(0.005)


# ============================================================================ volant et micro
_winmm = ctypes.WinDLL("winmm")


class JOYINFOEX(ctypes.Structure):
    _fields_ = [(n, wintypes.DWORD) for n in ("dwSize", "dwFlags", "dwXpos", "dwYpos", "dwZpos", "dwRpos", "dwUpos",
                                               "dwVpos", "dwButtons", "dwButtonNumber", "dwPOV", "dwReserved1",
                                               "dwReserved2")]


def joy_buttons(joy_id):
    info = JOYINFOEX()
    info.dwSize = ctypes.sizeof(info)
    info.dwFlags = 0x80
    if _winmm.joyGetPosEx(joy_id, ctypes.byref(info)) != 0:
        return None
    return info.dwButtons


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD), ("nSamplesPerSec", wintypes.DWORD),
                ("nAvgBytesPerSec", wintypes.DWORD), ("nBlockAlign", wintypes.WORD), ("wBitsPerSample", wintypes.WORD),
                ("cbSize", wintypes.WORD)]


class WAVEHDR(ctypes.Structure):
    _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD), ("dwBytesRecorded", wintypes.DWORD),
                ("dwUser", ctypes.c_size_t), ("dwFlags", wintypes.DWORD), ("dwLoops", wintypes.DWORD),
                ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]


class Microphone:
    """Micro toujours ouvert : 400 ms gardees avant l'appui pour ne perdre aucun mot."""
    RATE, CHUNK_MS, NBUF = 16000, 50, 16

    def __init__(self):
        self.hwi = wintypes.HANDLE()
        fmt = WAVEFORMATEX(1, 1, self.RATE, self.RATE * 2, 2, 16, 0)
        if _winmm.waveInOpen(ctypes.byref(self.hwi), ctypes.c_uint(0xFFFFFFFF), ctypes.byref(fmt), 0, 0, 0) != 0:
            raise RuntimeError("Micro indisponible (waveInOpen)")
        size = self.RATE * 2 * self.CHUNK_MS // 1000
        self.bufs, self.hdrs = [], []
        for _ in range(self.NBUF):
            b = ctypes.create_string_buffer(size)
            h = WAVEHDR(ctypes.cast(b, ctypes.c_void_p), size, 0, 0, 0, 0, None, 0)
            _winmm.waveInPrepareHeader(self.hwi, ctypes.byref(h), ctypes.sizeof(h))
            _winmm.waveInAddBuffer(self.hwi, ctypes.byref(h), ctypes.sizeof(h))
            self.bufs.append(b)
            self.hdrs.append(h)
        self.preroll = collections.deque(maxlen=8)
        self.recording, self.frames, self.lock = False, [], threading.Lock()
        _winmm.waveInStart(self.hwi)
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        i = 0
        while True:
            h = self.hdrs[i]
            if h.dwFlags & 1:
                data = ctypes.string_at(h.lpData, h.dwBytesRecorded)
                with self.lock:
                    (self.frames if self.recording else self.preroll).append(data)
                h.dwFlags &= ~1
                _winmm.waveInAddBuffer(self.hwi, ctypes.byref(h), ctypes.sizeof(h))
                i = (i + 1) % self.NBUF
            else:
                time.sleep(0.01)

    def start(self):
        with self.lock:
            self.frames = list(self.preroll)
            self.recording = True

    def stop(self):
        with self.lock:
            self.recording = False
            frames, self.frames = self.frames, []
        pcm = b"".join(frames)
        a = array.array("h", pcm[: len(pcm) // 2 * 2])
        level = math.sqrt(sum(x * x for x in a) / len(a)) if a else 0
        dur = len(pcm) / (self.RATE * 2)
        bio = io.BytesIO()
        with wave.open(bio, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.RATE)
            w.writeframes(self.trim(a).tobytes())
        return bio.getvalue(), dur, level

    def trim(self, a):
        """Retire les silences de debut et de fin (marges larges : 0,25 s avant la voix, 0,3 s apres)."""
        n = self.RATE // 50                                           # trames de 20 ms
        rms = [math.sqrt(sum(x * x for x in a[i:i + n]) / n) for i in range(0, len(a) - n + 1, n)]
        if not rms:
            return a
        thr = max(150.0, 0.1 * max(rms))
        voiced = [i for i, r in enumerate(rms) if r > thr]
        if not voiced:
            return a
        s = max(0, (voiced[0] - 12) * n)
        e = min(len(a), (voiced[-1] + 16) * n)
        return a[s:e] if e - s >= self.RATE // 2 else a


class StreamPlayer:
    """Lecture audio Windows (waveOut) au fil de l'eau : on peut jouer pendant que la voix est encore generee,
    et tout couper instantanement (waveOutReset)."""

    def __init__(self, rate=RATE):
        self.hwo = wintypes.HANDLE()
        fmt = WAVEFORMATEX(1, 1, rate, rate * 2, 2, 16, 0)
        if _winmm.waveOutOpen(ctypes.byref(self.hwo), ctypes.c_uint(0xFFFFFFFF), ctypes.byref(fmt), 0, 0, 0) != 0:
            raise RuntimeError("Sortie audio indisponible (waveOutOpen)")
        self.pending, self.lock = collections.deque(), threading.Lock()

    def _reap(self):
        while self.pending and self.pending[0][0].dwFlags & 1:
            hdr, buf = self.pending.popleft()
            _winmm.waveOutUnprepareHeader(self.hwo, ctypes.byref(hdr), ctypes.sizeof(hdr))

    def write(self, data):
        if not data:
            return
        buf = ctypes.create_string_buffer(data, len(data))
        hdr = WAVEHDR(ctypes.cast(buf, ctypes.c_void_p), len(data), 0, 0, 0, 0, None, 0)
        with self.lock:
            _winmm.waveOutPrepareHeader(self.hwo, ctypes.byref(hdr), ctypes.sizeof(hdr))
            _winmm.waveOutWrite(self.hwo, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self.pending.append((hdr, buf))
            self._reap()

    def playing(self):
        with self.lock:
            self._reap()
            return bool(self.pending)

    def play(self, path):
        with wave.open(path, "rb") as w:
            data = w.readframes(w.getnframes())
        self.write(data)

    def stop(self):
        with self.lock:
            _winmm.waveOutReset(self.hwo)
            self._reap()

    def set_volume(self, frac):
        v = int(max(0.0, min(1.0, frac)) * 0xFFFF)
        _winmm.waveOutSetVolume(None, v | (v << 16))      # volume de l'application (s'applique au son en cours)
        return _winmm.waveOutSetVolume(self.hwo, v | (v << 16))

    def get_volume(self):
        v = ctypes.c_uint32()
        _winmm.waveOutGetVolume(self.hwo, ctypes.byref(v))
        return (v.value & 0xFFFF) / 0xFFFF


def process_running(exe):
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {exe}", "/NH"], capture_output=True, text=True,
                             creationflags=0x08000000, timeout=10).stdout
        return exe.lower() in out.lower()
    except Exception:
        return False


_proc_cache = {"t": 0, "v": False}


def ac_running():
    if time.time() - _proc_cache["t"] > 4:
        _proc_cache["v"] = process_running("acs.exe")
        _proc_cache["t"] = time.time()
    return _proc_cache["v"]


# ============================================================================ formats
CATEGORY_TOKENS = {"gt3": "GT3", "gt4": "GT4", "gt2": "GT2", "gte": "GTE", "lmp1": "LMP1", "lmp2": "LMP2", "lmp3": "LMP3",
                   "f1": "Formule 1", "dtm": "DTM", "tcr": "TCR", "cup": "Coupe monotype", "rally": "Rallye", "drift": "Drift"}


def car_category(model):
    for t in re.split(r"[_\- ]", (model or "").lower()):
        if t in CATEGORY_TOKENS:
            return CATEGORY_TOKENS[t]
    return None


def pretty_car(model):
    m = re.sub(r"^(ks_|rss_|urd_|acfl_|vrc_)", "", model or "").replace("_", " ").strip()
    return " ".join(w.upper() if w in ("gt3", "gt4", "gt2", "amg", "lms", "rs", "gt", "gte", "rsr", "lmp1", "lmp2") else w.capitalize()
                    for w in m.split())


def surname(name):
    parts = (name or "").split()
    return parts[-1] if parts else "?"


def fr_num(x, d=1):
    return (f"{x:.{d}f}").replace(".", ",")


def say_gap(g):
    if g is None:
        return "?"
    if g < 0.95:
        t = max(1, round(g * 10))
        return f"{t} dixième" + ("s" if t > 1 else "")
    return fr_num(g) + " seconde" + ("s" if g >= 2 else "")


def fmt_lap(ms):
    if not ms or ms <= 0 or ms > 3600000:
        return None
    s = ms / 1000.0
    return f"{int(s // 60)}:{s % 60:04.1f}".replace(".", ",")


def say_lap(ms):
    if not ms or ms <= 0 or ms > 3600000:
        return None
    t = int(round(ms / 100.0))
    return f"{t // 600} {(t // 10) % 60:02d} {t % 10}"


def kp(k):
    return f"{k} place" + ("s" if k > 1 else "")


def secs(s):
    s = max(1, int(round(s)))
    return f"{s} seconde" + ("s" if s > 1 else "")


def laps_txt(n):
    return f"{n} tour" + ("s" if n > 1 else "")


def litres(x):
    return fr_num(x) + (" litre" if x < 2 else " litres")


def say_dur(minutes):
    h, m = divmod(int(round(minutes)), 60)
    hs = f"{h} heure" + ("s" if h > 1 else "")
    if h and m:
        return f"{hs} {m}"
    return hs if h else f"{m} minute" + ("s" if m > 1 else "")


class TrackMemory:
    """Mesures de Jona par circuit + voiture (conso, rythme, usure, meilleurs secteurs), gardees d'une session a
    l'autre : la conso mesuree en essais sert de point de depart en course. Uniquement des mesures, avec leur date."""

    def __init__(self, path=None):
        self.path = path or TRACK_FILE
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                self.data = json.load(f)
        except Exception:
            self.data = {}

    def get(self, key):
        return self.data.get(key) or {}

    def put(self, key, **vals):
        d = self.data.setdefault(key, {})
        d.update({k: v for k, v in vals.items() if v is not None})
        d["date"] = datetime.datetime.now().strftime("%d/%m %H:%M")
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except Exception as e:
            log("memoire circuit:", e)


def plan_text(plan, fuel_now=None, semantics=None):
    if not plan:
        return "aucun arrêt prévu"
    parts = []
    f = plan.get("carburant_a_ajouter_l", 0)
    rng = plan.get("carburant_plage")
    if rng and rng[0] != rng[1]:
        parts.append(f"plus {rng[0]} à {rng[1]} litres")
    elif f:
        parts.append(f"plus {f} litres" + (" (le plein)" if plan.get("plein") else "")
                     + (f" (soit {round(fuel_now + f)} litres au total dans ton menu)" if semantics == "total"
                        and fuel_now is not None else ""))
    else:
        parts.append("pas de carburant")
    parts.append(("pneus " + COMPOUND_FR[plan["gomme"]] if plan.get("gomme") in COMPOUND_FR else "pneus neufs")
                 if plan.get("pneus") else "on garde les pneus")
    rep = [lab for k, lab in (("reparer_carrosserie", "carrosserie"), ("reparer_suspension", "suspension"),
                              ("reparer_moteur", "moteur")) if plan.get(k)]
    if rep:
        parts.append("réparation " + " et ".join(rep))
    return ", ".join(parts)


SECONDARY = ("pos", "gap", "lap", "fuel", "info", "strategy", "other", "tyres", "comment", "insight", "incident_light")
TOPIC = {"pos": "la position", "gap": "les écarts", "lap": "ton tour", "fuel": "le carburant", "tyres": "les pneus",
         "strategy": "la stratégie", "other": "les autres voitures", "info": "la course", "incident": "l'incident",
         "recover": "la reprise", "answer": "ma réponse", "danger": "le danger devant", "flag": "le drapeau",
         "car": "la voiture", "pit": "l'arrêt"}
FRUSTRATION = re.compile(r"(putain|merde|fait chier|chiant|j'en ai marre|horrible|catastroph|niqu|foutu|nul|énerv|rage)", re.I)
URGENT = re.compile(r"(urgent|vite|aide|au secours|danger|plus de frein|crev|feu|fum|panne|cass|bloqu|je suis arr[êe]t|"
                    r"je me suis crash|accident|qu'est-ce que je fais|je fais quoi)", re.I)
COMPLAINT = re.compile(r"(pil[ée]|frein[ée] (devant|d'un coup)|ferm[ée] la porte|m'a (percut|touch|tap|pouss|sorti|envoy)|"
                       r"tourne plus|plus de puissance|n'avance plus|plus de grip|[çc]a glisse|la voiture tire|il m'a coup)", re.I)
WEATHER_Q = re.compile(r"(m[ée]t[ée]o|pluie|pleuvoir|averse|pneus pluie|il va pleuvoir)", re.I)
URGENT_RULE = ("La securite d'abord : commence par la consigne adaptee (lever le pied, tenir sa trajectoire, se ranger ou "
               "rentrer au stand prudemment), puis dis en quelques mots ce que montrent les donnees. Si les donnees ne "
               "montrent pas le probleme, ne contredis pas le pilote (il ressent peut-etre ce que les capteurs ne mesurent "
               "pas) et ne confirme pas non plus une cause que rien ne montre.")
DETAIL_Q = re.compile(r"(pourquoi|expliqu|d[ée]tail|comment [çc]a|strat[ée]gie|qu'est-ce qui s'est pass)", re.I)
FOCUS = [(re.compile(p, re.I), label) for p, label in (
    (r"carbu|essence|fuel|consomm|litre|jusqu'au bout|tenir", "carburant et strategie"),
    (r"pneu|gomme|pression|grip|surchauff", "pneus et temperatures"),
    (r"devant|derri[eè]re|[ée]cart|qui est|position|place|adversaire|rival|rattrap|rapproch", "classement, voitures juste devant et derriere, tendances"),
    (r"stand|arr[êe]t|box|pit", "plan d'arret et strategie"),
    (r"d[ée]g[aâ]t|cass|r[ée]par|moteur|suspension|carrosserie|aileron|touch", "etat de la voiture et elements touches"),
    (r"chrono|temps au tour|rythme|meilleur tour|plus rapide|lent", "chronos et rythme"),
    (r"combien de tours|reste|fin de course|dernier tour|temps restant", "duree restante de la course"))]
SENT_END = re.compile(r"[.!?…]+[»\"]?(?=\s)")


def cut_point(buf, n_done):
    """Ou couper le texte deja ecrit pour l'envoyer a la voix (n_done = morceaux deja envoyes) : fin de phrase,
    assez longue pour une bonne intonation ; pour le 1er morceau, une virgule suffit si la phrase s'allonge ;
    le 2e part vite (pas de blanc apres un 1er morceau court), les suivants sont groupes."""
    min_len = 18 if n_done == 0 else (20 if n_done == 1 else 50)
    for mt in SENT_END.finditer(buf):
        if mt.end() >= min_len:
            return mt.end()
    if n_done == 0:
        i = buf.find(", ", 25)
        if 0 < i <= 70:
            return i + 1
        if len(buf) > 70:
            i = buf.rfind(" ", 40, 70)
            if i > 0:
                return i
    return None


# ============================================================================ consignes du pilote (silence, alertes, plan)
# Niveaux de silence : 0 normal, 1 « parle moins », 2 « silence » (l'essentiel seulement), 3 « silence total » (securite).
MUTE_LABELS = {0: "radio normale", 1: "moins de messages", 2: "silence : l'essentiel seulement", 3: "silence total"}
ESSENTIAL_KINDS = ("pit", "danger", "flag", "lap:last", "info:end", "traffic", "start", "reminder", "net", "consigne")
TOTAL_KINDS = ("danger", "flag", "pit:box", "reminder", "net")


def muted_out(level, pri, kind):
    """True si un message ne doit pas passer avec ce niveau de silence. Les reponses au pilote passent toujours."""
    if not level or pri == 3:
        return False
    k = kind or ""
    base = k.split(":")[0]
    if level == 1:
        return pri == 2 or base in ("gap", "pos")
    if level == 2:
        if base == "incident":
            return pri != 0
        return not any(k == x or k.startswith(x + ":") or (x == "pit" and base == "pit") for x in ESSENTIAL_KINDS)
    return not any(k == x or k.startswith(x + ":") for x in TOTAL_KINDS)


MUTE_TOTAL = re.compile(r"silence (total|complet|absolu)|plus rien du tout|rien du tout|silence radio total|black[- ]?out", re.I)
MUTE_ON = re.compile(r"\b(tais[- ]toi|taisez[- ]vous|silence|chut|ferme[- ]la|la ferme|plus un mot|arr[êe]te de (parler|jacasser|bavarder)|"
                     r"ne (me )?dis plus rien|tu ne dis plus rien|laisse[- ]moi (tranquille|me concentrer|rouler)|mode silence)\b", re.I)
MUTE_LESS = re.compile(r"\b(parle (un peu )?moins|moins de (blabla|messages|commentaires)|trop bavard|tu parles trop)\b", re.I)
MUTE_OFF = re.compile(r"(tu peux (re)?parler|reparle\b|reparle[- ]moi$|fin du silence|radio normale|parle normalement|"
                      r"tu peux reprendre|\breviens\b|parle (plus|davantage)|tu peux me reparler|tu as le droit de parler)", re.I)
IGNORE_RX = re.compile(r"(ne (prends?|tiens?) pas en compte|ne tiens pas compte|ne prends pas ça en compte|\bignore\b|"
                       r"arr[êe]te de (me )?(parler|dire|pr[ée]venir|annoncer|signaler|proposer|demander|rappeler|faire)|"
                       r"ne me (parle|dis|pr[ée]viens|annonce|signale|propose|demande|rappelle|fais) plus|"
                       r"arr[êe]te (les|tes) (bilans?|rappels?|questions?|suivis?|propositions?)|"
                       r"(plus|pas) (de|d'autres?) (bilans?|rappels? pour boire|questions?|propositions?|suivis?)\b|"
                       r"plus besoin de|c'est un bug|c'[ée]tait un bug|un bug d|ça (ne )?sert à rien de|ça (ne )?servait à rien de)", re.I)
UNIGNORE_RX = re.compile(r"(reparle[- ]moi d|remets|tu peux (de nouveau |à nouveau |re)?me (parler|dire|pr[ée]venir|annoncer|signaler)|"
                         r"r[ée]active|annonce[- ]moi de nouveau|redis[- ]moi)", re.I)
IGNORE_TOPICS = [
    ("propositions_strategie", r"undercut|overcut|couvr|strat[ée]gi|propositions? d'arr[êe]t|virtuel"),
    ("bilans", r"bilans?|r[ée]sum[ée]s?"),
    ("hydratation", r"\bboire\b|hydrat|gourde"),
    ("questions", r"comment (je me sens|[çc]a va)|tes questions|me demander (si|comment)|prendre des nouvelles"),
    ("suivis", r"\bsuivis?\b|y revenir|me redire"),
    ("arrets_adversaires", r"arr[êe]ts? des (autres|adversaires|concurrents|rivaux)|adversaires? (au|aux) stands?|"
                           r"qui (rentre|s'arr[êe]te)|projections?"),
    ("positions", r"position|places?\b|classement|chute|d[ée]pass|doubl"),
    ("ecarts", r"[ée]cart|\bgap|aspiration"),
    ("estimations_voiture", r"puissance|moteur|direction|rotation|sous[- ]virage|tourne moins|estimation|pourcentage"),
    ("trafic", r"trafic|voitures? lentes?|voitures? arr[êe]t[ée]e?s?|ralenti"),
    ("pneus", r"pneu|gomme|temp[ée]rature"),
    ("economie_carburant", r"[ée]conom|consommation|essence|carburant"),
    ("temps", r"temps restant|minutes restantes|heures? restantes?|chrono restant"),
    ("propositions_musique", r"musique"),
]
IGNORE_WORD = {"positions": "positions", "ecarts": "écarts", "estimations_voiture": "estimations", "trafic": "voitures lentes",
               "pneus": "pneus", "economie_carburant": "économies", "temps": "temps restant",
               "propositions_musique": "propositions de musique", "propositions_strategie": "propositions de stratégie",
               "arrets_adversaires": "arrêts des adversaires", "bilans": "bilans", "hydratation": "rappels pour boire",
               "questions": "questions", "suivis": "suivis"}
IGNORE_LABELS = {"positions": "changements de position", "ecarts": "écarts", "estimations_voiture": "estimations de puissance et de direction",
                 "trafic": "voitures lentes devant", "pneus": "températures des pneus", "economie_carburant": "économies de carburant",
                 "temps": "temps restant", "propositions_musique": "propositions de musique",
                 "propositions_strategie": "propositions de stratégie (couvrir, undercut, overcut)",
                 "arrets_adversaires": "arrêts des adversaires et projections",
                 "bilans": "bilans de relais et bilans horaires", "hydratation": "rappels pour boire",
                 "questions": "questions sur comment tu te sens", "suivis": "suivis de ce que tu m'as dit"}
# categories de phrases (et d'analyses) concernees par chaque type d'alerte
IGNORE_CATS = {
    "positions": {"drop", "gain1", "gainN", "loss1", "lossN", "attempt_failed", "pos_same", "progress", "recover_loss",
                  "lead_taken", "lead_taken_nn", "lead_lost"},
    "ecarts": {"threat", "threat_close", "chase", "chase_close", "escape", "ahead_frag", "behind_frag", "push", "manage",
               "pace_catch", "pace_lose", "pace_threat", "pace_gap_grow"},
    "estimations_voiture": {"power_loss", "steering_loss"},
    "trafic": {"slow_ahead", "quali_traffic", "pileup", "other_crash", "backmarker", "lapping_me", "lapping_soon"},
    "pneus": {"cold_tyres", "tyre_temp_hot", "tyre_pressure_low", "brakes_hot", "quali_cooldown"},
    "economie_carburant": {"fuel_save_target"},
    "temps": {"time_left", "quali_time_left", "mid_race"},
    "propositions_musique": {"music_offer"},
    "propositions_strategie": {"cover_offer", "overcut_offer", "undercut_offer", "virtual_pos"},
    "arrets_adversaires": {"rival_pit_in", "rival_pit_proj", "rival_out", "opp_pitted"},
    "bilans": set(),
    "hydratation": {"drink"},
    "questions": {"checkin"},
    "suivis": {"fu_tyres_warm", "fu_tyres_cool", "fu_brakes_cool", "fu_contact_same", "fu_contact_diff", "fu_push_gain",
               "fu_push_none", "fu_manage"},
}
TYRE_WORDS = r"(pneus?|gommes?|m[ée]diums?|softs?|hards?|tendres?|durs)"
FOLLOW_RX = [
    ("pneus_froids", re.compile(TYRE_WORDS + r".{0,25}(froids?|pas (encore )?(chauds?|en temp)|chauffent pas|montent pas)|"
                                r"pas de grip", re.I)),
    ("pneus_chauds", re.compile(TYRE_WORDS + r".{0,25}(trop chauds?|surchauffe|chauffent trop|br[ûu]lent)", re.I)),
    ("freins_chauds", re.compile(r"freins?.{0,25}(chauffent|chauffe|trop chauds?|surchauffe|fading|longs?|mous)", re.I)),
    ("contact", re.compile(r"j'ai (touch[ée]|tap[ée]|pris un coup|eu un contact)|on m'a (touch[ée]|tap[ée]|pouss[ée]|percut[ée])|"
                           r"contact avec|il m'a (touch[ée]|tap[ée]|pouss[ée])", re.I)),
    ("attaque", re.compile(r"je (vais )?(pousse|pousser|attaque|attaquer)\b|j'attaque|on attaque|je mets la gomme|"
                           r"je vais tout donner", re.I)),
    ("gestion", re.compile(r"je (vais )?(g[èe]re|g[ée]rer|l[èe]ve le pied|lever le pied|calme le jeu|[ée]conomise|[ée]conomiser)\b",
                           re.I)),
]
# memoire de la conversation : phrases que le pilote veut voir retenues longtemps (toujours montrees a l'IA)
NOTE_PIN = re.compile(r"(ne (le |les |la )?prends? pas en compte|n'en tiens pas compte|c'est un bug|bug (de la carte|du circuit|du jeu)|"
                      r"n'oublie pas|retiens|souviens[- ]toi|rappelle[- ]toi|garde (ça|ca|le|la|les)? ?en t[êe]te|\btoujours\b|"
                      r"\bjamais\b|tout le week[- ]end|toute la (course|journ[ée]e|session))", re.I)
MEM_RESET = re.compile(r"(efface|vide|remets? à z[ée]ro|r[ée]initialise)[a-z]* (toute |ta |la )?m[ée]moire|"
                       r"oublie[a-z]* tout ce que je (t'ai|ai) dit|repars? de z[ée]ro avec moi", re.I)
NOTES_RECENT, NOTES_PINNED, NOTES_CHARS = 30, 12, 5000
# abandon annonce par le pilote (jamais deduit d'une seule phrase ambigue : Jona verifie la voiture et demande confirmation)
ABANDON_RX = re.compile(r"j'abandonne|je (dois|vais|veux|pr[ée]f[èe]re) abandonner|on abandonne|faut (que j'|qu'on )?abandonne|"
                        r"il faut abandonner|c'est fini pour (moi|nous)|je (rentre|vais) au garage|j'arr[êe]te la course|"
                        r"je me retire|je quitte la course|abandonner la course", re.I)
CONTINUE_RX = re.compile(r"\b(je continue|on continue|on repart|je repars|je reprends la course|je n'abandonne pas|"
                         r"j'abandonne pas|on n'abandonne pas|on abandonne pas|je vais continuer)\b", re.I)
RESULT_EMO = {"win": "joie", "podium": "joie", "good": "complice", "neutral": "complice", "bad": "decu", "abandon": "calme"}
RESULT_TONE = {
    "win": "Tu es fier et heureux pour lui, chaleureux et sincere, comme quelqu'un qui a vecu la course a cote de lui : rappelle "
           "un ou deux moments cles REELS (dans les faits et les evenements), puis une chose a retenir pour la prochaine fois.",
    "podium": "Content et chaleureux : felicite-le sincerement, rappelle un moment cle reel, puis un point a travailler.",
    "good": "Sincere et positif : un point fort reel, un point a travailler.",
    "neutral": "Sincere : un point fort reel, un point a travailler, sans felicitations automatiques.",
    "bad": "Decu avec lui mais encourageant : aucun reproche gratuit, un point positif reel, une piste concrete pour la prochaine fois.",
    "abandon": "Soutien, comme un ami dans le stand : c'est dur, dis ce qui allait bien (faits reels), aucun reproche, et propose "
               "de regarder ensemble ce qui s'est passe."}


def dur_txt(minutes):
    """« 4 heures », « 2 h 10 », « 35 minutes » : une duree de course dite a la radio."""
    m = int(round(minutes))
    if m < 60:
        return f"{m} minutes"
    h, mm = divmod(m, 60)
    if mm <= 4 or mm >= 56:
        h = h + (1 if mm >= 56 else 0)
        return "une heure" if h == 1 else f"{h} heures"
    return f"{h} h {mm:02d}"
MUTE_SAY = {1: "je parle moins", 2: "silence, l'essentiel seulement", 3: "silence total"}


def ago_txt(sec):
    sec = max(0, int(sec))
    if sec < 90:
        return "à l'instant"
    if sec < 3600:
        return f"il y a {sec // 60} min"
    return f"il y a {sec // 3600} h {sec % 3600 // 60:02d}"


# phrase coupee par le bouton (« Monte le son de » … « la musique s'il te plait ») : on attend la suite pour la recoller
FRAG_END = re.compile(r"\b(de|du|des|la|le|les|à|au|aux|pour|sur|en|et|avec|mon|ma|mes)\s*[.,!?…]*$", re.I)
FRAG_VERB = re.compile(r"^(monte|augmente|baisse|diminue|mets|met|lance|passe|remets|coupe|change|ajoute|prépare|prepare|"
                       r"rappelle|préviens|previens|box|je (rentre|m'arr[êe]te))\b", re.I)
QUESTION_RX = re.compile(r"\?|^(est[- ]ce|dois[- ]je|faut[- ]il|quand|combien|pourquoi|comment|tu penses|tu crois|on fait|je fais)", re.I)
PLAN_INTENT = re.compile(r"je (m'arr[êe]terai|vais m'arr[êe]ter|m'arr[êe]te|rentrerai|vais rentrer|rentre|ferai|mettrai|"
                         r"passerai)|arr[êe]ts? (au|aux) tours?|\bbox (au )?tour|on (s'arr[êe]te|rentre)", re.I)
STOP_WORDS = re.compile(r"arr[êe]t|arr[êe]te|stand|\bbox\b|rentr|pit", re.I)
COMPOUNDS = ((r"\bsofts?\b|tendres?|souples?", "Soft"), (r"m[ée]diums?|pneus? moyens?|gommes? moyennes?", "Medium"),
             (r"\bhards?\b|pneus? durs?|\bdurs\b|gommes? dures?", "Hard"), (r"pneus? pluie|\bwets?\b", "Wet"),
             (r"\binters?\b|interm[ée]diaires?", "Inter"))
COMPOUND_FR = {"Soft": "tendres", "Medium": "médiums", "Hard": "durs", "Wet": "pluie", "Inter": "intermédiaires"}
SEP_WORDS = {",", "/", "et", "puis", "au", "aux", "le", "les", "ensuite", "encore", "enfin", "un", "autre", "à", "a", "ou", "tour", "tours"}


def plan_laps(low, my_lap):
    """Tours d'arret annonces par le pilote : « tour 25, tour 50, tour 75 », « aux tours 25, 50 et 75 », « dans 3 tours »,
    « ce tour ». Seuls les tours a venir comptent ; un nombre AVANT « tours » (« 100 tours de course ») n'est pas un arret."""
    laps = []
    m = re.search(r"(rentr|arr[êe]t|\bbox|stand)[a-zàâçéèêëîïôûù' ]{0,24}?dans (\d{1,2}) tours?", low)
    if m:
        laps.append(my_lap + int(m.group(2)))
    if re.search(r"(rentr|\bbox|arr[êe]t)[a-zàâçéèêëîïôûù' ]{0,16}(à la fin de )?ce tour", low):
        laps.append(my_lap + 1)
    collecting = False
    for t in re.findall(r"\d{1,3}|[a-zàâçéèêëîïôûùüÿœ']+|[,/]", low):
        if t in ("tour", "tours"):
            collecting = True
        elif collecting:
            if t.isdigit():
                if 0 < int(t) < 1000:
                    laps.append(int(t))
            elif t not in SEP_WORDS:
                collecting = False
    return sorted({n for n in laps if n > my_lap})


def plan_tyres(low):
    """(changer ?, gomme) d'apres la phrase du pilote ; None si rien n'est dit."""
    if re.search(r"(sans|pas de|garde[a-z]* (les |mes )?)(changer (les |de )?)?pneus|m[êe]mes pneus", low):
        return False, None
    for rx, name in COMPOUNDS:
        if re.search(rx, low):
            return True, name
    if re.search(r"(change|mets|prends|monte)[a-z]* (les |des |de nouveaux )?pneus|pneus neufs|nouveaux pneus", low):
        return True, None
    return None, None


def plan_fuel(low):
    """Carburant annonce : (min, max) en litres, « plein », ou None."""
    if re.search(r"\b(le|un|faire le) plein\b", low):
        return "plein"
    m = re.search(r"(\d{1,3}) ?(?:l\b|litres?)? ?(?:et|à|a|-) ?(\d{1,3}) ?(?:l\b|litres?)", low)
    if m and 1 <= int(m.group(1)) <= int(m.group(2)) <= 300:
        return (int(m.group(1)), int(m.group(2)))
    m = re.search(r"(\d{1,3}) ?(?:l\b|litres?)", low)
    if m and 1 <= int(m.group(1)) <= 300:
        return (int(m.group(1)), int(m.group(1)))
    return None


def join_fr(items):
    items = [str(x) for x in items]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " et " + items[-1]


def driver_plan_text(dp):
    """« pneus médiums, 80 à 86 litres » : ce que le pilote a prevu de faire a chaque arret."""
    parts = []
    if dp.get("pneus") is True:
        parts.append("pneus " + COMPOUND_FR.get(dp.get("gomme"), "neufs"))
    elif dp.get("pneus") is False:
        parts.append("on garde les pneus")
    f = dp.get("carburant")
    if f == "plein":
        parts.append("le plein")
    elif f:
        parts.append(f"{f[0]} litres" if f[0] == f[1] else f"{f[0]} à {f[1]} litres")
    return ", ".join(parts)


SWAP_1ST = {"je": "tu", "j'": "tu ", "me": "te", "m'": "t'", "mes": "tes", "mon": "ton", "ma": "ta", "moi": "toi", "suis": "es"}


def to_second_person(text):
    out = []
    for w in re.findall(r"j'|m'|[^\s]+", text):
        out.append(SWAP_1ST.get(w.lower(), w))
    return re.sub(r"\s+", " ", " ".join(out).replace("' ", "'")).strip(" .")


# ============================================================================ ingenieur
class Engineer:
    BINS = 500

    def __init__(self, ai, voice, profile, phrases=None, day_file=None):
        self.ai, self.voice, self.profile = ai, voice, profile
        # memoire du jour sur le disque (seulement pour l'application : les tests n'ecrivent rien)
        self.day_file, self.day_lock, self.day_sig, self.day_written, self.day_check_t = day_file, threading.Lock(), None, 0.0, 0.0
        self.day_key, self.day_restored, self.sess_name = None, False, "avant la session"
        self.phrases = phrases or Phrases()
        self.tel = T.Telemetry()
        self.pool = ThreadPoolExecutor(max_workers=6)
        self.lock = threading.Lock()
        self.history = collections.deque(maxlen=6)
        self.track_len, self.prev, self.connected = 5000.0, None, False
        self.frustration_t = 0.0
        self.model_first, self.model_off = dict(MODEL_FIRST), set()
        self.cur_src = None
        self.music, self.calm_since = None, None      # musique Spotify (jona_spotify.Music), branchee par l'application
        self.coord = A.Coordinator(self.voice_insight)
        self.mem = TrackMemory()
        self.err_seen = {}
        # consignes du pilote valables tout le week-end (pas remises a zero entre essais, qualif et course)
        self.ignored = set()            # types d'alertes que le pilote a demande d'ignorer
        # bon moment pour parler : zones de freinage apprises (et gardees par circuit)
        self.brake_zones, self.brk_laps, self.brk_cur = set(), collections.deque(maxlen=6), set()
        self.cur_brake, self.cur_spl, self.cur_speed = 0.0, 0.0, 0.0
        self.cur_tyre_t, self.cur_brake_t = None, None
        self.followups = {}             # suivis : ce que le pilote a dit et que Jona verifie
        self.frag = None                # debut de phrase coupe par le bouton, en attente de la suite
        if hasattr(self.voice, "quiet_gate"):
            self.voice.quiet_gate = self.bad_moment
        self.notes = collections.deque(maxlen=300)      # ce que le pilote a dit aujourd'hui (memoire longue pour l'IA)
        self.driver_plan = None                         # plan d'arrets annonce par le pilote (tours, pneus, litres)
        self.reminders = []                             # « rappelle-moi au tour 30 de ... »
        self.last_alert = None                          # (instant, categorie) de la derniere alerte dite
        self.reset_session()
        self.load_day()

    # ---------------------------------------------------------------- session
    def reset_session(self):
        self.passes = collections.defaultdict(dict)
        self.last_bin = {}
        self.gap_hist = {"ahead": collections.deque(maxlen=400), "behind": collections.deque(maxlen=400)}
        self.phase = "attente"
        self.greeted = self.started = False
        self.start_time, self.start_pos = 0.0, None
        self.pos_stable = self.pos_candidate = None
        self.pos_since, self.pos_change = 0.0, None
        self.pos_hist = collections.deque(maxlen=300)
        self.last_gain = None
        self.last_laps = -1
        self.cooldown = {}
        self.inc = None
        self.pending = None
        self.incident_times = []
        self.prev_damage, self.prev_susp = None, None
        self.speed_hist = collections.deque(maxlen=80)
        self.state = {}
        self.session_key = None
        self.lap_times, self.best_ms = [], None
        self.clean_laps = []
        self.last_gap_said = {}
        self.lap_invalid = False
        self.events = collections.deque(maxlen=40)
        self.others = {}
        self.spec_key, self.spec = None, {}
        self.in_pitlane = False
        self.pit_t, self.pit_spl = None, None
        self.cold_said = self.mid_said = False
        self.last_progress_lap = self.last_strategy_lap = -5
        self.load = "calme"
        self.car, self.fuel, self.pits, self.oppa, self.weather = A.CarAgent(), A.FuelAgent(), A.PitPlanner(), A.OpponentAgent(), A.WeatherAgent()
        self.pits.fuel_semantics = self.profile.get("pit_fuel_semantics")
        self.car_rep, self.car_rep_t, self.fuel_est = {"niveau": 0}, 0.0, {}
        self.said_once = set()
        self.opp_stops = {}
        self.stop_since, self.rpm_zero_since, self.hot_since, self.brake_hot_since = None, None, {}, {}
        self.pit_box_since = self.box_fuel = None
        self.examples = None            # exemples de ton fixes pour la session : debut du prompt identique (cache serveur)
        # qualif / essais / course longue
        self.tyres = A.TyreAgent()
        self.tyres.new_stint()
        self.sec = {"n": 0, "idx": None, "splits": [], "ok": False, "best": [], "last": None}
        self.my_ref = {}                # vitesse de reference du pilote par portion de piste (pour reperer le trafic)
        self.lap_pit = True             # le tour en cours est passe par les stands (tour de sortie / de rentree)
        self.q_push = False             # qualif : tour lance en cours
        self.run_laps = []              # essais : tours propres consecutifs (regularite)
        self.time_seen = 0.0            # plus grand temps de session vu (ms)
        self.time_said = set()
        self.timed_race, self.race_total_ms = False, None
        # moments forts (prise de tete, dernier tour, arrivee, abandon) : faits mesures pour reagir comme un humain
        self.led_laps, self.lead_taken, self.worst_pos, self.last_lap_start_pos = 0, None, None, None
        self.abandon_ask, self.abandon_moving, self.race_result, self.is_race = None, None, None, False
        self.best_other_cur, self.left_info = None, (None, None)
        self.expired_at, self.post_cross, self.last_lapcount, self.leader_done = None, {}, {}, False
        self.last_routine_lap = -5
        self.laps_total_cur = None
        self.mem_key = None
        self.prior = None
        self.hour_said, self.lap_clock, self.sec_hist = 0, collections.deque(maxlen=400), []
        # classement en direct calcule par Jona (le classement en direct d'AC se trompe pres de la ligne sur certains circuits)
        self.order, self.ranks = {}, {}
        if getattr(self, "driver_plan", None):
            self.driver_plan["done"] = []               # nouvelle session : les arrets prevus sont a refaire
        self.ratio_hist = collections.deque(maxlen=400)     # vitesse / vitesse de reference a cet endroit (10-20 s)
        self.last_off_t = 0.0
        self.slow_spots = []                                 # endroits ou une voiture lente a deja ete annoncee
        # stratege : arrets des adversaires, rythme compare, relais
        self.rival_pit, self.rival_proj, self.vpos_check, self.vpos_cur = {}, {}, None, None
        self.last_pace_lap = -5
        self.stuck = {"idx": None, "laps": 0}
        self.neigh_hist = collections.deque(maxlen=40)
        self.stint, self.stint_said = {"start_lap": 0, "start_pos": None, "clean": []}, False
        self.cars_cur = []
        self.pit_prior = None
        self.tel.reset()
        self.coord.active.clear()

    def cool(self, key, seconds):
        now = time.time()
        if now - self.cooldown.get(key, 0) < seconds:
            return False
        self.cooldown[key] = now
        return True

    def once(self, key):
        if key in self.said_once:
            return False
        self.said_once.add(key)
        return True

    def event(self, text):
        self.events.append((time.time(), text))
        log("EVENT", text)

    def gentle(self):
        recent = [t for t in self.incident_times if time.time() - t < 300]
        return time.time() - self.frustration_t < 240 or len(recent) >= 2

    def say_cat(self, cat, pri, kind, valid=None, t_detect=None, **kw):
        if self.cat_ignored(cat):
            return ""
        if pri <= 2:
            self.last_alert = (time.time(), cat)
        text, emo = self.phrases.pick(cat, gentle=self.gentle(), **kw)
        self.voice.say(text, pri, kind=kind, emotion=emo, valid=valid, t_detect=t_detect, topic=TOPIC.get(kind.split(":")[0]))
        return text

    # ---------------------------------------------------------------- coordinateur -> voix
    def voice_insight(self, ins):
        if self.phase in ("incident", "reprise") and ins.priority > 0:
            return  # l'incident passe avant ; l'analyse reste disponible pour les questions
        if muted_out(getattr(self.voice, "mute_level", 0), ins.priority, "insight:" + ins.topic):
            return
        if ins.cat and self.cat_ignored(ins.cat):
            return
        if ins.cat:
            self.last_alert = (time.time(), ins.cat)
        if ins.cat:
            text, emo = self.phrases.pick(ins.cat, gentle=self.gentle(), **ins.kw)
        else:
            text, emo = ins.conclusion, "neutre"
        if ins.signal:
            text, emo = self.phrases.pick("signal_incident" if ins.priority <= 1 else "signal_info",
                                          info=ins.kw.get("info") or ins.conclusion)
        key = ins.key
        self.voice.say(text, ins.priority, kind="insight:" + ins.topic, emotion=emo,
                       valid=lambda: key in self.coord.active, topic=ins.topic)

    # ---------------------------------------------------------------- boucle
    def run(self, exit_when_idle=False):
        log("moteur demarre")
        absent_since = None
        while True:
            try:
                ok = self.tick()
            except Exception:
                # une erreur qui se repete a chaque tick (20 par seconde) ne doit pas remplir le disque en 4 h de course
                tb = traceback.format_exc()
                n, t0 = self.err_seen.get(tb, (0, 0.0))
                if time.time() - t0 > 60:
                    log("erreur tick" + (f" (repetee {n} fois depuis)" if n else "") + ":", tb)
                    self.err_seen[tb] = (0, time.time())
                else:
                    self.err_seen[tb] = (n + 1, t0)
                if len(self.err_seen) > 50:
                    self.err_seen.clear()
                ok = False
            self.connected = ok
            if ok:
                absent_since = None
                time.sleep(0.05)
            else:
                self.tel.close()
                absent_since = absent_since or time.time()
                if (time.time() - absent_since > 5 and self.started and self.is_race
                        and self.phase not in ("fini", "abandon", "attente") and not ac_running()):
                    self.race_left()
                if exit_when_idle and time.time() - absent_since > 180 and not process_running("Content Manager.exe"):
                    os._exit(0)
                time.sleep(1.5)

    def tick(self):
        if not ac_running():
            return False
        g, p, s, c, x = self.tel.read()
        if not g or not p or not s:
            return False
        if g.status != 2:
            if g.status == 3:                 # jeu en pause : moment calme possible pour proposer de la musique
                self.music_moment(time.time(), self.phase != "incident", 8)
            return True
        now = time.time()
        key = (g.session, s.track, s.carModel)
        restart = self.prev is not None and (
            g.distanceTraveled + 50 < self.prev["dist"]
            or (g.completedLaps == 0 and self.prev["laps"] == 0 and g.iCurrentTime + 5000 < self.prev["ict"] and self.prev["ict"] > 8000)
            # chrono qui remonte = redemarrage ; sauf au depart d'une course au temps (compte a rebours puis duree)
            or (g.numberOfLaps == 0 and g.sessionTimeLeft > self.prev["left"] + 15000 and (g.session != 2 or self.started)))
        if key != self.session_key or g.completedLaps < self.last_laps or restart:
            if self.session_key is not None:
                log("nouvelle session / redemarrage")
                self.voice.purge(SECONDARY + ("incident", "recover", "danger", "traffic", "pit", "car"))
            self.reset_session()
            self.session_key = key
        self.prev = {"dist": g.distanceTraveled, "laps": g.completedLaps, "ict": g.iCurrentTime, "left": g.sessionTimeLeft}
        cars = []
        internal_ok, car0 = False, None
        if c and c.numVehicles > 0:
            internal_ok, car0 = c.isInternalMemoryModuleLoaded == 1, c.vehicleInfo[0]
            for i in range(min(c.numVehicles, 64)):
                v = c.vehicleInfo[i]
                if v.isConnected or i == 0:
                    cars.append((i, v))
        self.update(now, g, p, s, cars, x, car0, internal_ok)
        return True

    # ---------------------------------------------------------------- ecarts
    def track_pass(self, idx, lap, spl, now):
        b = int((spl % 1.0) * self.BINS)
        prev = self.last_bin.get(idx)
        d = self.passes[idx]
        if prev is not None:
            steps = (b - prev) % self.BINS
            if 0 < steps < self.BINS // 4:
                for k in range(1, steps + 1):
                    d[(prev + k) % self.BINS] = (lap, now)
        d[b] = (lap, now)
        self.last_bin[idx] = b

    def gap_time(self, front_idx, rear_spl, prog_diff, rear_speed_ms):
        rec = self.passes.get(front_idx, {}).get(int((rear_spl % 1.0) * self.BINS))
        if rec and prog_diff < 1.0:
            gap = time.time() - rec[1]
            if 0 <= gap < 150:
                return gap
        if rear_speed_ms > 5 and 0 < prog_diff:
            return prog_diff * self.track_len / rear_speed_ms
        return None

    def race_ranks(self, cars, g):
        """Classement en direct calcule par Jona : distance parcourue (tours + position sur la piste). Les tours sont comptes
        au passage de l'origine de la piste et recales sur le compteur du jeu au milieu du tour : pres de la ligne, le compteur
        de tours et la position sur la piste ne changent pas au meme endroit sur certains circuits, et le classement en direct
        d'AC fait alors chuter des voitures de plusieurs places a chaque tour (fausse alerte « tu as perdu 3 places »)."""
        prog = {}
        for idx, v in cars:
            lc, spl = (g.completedLaps, g.normalizedCarPosition) if idx == 0 else (v.lapCount, v.splinePosition)
            spl = spl % 1.0
            o = self.order.get(idx)
            if o is None or 0.25 < spl < 0.75:
                laps = lc
            else:
                laps = o["laps"]
                if o["spl"] > 0.75 and spl < 0.25:
                    laps += 1
                elif o["spl"] < 0.25 and spl > 0.75:
                    laps -= 1
            self.order[idx] = {"laps": laps, "spl": spl}
            prog[idx] = laps + spl
        items = sorted(prog.items(), key=lambda kv: (-kv[1], kv[0]))
        return {idx: i + 1 for i, (idx, _) in enumerate(items)}

    def rank_of(self, idx, v):
        return self.ranks.get(idx) or (v.carRealTimeLeaderboardPosition + 1)

    def median_lap_ms(self):
        laps = [l for l in self.lap_times[-5:] if l and l > 0]
        return statistics.median(laps) if laps else None

    # ---------------------------------------------------------------- secteurs du pilote
    def track_sectors(self, g, n):
        """Temps par secteur du pilote : chrono du tour au moment ou l'index de secteur change."""
        sc = self.sec
        if not n or n < 2:
            return
        if sc["n"] != n:
            sc.update({"n": n, "idx": None, "splits": [], "ok": False, "best": [None] * n, "last": None})
        idx = g.currentSectorIndex
        if sc["idx"] is None:
            sc["idx"], sc["ok"] = idx, idx == 0 and g.iCurrentTime < 5000
            return
        if idx == sc["idx"]:
            return
        if idx == sc["idx"] + 1 and idx < n:
            sc["splits"].append(g.iCurrentTime)
        elif not (idx == 0 and sc["idx"] == n - 1):
            sc["ok"] = False                            # saut (retour au stand, teleportation) : tour inexploitable
        sc["idx"] = idx

    def finish_sectors(self, lap_ms, valid):
        """Fin de tour : temps des secteurs du tour, meilleurs secteurs AVANT ce tour."""
        sc = self.sec
        n, secs = sc["n"], None
        if n >= 2 and sc["ok"] and len(sc["splits"]) == n - 1 and lap_ms > 0:
            pts = [0] + sc["splits"] + [lap_ms]
            secs = [pts[i + 1] - pts[i] for i in range(n)]
            if min(secs) <= 0:
                secs = None
        before = list(sc["best"])
        sc["last"] = secs
        if secs and valid:
            sc["best"] = [v if b is None or v < b else b for v, b in zip(secs, sc["best"])]
        sc["splits"], sc["ok"] = [], True
        return secs, before

    @staticmethod
    def sector_loss(secs, best):
        if not secs or not best or not all(best):
            return None
        d = [(a - b) / 1000.0 for a, b in zip(secs, best)]
        k = max(range(len(d)), key=lambda i: d[i])
        return (k + 1, d[k]) if d[k] >= 0.15 else None

    def sector_report(self):
        sc = self.sec
        if sc["n"] < 2:
            return "indisponible (le jeu ne fournit pas de secteurs pour ce circuit)"
        best = sc["best"]
        out = {"nombre": sc["n"],
               "dernier_tour_s": [round(v / 1000, 2) for v in sc["last"]] if sc["last"] else "pas de tour complet mesure",
               "meilleurs_s": [round(v / 1000, 2) if v else None for v in best]}
        if all(best):
            out["tour_ideal"] = fmt_lap(sum(best))
            if sc["last"]:
                out["perte_dernier_tour_par_secteur_s"] = [round((a - b) / 1000, 2) for a, b in zip(sc["last"], best)]
        out["note"] = "secteurs du pilote mesures par Jona (precision environ 0,05 s) ; ceux des adversaires ne sont pas fournis"
        return out

    # ---------------------------------------------------------------- relais, preparation
    def tyre_report(self):
        est = self.fuel_est or {}
        k = est.get("arrets_carburant") or 0
        nxt = None
        if k >= 2:
            nxt = est.get("tours_par_plein")
        elif k == 1:
            nxt = max(0.0, (est.get("distance_restante_tours") or 0) - (est.get("tours_avant_arret") or 0))
        try:
            thr = float(self.profile.get("tyre_min_wear"))
        except Exception:
            thr = 94.0
        return self.tyres.report(nxt, thr)

    def race_prep(self):
        """Essais / qualif : de quoi preparer la course (conso, autonomie d'un plein, arrets selon la duree)."""
        est = self.fuel_est or {}
        cons, clean = est.get("conso_l_tour"), self.clean_laps[-10:]
        if not cons or len(clean) < 3:
            return "pas encore assez de tours propres mesures"
        lap = statistics.median(clean)
        out = {"conso_l_tour": cons, "statut_conso": est.get("conso_statut"), "tour_median": fmt_lap(lap)}
        tank = est.get("capacite_reservoir_l")
        if tank:
            per = est.get("tours_par_plein") or 0
            out.update({"reservoir_l": tank, "tours_par_plein": per, "duree_d_un_plein": say_dur(per * lap / 60000)})
            reserve = max(0.5, 0.25 * cons)
            stops = {}
            for h in (1, 2, 3, 4, 6):
                need = (h * 3600000 / lap + 1.5) * cons * 1.03          # depart reservoir plein
                stops[f"{h} h"] = max(0, math.ceil((need - tank) / max(1.0, tank - reserve)))
            out["arrets_carburant_selon_duree"] = stops
        out["note"] = "estimations sur les tours propres de cette session ; le temps perdu aux stands n'est pas compte"
        return out

    def track_time(self, now, g, s, race, cars, my_speed):
        """Sessions au temps : annonces du temps restant en qualif, chrono a zero, passages sur la ligne apres le zero."""
        left = g.sessionTimeLeft
        if race and self.started and self.timed_race and self.race_total_ms is None and left > 0:
            self.race_total_ms = left + (now - self.start_time) * 1000
        if g.session == 1 and left > 0 and self.phase != "fini":
            for m in QUALI_TIME_CALLS:
                if left <= m * 60000 and self.time_seen > (m + 1) * 60000 and m not in self.time_said:
                    self.time_said.update(x for x in QUALI_TIME_CALLS if x >= m)
                    self.say_cat("quali_time_left", 2, "info", s=say_dur(m))
                    break
        if race:
            need = 2 if s.hasExtraLap else 1
            for idx, v in cars:
                lc = g.completedLaps if idx == 0 else v.lapCount
                prev = self.last_lapcount.get(idx)
                if self.expired_at and prev is not None and lc > prev:
                    self.post_cross[idx] = self.post_cross.get(idx, 0) + 1
                    if self.rank_of(idx, v) == 1 and self.post_cross[idx] >= need:
                        self.leader_done = True
                self.last_lapcount[idx] = lc
            if self.expired_at and g.flag == 5:
                self.leader_done = True
        if self.expired_at is None and self.time_seen > 60000 and left <= 500 and self.phase not in ("attente", "fini"):
            self.expired_at = now
            if race and self.started and self.timed_race and self.phase != "abandon":
                self.event("chrono a zero")
                self.say_cat("time_up_extra" if s.hasExtraLap else "time_up_last", 1, "info:end")
            elif g.session == 1 and my_speed > 30 and not (g.isInPitLane or g.isInPit):
                self.event("qualif : chrono a zero")
                self.say_cat("quali_time_up", 1, "info")

    def remember(self, g, s):
        """Garde la conso et le rythme mesures sur ce circuit avec cette voiture (pour la session suivante)."""
        est = self.fuel_est or {}
        if est.get("tours_representatifs", 0) < 3 or est.get("source_prior") or not self.mem_key:
            return
        clean = self.clean_laps[-10:]
        rate = self.tyres.report().get("usure_par_tour_pts")
        if len(self.oppa.pit_losses) >= 2:
            self.mem.put(self.mem_key, perte_stand_s=round(self.oppa.pit_loss()[0], 1))
        self.mem.put(self.mem_key, conso=est.get("conso_l_tour"), taux_conso=round(s.aidFuelRate, 2),
                     tour_ms=int(statistics.median(clean)) if len(clean) >= 3 else None, reservoir=s.maxFuel or None,
                     session=SESSION_NAMES.get(g.session, "sessions"), meilleur_tour=fmt_lap(self.best_ms),
                     usure_par_tour=rate if isinstance(rate, float) else None)

    # ---------------------------------------------------------------- mise a jour
    def update(self, now, g, p, s, cars, x=None, car0=None, internal_ok=False):
        self.static = s
        self.track_len = s.trackSPlineLength or self.track_len
        smp = self.tel.sample(now, g, p, x, car0, internal_ok)
        driver = s.playerName or "pilote"
        me_v = cars[0][1] if cars else None
        race = g.session == 2
        self.sess_name = SESSION_NAMES.get(g.session, "autre")
        if self.day_file and time.time() - self.day_check_t > 5:
            self.day_check_t = time.time()
            self.pool.submit(self.save_day)
        my_lap, my_spl, my_speed = g.completedLaps, g.normalizedCarPosition, p.speedKmh
        my_prog = my_lap + my_spl
        self.speed_hist.append((now, my_speed))
        for idx, v in cars:
            self.track_pass(idx, my_lap if idx == 0 else v.lapCount, my_spl if idx == 0 else v.splinePosition, now)
            if idx:
                self.tel.opp.add(now, idx, v)
                self.oppa.tick(idx, v, None)
        self.ranks = self.race_ranks(cars, g) if (race and cars) else {}
        my_pos = (self.ranks.get(0) or me_v.carRealTimeLeaderboardPosition + 1) if (me_v and race) else g.position
        self.pos_hist.append((now, my_pos))
        if me_v and me_v.currentLapInvalid:
            self.lap_invalid = True

        def dist_ahead(v):
            return ((v.splinePosition - my_spl) % 1.0) * self.track_len

        standings, by_pos = [], {}
        # en course : progression comptee par Jona (le compteur de tours du jeu change a un autre endroit que la position
        # sur la piste ; au passage de la ligne, l'ecart serait faux d'un tour)
        own = self.progress() if (race and self.ranks) else {}
        if 0 in own:
            my_prog = own[0]
        for idx, v in cars:
            name = v.driverName.decode("utf-8", "ignore") if idx else driver
            pos = self.rank_of(idx, v) if race else (v.carLeaderboardPosition + 1)
            prog = my_prog if idx == 0 else own.get(idx, v.lapCount + v.splinePosition)
            o = self.others.get(idx, {})
            status = "toi" if idx == 0 else ("abandon probable" if o.get("out") else (
                "au stand" if (v.isCarInPitline or v.isCarInPit) else ("arrete en piste" if o.get("slow_since") else "en piste")))
            row = {"P": pos, "nom": name, "voiture": pretty_car(v.carModel.decode("utf-8", "ignore") if idx else s.carModel),
                   "tours": v.lapCount if idx else my_lap, "dernier_tour": fmt_lap(v.lastLapTimeMS if idx else g.iLastTime),
                   "meilleur_tour": fmt_lap(v.bestLapMS if idx else g.iBestTime), "statut": status}
            if idx:
                row["arrets_stand"] = self.tel.opp.pit[idx]["stops"]
                if my_speed < 5 and v.speedMS < 1.5:
                    gap = None
                elif prog > my_prog:
                    gap = self.gap_time(idx, my_spl, prog - my_prog, my_speed / 3.6)
                    row["ecart_devant_toi_s"] = round(gap, 1) if gap is not None else None
                else:
                    gap = self.gap_time(0, v.splinePosition, my_prog - prog, v.speedMS)
                    row["ecart_derriere_toi_s"] = round(gap, 1) if gap is not None else None
                row["_idx"], row["_gap"] = idx, gap
                if abs(prog - my_prog) >= 1:
                    row["tours_d_ecart"] = int(prog - my_prog)
                by_pos[pos] = row
            standings.append(row)
        standings.sort(key=lambda r: r["P"])
        self.rows = standings
        ahead, behind = by_pos.get(my_pos - 1), by_pos.get(my_pos + 1)
        for side, r in (("ahead", ahead), ("behind", behind)):
            if r and r["_gap"] is not None:
                self.gap_hist[side].append((now, r["_idx"], r["_gap"]))

        def trend(side, idx, window=30):
            pts = [(t, gp) for (t, i, gp) in self.gap_hist[side] if i == idx and now - t <= window]
            if len(pts) < 5 or pts[-1][0] - pts[0][0] < window * 0.6:
                return None
            return pts[-1][1] - pts[0][1]

        for side, r in (("ahead", ahead), ("behind", behind)):
            if r:
                tr = r["_trend"] = trend(side, r["_idx"])
                r["tendance_30s"] = ("inconnue" if tr is None else "ecart stable" if abs(tr) < 0.15 else
                                     f"l'ecart se reduit de {fr_num(-tr)} s" if tr < 0 else f"l'ecart augmente de {fr_num(tr)} s")

        on_track = [(idx, v) for idx, v in cars if idx and not (v.isCarInPitline or v.isCarInPit)]
        self.cars_cur = cars
        self.track_others(now, cars, race, my_pos, dist_ahead)
        self.strategist(now, cars, race, my_pos)
        if race and self.started and now - getattr(self, "vpos_t", 0) > 2:
            self.vpos_t = now
            self.vpos_cur = self.virtual_position(cars)

        in_pit = bool(g.isInPitLane or g.isInPit)
        if in_pit:
            self.lap_pit = True
        elif my_speed > 30:
            b = int((my_spl % 1.0) * 250)
            if my_speed > self.my_ref.get(b, 0):
                self.my_ref[b] = my_speed
        ref = self.my_ref.get(int((my_spl % 1.0) * 250))
        if ref and ref > 60 and not in_pit:
            self.ratio_hist.append((now, my_speed / ref))
        self.learn_braking(my_spl, p.brake, p.speedKmh, in_pit)
        self.check_followups_live(now, p)
        self.track_sectors(g, s.sectorCount)
        if self.mem_key is None:
            self.mem_key = f"{s.track}|{s.trackConfiguration}|{s.carModel}"
            if self.day_key and self.day_key != self.mem_key and (self.driver_plan or self.reminders):
                log(f"autre circuit ou voiture ({self.day_key} -> {self.mem_key}) : plan d'arrets et rappels d'avant effaces")
                self.driver_plan, self.reminders = None, []
            self.day_key = self.mem_key
            d = self.mem.get(self.mem_key)
            self.pit_prior = d.get("perte_stand_s")
            self.brk_laps.clear()
            self.brake_zones = set()
            if d.get("freinages"):
                self.set_brake_zones(d["freinages"])
            if d.get("conso") and abs(d.get("taux_conso", 1.0) - s.aidFuelRate) < 0.01:
                self.prior = {"conso": d["conso"], "tour_ms": d.get("tour_ms"),
                              "source": f"tes {d.get('session', 'sessions')} du {d.get('date', '?')}"}
        self.fuel.tick(p.fuel, in_pit, my_lap)
        self.weather.tick(now, p.roadTemp, p.airTemp)
        if self.phase == "course" and not self.pending and not in_pit:
            self.car.learn(smp)
        if now - self.car_rep_t > 0.4:
            self.car_rep_t = now
            self.car_rep = self.car.assess(p, self.tel.base, smp.susp, smp.engine, smp.infl, s.aidMechanicalDamage,
                                           self.tel.hist, now)
        laps_total = g.numberOfLaps if g.numberOfLaps > 0 else None
        self.laps_total_cur = laps_total
        laps_left = (laps_total - my_lap) if laps_total else None
        timed = bool(s.isTimedRace) or (not laps_total and g.sessionTimeLeft > 0)
        self.time_seen = max(self.time_seen, g.sessionTimeLeft)
        if race and timed:
            self.timed_race = True
        timed = timed or self.timed_race                   # apres le chrono a zero, la course reste « au temps »
        self.track_time(now, g, s, race, cars, my_speed)
        # juste apres la ligne, le compteur de tours peut avoir change avant la position sur la piste (0,99) : on compte 0
        lap_frac = 0.0 if (my_spl > 0.8 and 0 <= g.iCurrentTime < 10000) else my_spl
        self.lap_frac_cur = lap_frac
        if self.reminders and self.phase != "fini":
            self.check_reminders()
        self.fuel_est = self.fuel.estimate(p.fuel, laps_total, my_lap, lap_frac, max(0.0, g.sessionTimeLeft) if timed else None,
                                           timed, bool(s.hasExtraLap), self.median_lap_ms(), tank=s.maxFuel or None,
                                           prior=self.prior)
        best_other = min(((v.bestLapMS, v.driverName.decode("utf-8", "ignore")) for idx, v in cars
                          if idx and 0 < v.bestLapMS < 3600000), default=None)
        damage = sum(p.carDamage)
        battle = any(r and r["_gap"] is not None and r["_gap"] < 1.0 for r in (ahead, behind))
        if self.phase == "incident" or (race and battle) or abs(p.accG[0]) > 1.3:
            self.load = "intense"
        elif my_speed < 40 or in_pit or self.phase in ("fini", "abandon", "attente"):
            self.load = "calme"
        else:
            self.load = "normale"
        self.music_moment(now, self.music_calm(race, my_speed, in_pit), 20)

        def clean(r):
            return {k: v for k, v in r.items() if not k.startswith("_")} if r else None

        av = self.tel.avail.status

        def mes(name, value):
            st = av(name)
            return value if st == "mesure" else st

        stype = SESSION_NAMES.get(g.session, "autre")
        state = {
            "contexte_sportif": {
                "session": stype, "circuit": s.track, "configuration": s.trackConfiguration or None,
                "longueur_m": round(self.track_len), "voiture": pretty_car(s.carModel),
                "categorie": car_category(s.carModel) or "non fournie par le jeu",
                "duree": (laps_txt(laps_total) if laps_total else
                          (f"{round(g.sessionTimeLeft / 60000)} minutes restantes" if g.sessionTimeLeft > 0 else "inconnue")),
                "voitures": len(cars)},
            "regles_session": {"course_au_temps": timed, "tour_supplementaire": bool(s.hasExtraLap),
                               "fenetre_arret": (f"{s.pitWindowStart} a {s.pitWindowEnd}" if s.pitWindowStart > 0 else "aucune"),
                               "arret_obligatoire_fait": bool(g.mandatoryPitDone) if s.pitWindowStart > 0 else "sans objet",
                               "taux_degats_mecaniques": round(s.aidMechanicalDamage, 2),
                               "taux_consommation": round(s.aidFuelRate, 2)},
            "situation": {"phase": self.phase, "charge_pilotage": self.load, "ambiance": self.mood(my_pos),
                          "tour_en_cours": my_lap + 1, "tours_restants_y_compris_celui_ci": laps_left,
                          "drapeau": {0: "aucun", 1: "bleu", 2: "jaune", 3: "noir", 4: "blanc", 5: "damier", 6: "penalite"}.get(g.flag, "?"),
                          "meilleur_tour_adversaires": {"temps": fmt_lap(best_other[0]), "pilote": best_other[1]} if best_other else None},
            "pilote": {"nom_dans_le_jeu": driver, "position": my_pos, "position_depart": self.start_pos,
                       "dernier_tour": fmt_lap(g.iLastTime), "meilleur_tour": fmt_lap(g.iBestTime),
                       "chrono_tour_en_cours": fmt_lap(g.iCurrentTime), "tour_en_cours_invalide": bool(self.lap_invalid),
                       "au_stand": in_pit,
                       "position_virtuelle": (f"P{self.vpos_cur} en ajoutant le temps d'arret aux voitures qui ont fait moins "
                                              f"d'arrets (hypothese : meme nombre d'arrets pour tous)") if self.vpos_cur else
                                             "sans objet (tout le monde a fait le meme nombre d'arrets, ou perte au stand inconnue)"},
            "telemetrie": {"vitesse_kmh": round(my_speed), "rapport": p.gear - 1, "regime_tr_min": p.rpms,
                           "accelerateur_pct": round(p.gas * 100), "frein_pct": round(p.brake * 100),
                           "embrayage_pct": mes("embrayage", round(p.clutch * 100)), "direction": round(p.steerAngle, 2),
                           "carburant_l": round(p.fuel, 1),
                           "pneus": {"gomme": g.tyreCompound, "temp_coeur_c": [round(t) for t in p.tyreCoreTemperature],
                                     "temp_int_mil_ext_c": mes("temp_pneus_IMO", [[round(p.tyreTempI[i]), round(p.tyreTempM[i]), round(p.tyreTempO[i])] for i in range(4)]),
                                     "pression_psi": [round(v, 1) for v in p.wheelsPressure],
                                     "usure_brute": mes("usure_pneus", [round(v, 1) for v in p.tyreWear]),
                                     "ordre": "AVG, AVD, ARG, ARD"},
                           "temp_freins_c": mes("temp_freins", [round(v) for v in p.brakeTemp]),
                           "repartiteur_freinage": mes("repartiteur", round(p.brakeBias, 3))},
            "voiture": {k: v for k, v in self.car_rep.items()},
            "carburant": self.fuel_est,
            "secteurs_pilote": self.sector_report(),
            "pneus_relais": self.tyre_report(),
            "stand": {"plan": self.pits.plan, "dernier_arret": self.pits.results[-1] if self.pits.results else None,
                      "menu_stands": "non pilotable : pas d'API fiable, le pilote saisit le plan dans le menu d'AC",
                      "semantique_carburant_menu": self.pits.fuel_semantics or "inconnue (apprise apres un arret)"},
            "meteo": self.weather.state(now),
            "juste_devant": clean(ahead), "juste_derriere": clean(behind),
            "classement": [clean(r) for r in standings],
            "adversaires_en_difficulte": [f"{r['nom']} (P{r['P']}) : {r['statut']}" for r in standings
                                          if r["statut"] in ("arrete en piste", "abandon probable")] or "aucun",
            "analyses_internes": self.coord.summary(now),
            "disponibilite_donnees": {n: av(n) for n in ("accelerateur", "frein", "embrayage", "regime", "carburant", "temp_freins",
                                                         "temp_pneus_IMO", "pression_pneus", "usure_pneus", "carrosserie",
                                                         "suspensions", "vie_moteur", "gonflage_pneus", "repartiteur")},
            "note": "ecarts en secondes ; statut 'indisponible' = donnee non fournie, jamais zero ; degats en unites brutes du jeu",
        }
        if timed and g.sessionTimeLeft > 0:
            state["situation"]["temps_restant"] = say_dur(g.sessionTimeLeft / 60000)
        if self.expired_at:
            state["situation"]["fin_au_temps"] = {"chrono_a_zero": True, "leader_a_fini": self.leader_done,
                                                  "tour_supplementaire": bool(s.hasExtraLap)}
        if not race:
            state["preparation_course"] = self.race_prep()
        with self.lock:
            self.state = state
        self.detect(now, g, p, s, race, my_pos, my_lap, my_speed, ahead, behind, laps_total, laps_left, damage, in_pit,
                    on_track, dist_ahead, best_other, smp)
        self.last_laps = my_lap

    def mood(self, my_pos):
        recent_inc = [t for t in self.incident_times if time.time() - t < 300]
        if time.time() - self.frustration_t < 240:
            return "pilote frustre"
        if len(recent_inc) >= 2:
            return "serie d'incidents"
        if self.start_pos and my_pos and self.start_pos - my_pos >= 3:
            return "remontee en cours"
        if self.start_pos and my_pos and my_pos - self.start_pos >= 3:
            return "course difficile"
        return "normale"

    # ---------------------------------------------------------------- adversaires (incidents + arrets)
    def track_others(self, now, cars, race, my_pos, dist_ahead):
        for idx, v in cars:
            if not idx:
                continue
            stops = self.tel.opp.pit[idx]["stops"]
            if stops > self.opp_stops.get(idx, 0):
                self.opp_stops[idx] = stops
                ev = self.tel.opp.pit[idx].get("events", [])
                pace = self.oppa.pace(idx)
                if ev and pace:
                    self.oppa.record_pit_loss(ev[-1][0], ev[-1][1], ev[-1][2], pace * 1000)
                name, pos = v.driverName.decode("utf-8", "ignore"), self.rank_of(idx, v)
                self.event(f"arret au stand : {name} (P{pos}), arret n{stops}")
                if race and (pos <= 3 or abs(pos - my_pos) <= 3 or idx in self.rival_proj):
                    self.coord.submit(self.rival_out(idx, v, my_pos) or A.Insight(
                        "adversaires", f"pit{idx}", f"arret {name}", f"{name} s'est arrete", priority=2, confidence=0.95,
                        ttl=90, cat="opp_pitted", kw={"n": surname(name), "q": pos}))
        if not (race and self.started and now - self.start_time > 20):
            return
        newly = []
        for idx, v in cars:
            if not idx:
                continue
            o = self.others.setdefault(idx, {})
            spd = v.speedMS * 3.6
            in_pit = v.isCarInPitline or v.isCarInPit
            if spd > 80:
                o["fast_t"] = now
            if spd < 30 and not in_pit:
                o.setdefault("slow_since", now)
            else:
                o.pop("slow_since", None)
                o.pop("reported", None)
            if o.get("slow_since") and now - o["slow_since"] > 2 and now - o.get("fast_t", 0) < 8 and not o.get("reported"):
                o["reported"] = True
                newly.append((idx, v))
            if o.get("slow_since") and now - o["slow_since"] > 45 and not o.get("out"):
                o["out"] = True
                name = v.driverName.decode("utf-8", "ignore")
                self.event(f"abandon probable : {name}")
                pos = self.rank_of(idx, v)
                if pos <= 3 or abs(pos - my_pos) <= 3:
                    self.coord.submit(A.Insight("incidents", f"out{idx}", f"etat {name}", f"{name} immobilise depuis 45 s",
                                                priority=2, confidence=0.7, ttl=300, cat="retire_other", kw={"n": surname(name)}))
        slow_now = sum(1 for o in self.others.values() if o.get("slow_since"))
        if not newly:
            return
        if slow_now >= 4:
            self.event(f"ralentissement general ({slow_now} voitures lentes)")
            if self.phase == "course" and self.cool("pileup", 60):
                self.say_cat("pileup", 1, "other")
            return
        for idx, v in newly:
            name, pos = v.driverName.decode("utf-8", "ignore"), self.rank_of(idx, v)
            self.event(f"incident : {name} (P{pos}) arrete/crash en piste")
            d = dist_ahead(v)
            if (pos <= 3 or abs(pos - my_pos) <= 3) and not (80 < d < 700):
                o = self.others[idx]
                self.coord.submit(A.Insight("incidents", f"inc{idx}", f"etat {name}", f"{name} arrete en piste",
                                            priority=2, confidence=0.75, ttl=40, cat="other_crash",
                                            kw={"n": surname(name), "q": pos,
                                                "info": f"{surname(name)} arrêté en piste, il était P{pos}"}, signal=True))

    # ---------------------------------------------------------------- decisions
    def detect(self, now, g, p, s, race, my_pos, my_lap, my_speed, ahead, behind, laps_total, laps_left, damage, in_pit,
               on_track, dist_ahead, best_other, smp):
        self.is_race, self.best_other_cur = race, best_other
        self.left_info = (laps_left, g.sessionTimeLeft if (self.timed_race and g.sessionTimeLeft > 0) else None)
        if race and self.phase == "abandon" and self.race_result and not self.race_result.get("course_quittee"):
            if my_speed > 120 and not in_pit:
                self.abandon_moving = self.abandon_moving or now
                if now - self.abandon_moving > 90 and self.cool("abandon_moving", 600):
                    self.say_cat("abandon_moving", 1, "consigne")
            else:
                self.abandon_moving = None
        if not self.greeted and my_speed < 3 and g.iCurrentTime < 60000:
            self.greeted = True
            self.start_pos = my_pos if race else None
            self.greet(g, race, my_pos, laps_total)
        elif self.day_restored and not self.greeted:
            back = self.restored_line(with_plan=True)     # Jona relance en pleine session : pas d'accueil, juste ses consignes
            if back:
                self.voice.say(back, 1, kind="consigne", emotion="neutre")
        if race and not self.started and my_speed > 40 and my_lap == 0:
            self.started, self.start_time, self.phase = True, now, "course"
            self.start_pos = self.start_pos or my_pos
            self.fuel.flag("depart")
            self.say_cat("start", 0, "start")
            self.pos_stable = my_pos
            self.stint = {"start_lap": 0, "start_pos": my_pos, "clean": []}
        if not race and self.phase == "attente" and my_speed > 30:
            self.phase = "course"

        self.detect_pits(now, g, p, s, race, in_pit, smp)
        self.detect_incident(now, g, p, race, my_pos, my_speed, damage, in_pit, on_track, dist_ahead, smp)
        self.detect_mechanical(now, p, race, my_speed, in_pit, smp)

        if race and self.started and now - self.start_time > 25 and my_speed > 60 and self.phase in ("course", "reprise")                 and g.flag != 5 and "trafic" not in self.ignored:
            self.slow_spots = [(t, sp) for (t, sp) in self.slow_spots if now - t < 25]
            for idx, ov in on_track:
                d = dist_ahead(ov)
                if 80 < d < 700 and ov.speedMS * 3.6 < 40 and self.cool(f"slow{idx}", 30):
                    spot = ov.splinePosition % 1.0
                    if any(min(abs(spot - sp), 1 - abs(spot - sp)) * self.track_len < 250 for _, sp in self.slow_spots):
                        continue                # meme endroit deja annonce (file de voitures qui ralentissent)
                    self.slow_spots.append((now, spot))
                    self.event(f"voiture lente devant : {surname(ov.driverName.decode('utf-8', 'ignore'))} a {round(d)} m")
                    self.say_cat("slow_ahead", 0, "danger", d=int(round(d / 50) * 50))
                    break
        if g.session == 1 and self.q_push and my_speed > 80 and not in_pit and not self.lap_invalid and self.phase == "course":
            # qualif, tour lance : voiture nettement plus lente que ma reference a cet endroit (tour de sortie, rentree)
            for idx, ov in on_track:
                d = dist_ahead(ov)
                ref = self.my_ref.get(int((ov.splinePosition % 1.0) * 250))
                if 120 < d < 600 and ref and ref > 80 and ov.speedMS * 3.6 < 0.7 * ref and self.cool(f"qtraffic{idx}", 45):
                    self.event(f"qualif : trafic devant, {surname(ov.driverName.decode('utf-8', 'ignore'))} a {round(d)} m")
                    self.say_cat("quali_traffic", 1, "other", d=int(round(d / 50) * 50))
                    break
        if self.phase not in ("attente", "fini"):
            if g.flag == 2 and self.cool("yellow", 40):
                self.say_cat("yellow", 0, "flag")
            elif g.flag == 1 and self.cool("blue", 40):
                self.say_cat("blue", 0, "flag")

        self.detect_tyres_brakes(now, p, race, my_lap, my_speed)
        if self.phase == "course" and race and self.started and not self.pending and not in_pit:
            self.detect_positions(now, my_pos, my_lap, ahead, behind)
            self.detect_gaps(now, ahead, behind)
            self.speculate(my_pos, ahead, behind)
        if my_lap != self.last_laps and self.last_laps >= 0 and my_lap > self.last_laps:
            self.lap_done(g, p, s, race, my_pos, my_lap, ahead, behind, laps_total, laps_left, best_other)

    def greet(self, g, race, my_pos, laps_total):
        st = self.snapshot()
        mem_line = self.memory_line(g.session)
        prep = None
        est = self.fuel_est or {}
        if race and est.get("source_prior") and (est.get("arrets_carburant") or 0) >= 1 and est.get("tours_par_plein"):
            prep = self.phrases.pick("prep_plan", k=est["arrets_carburant"], l=laps_txt(int(est["tours_par_plein"])))

        def job():
            if race:
                fb = self.phrases.pick("greet_race" if laps_total else "greet_race_time", p=my_pos,
                                       l=laps_txt(laps_total) if laps_total else f"{round(g.sessionTimeLeft / 60000)} minutes")
            else:
                fb = self.phrases.pick("greet_quali" if g.session == 1 else "greet_practice")
            text = None
            if (self.profile.get("personal_context") or "").strip() and self.ai:
                try:
                    msgs = self.messages(st) + [{"role": "user", "content":
                        "[Consigne interne] Debut de session. Salue le pilote de facon personnelle (prenom ou detail de son "
                        f"contexte personnel), puis l'info cle. Base : « {fb[0]} ». 15 mots max."}]
                    text = self.ai.chat(msgs, max_tokens=60, temperature=0.95, timeout=4)
                except Exception as e:
                    log("accueil IA:", e)
            self.voice.say(clean_text(text) if text else fb[0], 2, kind="info", emotion="complice")
            back = self.restored_line(with_plan=False)
            if back:
                self.voice.say(back, 1, kind="consigne", emotion="neutre")
            dp = self.driver_plan
            todo = [n for n in dp["laps"] if n not in dp["done"]] if (dp and race) else []
            if todo:
                what = driver_plan_text(dp)
                self.voice.say(f"Ton plan : arrêt{'s' if len(todo) > 1 else ''} au{'x' if len(todo) > 1 else ''} tour"
                               f"{'s' if len(todo) > 1 else ''} {join_fr(todo)}" + (f", {what}" if what else "")
                               + ". Je t'appelle au bon moment.", 2, kind="info", emotion="neutre")
            elif prep:
                self.voice.say(prep[0], 2, kind="info", emotion=prep[1])
            if mem_line:
                self.voice.say(mem_line, 2, kind="info", emotion="neutre")

        self.pool.submit(job)

    # ---------------------------------------------------------------- stands : arret au box, verification
    def detect_pits(self, now, g, p, s, race, in_pit, smp):
        if in_pit != self.in_pitlane:
            self.in_pitlane = in_pit
            if in_pit:
                self.pit_t, self.pit_spl = now, g.normalizedCarPosition
                self.q_push, self.run_laps = False, []
                self.pits.on_entry(p.fuel, p.tyreWear, p.carDamage, smp.susp, smp.engine)
                self.stint["end_pos"] = self.state.get("pilote", {}).get("position")
                if self.phase in ("course", "incident", "reprise") and (self.started or not race) and now - self.start_time > 5:
                    if self.phase != "course":
                        self.phase, self.inc = "course", None
                    self.say_cat("pit_in", 1, "pit")
            else:
                res = self.pits.on_exit(p.fuel, p.tyreWear, p.carDamage, smp.susp, smp.engine)
                if self.pit_t and self.median_lap_ms():
                    self.oppa.record_pit_loss(now - self.pit_t, self.pit_spl, g.normalizedCarPosition, self.median_lap_ms())
                self.pit_box_since = None
                if res:
                    self.fuel.flag("stand")
                    if res["pneus_changes"]:
                        self.tyres.new_stint(list(p.tyreWear))
                    if res["carburant_ajoute_l"] > 0.3:
                        self.event(f"ravitaillement : +{res['carburant_ajoute_l']} L")
                    if self.pits.fuel_semantics and self.pits.fuel_semantics != self.profile.get("pit_fuel_semantics"):
                        self.profile.set("pit_fuel_semantics", self.pits.fuel_semantics)
                        self.profile.save()
                    done = []
                    if res["carburant_ajoute_l"] > 0.3:
                        done.append(f"plus {fr_num(res['carburant_ajoute_l'])} litres")
                    if res["pneus_changes"]:
                        done.append("pneus changés")
                    for k, lab in (("carrosserie_reparee", "carrosserie réparée"), ("suspension_reparee", "suspension réparée"),
                                   ("moteur_repare", "moteur réparé")):
                        if res[k]:
                            done.append(lab)
                    self.event(f"arret verifie : {res}")
                    if res["verdict"] == "ecarts":
                        self.say_cat("pit_mismatch", 1, "pit", res="; ".join(res["ecarts"]))
                    else:
                        self.say_cat("pit_verified", 1, "pit", res=", ".join(done) or "rien de modifié")
                if res:
                    self.plan_stop_done(g.completedLaps)
                if self.phase not in ("attente", "fini"):
                    self.say_cat("pit_out", 1, "pit")
                    if getattr(self.voice, "mute_level", 0) >= 2 and self.cool("mute_remind", 1200):
                        self.voice.say("Je reste en silence radio ; dis « tu peux reparler » quand tu veux.", 1, kind="pit")
                # perdre des places pendant un arret est normal : on repart de la position reelle
                cur = self.state.get("pilote", {}).get("position")
                if res:
                    self.stint, self.stint_said = {"start_lap": g.completedLaps, "start_pos": cur, "clean": []}, False
                    self.vpos_check = now + 8
                self.pos_stable = self.pos_candidate = cur
                self.pos_change = None
                self.pos_hist.clear()
                for side in self.gap_hist.values():
                    side.clear()
        if in_pit and g.isInPit and p.speedKmh < 1 and race:
            self.pit_box_since = self.pit_box_since or now
            if not self.stint_said and now - self.pit_box_since > 2 and self.started:
                self.stint_said = True
                self.stint_debrief(self.state.get("pilote", {}).get("position"))
            if self.box_fuel is None or p.fuel > self.box_fuel + 0.2:
                if self.box_fuel is not None:
                    self.pit_box_since = now          # ravitaillement en cours : ce n'est pas une immobilisation anormale
                self.box_fuel = p.fuel
            plan_l = (self.pits.plan or {}).get("carburant_a_ajouter_l", 0) or 0
            if now - self.pit_box_since > 45 + plan_l * 0.5 and self.cool("pitbox", 30):
                self.say_cat("stopped_pits", 2, "pit", s=secs(now - self.pit_box_since))
        elif not g.isInPit:
            self.pit_box_since = self.box_fuel = None

    # ---------------------------------------------------------------- incidents (multi-signaux)
    def detect_incident(self, now, g, p, race, my_pos, my_speed, damage, in_pit, on_track, dist_ahead, smp):
        rep = self.car_rep
        if self.prev_damage is None:
            self.prev_damage, self.prev_susp = damage, (sum(smp.susp) if smp.susp else 0.0)
        susp_now = sum(smp.susp) if smp.susp else 0.0
        dmg_jump, susp_jump = damage - self.prev_damage, susp_now - self.prev_susp
        self.prev_damage, self.prev_susp = damage, susp_now
        yaw = abs(p.localAngularVel[1])
        lv = p.localVelocity
        slip = math.degrees(math.atan2(abs(lv[0]), abs(lv[2]))) if abs(lv[2]) > 1.0 else None
        past = [sp for (t, sp) in self.speed_hist if 0.4 <= now - t <= 1.5]
        speed_drop = (max(past) - my_speed) if past else 0
        spike = math.hypot(p.accG[0], p.accG[2]) > 3.0 and p.brake < 0.3 and speed_drop > 15
        active = (self.started or not race) and self.phase in ("course", "incident", "reprise") and not in_pit \
            and not p.pitLimiterOn

        if active and p.numberOfTyresOut >= 3 and my_speed > 50 and self.phase == "course":
            self.off_since = getattr(self, "off_since", None) or now
            if now - self.off_since > 0.8:
                self.last_off_t = now
            if now - self.off_since > 0.8 and self.cool("off", 25):
                self.event("sortie de piste")
                self.say_cat("off", 2, "incident_light", valid=lambda: self.phase == "course")
        else:
            self.off_since = None

        contact = dmg_jump > 0.3 or susp_jump > 0.003 or spike
        spin = yaw > 2.0 and my_speed > 25 and (slip is None or slip > 35)
        if active and self.phase == "course" and (contact or spin) and not self.pending:
            before = [s for s in self.tel.hist.window(now, 2.0) if now - s.t > 0.6]
            pos_before = next((ps for (t, ps) in self.pos_hist if now - t <= 5), my_pos)
            self.pending = {"t": now, "spin": spin, "dmg0": damage - max(dmg_jump, 0), "level0": self.car.last_level,
                            "speed0": max([s.speed for s in before] or [my_speed]), "pos": min(pos_before, self.pos_stable or pos_before),
                            "contact": contact}
        if self.pending and (self.pending["spin"] or spin):
            self.pending["spin"] = True
        if self.pending and now - self.pending["t"] >= 0.6:
            pd, self.pending = self.pending, None
            rep = self.car.assess(p, self.tel.base, smp.susp, smp.engine, smp.infl, self.static.aidMechanicalDamage,
                                  self.tel.hist, now)
            self.car_rep, self.car_rep_t = rep, now
            level = rep["niveau"]
            lost_speed = pd["speed0"] - my_speed
            if not pd["spin"] and level <= 1 and lost_speed < 35:
                self.car.last_level = level
                self.event(f"contact leger (carrosserie +{round(damage - pd['dmg0'], 1)})")
                if damage - pd["dmg0"] > 0.3 and self.cool("contact_light", 60):
                    self.say_cat("contact_light", 2, "incident_light")
                return
            self.start_incident(now, pd, level, rep, my_pos, my_speed, lost_speed)
            return

        # immobilisation sans preuve d'accident
        if active and race and self.phase == "course" and my_speed < 3 and p.rpms > 300:
            self.stop_since = self.stop_since or now
            if now - self.stop_since > 4:
                self.phase = "incident"
                self.inc = {"t": now, "kind": "stop", "confirmed": False, "pos_before": self.pos_stable or my_pos,
                            "traffic_t": 0, "slow_since": None, "said_damage": True}
                self.event("immobilisation en piste sans choc detecte")
                self.voice.purge(SECONDARY)
                self.say_cat("stopped_track", 1, "incident", valid=lambda: self.phase in ("incident", "reprise"))
                return
        else:
            self.stop_since = None
        if race and self.phase == "course" and not in_pit and "positions" not in self.ignored:
            old = [ps for (t, ps) in self.pos_hist if 6 <= now - t <= 9]
            # perdre 3 places en quelques secondes sans ralentir ni sortir est impossible : sans cause mesuree, ce n'est
            # pas un incident (classement du jeu faux, arrets des autres...) ; le changement de place reste annonce normalement
            slowed = any(r < 0.6 for (t, r) in self.ratio_hist if now - t <= 10)
            if old and my_pos - old[0] >= 3 and (slowed or now - self.last_off_t < 12):
                self.start_incident(now, {"t": now, "spin": False, "pos": old[0], "dmg0": damage, "contact": False},
                                    self.car_rep.get("niveau", 0), self.car_rep, my_pos, my_speed, 0, drop=True)
                return
        if not in_pit:
            self.follow_incident(now, p, race, my_pos, my_speed, damage, on_track, dist_ahead, dmg_jump)

    def start_incident(self, now, pd, level, rep, my_pos, my_speed, lost_speed, drop=False):
        repeat = sum(1 for t in self.incident_times if now - t < 180) >= 1
        self.incident_times.append(now)
        self.car.frozen = level >= 2
        self.car.last_level = level
        self.phase = "incident"
        self.inc = {"t": now, "kind": "drop" if drop else ("spin" if pd["spin"] else "contact"), "confirmed": level >= 2,
                    "pos_before": pd["pos"], "traffic_t": 0, "slow_since": None, "said_damage": False, "level": level}
        self.fuel.flag("incident")
        self.voice.purge(SECONDARY)
        self.pos_change = None
        valid = lambda: self.phase in ("incident", "reprise")
        self.event(f"incident du pilote : {self.inc['kind']}, gravite {level} ({rep.get('niveau_txt')})" + (" (repete)" if repeat else ""))
        elems = ", ".join(rep.get("elements") or []) or "la carrosserie"
        if drop:
            lost = my_pos - pd["pos"]
            self.say_cat("drop", 0, "incident", valid, k=lost, kp=kp(lost), p=my_pos)
        elif level >= 4:
            self.say_cat("damage_terminal", 0, "incident", valid)
            self.inc["said_damage"] = True
        elif level == 3:
            self.say_cat("damage_pit", 0, "incident", valid, raison=("dégâts sur " + elems))
            self.inc["said_damage"] = True
        elif pd["spin"]:
            self.say_cat("repeat_error" if repeat else "spin", 0, "incident", valid)
        elif level == 2:
            self.say_cat("damage_continue", 0, "incident", valid, elements=elems)
            self.inc["said_damage"] = True
        else:
            self.say_cat("repeat_error" if repeat else "crash_probable", 0, "incident", valid)
        cons = " ".join(rep.get("consequences") or [])
        if level >= 2 and "avant" in cons and self.once("aero_front"):
            self.say_cat("damage_aero_front", 1, "car", valid)
        elif level >= 2 and "arriere" in cons and self.once("aero_rear"):
            self.say_cat("damage_aero_rear", 1, "car", valid)
        if level == 3:
            self.propose_pit("degats")

    def follow_incident(self, now, p, race, my_pos, my_speed, damage, on_track, dist_ahead, dmg_jump):
        inc = self.inc
        if not inc or self.phase not in ("incident", "reprise"):
            return
        if my_speed < 30 and now - inc["traffic_t"] > 8 and now - inc["t"] > 0.8:
            inc["traffic_t"] = now
            threat = None
            for idx, ov in on_track:
                d_behind = (self.track_len - dist_ahead(ov)) % self.track_len
                tsec = d_behind / max(ov.speedMS, 1)
                if d_behind < 600 and ov.speedMS > 15 and (threat is None or tsec < threat[0]):
                    threat = (tsec, surname(ov.driverName.decode("utf-8", "ignore")))
            ok_slow = lambda: self.state.get("telemetrie", {}).get("vitesse_kmh", 0) < 50
            if threat and threat[0] < 8:
                self.say_cat("traffic", 0, "traffic", ok_slow, n=threat[1], s=secs(threat[0]))
            else:
                self.say_cat("clear", 0, "traffic", ok_slow)
        if self.phase == "incident" and my_speed > 40:
            self.phase, inc["rep_t"] = "reprise", now
        elif self.phase == "reprise":
            if my_speed < 12:
                inc["slow_since"] = inc["slow_since"] or now
                if now - inc["slow_since"] > 2:
                    self.phase = "incident"
            else:
                inc["slow_since"] = None
            if not inc.get("summary") and my_speed > 70 and now - inc["rep_t"] > 3:
                inc["summary"] = now
                lost = my_pos - inc["pos_before"]
                if lost > 0:
                    self.say_cat("recover_loss", 1, "recover", p=my_pos, k=lost, kp=kp(lost))
                else:
                    self.say_cat("recover_ok", 1, "recover", p=my_pos)
                lvl = self.car_rep.get("niveau", 0)
                if lvl >= 2 and not inc["said_damage"]:
                    inc["said_damage"] = True
                    self.say_cat("damage_continue", 1, "recover2", elements=", ".join(self.car_rep.get("elements") or ["la voiture"]))
            if inc.get("summary") and now - inc["summary"] > 6:
                self.back_to_race(my_pos)
        # arrete longtemps apres un incident : comme un humain, Jona demande d'abord ; il ne conclut a l'abandon que plus tard
        if race and self.phase == "incident" and my_speed < 3 and now - inc["t"] > 40 and not inc.get("asked"):
            inc["asked"] = self.abandon_ask = now
            self.event("immobilise depuis 40 s apres l'incident : je demande au pilote")
            self.say_cat("stopped_ask_dead" if self.car_rep.get("niveau", 0) >= 4 else "stopped_ask", 1, "recover")
        if (race and self.phase == "incident" and my_speed < 3 and inc.get("asked") and now - inc["asked"] > 120
                and not inc.get("retired")):
            inc["retired"] = True
            self.accept_abandon(why="immobile")

    def back_to_race(self, my_pos):
        self.phase, self.inc = "course", None
        self.pos_stable = self.pos_candidate = my_pos
        self.pos_change = None
        for side in self.gap_hist.values():
            side.clear()
        now = time.time()
        for k in list(self.cooldown):
            if k.startswith(("threat", "chase", "escape")):
                self.cooldown[k] = now - 35
        self.event("retour en course")

    # ---------------------------------------------------------------- pannes et etat mecanique
    def detect_mechanical(self, now, p, race, my_speed, in_pit, smp):
        rep = self.car_rep
        active = (self.started or not race) and self.phase not in ("attente", "fini")
        if not active:
            return
        eng = rep.get("moteur_pct")
        if isinstance(eng, (int, float)):
            if eng < 3 and self.once("engine_dead"):
                self.event("moteur hors d'usage (vie moteur mesuree)")
                self.say_cat("engine_dead", 0, "car")
                if self.phase == "course":
                    self.phase = "incident"
                    self.inc = {"t": now, "kind": "moteur", "confirmed": True, "pos_before": self.pos_stable or 0,
                                "traffic_t": 0, "slow_since": None, "said_damage": True}
            elif eng < 70:
                band = int(eng // 10)
                if self.once(f"engine_warn{band}") and band <= 6:
                    self.coord.submit(A.Insight("voiture", "moteur", "moteur", f"moteur a {eng} %", priority=1, confidence=0.9,
                                                ttl=300, cat="engine_warning", kw={"pct": eng}))
        # moteur arrete : regime nul en roulant (panne) ou a l'arret (cale)
        if p.rpms < 300 and not in_pit:
            self.rpm_zero_since = self.rpm_zero_since or now
            if now - self.rpm_zero_since > 1.5:
                if my_speed > 20 and p.gear > 1 and self.once(f"rpm0_{int(now // 60)}"):
                    self.event("regime moteur nul en roulant")
                    self.say_cat("engine_dead", 0, "car")
                elif my_speed < 3 and self.started and self.cool("stall", 30):
                    self.say_cat("engine_stall", 1, "car")
        else:
            self.rpm_zero_since = None
        infl = rep.get("gonflage_pct")
        if isinstance(infl, dict):
            for w, v in infl.items():
                coin = A.WHEELS_FR[A.WHEELS.index(w)]
                if v < 50 and self.once(f"flat_{w}"):
                    self.event(f"crevaison {w} (gonflage {v} %)")
                    self.say_cat("puncture", 0, "car", coin=coin)
                    self.propose_pit("crevaison")
                elif v < 85 and self.once(f"slow_{w}"):
                    self.coord.submit(A.Insight("voiture", f"gonflage_{w}", f"pneu {w}", f"pneu {w} a {v} %", priority=1,
                                                confidence=0.85, ttl=300, cat="slow_puncture", kw={"coin": coin}))
        susp = rep.get("suspensions")
        if isinstance(susp, dict):
            for w, v in susp.items():
                if v > 0.02 and self.once(f"susp_{w}"):
                    self.coord.submit(A.Insight("voiture", f"susp_{w}", f"suspension {w}", f"suspension {w} touchee", priority=1,
                                                confidence=0.85, ttl=300, cat="susp_damage", kw={"coin": A.WHEELS_FR[A.WHEELS.index(w)]}))
        beh = rep.get("comportement_estime") or {}
        # ces estimations comparent la voiture a elle-meme : pneus froids, trafic ou debut de relais les faussent. On ne
        # les dit qu'apres un choc ou des degats mesures, pneus chauds, hors tour de sortie des stands.
        hit = any(now - t < 900 for t in self.incident_times) or rep.get("niveau", 0) >= 1
        if not (hit and min(p.tyreCoreTemperature) >= 70 and not self.lap_pit and "estimations_voiture" not in self.ignored):
            beh = {}
        pw = beh.get("puissance_relative_pct")
        if isinstance(pw, (int, float)) and pw < 85 and self.cool("power_loss", 120):
            self.coord.submit(A.Insight("voiture", "puissance", "puissance", f"puissance estimee {pw} %", priority=1,
                                        confidence=0.55, ttl=180, cat="power_loss", kw={"pct": pw}))
        for side in ("gauche", "droite"):
            tr = beh.get(f"reponse_direction_{side}_pct")
            if isinstance(tr, (int, float)) and tr < 80 and self.cool(f"steer_{side}", 120):
                self.coord.submit(A.Insight("voiture", f"direction_{side}", "direction", f"rotation {side} {tr} %", priority=2,
                                            confidence=0.5, ttl=180, cat="steering_loss", kw={"cote": side, "pct": tr}))

    def detect_tyres_brakes(self, now, p, race, my_lap, my_speed):
        if not (race and self.started) and self.phase == "attente":
            return
        temps = list(p.tyreCoreTemperature)
        if race and self.started and my_lap == 0 and not self.cold_said and now - self.start_time > 4 \
                and max(temps) < 62 and self.phase == "course":
            self.cold_said = True
            self.say_cat("cold_tyres", 2, "tyres")
        for i, t in enumerate(temps):
            if t > 106 and my_speed > 60:
                self.hot_since[i] = self.hot_since.get(i) or now
                if now - self.hot_since[i] > 10 and self.phase == "course" and self.cool(f"hot{i}", 150):
                    self.coord.submit(A.Insight("voiture", f"pneu_chaud{i}", f"pneu {i}", f"pneu {A.WHEELS[i]} {round(t)} C",
                                                priority=2, confidence=0.9, ttl=60, cat="tyre_temp_hot",
                                                kw={"coin": A.WHEELS_FR[i], "t": f"{round(t)} degrés"}))
            else:
                self.hot_since.pop(i, None)
        if self.tel.avail.status("temp_freins") == "mesure":
            for i, t in enumerate(p.brakeTemp):
                if t > 750 and my_speed > 60:
                    self.brake_hot_since[i] = self.brake_hot_since.get(i) or now
                    if now - self.brake_hot_since[i] > 5 and self.phase == "course" and self.cool(f"bhot{i}", 150):
                        self.coord.submit(A.Insight("voiture", f"frein_chaud{i}", f"frein {i}", f"frein {A.WHEELS[i]} {round(t)} C",
                                                    priority=2, confidence=0.9, ttl=60, cat="brakes_hot",
                                                    kw={"coin": A.WHEELS_FR[i], "t": f"{round(t)} degrés"}))
                else:
                    self.brake_hot_since.pop(i, None)
        if not isinstance(self.car_rep.get("gonflage_pct"), dict) and my_speed > 80 and self.started:
            pr = list(p.wheelsPressure)
            for i in range(4):
                others = [pr[j] for j in range(4) if j != i]
                if pr[i] > 0 and pr[i] < statistics.mean(others) - 3 and self.cool(f"press{i}", 120):
                    self.coord.submit(A.Insight("voiture", f"pression{i}", f"pneu {i}", f"pression basse {A.WHEELS[i]}",
                                                priority=1, confidence=0.7, ttl=120, cat="tyre_pressure_low",
                                                kw={"coin": A.WHEELS_FR[i], "psi": f"{fr_num(pr[i])} psi"}))

    # ---------------------------------------------------------------- positions, ecarts
    def detect_positions(self, now, my_pos, my_lap, ahead, behind):
        if self.pos_stable is None:
            self.pos_stable = my_pos
        if "positions" in self.ignored:
            self.pos_stable, self.pos_candidate, self.pos_change = my_pos, my_pos, None
            return
        if my_pos != self.pos_candidate:
            self.pos_candidate, self.pos_since = my_pos, now
        elif my_pos != self.pos_stable and now - self.pos_since > 1.2:
            if self.pos_change is None:
                self.pos_change = {"from": self.pos_stable, "t": now}
            self.pos_stable = my_pos
        if not (self.pos_change and now - self.pos_change["t"] > (5 if my_lap == 0 else 1.5)):
            return
        old, t_det = self.pos_change["from"], self.pos_change["t"]
        self.pos_change = None
        k = abs(my_pos - old)
        valid = lambda p=my_pos: self.phase == "course" and self.state.get("pilote", {}).get("position") == p
        if my_pos < old:
            who = surname(behind["nom"]) if behind else "lui"
            self.event(f"gain de {k} place(s) : P{old} -> P{my_pos}" + (f", depasse {who}" if k == 1 else ""))
            self.last_gain = {"t": now, "n": who, "p": my_pos} if k == 1 else None
            spec = self.spec.get("gain")
            if my_pos == 1 and old > 1 and self.is_race and self.started:
                self.lead_taken = {"lap": my_lap, "n": who if k == 1 else None, "t": now}
                self.event(f"prend la tete au tour {my_lap + 1}" + (f" devant {who}" if k == 1 else ""))
                self.spec.pop("gain", None)
                if k == 1 and who != "lui":
                    self.say_cat("lead_taken", 1, "pos", valid, t_det, n=who)
                else:
                    self.say_cat("lead_taken_nn", 1, "pos", valid, t_det)
            elif k == 1 and spec and spec[0] == (my_pos, who):
                self.phrases.mark("gain1", spec[3])
                self.voice.say(spec[1], 1, kind="pos", emotion=spec[2], valid=valid, t_detect=t_det, topic=TOPIC["pos"])
                self.spec.pop("gain", None)
            elif k == 1:
                self.say_cat("gain1", 1, "pos", valid, t_det, p=my_pos, n=who)
            else:
                self.say_cat("gainN", 1, "pos", valid, t_det, p=my_pos, k=k, kp=kp(k))
        elif my_pos > old:
            who = surname(ahead["nom"]) if ahead else "il"
            self.event(f"perte de {k} place(s) : P{old} -> P{my_pos}" + (f", passe par {who}" if k == 1 else ""))
            lg = self.last_gain
            if old == 1 and self.is_race and self.started:
                self.event(f"perd la tete au tour {my_lap + 1}")
                self.say_cat("lead_lost", 1, "pos", valid, t_det, n=who)
            elif k == 1 and lg and now - lg["t"] < 15 and lg["n"] == who:
                self.say_cat("attempt_failed", 1, "pos", valid, t_det, p=my_pos, n=who)
            elif k == 1:
                spec = self.spec.get("loss")
                if spec and spec[0] == (my_pos, who):
                    self.phrases.mark("loss1", spec[3])
                    self.voice.say(spec[1], 1, kind="pos", emotion=spec[2], valid=valid, t_detect=t_det, topic=TOPIC["pos"])
                    self.spec.pop("loss", None)
                else:
                    self.say_cat("loss1", 1, "pos", valid, t_det, p=my_pos, n=who)
            else:
                self.say_cat("lossN", 1, "pos", valid, t_det, p=my_pos, k=k, kp=kp(k))
            self.last_gain = None

    def speculate(self, my_pos, ahead, behind):
        key = (my_pos, ahead and ahead["nom"], behind and behind["nom"])
        if key == self.spec_key:
            return
        self.spec_key, self.spec = key, {}
        texts = []
        if ahead and my_pos > 1:
            t, e, tpl = self.phrases.pick_tpl("gain1", self.gentle(), False, p=my_pos - 1, n=surname(ahead["nom"]))
            self.spec["gain"] = ((my_pos - 1, surname(ahead["nom"])), t, e, tpl)
            texts.append((t, e))
        if behind:
            t, e, tpl = self.phrases.pick_tpl("loss1", self.gentle(), False, p=my_pos + 1, n=surname(behind["nom"]))
            self.spec["loss"] = ((my_pos + 1, surname(behind["nom"])), t, e, tpl)
            texts.append((t, e))
        self.voice.prewarm(texts)

    def detect_gaps(self, now, ahead, behind):
        valid = lambda: self.phase == "course"
        # course longue : une longue bagarre avec la meme voiture n'est pas commentee toutes les 45 s pendant 4 h
        cd = 120 if self.long_race(self.laps_total_cur) else 45
        if behind and behind["_gap"] is not None and behind.get("_trend") is not None:
            if behind["_gap"] < 0.4 and behind["_trend"] < -0.2 and self.cool(f"threat{behind['_idx']}", cd):
                self.say_cat("threat_close", 1, "gap", valid, n=surname(behind["nom"]))
            elif behind["_gap"] < 1.0 and behind["_trend"] < -0.4 and self.cool(f"threat{behind['_idx']}", cd):
                self.say_cat("threat", 1, "gap", valid, n=surname(behind["nom"]), g=say_gap(behind["_gap"]))
        if ahead and ahead["_gap"] is not None and ahead.get("_trend") is not None:
            if ahead["_gap"] < 0.4 and ahead["_trend"] < -0.2 and self.cool(f"chase{ahead['_idx']}", cd):
                self.say_cat("chase_close", 1, "gap", valid, n=surname(ahead["nom"]))
            elif ahead["_gap"] < 1.5 and ahead["_trend"] < -0.4 and self.cool(f"chase{ahead['_idx']}", cd):
                self.say_cat("chase", 1, "gap", valid, n=surname(ahead["nom"]), g=say_gap(ahead["_gap"]))
            elif ahead["_trend"] > 0.8 and ahead["_gap"] < 5 and self.cool(f"escape{ahead['_idx']}", cd * 2):
                self.say_cat("escape", 2, "gap", valid, n=surname(ahead["nom"]), g=say_gap(ahead["_gap"]))

    # ---------------------------------------------------------------- tour, carburant, strategie
    def lap_done(self, g, p, s, race, my_pos, my_lap, ahead, behind, laps_total, laps_left, best_other):
        lap_ms, best = g.iLastTime, g.iBestTime
        invalid, self.lap_invalid = self.lap_invalid, False
        pit_lap, self.lap_pit = self.lap_pit, bool(g.isInPitLane or g.isInPit)
        prev_best = self.best_ms
        prev_lap = self.lap_times[-1] if self.lap_times else None
        self.lap_times.append(lap_ms)
        del self.lap_times[:-500]
        valid_lap = lap_ms > 0 and not invalid
        secs, best_secs = self.finish_sectors(lap_ms, valid_lap and not pit_lap)
        if valid_lap and not pit_lap and (self.best_ms is None or lap_ms < self.best_ms):
            self.best_ms = lap_ms
        clean = valid_lap and not pit_lap and self.phase == "course"
        if clean:
            self.clean_laps.append(lap_ms)
            del self.clean_laps[:-60]
            self.stint["clean"].append(lap_ms)
            del self.stint["clean"][:-200]
        self.fuel.lap_done(my_lap, p.fuel, lap_ms, first_race_lap=(race and my_lap == 1))
        self.tyres.lap_done(my_lap, list(p.tyreWear), lap_ms, clean)
        self.event(f"tour {my_lap} en {fmt_lap(lap_ms)}, P{my_pos}" + (" (invalide)" if invalid else "")
                   + (" (passage aux stands)" if pit_lap else ""))
        self.remember(g, s)
        self.braking_lap_done()
        if clean:
            self.lap_clock.append((time.time(), lap_ms, my_lap))
        self.weekend_memory(lap_ms, valid_lap and not pit_lap, my_pos, secs, g)
        if self.phase != "fini":
            self.check_followups_lap(my_lap)
        if race and self.phase not in ("abandon", "fini", "attente") and self.started:
            self.driver_plan_calls(my_lap)
        if self.reminders and self.phase != "fini":
            self.check_reminders(my_lap)
        if (race and self.started and self.phase not in ("abandon", "fini", "attente")
                and ((laps_total and my_lap >= laps_total) or (self.expired_at and self.leader_done))):
            self.finish(my_pos, best, ahead, behind, my_lap)
            return
        if self.phase in ("incident", "reprise", "abandon", "fini"):
            return
        if race:
            self.race_lap(g, p, s, my_pos, my_lap, ahead, behind, laps_total, laps_left, best_other,
                          lap_ms, valid_lap, pit_lap, prev_best, prev_lap)
        else:
            self.session_lap(g, p, my_pos, lap_ms, valid_lap, invalid, pit_lap, prev_best, secs, best_secs, best_other)

    def _frags(self):
        frags, emo = [], []

        def add(cat, **kw):
            if self.cat_ignored(cat):
                return
            t, e = self.phrases.pick(cat, gentle=self.gentle(), **kw)
            frags.append(t)
            emo.append(e)
        return frags, emo, add

    def long_race(self, laps_total):
        return bool((laps_total and laps_total >= 25) or (self.race_total_ms and self.race_total_ms >= 40 * 60000))

    def race_lap(self, g, p, s, my_pos, my_lap, ahead, behind, laps_total, laps_left, best_other,
                 lap_ms, valid_lap, pit_lap, prev_best, prev_lap):
        frags, emos, add = self._frags()
        long_race = self.long_race(laps_total)
        is_pb = valid_lap and prev_best is not None and lap_ms < prev_best
        if my_pos == 1:
            self.led_laps += 1
        self.worst_pos = max(self.worst_pos or my_pos, my_pos)
        quiet_last = False
        if laps_left == 1 or (self.expired_at and not self.leader_done):
            self.last_lap_start_pos = my_pos
            ga = ahead["_gap"] if ahead and ahead.get("_gap") is not None else None
            gb = behind["_gap"] if behind and behind.get("_gap") is not None else None
            if my_pos == 1 and gb is not None and gb < 1.2:
                add("last_lap_lead_close", n=surname(behind["nom"]), g=say_gap(gb))
            elif my_pos == 1 and gb is not None and gb < 30:
                add("last_lap_lead", g=say_gap(gb))
            elif ga is not None and ga < 1.5:
                add("last_lap_attack", n=surname(ahead["nom"]), g=say_gap(ga))
            elif gb is not None and gb < 1.0:
                add("last_lap_defend", n=surname(behind["nom"]), g=say_gap(gb))
            elif self.expired_at and time.time() - self.expired_at < 90:
                quiet_last = True                 # « le temps est ecoule : dernier tour » vient d'etre dit : pas de doublon
            else:
                add("last_lap")
        if valid_lap and len(self.lap_times) > 1:
            if is_pb and best_other and lap_ms < best_other[0]:
                add("fastest_overall", t=say_lap(lap_ms))
            elif is_pb and lap_ms < prev_best - 500:
                add("exceptional", t=say_lap(lap_ms), delta=say_gap((prev_best - lap_ms) / 1000))
            elif is_pb:
                add("pb", t=say_lap(lap_ms))
            elif prev_lap and prev_lap > 0 and lap_ms > prev_lap + 1500 and not pit_lap:
                add("slow_lap", delta=say_gap((lap_ms - prev_lap) / 1000))
        # course au temps : temps restant (heures puis dernieres minutes) et mi-course
        left, time_frag = g.sessionTimeLeft, False
        if self.timed_race and self.race_total_ms and left > 0 and not self.expired_at:
            if not self.mid_said and self.race_total_ms >= 20 * 60000 and left <= self.race_total_ms / 2:
                self.mid_said, time_frag = True, True
                self.time_said.update(m for m in RACE_TIME_CALLS if m * 60000 >= left)
                add("mid_race", p=my_pos)
            else:
                due = [m for m in RACE_TIME_CALLS if left <= m * 60000 < self.race_total_ms - 5 * 60000 and m not in self.time_said]
                if due and self.hourly_on() and min(due) >= 60:
                    self.time_said.update(x for x in RACE_TIME_CALLS if x >= min(due))     # dit dans le bilan horaire
                    due = []
                if due:
                    m = min(due)
                    self.time_said.update(x for x in RACE_TIME_CALLS if x >= m)
                    add("time_left", s=say_dur(m))
                    time_frag = True
        if laps_total and not self.mid_said and laps_total >= 4 and my_lap == laps_total // 2:
            self.mid_said = True
            add("mid_race", p=my_pos)
        elif self.start_pos and self.start_pos - my_pos >= 3 and my_lap - self.last_progress_lap >= (8 if long_race else 2):
            self.last_progress_lap = my_lap
            k = self.start_pos - my_pos
            add("progress", k=k, kp=kp(k), p=my_pos)
        elif not long_race or (my_lap - self.last_routine_lap >= 3 and not time_frag):
            # course longue : la position seule n'est rappelee qu'un tour sur trois (pas de « P5 » a chaque tour pendant 4 h)
            self.last_routine_lap = my_lap
            add("pos_same", p=my_pos)

        def gap_news(side, r):
            if not long_race:
                return True
            last = self.last_gap_said.get(side)
            fresh = not last or last[0] != r["_idx"] or abs(last[1] - r["_gap"]) >= 0.3 or my_lap - last[2] >= 3
            if fresh:
                self.last_gap_said[side] = (r["_idx"], r["_gap"], my_lap)
            return fresh

        if ahead and ahead["_gap"] is not None and ahead["_gap"] < 3:
            if gap_news("ahead", ahead):
                add("ahead_frag", n=surname(ahead["nom"]), g=say_gap(ahead["_gap"]))
        elif behind and behind["_gap"] is not None and behind["_gap"] < 1.5:
            if gap_news("behind", behind):
                add("behind_frag", n=surname(behind["nom"]), g=say_gap(behind["_gap"]))
        elif laps_left and laps_left in (2, 3):
            add("laps_left", l=laps_txt(laps_left))
        elif my_lap - self.last_strategy_lap >= (6 if long_race else 3):
            self.last_strategy_lap = my_lap
            ga = ahead["_gap"] if ahead and ahead["_gap"] is not None else 99
            gb = behind["_gap"] if behind and behind["_gap"] is not None else 99
            if ga < 2.0:
                add("push")
            elif ga > 4 and gb > 4:
                add("manage")
        if len(frags) < 3 and long_race and not (laps_left and laps_left <= 3):
            self.pace_frag(add, my_lap, ahead, behind)
        if long_race and self.phase == "course" and not pit_lap:
            self.undercut_check(ahead)
        is_last = laps_left == 1 or (self.expired_at and not self.leader_done)
        msg = "" if quiet_last else " ".join(frags[:1] if (is_last and frags) else frags[:3])   # dernier tour : la phrase du moment
        if msg:
            last = laps_left == 1 or bool(self.expired_at)
            self.voice.say(msg, 1 if last else 2, kind="lap:last" if last else "lap", emotion=emos[0] if emos else "neutre",
                           valid=lambda: self.phase == "course", topic=TOPIC["lap"])
        if long_race:
            self.traffic_calls(my_lap, self.cars_cur)
        self.strategy(g, p, s, my_pos, ahead, behind, laps_left)
        self.human_lap(time.time(), g, my_pos, my_lap, ahead, behind, laps_left, long_race)

    def session_lap(self, g, p, my_pos, lap_ms, valid_lap, invalid, pit_lap, prev_best, secs, best_secs, best_other):
        """Essais et qualification : chrono, secteur ou part le temps, ecart a la pole, regularite, conso."""
        frags, emos, add = self._frags()
        quali = g.session == 1
        in_pit_now = bool(g.isInPitLane or g.isInPit)
        if self.expired_at and quali:
            self.phase = "fini"
            if self.best_ms:
                add("quali_end", p=my_pos, t=say_lap(self.best_ms))
        elif pit_lap:
            # tour de sortie ou de rentree : chrono sans interet
            if quali and not in_pit_now:
                self.q_push = True
                add("quali_push")
            if in_pit_now:
                self.q_push = False
        elif invalid:
            add("lap_invalid")
        elif valid_lap:
            first = prev_best is None
            is_pb = first or lap_ms < prev_best
            loss = None if is_pb else self.sector_loss(secs, best_secs)
            if quali:
                if not first and lap_ms < prev_best - 500:
                    add("exceptional", t=say_lap(lap_ms), delta=say_gap((prev_best - lap_ms) / 1000))
                elif is_pb:
                    add("quali_lap", t=say_lap(lap_ms), p=my_pos)
                else:
                    add("lap_time", t=say_lap(lap_ms))
                if is_pb and best_other:
                    if lap_ms < best_other[0]:
                        add("quali_pole")
                    else:
                        add("quali_gap_pole", g=say_gap((lap_ms - best_other[0]) / 1000), n=surname(best_other[1]))
                elif loss:
                    add("sector_loss", k=loss[0], g=say_gap(loss[1]))
                if not in_pit_now and max(p.tyreCoreTemperature) > 100 and self.cool("q_cooldown", 240):
                    add("quali_cooldown")
            else:
                if not first and lap_ms < prev_best - 500:
                    add("exceptional", t=say_lap(lap_ms), delta=say_gap((prev_best - lap_ms) / 1000))
                elif is_pb and not first:
                    add("pb", t=say_lap(lap_ms))
                else:
                    add("lap_time", t=say_lap(lap_ms))
                if loss:
                    add("sector_loss", k=loss[0], g=say_gap(loss[1]))
                self.run_laps.append(lap_ms)
                if len(self.run_laps) % 5 == 0:
                    spread = (max(self.run_laps[-5:]) - min(self.run_laps[-5:])) / 1000
                    if spread <= 0.6:
                        add("consistency_praise")
                    else:
                        add("consistency_spread", k=5, g=say_gap(spread))
                best = self.sec["best"]
                if len(frags) < 3 and best and all(best) and self.best_ms and sum(best) < self.best_ms - 300 \
                        and not is_pb and self.cool("ideal_lap", 420):
                    add("ideal_lap", t=say_lap(sum(best)), delta=say_gap((self.best_ms - sum(best)) / 1000))
            est = self.fuel_est or {}
            if not quali and len(frags) < 3 and est.get("tours_representatifs", 0) >= 3 and est.get("tours_par_plein") \
                    and self.once("practice_fuel"):
                add("practice_fuel", f=litres(est["conso_l_tour"]), l=laps_txt(int(est["tours_par_plein"])))
        msg = " ".join(frags[:3])
        if msg:
            self.voice.say(msg, 2, kind="lap", emotion=emos[0] if emos else "neutre",
                           valid=lambda: self.phase in ("course", "fini"), topic=TOPIC["lap"])

    def strategy(self, g, p, s, my_pos, ahead, behind, laps_left):
        """Analyse carburant / stands / adversaires a chaque tour : conclusions envoyees au coordinateur."""
        est = self.fuel_est
        n = est.get("tours_representatifs", 0)
        conf = 0.85 if n >= 3 else (0.65 if n >= 2 else 0.4)
        reco = est.get("reco")
        stint_mode = est.get("arrets_carburant") is not None          # reservoir connu : strategie en relais
        if reco in ("economiser", "economiser legerement") and est.get("economie_l_tour", 0) > 0.02:
            raison = (f"sinon il manque {litres(est['deficit_l'])} à l'arrivée" if est.get("deficit_l")
                      else f"la marge n'est que de {litres(max(0.0, est.get('ecart_l', 0)))}")
            eco = max(0.05, round(est["economie_l_tour"] * 20) / 20)    # arrondi : pas de nouvelle annonce pour 0,01 L
            self.coord.submit(A.Insight("strategie", "carburant", "carburant", f"economiser {fr_num(eco, 2)} L/tour",
                                        priority=1, confidence=conf, ttl=200, cat="fuel_save_target",
                                        kw={"eco": litres(eco), "raison": raison}, voice=self.cool("fuel_save_voice", 240),
                                        detail=f"objectif {est.get('objectif_l_tour')} L/tour, conso {est.get('conso_l_tour')} L/tour"))
        elif reco == "arret necessaire" and stint_mode:
            self.stint_calls(est, conf)
        elif reco == "arret necessaire":
            f5 = int(math.ceil(est["carburant_a_ajouter_l"] / 5.0) * 5)
            self.coord.submit(A.Insight("strategie", "carburant", "carburant", f"arret carburant environ {f5} L",
                                        priority=1, confidence=conf, ttl=300, cat="fuel_pit_needed",
                                        kw={"f": litres(est["carburant_a_ajouter_l"])}, voice=self.cool("fuel_pit_voice", 300)))
            self.propose_pit("carburant")
        elif reco == "continuer" and (n >= 2 or (stint_mode and self.pits.results)) and self.once("fuel_ok"):
            self.coord.submit(A.Insight("strategie", "carburant", "carburant", "carburant suffisant", priority=2, confidence=conf,
                                        ttl=600, cat="fuel_no_more_stop" if (stint_mode and self.pits.results) else "fuel_finish_ok",
                                        kw={"marge": litres(max(0.0, est.get("ecart_l", 0)))}))
        # arret obligatoire
        if s.pitWindowStart > 0 and not g.mandatoryPitDone:
            self.coord.submit(A.Insight("strategie", "obligatoire", "arret obligatoire", "arret obligatoire a faire", priority=1,
                                        confidence=0.95, ttl=400, cat="mandatory_pending"))
        # projection face a un adversaire qui n'a pas encore fait son arret
        my_stops = len(self.pits.results)
        for r, is_ahead in ((ahead, True), (behind, False)):
            if not r or my_stops == 0:
                continue
            idx = r["_idx"]
            proj = self.oppa.projection(r["nom"], r["_gap"], is_ahead, self.tel.opp.pit[idx]["stops"], my_stops,
                                        s.pitWindowStart > 0 and not bool(g.mandatoryPitDone), (self.median_lap_ms() or 0) / 1000 or None,
                                        self.oppa.pace(idx))
            if not proj:
                continue
            voice = proj["certitude"] >= 0.5 and self.cool(f"projv{idx}", 240)
            self.coord.submit(A.Insight("strategie", f"proj{idx}", f"projection {r['nom']}", proj["conclusion"], priority=2,
                                        confidence=proj["certitude"], ttl=120, cat="opp_projection",
                                        kw={"n": surname(r["nom"]), "concl": proj["conclusion"]}, voice=voice, detail=proj))
            if voice and is_ahead and proj.get("ecart_projete_s", 0) < -2 and r["_gap"] is not None and r["_gap"] < 1.5:
                self.coord.submit(A.Insight("strategie", f"preserve{idx}", "attaque ou preservation",
                                            "preserver plutot qu'attaquer", priority=1, confidence=proj["certitude"], ttl=120,
                                            cat="preserve_car", kw={"raison": f"{surname(r['nom'])} doit encore s'arrêter, ça te "
                                                                              f"ramènerait devant d'environ {fr_num(-proj['ecart_projete_s'])} s"}))
        w = self.weather.state(time.time())
        ev = w.get("evolution_piste_10min_c")
        if ev is not None and abs(ev) >= 3 and self.cool("weather", 600):
            self.coord.submit(A.Insight("meteo", "piste", "temperature piste", f"piste {'+' if ev > 0 else ''}{ev} C",
                                        priority=2, confidence=0.9, ttl=300,
                                        cat="weather_track_warmer" if ev > 0 else "weather_track_cooler",
                                        kw={"t": f"{fr_num(abs(ev), 0)} degrés"}))

    def stint_calls(self, est, conf):
        """Course longue (reservoir connu) : plan des relais une fois par relais, puis appel au box 3 tours avant et au
        dernier tour possible. Le plan d'arret reste a jour en silence pour les questions du pilote."""
        k, box_in = est.get("arrets_carburant") or 0, est.get("tours_avant_arret")
        stint = len(self.pits.results)
        if not k or box_in is None:
            return
        dp = self.driver_plan
        todo = [n for n in dp["laps"] if n not in dp["done"] and n > self.last_laps] if dp else []
        if todo:
            # le pilote a son plan : Jona l'appelle a ses tours (driver_plan_calls) et verifie seulement que le carburant tient
            if box_in <= 0 and self.once(f"fuel_crit{stint}"):
                self.say_cat("fuel_critical", 0, "pit:box", f=litres(est.get("carburant_l", 0)))
            elif (conf >= 0.6 or est.get("source_prior")) and self.last_laps + box_in < todo[0] and self.once(f"dplan_fuel{todo[0]}"):
                new = self.last_laps + max(1, box_in)
                dp["laps"] = sorted((set(dp["laps"]) - {todo[0]}) | {new})
                self.event(f"plan pilote : carburant insuffisant, arret avance du tour {todo[0]} au tour {new}")
                self.voice.say(f"Attention, au rythme actuel tu ne tiens pas jusqu'au tour {todo[0]} : j'avance ton arrêt au "
                               f"tour {new}.", 1, kind="pit:box", emotion="ferme", topic=TOPIC["pit"])
                self.driver_plan_calls(self.last_laps)
            return
        if conf < 0.6 and not est.get("source_prior"):
            self.propose_pit("carburant", announce=False)
            return
        if box_in >= 4 and self.once(f"stint_plan{stint}"):
            cat = "fuel_stint_plan" if stint == 0 else ("fuel_stint_last" if k == 1 else "fuel_stint_left")
            self.coord.submit(A.Insight("strategie", "relais", "relais carburant",
                                        f"{k} arret(s) carburant, le prochain au plus tard dans {box_in} tours", priority=2,
                                        confidence=conf, ttl=600, cat=cat, kw={"k": k, "l": laps_txt(box_in)}))
        self.propose_pit("carburant", announce=False)
        if not self.pits.plan:
            return
        txt = plan_text(self.pits.plan, self.state.get("telemetrie", {}).get("carburant_l"), self.pits.fuel_semantics)
        if box_in <= 0 and self.once(f"fuel_crit{stint}"):
            self.say_cat("fuel_critical", 0, "pit:box", f=litres(est.get("carburant_l", 0)))
        elif box_in == 1 and self.once(f"box_now{stint}"):
            self.event(f"appel au box : {txt}")
            self.say_cat("box_now", 1, "pit:box", plan=txt)
        elif 2 <= box_in <= 3 and self.once(f"box_soon{stint}"):
            self.say_cat("box_soon", 1, "pit:box", l=laps_txt(box_in), plan=txt)
            if self.once("pit_cannot_apply"):
                self.say_cat("pit_cannot_apply", 2, "pit")

    def propose_pit(self, why, announce=True):
        if self.pits.plan and self.pits.plan.get("manuel"):
            return
        if self.in_pitlane:
            return                              # arret en cours : le plan saisi avant l'entree ne change plus
        dp = self.driver_plan
        if dp and any(n not in dp["done"] and n > self.last_laps for n in dp["laps"]):
            announce = False                    # le pilote a annonce son plan : pas de plan concurrent a la radio
        wear = list(self.state.get("telemetrie", {}).get("pneus", {}).get("usure_brute") or []) \
            if isinstance(self.state.get("telemetrie", {}).get("pneus", {}).get("usure_brute"), list) else None
        wear_pct = round(min(wear)) if wear else None
        plan = self.pits.propose(self.fuel_est, self.car_rep, wear_pct, tyre_advice=self.tyre_report())
        if not plan:
            return
        changed = self.pits.set(plan, manual=False)
        if changed:
            fuel_now = self.state.get("telemetrie", {}).get("carburant_l")
            txt = plan_text(self.pits.plan, fuel_now, self.pits.fuel_semantics)
            self.coord.submit(A.Insight("stands", "plan", "plan d'arret", txt, priority=1, confidence=0.8, ttl=900, cat="pit_plan",
                                        kw={"plan": txt}, detail=plan, voice=announce))
            if announce and self.once("pit_cannot_apply"):
                self.say_cat("pit_cannot_apply", 2, "pit")

    def finish(self, my_pos, best, ahead=None, behind=None, my_lap=None):
        self.phase = "fini"
        sp = self.start_pos
        if my_pos == 1:
            self.led_laps += 1                        # le dernier tour, mene jusqu'au damier
        f = self.race_facts(my_pos, best, ahead, behind, my_lap)
        self.event(f"arrivee : P{my_pos} (depart P{sp})")
        dur = f["duree_min"] or 0
        gb, ga, llp, lt, laps = f["ecart_derriere_s"], f["ecart_devant_s"], self.last_lap_start_pos, self.lead_taken, f["tours"] or 0
        if my_pos == 1:
            mood = "win"
            if lt and laps and lt["lap"] >= laps - 1 and sp != 1:
                cat, kw = "win_last_lap", {}
            elif gb is not None and gb < 1.0:
                cat, kw = "win_close", {"g": say_gap(gb)}
            elif sp and sp >= 5:
                cat, kw = "win_comeback", {"sp": sp}
            elif dur >= 90:
                cat, kw = "win_long", {"h": dur_txt(dur)}
            else:
                cat, kw = "finish_win", {}
        elif my_pos <= 3:
            mood = "podium"
            if my_pos == 2 and ga is not None and ga < 1.0:
                cat, kw = "podium_close", {"g": say_gap(ga)}
            elif llp and llp > my_pos:
                cat, kw = "finish_gained_last", {"p": my_pos, "kp": kp(llp - my_pos)}
            else:
                cat, kw = "finish_podium", {"p": my_pos}
        elif llp and my_pos > llp:
            mood, cat, kw = "bad", "finish_lost_last", {"p": my_pos}
        elif llp and my_pos < llp:
            mood, cat, kw = "good", "finish_gained_last", {"p": my_pos, "kp": kp(llp - my_pos)}
        elif self.car_rep.get("niveau", 0) >= 2:
            mood, cat, kw = "good", "finish_damaged", {"p": my_pos}
        elif sp and sp - my_pos >= 2:
            mood, cat, kw = "good", "finish_gain", {"p": my_pos, "k": sp - my_pos, "kp": kp(sp - my_pos)}
        elif sp and my_pos - sp >= 2:
            mood, cat, kw = "bad", "finish_loss", {"p": my_pos, "k": my_pos - sp, "kp": kp(my_pos - sp)}
        elif my_pos <= 10:
            mood, cat, kw = "good", "finish_top10", {"p": my_pos}
        else:
            mood, cat, kw = "neutral", "finish_other", {"p": my_pos}
        self.voice.purge(SECONDARY)
        self.say_cat(cat, 1, "info:end", **kw)
        story = self.story_line(f, mood, said_duration=(cat == "win_long"))
        if story:
            self.voice.say(story, 1, kind="info:end", emotion=RESULT_EMO[mood])
        self.race_result = dict(f, resultat=mood)
        self.save_last_race(f, abandon=False)
        self.pool.submit(lambda: self.debrief_ai(mood, f, wait=8.0))

    # ---------------------------------------------------------------- moments forts : faits, abandon
    def race_facts(self, my_pos, best=None, ahead=None, behind=None, my_lap=None):
        """Les faits de la course (mesures) sur lesquels Jona reagit : rien d'autre n'est dit."""
        dur = (time.time() - self.start_time) / 60.0 if (self.started and self.start_time) else None
        best = best or self.best_ms
        bo = self.best_other_cur
        laps = my_lap if my_lap is not None else max(0, self.last_laps)
        return {"position": my_pos, "depart": self.start_pos, "tours": laps, "duree_min": round(dur) if dur else None,
                "arrets": len(self.pits.results), "incidents": len(self.incident_times),
                "meilleur_tour": fmt_lap(best) if best and best > 0 else None,
                "meilleur_tour_de_la_course": bool(best and best > 0 and bo and best < bo[0]),
                "tours_en_tete": self.led_laps, "prise_de_tete_tour": (self.lead_taken or {}).get("lap"),
                "pire_position": self.worst_pos,
                "ecart_derriere_s": behind["_gap"] if behind and behind.get("_gap") is not None else None,
                "nom_derriere": surname(behind["nom"]) if behind else None,
                "ecart_devant_s": ahead["_gap"] if ahead and ahead.get("_gap") is not None else None,
                "nom_devant": surname(ahead["nom"]) if ahead else None,
                "position_au_debut_du_dernier_tour": self.last_lap_start_pos,
                "degats_voiture": self.car_rep.get("niveau_txt") if self.car_rep.get("niveau", 0) >= 2 else None}

    def story_line(self, f, mood, said_duration=False):
        """Une phrase de faits apres la reaction a chaud : « Parti P11, 12 tours en tete, 3 arrets et le meilleur tour. »"""
        parts, sp, pos, worst = [], f["depart"], f["position"], f["pire_position"]
        if mood in ("win", "podium", "good"):
            if sp and sp != pos:
                parts.append(f"parti P{sp}")
            if worst and worst - pos >= 3 and worst != sp:
                parts.append(f"remonté depuis P{worst}")
            led, laps = f["tours_en_tete"], f["tours"]
            if mood == "win" and led:
                parts.append("en tête de bout en bout" if sp == 1 and laps and led >= laps
                             else f"{led} tour{'s' if led > 1 else ''} en tête")
            if f["duree_min"] and f["duree_min"] >= 60 and not said_duration:
                parts.append(f"{dur_txt(f['duree_min'])} de course")
            if f["arrets"]:
                parts.append(f"{f['arrets']} arrêt{'s' if f['arrets'] > 1 else ''}")
            if f["meilleur_tour_de_la_course"]:
                parts.append("le meilleur tour de la course")
        else:
            if f["meilleur_tour_de_la_course"]:
                parts.append("tu as quand même signé le meilleur tour de la course")
            elif worst and worst - pos >= 3:
                parts.append(f"tu étais remonté depuis P{worst}")
            if f["duree_min"] and f["duree_min"] >= 90:
                parts.append(f"tu l'as amenée au bout après {dur_txt(f['duree_min'])}, ce n'est pas rien")
        if not parts:
            return None
        txt = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " et " + parts[-1]
        return txt[0].upper() + txt[1:] + "."

    def where_txt(self, f):
        if not f.get("position"):
            return ""
        d = f.get("duree_min")
        when = f"après {dur_txt(d)} de course" if d and d >= 10 else (f"après {f['tours']} tours" if f.get("tours") else "")
        return f"Tu étais P{f['position']}" + (f" {when}" if when else "") + "."

    def remaining_txt(self):
        laps_left, left_ms = self.left_info
        if left_ms:
            m = left_ms / 60000.0
            return "il reste " + (dur_txt(m) if m >= 1 else "moins d'une minute")
        if laps_left:
            return f"encore {laps_left} tour{'s' if laps_left > 1 else ''}"
        return ""

    def abandon_eval(self):
        """Avant d'accepter un abandon : ce que montre la voiture, ta place et ce qu'il reste (comme un humain qui verifie)."""
        pos = (self.state.get("pilote") or {}).get("position")
        lvl = self.car_rep.get("niveau", 0)
        el = ", ".join(self.car_rep.get("elements") or [])
        if lvl >= 4:
            car = "Les dégâts sont très lourds, je comprends."
        elif lvl >= 2:
            car = (f"La voiture est touchée ({el or 'dégâts mesurés'}), mais elle roule encore : un arrêt pour réparer est possible.")
        else:
            car = "Attends, je ne vois rien de grave sur la voiture."
        rem = self.remaining_txt()
        where = (f" Tu es P{pos}" + (f", {rem}" if rem else "") + ".") if pos else ""
        return car + where, lvl

    def abandon_command(self, question, low, question_like):
        """« J'abandonne », « est-ce que je dois abandonner ? », « finalement je continue »."""
        if not (self.is_race and self.started) or self.phase in ("fini", "attente"):
            return False
        now = time.time()
        if CONTINUE_RX.search(low):
            if self.phase == "abandon" and not (self.race_result or {}).get("course_quittee"):
                pos = (self.state.get("pilote") or {}).get("position")
                self.back_to_race(pos)
                self.race_result, self.abandon_moving = None, None
                self.event("le pilote reprend la course apres l'abandon")
                t, e = self.phrases.pick("continue_back")
                return self.reply(question, t, e)
            if self.abandon_ask and now - self.abandon_ask < 180:
                self.abandon_ask = None
                t, e = self.phrases.pick("continue_back")
                return self.reply(question, t, e)
            return False
        if not ABANDON_RX.search(low):
            return False
        if self.phase == "abandon":
            return self.reply(question, "C'est noté, on s'est arrêtés là. Rentre tranquillement.", "calme")
        confirm = self.abandon_ask is not None and now - self.abandon_ask < 180
        ev, lvl = self.abandon_eval()
        if question_like and not confirm:
            self.abandon_ask = now
            return self.reply(question, ev + " C'est toi qui décides : si tu arrêtes, dis-moi « j'abandonne ».", "calme")
        if confirm or lvl >= 4:
            return self.accept_abandon(question)
        self.abandon_ask = now
        if lvl >= 2:
            ask = " Tu veux rentrer réparer, ou on arrête ? Redis « j'abandonne » et c'est acté."
        else:
            ask = " Si c'est toi qui ne te sens pas bien, on arrête, pas de souci. Tu es sûr ? Redis « j'abandonne » et c'est acté."
        return self.reply(question, ev + ask, "calme")

    def accept_abandon(self, question=None, why="pilote"):
        pos = (self.state.get("pilote") or {}).get("position")
        self.phase, self.abandon_ask, self.abandon_moving = "abandon", None, None
        if self.inc:
            self.inc["retired"] = True
        self.voice.purge(SECONDARY)
        self.event(f"abandon ({'demande du pilote' if why == 'pilote' else 'voiture immobilisee'})" + (f" en P{pos}" if pos else ""))
        f = self.race_facts(pos)
        self.race_result = dict(f, resultat="abandon")
        t1, _ = self.phrases.pick("retire_accept" if why == "pilote" else "retire_self")
        t2, _ = self.phrases.pick("retire_support")
        text = " ".join(x for x in (t1, self.where_txt(f), t2) if x)
        if question is not None:
            self.reply(question, text, "calme")
        else:
            self.voice.say(text, 1, kind="info:end", emotion="calme")
        self.save_last_race(f, abandon=True)
        self.pool.submit(lambda: self.debrief_ai("abandon", f, wait=25.0))
        return True

    def race_left(self):
        """Le jeu s'est ferme en pleine course (course quittee ou plantage) : Jona le dit, sans supposer laquelle."""
        pos = (self.state.get("pilote") or {}).get("position")
        f = self.race_facts(pos)
        self.phase = "abandon"
        self.race_result = dict(f, resultat="abandon", course_quittee=True)
        self.event("course quittee : le jeu s'est ferme pendant la course")
        w = self.where_txt(f)
        self.voice.say("Je n'ai plus la course : tu l'as quittée, ou le jeu s'est fermé." + (f" {w}" if w else ""), 1,
                       kind="info:end", emotion="calme")
        self.save_last_race(f, abandon=True)

    def save_last_race(self, f, abandon):
        if not self.mem_key:
            return
        self.mem.put(self.mem_key, derniere_course={"jour": datetime.date.today().isoformat(), "position": f.get("position"),
                                                    "depart": f.get("depart"), "tours": f.get("tours"),
                                                    "meilleur_tour": f.get("meilleur_tour"), "arrets": f.get("arrets"),
                                                    "abandon": abandon})

    def debrief_ai(self, mood, facts, wait=8.0):
        """Le debrief, une fois la ligne passee (ou l'abandon digere) : ton selon le resultat, faits reels seulement."""
        if not self.ai:
            return
        time.sleep(wait)
        cats = {"win": ("debrief_positive",), "podium": ("debrief_positive",), "bad": ("debrief_negative", "debrief_mixed"),
                "abandon": ("debrief_negative",)}.get(mood, ("debrief_positive", "debrief_mixed"))
        ex = " / ".join(self.phrases.sample(5, cats=cats))
        st = self.snapshot()
        said = " / ".join(list(self.voice.said)[-3:]) if hasattr(self.voice, "said") else ""
        msgs = self.messages(st) + [{"role": "user", "content":
            "[Consigne interne] " + ("Le pilote a abandonne. " if mood == "abandon" else "La course est finie. ")
            + "Faits mesures (n'invente rien d'autre) : " + json.dumps(facts, ensure_ascii=False, default=str)
            + f". Evenements : {' | '.join(e for _, e in list(self.events)[-16:])}. "
            + "Debrief radio en deux ou trois phrases courtes, tutoiement, naturel. Ton : " + RESULT_TONE[mood]
            + (f" Tu viens deja de dire : « {said} » : ne le repete pas." if said else "") + f" Exemples de ton : {ex}"}]
        try:
            text = clean_text(self.ai.chat(msgs, max_tokens=110, temperature=0.9, timeout=6))
            self.voice.say(text, 2, kind="debrief", emotion=RESULT_EMO.get(mood, "complice"), style="explication")
        except Exception as e:
            log("debrief:", e)

    # ---------------------------------------------------------------- conversation
    def snapshot(self):
        with self.lock:
            return json.loads(json.dumps(self.state, default=str))

    def recent_events(self):
        now = time.time()
        return [f"il y a {int(now - t)} s : {e}" for (t, e) in list(self.events)[-15:] if now - t < 600]

    def persona(self, st):
        eng = (self.profile.get("engineer_name") or "Jona").strip()
        ctx = (self.profile.get("personal_context") or "").strip()
        game_name = st.get("pilote", {}).get("nom_dans_le_jeu", "")
        if not self.examples:
            self.examples = " / ".join(self.phrases.sample(10))
        examples = self.examples
        style = PH.STYLE
        return (
            f"Tu es {eng}, ingenieur de course a la radio d'un pilote de sim racing (Assetto Corsa). Vous etes complices : "
            "tu le tutoies, tu peux etre drole ou piquant, mais toujours dans son camp et concentre.\n"
            "STYLE RADIO : francais naturel d'ingenieur, phrases courtes, vocabulaire precis. Longueur selon "
            "situation.charge_pilotage : intense = 10 mots ; normale = une phrase de 20 mots ; calme = jusqu'a 3 phrases si "
            f"le pilote demande des details. Exclamation spontanee possible ({', '.join(style['spontanees'])}) mais l'info utile "
            "suit immediatement. Emotion proportionnee. Transitions breves et variees quand tu changes de sujet. "
            f"Acquittements : {', '.join(style['acquittements'])}.\n"
            f"Exemples du ton (ne les recopie pas) : {examples}.\n"
            "DONNEES : ta source prioritaire est la telemetrie du pilote (section telemetrie, voiture, carburant). Chaque donnee a "
            "un statut : une valeur 'indisponible' n'est JAMAIS zero. Distingue mesure, estimation et hypothese ; une hypothese "
            "se dit comme telle (probablement, on dirait). Ne cite une piece endommagee que si 'voiture.elements' la nomme. "
            "Pour les adversaires tu n'as que position, ecart, vitesse, position en piste, chronos et passages au stand : ni "
            "pedales, ni degats, ni carburant. Tu as les temps par secteur du PILOTE seulement (secteurs_pilote, mesures par "
            "toi) ; ceux des adversaires ne sont pas fournis : si on te les demande, dis-le sans inventer.\n"
            + self.session_guide(st) +
            "PLAINTES DU PILOTE (il a pile, il m'a ferme la porte, plus de puissance...) : appuie-toi sur 'analyse_recente', "
            "explique ce que les donnees permettent de conclure et ce qu'elles ne permettent pas ; ne confirme pas "
            "automatiquement son interpretation ni la responsabilite d'un adversaire.\n"
            "STRATEGIE : chaque consigne a une raison concrete et si possible un objectif chiffre ; explique le compromis "
            "(temps perdu maintenant contre benefice attendu). Les projections sont des hypotheses avec un niveau de confiance. "
            "Tu peux dire 'On me signale...' uniquement pour une information presente dans 'analyses_internes' ou les evenements.\n"
            "STANDS : tu ne peux PAS regler le menu des stands d'AC (aucune commande fiable). Tu prepares le plan (section "
            "stand), le pilote le saisit, et tu verifies apres l'arret. Ne pretends jamais avoir regle ou valide un arret.\n"
            "ENGAGEMENTS : ne promets que ce qui figure dans 'Consignes actives' : Jona applique automatiquement le plan d'arrets "
            "du pilote (appels au box, verification), le niveau de silence, les alertes ignorees et les rappels. Si le pilote "
            "donne une consigne qui n'y figure pas, ne dis jamais « je garde », « je note », « je te previens », « je me tais » ou "
            "« je n'en tiens plus compte » : donne-lui la phrase qui l'enregistre (« arrets aux tours 25 et 50, mediums, 80 "
            "litres », « silence », « parle moins », « ignore les positions », « rappelle-moi au tour 30 de ... »). Tu te "
            "souviens de ce que le pilote t'a dit (memoire du week-end) : sers-t'en.\n"
            "METEO : pas de prevision ni de pluie dans cette installation ; seulement les temperatures.\n"
            "Format : nombres a la francaise (1,4), positions en P9, pas de liste, pas d'emoji, rien entre crochets. Ta "
            "premiere phrase donne deja l'essentiel : elle part a la radio pendant que tu ecris la suite.\n"
            f"CONTEXTE PERSONNEL du pilote (relation uniquement, jamais une source de faits de course) : {ctx or 'non renseigne'}. "
            f"Nom dans le jeu : {game_name or 'inconnu'}."
        )

    def session_guide(self, st):
        sess = st.get("contexte_sportif", {}).get("session")
        if sess == "essais":
            return ("SESSION : ESSAIS LIBRES. But : apprendre et preparer la course. Parle chronos, regularite, secteur ou il "
                    "perd du temps (secteurs_pilote, tour_ideal), conso mesuree et autonomie d'un plein (preparation_course : "
                    "arrets selon la duree de course). Les positions ne sont pas un enjeu ici.\n")
        if sess == "qualification":
            return ("SESSION : QUALIFICATION. But : un tour rapide. Tour de sortie pour chauffer les pneus, puis tour lance. "
                    "Pendant un tour lance, 8 mots maximum sauf danger. Donne l'ecart a la pole (meilleur_tour_adversaires) et "
                    "le secteur ou il perd du temps. Pas de strategie carburant.\n")
        if sess == "course" and self.long_race(self.laps_total_cur):
            return ("SESSION : COURSE LONGUE (endurance). Relais et arrets comptent plus qu'un tour rapide : section carburant "
                    "(arrets_carburant, tours_avant_arret = tours a faire avant de rentrer, carburant_a_ajouter_l au prochain "
                    "arret) et pneus_relais (usure par tour, perte de chrono, conseil). Regularite, zero erreur, menager la "
                    "voiture. Parle moins mais au bon moment.\n")
        return "SESSION : COURSE.\n" if sess == "course" else ""

    def messages(self, st, analysis=None, skip=None):
        recent = list(self.voice.said)[-6:]
        msgs = [{"role": "system", "content": self.persona(st)},
                {"role": "system", "content": "Donnees de la course en direct : " + json.dumps(st, ensure_ascii=False, default=str)},
                {"role": "system", "content": "Evenements recents : " + (" | ".join(self.recent_events()) or "aucun")},
                {"role": "system", "content": "Tes dernieres phrases (ne les repete pas) : " + (" / ".join(recent) or "aucune")},
                {"role": "system", "content": "Consignes actives (Jona les applique vraiment) : "
                 + json.dumps(self.consignes(), ensure_ascii=False)},
                {"role": "system", "content": "Ce que le pilote t'a dit aujourd'hui (memoire gardee meme si Jona redemarre, du "
                 "plus ancien au plus recent ; tiens-en compte et ne lui fais pas repeter ; si c'est une consigne, seules les "
                 "consignes actives ci-dessus sont vraiment appliquees) : " + self.notes_for_ai(skip)},
                {"role": "system", "content": "Memoire du circuit (mesures de Jona, avec leur date ; ne rien inventer au-dela) : "
                 + json.dumps(self.memory_for_ai(), ensure_ascii=False)
                 + ". Suivis en cours (Jona reviendra de lui-meme vers le pilote quand la mesure aura change) : "
                 + (", ".join(self.followups) or "aucun")}]
        if self.race_result:
            msgs.append({"role": "system", "content": "Resultat de la course du pilote (mesure, deja annonce) : "
                         + json.dumps(self.race_result, ensure_ascii=False, default=str) + ". S'il en parle, reagis comme "
                         "un humain qui a vecu la course a cote de lui (joie, fierte, deception ou soutien selon le resultat), "
                         "avec ces faits seulement."})
        if analysis:
            msgs.append({"role": "system", "content": "analyse_recente (8 dernieres secondes) : " + json.dumps(analysis, ensure_ascii=False)})
        if self.music is not None:
            msgs.append({"role": "system", "content": "Musique (etat reel lu sur Spotify) : " + json.dumps(self.music.summary(), ensure_ascii=False)
                         + ". Tu ne lances, n'arretes et ne changes jamais la musique toi-meme : seules les commandes vocales "
                           "reconnues le font (« mets de la musique », « pause musique », « morceau suivant », « monte la "
                           "musique », « mets la musique a 40 »). Tu ne baisses jamais la musique de toi-meme. Ne pretends jamais avoir agi sur la musique ; n'invente aucun nom de playlist. "
                           "Si le pilote te demande ici une action sur la musique, c'est que sa phrase n'a pas ete comprise : "
                           "reponds seulement « Je n'ai pas compris pour la musique, redis « mets la playlist » et son nom. » "
                           "Ne dis jamais que tu n'as pas le controle de la musique ou que tu ne peux pas la changer : c'est faux, "
                           "tu la pilotes par ces commandes vocales."})
        return msgs

    def pit_command(self, low):
        """Commandes vocales sur le plan d'arret. Renvoie True si traitee."""
        plan = dict(self.pits.plan or {"carburant_a_ajouter_l": 0, "pneus": False, "reparer_carrosserie": False,
                                       "reparer_suspension": False, "reparer_moteur": False, "raisons": ["demande du pilote"]})
        changed = False
        if re.search(r"annule[a-z]* (l'|mon |le )?(arr[êe]t|plan)", low):
            self.pits.plan = None
            self.voice.say("Arrêt annulé, plus rien de prévu.", 3, kind="answer", emotion="neutre")
            return True
        m = re.search(r"(mets|ajoute|prends|remets|rajoute|pr[ée]vois)[a-z]* (\d{1,3}) ?(l\b|litre)", low)
        if m:
            plan["carburant_a_ajouter_l"], changed = int(m.group(2)), True
        if re.search(r"(pas de|sans|garde (les )?)pneus", low):
            plan["pneus"], changed = False, True
        elif re.search(r"(change|mets|prends|monte)[a-z]* (les |des |de nouveaux )?pneus|pneus neufs", low):
            plan["pneus"], changed = True, True
        for word, key in (("carrosserie", "reparer_carrosserie"), ("suspension", "reparer_suspension"), ("moteur", "reparer_moteur")):
            if re.search(r"r[ée]par[a-z]* .*" + word, low):
                plan[key], changed = True, True
            if re.search(r"(pas de|sans) r[ée]paration .*" + word, low):
                plan[key], changed = False, True
        if re.search(r"r[ée]par[a-z]* (tout|toute la voiture|l'enti[èe]ret[ée])", low):
            plan.update({"reparer_carrosserie": True, "reparer_suspension": True})
            changed = True
            if re.search(r"sauf (le )?moteur", low) is None:
                plan["reparer_moteur"] = True
        if re.search(r"(pr[ée]pare|planifie|programme|pr[ée]vois)[a-z]* (un |l'|mon |l')?arr[êe]t|pit[- ]?stop", low) and not changed:
            proposal = self.pits.propose(self.fuel_est, self.car_rep, None) or plan
            self.pits.set(proposal, manual=False)
            txt = plan_text(self.pits.plan, self.state.get("telemetrie", {}).get("carburant_l"), self.pits.fuel_semantics)
            t, e = self.phrases.pick("pit_plan", plan=txt)
            t2, _ = self.phrases.pick("pit_cannot_apply")
            self.voice.say(f"{t} {t2}", 3, kind="answer", emotion=e)
            return True
        if changed:
            self.pits.set(plan, manual=True)
            txt = plan_text(self.pits.plan, self.state.get("telemetrie", {}).get("carburant_l"), self.pits.fuel_semantics)
            t, e = self.phrases.pick("pit_manual_ack", plan=txt)
            extra = "" if self.once("cannot_apply_answer") is False else " " + self.phrases.pick("pit_cannot_apply")[0]
            self.voice.say(t + extra, 3, kind="answer", emotion=e)
            return True
        return False

    def answer(self, question, interrupted=None, t_detect=None, whole=False):
        low = question.lower()
        v = self.voice
        now = time.time()
        frag = self.frag
        if frag is not None and now - frag[0] < 8:
            self.frag = None
            question = frag[1].strip().rstrip(".,!?…") + " " + question.strip()[:1].lower() + question.strip()[1:]
            low = question.lower()
            log(f"phrase en deux morceaux recollee : {question}")
        elif not whole and len(low.split()) <= 6 and FRAG_END.search(low.strip()) and FRAG_VERB.search(low.strip()):
            mine = self.frag = [now, question]
            log(f"phrase coupee, j'attends la suite : {question}")

            def alone():
                time.sleep(6)
                if self.frag is mine:             # pas de suite : on traite le morceau tel quel
                    self.frag = None
                    self.answer(question, interrupted, t_detect, whole=True)
            self.pool.submit(alone)
            if hasattr(v, "answer_ready"):
                v.answer_ready()
            return
        try:
            if FRUSTRATION.search(low):
                self.frustration_t = time.time()
            note = None
            if not MUSIC_WORDS.search(low):
                note = {"t": time.time(), "lap": self.last_laps + 1 if self.last_laps >= 0 else 0, "s": self.sess_name,
                        "q": question.strip()[:200]}
                self.notes.append(note)
                self.register_followup(low)
            if self.command(question, low):
                return
            if self.music is not None and self.music_answer(question, t_detect):
                return
            # volume de MA voix (« parle plus fort ») : independant du volume de la musique (« monte la musique »)
            if re.search(r"(monte|augmente|baisse|diminue)[a-z]* (le )?(son|volume)|plus fort|moins fort", low) and not MUSIC_WORDS.search(low):
                up = not re.search(r"(baisse|diminue|moins fort)", low)
                vol = int(self.profile.get("volume"))
                amp = float(self.profile.get("amp_db"))
                if up and vol >= 100:
                    amp = min(6.0, amp + 2)
                elif up:
                    vol = min(100, vol + 20)
                elif amp > 0:
                    amp = max(0.0, amp - 2)
                else:
                    vol = max(10, vol - 20)
                self.profile.set("volume", vol)
                self.profile.set("amp_db", amp)
                self.profile.save()
                v.apply_volume()
                t, e = self.phrases.pick("volume")
                v.say(f"Ma voix : volume {vol} %, amplification {fr_num(amp, 0)} décibels. {t}", 3, kind="answer", emotion=e)
                return
            if self.pit_command(low):
                return
            t_ctx = time.time()
            st = self.snapshot()
            urgent = bool(URGENT.search(low)) or self.phase == "incident"
            my_spl = self.tel.hist.buf[-1].spl if self.tel.hist.buf else 0.0
            analysis = A.analyse_recente(time.time(), self.tel.hist, self.tel.opp, getattr(self, "rows", []), my_spl,
                                         self.track_len, self.car_rep,
                                         [f"{k} indisponible" for k, s in st.get("disponibilite_donnees", {}).items() if s == "indisponible"])
            msgs = self.messages(st, analysis, skip=note)
            if COMPLAINT.search(low):
                msgs.append({"role": "system", "content": "Le pilote se plaint d'un adversaire ou de sa voiture. Reponds avec ce que "
                             "montrent les donnees (chiffres de analyse_recente), dis clairement ce qu'elles ne permettent pas de "
                             "conclure, sans valider automatiquement sa version ni accuser l'adversaire."})
            if WEATHER_Q.search(low):
                msgs.append({"role": "system", "content": "Question meteo : precise qu'aucune prevision ni pluie n'est disponible ; "
                                                          "donne seulement les temperatures et leur evolution mesurees."})
            if interrupted and not urgent:
                msgs.append({"role": "system", "content":
                    f"Tu as ete coupe pendant : « {interrupted['text']} » (sujet : {interrupted['topic']}). Demande non urgente : "
                    f"si ce point reste utile, commence par une transition breve du type « Je termine sur {interrupted['topic']}, "
                    "puis je reponds. », termine-le en quelques mots, puis transition claire et reponse. Sinon reponds directement."})
            elif interrupted and urgent:
                msgs.append({"role": "system", "content":
                    f"Le pilote t'a coupe pendant « {interrupted['text']} ». Demande URGENTE : reponds immediatement, abandonne le "
                    "sujet precedent, ton ferme et clair. " + URGENT_RULE})
            elif urgent:
                msgs.append({"role": "system", "content": "Demande urgente : reponse immediate, ferme et claire, 15 mots max. " + URGENT_RULE})
            focus = [label for rx, label in FOCUS if rx.search(low)]
            if focus and not urgent:
                msgs.append({"role": "system", "content": "La question porte surtout sur : " + ", ".join(focus) + ". Cherche "
                             "d'abord dans ces donnees et donne les chiffres exacts qui repondent ; si une donnee est "
                             "indisponible, dis-le au lieu d'estimer au hasard."})
            for q, a in self.history:
                msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
            msgs.append({"role": "user", "content": question})
            max_tok = 60 if urgent else {"intense": 70, "normale": 120, "calme": 200}.get(self.load, 120) + (40 if interrupted else 0)
            emo = "ferme" if urgent else ("calme" if time.time() - self.frustration_t < 240 else "complice")
            style = "urgent" if urgent else ("explication" if self.load == "calme" and DETAIL_Q.search(low) else "consigne")
            pri = 0 if urgent else 3
            t_detect = t_detect or time.time()
            ctx_ms = int((time.time() - t_ctx) * 1000)
            if not (getattr(v, "streaming", None) is not None and hasattr(self.ai, "chat_stream")):
                text = self._answer_whole(msgs, max_tok)            # composants simplifies (tests)
                self.history.append((question, text))
                v.say(text, pri, kind="answer", emotion=emo, t_detect=t_detect, topic=TOPIC["answer"], style=style)
                return text
            src, meta = AnswerStream(), {"contexte_ms": ctx_ms}
            self.cur_src = src
            v.say("", pri, kind="answer", emotion=emo, t_detect=t_detect, topic=TOPIC["answer"], style=style, source=src, meta=meta)
            text = self._answer_stream(msgs, max_tok, urgent, t_detect, src, meta)
            if src.cancelled and not src.started:
                log(f"reponse annulee avant d'etre dite : {text}")
                return None
            self.history.append((question, text))
            log(f"reponse complete en {(time.time() - t_detect) * 1000:.0f} ms apres relache (urgent={urgent}, "
                f"reprise={'oui' if interrupted else 'non'}) : {text}")
            return text
        finally:
            v.answer_ready()
            if self.day_file:
                self.pool.submit(self.save_day)

    # ---------------------------------------------------------------- memoire du jour
    def notes_for_ai(self, skip=None):
        """Ce que le pilote a dit aujourd'hui, avec la session, le tour et l'heure, dans cet ordre de priorite :
        1. ce qu'il a demande de retenir (« c'est un bug », « n'oublie pas »...), meme tres ancien ;
        2. les 12 dernieres phrases (le fil de la conversation) ;
        3. tout ce qu'il a affirme (« je suis en mediums », « ma direction tire a gauche »), du plus recent au plus ancien ;
        4. ses questions plus anciennes.
        Taille bornee : la reponse ne ralentit pas en fin de course."""
        now = time.time()
        ns = [n for n in list(self.notes) if n is not skip]
        if not ns:
            return "rien"
        pinned = [n for n in ns if NOTE_PIN.search(n["q"])][-NOTES_PINNED:]
        recent = list(reversed(ns[-12:]))
        older = list(reversed(ns[:-12]))
        said = [n for n in older if not QUESTION_RX.search(n["q"].lower().strip())]
        asked = [n for n in older if QUESTION_RX.search(n["q"].lower().strip())][:NOTES_RECENT]

        def fmt(n):
            return f"[{n.get('s') or '?'}, tour {n.get('lap', 0)}, {ago_txt(now - n.get('t', now))}] {n['q']}"
        keep, seen, size = [], set(), 0
        for n in pinned + recent + said + asked:
            if id(n) in seen:
                continue
            line = fmt(n)
            if size + len(line) > NOTES_CHARS:
                break
            keep.append(n)
            seen.add(id(n))
            size += len(line) + 3
        keep.sort(key=lambda n: n.get("t", 0))
        hidden = len(ns) - len(keep)
        return (f"({hidden} phrases plus anciennes non montrees) " if hidden > 0 else "") + " | ".join(fmt(n) for n in keep)

    def day_state(self):
        return {"version": 1, "maj": time.time(), "circuit": self.mem_key or self.day_key,
                "silence": int(getattr(self.voice, "mute_level", 0) or 0), "ignores": sorted(self.ignored),
                "plan": self.driver_plan, "rappels": list(self.reminders),
                "phrases": list(self.notes), "echanges": [list(x) for x in list(self.history)]}

    def save_day(self):
        """Ecrit la memoire du jour quand elle a change (et toutes les 30 min pour dater la derniere utilisation)."""
        if not self.day_file:
            return
        with self.day_lock:
            try:
                d = self.day_state()
                sig = json.dumps({k: v for k, v in d.items() if k != "maj"}, ensure_ascii=False, sort_keys=True, default=str)
                if sig == self.day_sig and time.time() - self.day_written < 1800:
                    return
                tmp = self.day_file + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(d, f, ensure_ascii=False, indent=1, default=str)
                os.replace(tmp, self.day_file)
                self.day_sig, self.day_written = sig, time.time()
            except Exception as e:
                log("memoire du jour : sauvegarde impossible :", e)

    def load_day(self):
        """Au lancement : reprend ce que le pilote a dit aujourd'hui (consignes, plan, rappels, phrases, derniers echanges)."""
        if not self.day_file or not os.path.exists(self.day_file):
            return
        try:
            with open(self.day_file, encoding="utf-8") as f:
                d = json.load(f)
            age = time.time() - float(d.get("maj") or 0)
            if not 0 <= age <= DAY_KEEP_H * 3600:
                log(f"memoire du jour : derniere utilisation il y a {age / 3600:.1f} h, on repart de zero")
                return
            self.ignored = {k for k in d.get("ignores") or [] if k in IGNORE_LABELS}
            lvl = int(d.get("silence") or 0)
            if lvl in MUTE_LABELS and hasattr(self.voice, "mute_level"):
                self.voice.mute_level = lvl
            dp = d.get("plan")
            if isinstance(dp, dict) and isinstance(dp.get("laps"), list):
                if isinstance(dp.get("carburant"), list):
                    dp["carburant"] = tuple(dp["carburant"])
                dp.setdefault("done", [])
                self.driver_plan = dp
            self.reminders = [r for r in d.get("rappels") or [] if isinstance(r, dict) and r.get("text")]
            for n in (d.get("phrases") or [])[-300:]:
                if isinstance(n, dict) and n.get("q"):
                    self.notes.append(n)
            for qa in (d.get("echanges") or [])[-6:]:
                if isinstance(qa, list) and len(qa) == 2:
                    self.history.append((qa[0], qa[1]))
            self.day_key = d.get("circuit")
            self.day_restored = bool(self.notes or self.ignored or lvl or self.driver_plan or self.reminders)
            log(f"memoire du jour reprise ({age / 60:.0f} min) : {len(self.notes)} phrases, silence {lvl}, "
                f"ignores {sorted(self.ignored)}, plan {bool(self.driver_plan)}, {len(self.reminders)} rappels")
        except Exception as e:
            log("memoire du jour illisible, on repart de zero :", e)

    def restored_line(self, with_plan):
        """Une phrase, une seule fois apres un redemarrage : ce qui reste en vigueur."""
        if not self.day_restored:
            return None
        self.day_restored = False
        parts = []
        lvl = int(getattr(self.voice, "mute_level", 0) or 0)
        if lvl:
            parts.append(MUTE_SAY.get(lvl, "silence"))
        if self.ignored:
            parts.append("alertes coupées : " + join_fr([IGNORE_LABELS[k] for k in sorted(self.ignored)]))
        dp = self.driver_plan
        todo = [n for n in dp["laps"] if n not in dp["done"] and n > self.last_laps] if dp else []
        if with_plan and todo:
            parts.append(f"ton plan : arrêt{'s' if len(todo) > 1 else ''} au{'x' if len(todo) > 1 else ''} tour"
                         f"{'s' if len(todo) > 1 else ''} {join_fr(todo)}")
        if self.reminders:
            k = len(self.reminders)
            parts.append(f"{k} rappel{'s' if k > 1 else ''} en attente")
        text = "Je me souviens de ce que tu m'as dit aujourd'hui" + (" : " + " ; ".join(parts) if parts else "") + "."
        if lvl >= 2:
            text += " Dis « tu peux reparler » pour reprendre."
        return text

    def forget_day(self):
        self.notes.clear()
        self.history.clear()
        self.ignored = set()
        self.driver_plan, self.reminders = None, []
        if hasattr(self.voice, "mute_level"):
            self.voice.mute_level = 0
        self.day_restored = False

    # ---------------------------------------------------------------- stratege de course longue
    def lap_s(self):
        """Temps au tour de reference (s) pour convertir une distance en temps : mes tours propres, sinon le dernier tour."""
        clean = self.clean_laps[-5:]
        if clean:
            return statistics.median(clean) / 1000.0
        m = self.median_lap_ms()
        return m / 1000.0 if m else None

    def pit_loss_s(self):
        loss, _ = self.oppa.pit_loss()
        return loss if loss is not None else self.pit_prior

    def progress(self):
        return {idx: o["laps"] + o["spl"] for idx, o in self.order.items()}

    def virtual_position(self, cars):
        """Classement en comptant les arrets qui restent : chaque voiture qui a fait moins d'arrets que le maximum du
        peloton recoit le temps perdu au stand. Hypothese (meme nombre d'arrets pour tous), donnee comme telle."""
        loss, lap = self.pit_loss_s(), self.lap_s()
        prog = self.progress()
        if not loss or not lap or len(prog) < 3 or 0 not in prog:
            return None
        stops = {}
        for idx, v in cars:
            if idx == 0:
                stops[0] = len(self.pits.results) + (1 if self.in_pitlane else 0)
            else:
                stops[idx] = self.tel.opp.pit[idx]["stops"] + (1 if (v.isCarInPitline or v.isCarInPit) else 0)
        top = max(stops.values())
        if top == min(stops.values()) or not any(n for i, n in stops.items() if i):
            return None                     # personne d'autre ne s'est encore arrete : rien ne dit qu'ils le feront
        lead = max(prog.values())
        corr = {i: (lead - prog[i]) * lap + (top - stops.get(i, 0)) * loss for i in prog if i in stops}
        order = sorted(corr, key=lambda i: corr[i])
        return order.index(0) + 1

    def strategist(self, now, cars, race, my_pos):
        """Arrets des adversaires (entree : projection de sortie ; proposition de couvrir), position virtuelle."""
        if not (race and self.started and self.phase in ("course", "reprise")):
            return
        lap, loss, prog = self.lap_s(), self.pit_loss_s(), self.progress()
        my_prog = prog.get(0)
        # voisins d'il y a quelques secondes : a l'entree des stands, le rival ralentit et on le depasse tout de suite
        self.neigh_hist.append((now, dict(self.ranks), dict(prog)))
        old_t, old_ranks, old_prog = next((h for h in self.neigh_hist if h[0] >= now - 5), self.neigh_hist[-1])
        old_me = old_ranks.get(0, my_pos)
        ahead_idx = next((i for i, q in old_ranks.items() if q == old_me - 1), None)
        behind_idx = next((i for i, q in old_ranks.items() if q == old_me + 1), None)
        for idx, v in cars:
            if not idx:
                continue
            inpit = bool(v.isCarInPitline or v.isCarInPit)
            was = self.rival_pit.get(idx)
            self.rival_pit[idx] = inpit
            if not inpit or was is None or was or v.speedMS * 3.6 < 15:     # teleporte au garage : pas un arret
                continue
            pos = self.rank_of(idx, v)
            direct = idx in (ahead_idx, behind_idx)
            if not (direct or pos <= 3 or abs(pos - my_pos) <= 3) or "positions" in self.ignored and not direct:
                continue
            name = surname(v.driverName.decode("utf-8", "ignore"))
            self.event(f"entree au stand : {name} (P{pos})")
            kw, cat = {"n": name, "q": pos}, "rival_pit_in"
            if loss and lap and my_prog is not None and idx in prog:
                rel = (prog[idx] - my_prog) * lap - loss                   # > 0 : il ressort devant moi
                t_i = {j: (max(prog.values()) - p) * lap for j, p in prog.items()}
                proj = t_i[idx] + loss
                q = 1 + sum(1 for j, t in t_i.items() if j != idx and t < proj)
                self.rival_proj[idx] = (q, rel)
                if abs(rel) < 90:
                    kw.update({"q": q, "g": say_gap(abs(rel)), "cote": "devant" if rel > 0 else "derrière"})
                    cat = "rival_pit_proj"
            self.coord.submit(A.Insight("adversaires", f"pitin{idx}", f"arret {name}", f"{name} rentre au stand",
                                        priority=1 if direct else 2, confidence=0.9, ttl=60, cat=cat, kw=kw))
            # le rival direct s'arrete et mon arret est proche : proposition (le pilote decide)
            close = lap and 0 in old_prog and idx in old_prog and abs((old_prog[idx] - old_prog[0]) * lap) < 4.0
            if direct and close and not self.in_pitlane and self.cover_possible() and self.cool("cover_offer", 300):
                if idx == behind_idx:
                    self.say_cat("cover_offer", 1, "strat", n=name)
                else:
                    self.say_cat("overcut_offer", 2, "strat", n=name)
        # position virtuelle : dite une fois apres mon arret si elle change vraiment la lecture du classement
        if self.vpos_check and now >= self.vpos_check:
            self.vpos_check = None
            vp = self.virtual_position(cars)
            if vp and my_pos - vp >= 1:
                self.say_cat("virtual_pos", 2, "info", p=my_pos, v=vp)

    def undercut_check(self, ahead):
        if not ahead or ahead["_gap"] is None or ahead["_gap"] > 1.5:
            self.stuck = {"idx": None, "laps": 0}
            return
        st = self.stuck if self.stuck.get("idx") == ahead["_idx"] else {"idx": ahead["_idx"], "laps": 0}
        st["laps"] += 1
        self.stuck = st
        clean = self.stint["clean"]
        if st["laps"] < 3 or len(clean) < 6 or not self.cover_possible():
            return
        first = statistics.median(sorted(clean[:len(clean) // 2])[:3])
        deg = (statistics.median(clean[-3:]) - first) / 1000.0
        if deg >= 0.4 and self.cool(f"undercut{ahead['_idx']}", 600):
            self.say_cat("undercut_offer", 2, "strat", n=surname(ahead["nom"]), k=laps_txt(st["laps"]), d=say_gap(deg))

    def cover_possible(self):
        """Rentrer au prochain tour est-il raisonnable ? Mon arret prevu (plan du pilote ou carburant) est dans 1 a 5 tours."""
        cur = self.last_laps if self.last_laps >= 0 else 0
        dp = self.driver_plan
        todo = [n for n in dp["laps"] if n not in dp["done"] and n > cur] if dp else []
        est = self.fuel_est or {}
        if todo:
            ok = 1 <= todo[0] - cur <= 5
        else:
            box_in = est.get("tours_avant_arret")
            ok = bool(est.get("arrets_carburant")) and box_in is not None and 1 <= box_in <= 5
        # dernier arret : en rentrant plus tot, le relais final doit encore tenir avec un plein
        rest, per = est.get("distance_restante_tours"), est.get("tours_par_plein")
        if ok and rest is not None and per and (est.get("arrets_carburant") or 1) <= 1 and len(todo) <= 1:
            ok = rest - 1 <= per * 0.97
        return ok

    def rival_out(self, idx, v, my_pos):
        """Sortie des stands d'un adversaire suivi : sa vraie position et son ecart."""
        lap, prog = self.lap_s(), self.progress()
        pos = self.rank_of(idx, v)
        name = surname(v.driverName.decode("utf-8", "ignore"))
        if lap and 0 in prog and idx in prog:
            rel = (prog[idx] - prog[0]) * lap
            if abs(rel) < 60:
                return A.Insight("adversaires", f"pit{idx}", f"arret {name}", f"{name} ressort P{pos}", priority=2,
                                 confidence=0.9, ttl=60, cat="rival_out",
                                 kw={"n": name, "q": pos, "g": say_gap(abs(rel)), "cote": "devant" if rel > 0 else "derrière"})
        return None

    def pace_frag(self, add, my_lap, ahead, behind):
        """Rythme compare avec les voitures autour (3 derniers tours) : qui reprend combien, contact dans combien de tours."""
        mine = self.clean_laps[-3:]
        if len(mine) < 3 or my_lap - self.last_pace_lap < 4:
            return False
        my_pace = statistics.median(mine) / 1000.0
        for side, r in (("behind", behind), ("ahead", ahead), ("behind", behind)):
            if not r or r["_gap"] is None or not 1.0 <= r["_gap"] <= (12 if side == "ahead" else 8):
                continue
            his = self.oppa.pace(r["_idx"])
            if not his:
                continue
            d = his - my_pace                       # > 0 : je suis plus rapide
            n = surname(r["nom"])
            if abs(d) < 0.15 or (side == "behind" and d > 0 and r is behind and ahead and ahead.get("_gap") is not None
                                 and 1.0 <= ahead["_gap"] <= 12 and self.oppa.pace(ahead["_idx"])):
                continue                            # derriere qui ne revient pas : la voiture de devant d'abord
            k = max(1, int(round(r["_gap"] / abs(d))))
            if k > 12 and ((side == "ahead" and d > 0) or (side == "behind" and d < 0)):
                continue                            # contact trop lointain pour etre utile
            self.last_pace_lap = my_lap
            if side == "ahead":
                if d > 0:
                    add("pace_catch", n=n, d=say_gap(d), k=laps_txt(k), t=say_lap(his * 1000))
                else:
                    add("pace_lose", n=n, d=say_gap(-d), t=say_lap(his * 1000))
            elif d < 0:
                add("pace_threat", n=n, d=say_gap(-d), k=laps_txt(k), t=say_lap(his * 1000))
            else:
                add("pace_gap_grow", n=n, d=say_gap(d))
            return True
        return False

    def traffic_calls(self, my_lap, cars):
        """Retardataire que je vais rattraper, ou voiture qui va me prendre un tour (annonce tot, puis a l'approche)."""
        my_lap_s = self.lap_s()
        if not my_lap_s:
            return
        prog = self.progress()
        me = prog.get(0)
        if me is None:
            return
        for idx, v in cars:
            if not idx or idx not in prog or v.isCarInPitline or v.isCarInPit:
                continue
            his = self.oppa.pace(idx)
            if not his:
                continue
            ahead_track = (prog[idx] - me) % 1.0                   # distance sur la piste devant moi (fraction de tour)
            name = surname(v.driverName.decode("utf-8", "ignore"))
            down = int(math.floor(me - prog[idx]))             # tours de retard qu'il a sur moi
            if prog[idx] < me - 0.5 and ahead_track < 0.5 and his > my_lap_s + 0.3:
                k = ahead_track * his / (his - my_lap_s)        # en tours a mon rythme
                if k <= 1.5 and self.once(f"backm{idx}_{down}") and self.cool("backmarker", 120):
                    self.say_cat("backmarker", 2, "other", n=name, k=laps_txt(max(1, int(round(k)))))
                    return
            up = int(math.floor(prog[idx] - me))                # tours d'avance qu'il a deja sur moi
            behind_track = (me - prog[idx]) % 1.0
            if his < my_lap_s - 0.3:
                k = behind_track * his / (my_lap_s - his)       # tours avant qu'il me rattrape (sur la piste)
                if k <= 1.5 and self.once(f"lapme{idx}_{up}_now"):
                    self.said_once.add(f"lapme{idx}_{up}_soon")
                    self.say_cat("lapping_me", 1, "other", n=name, k=laps_txt(max(1, int(round(k)))))
                    return
                if 1.6 <= k <= 8 and self.rank_of(idx, v) < self.ranks.get(0, 99) and self.once(f"lapme{idx}_{up}_soon"):
                    self.say_cat("lapping_soon", 2, "other", n=name, k=laps_txt(int(round(k))))
                    return

    def stint_debrief(self, my_pos):
        """A l'arret au box (pendant le ravitaillement) : bilan du relais et objectif du suivant."""
        if "bilans" in self.ignored:
            return
        st = self.stint
        laps = (self.last_laps - st["start_lap"]) if self.last_laps >= 0 else 0
        if laps < 3:
            return
        parts = [self.phrases.pick("stint_intro", k=len(self.pits.results) + 1)[0], laps_txt(laps)]
        clean = st["clean"]
        if len(clean) >= 3:
            parts.append(f"{say_lap(statistics.median(clean))} de moyenne")
        if len(clean) >= 6:
            first = statistics.median(sorted(clean[:len(clean) // 2])[:3])
            deg = (statistics.median(clean[-3:]) - first) / 1000.0
            if deg >= 0.3:
                parts.append(f"{say_gap(deg)} perdus en fin de relais")
        end = st.get("end_pos") or my_pos
        if st.get("start_pos") and end:
            if end < st["start_pos"]:
                n = st["start_pos"] - end
                parts.append(f"de P{st['start_pos']} à P{end}, " + ("une place gagnée" if n == 1 else f"{n} places gagnées"))
            elif end > st["start_pos"]:
                parts.append(f"de P{st['start_pos']} à P{end}")
            else:
                parts.append(f"P{end} tenue")
        text = parts[0] + " " + ", ".join(parts[1:]) + "."
        nxt = self.next_stint_laps()
        if nxt:
            text += f" Prochain relais : {laps_txt(nxt)}"
            if len(clean) >= 3:
                text += f", objectif {say_lap(statistics.median(clean))}"
            text += "."
        self.event("bilan de relais : " + text)
        self.voice.say(text, 2, kind="info:stint", emotion="neutre", topic="le relais")

    def next_stint_laps(self):
        cur = self.last_laps if self.last_laps >= 0 else 0
        dp = self.driver_plan
        todo = [n for n in dp["laps"] if n not in dp["done"] and n > cur + 1] if dp else []
        est = self.fuel_est or {}
        if todo:
            n = todo[0] - cur
        elif (est.get("arrets_carburant") or 0) >= 2 and est.get("tours_par_plein"):
            n = int(est["tours_par_plein"])
        elif est.get("distance_restante_tours") is not None:
            n = int(math.ceil(est["distance_restante_tours"]))
        elif self.laps_total_cur:
            n = max(0, self.laps_total_cur - cur)
        else:
            return None
        # ce que le carburant prevu pour cet arret permet vraiment
        plan, cons, fuel = self.pits.plan or {}, est.get("conso_l_tour"), est.get("carburant_l")
        tank = (self.state.get("voiture", {}) or {}).get("reservoir_l") or est.get("capacite_reservoir_l")
        if cons and fuel is not None and plan:
            after = (tank or 999) if plan.get("plein") else fuel + (plan.get("carburant_a_ajouter_l") or 0)
            n = min(n, int(min(after, tank or after) / cons))
        return n

    # ---------------------------------------------------------------- comme quelqu'un a cote : bon moment, suivis, memoire
    BRK_BINS = 250

    def learn_braking(self, spl, brake, speed_kmh, in_pit):
        """Zones de freinage apprises tour apres tour (et gardees par circuit) : Jona attend la ligne droite pour parler."""
        self.cur_brake, self.cur_spl, self.cur_speed = brake, spl % 1.0, speed_kmh / 3.6
        if not in_pit and speed_kmh > 40 and brake > 0.35:
            self.brk_cur.add(int(self.cur_spl * self.BRK_BINS))

    def set_brake_zones(self, bins):
        # la zone commence un peu avant le point de freinage et couvre l'entree du virage
        self.brake_zones = {(b + d) % self.BRK_BINS for b in bins for d in (-1, 0, 1, 2, 3)}

    def braking_lap_done(self):
        if len(self.brk_cur) >= 3:
            self.brk_laps.append(frozenset(self.brk_cur))
        self.brk_cur = set()
        if len(self.brk_laps) >= 2:
            cnt = collections.Counter(b for lap in self.brk_laps for b in lap)
            need = max(2, (len(self.brk_laps) + 1) // 2)
            zones = sorted(b for b, c in cnt.items() if c >= need)
            if zones:
                self.set_brake_zones(zones)
                if len(self.brk_laps) >= 3 and self.mem_key and self.cool("brk_save", 300):
                    self.mem.put(self.mem_key, freinages=zones)

    def bad_moment(self):
        """Vrai si le pilote freine, ou va freiner dans 2 s environ : les messages non urgents attendent la ligne droite."""
        if self.in_pitlane or self.cur_speed < 15:
            return False
        if self.cur_brake > 0.15:
            return True
        if not self.brake_zones or not self.track_len:
            return False
        per = self.track_len / self.BRK_BINS
        n = int(math.ceil(self.cur_speed * 2.2 / per))
        b0 = int(self.cur_spl * self.BRK_BINS)
        return any((b0 + k) % self.BRK_BINS in self.brake_zones for k in range(n + 1))

    # suivis : ce que le pilote a dit, Jona y revient quand la mesure a change
    def register_followup(self, low):
        now = time.time()
        temps = list(self.cur_tyre_t or [])
        for kind, rx in FOLLOW_RX:
            if not rx.search(low):
                continue
            f = {"kind": kind, "t": now, "lap": max(0, self.last_laps), "base": None}
            clean = self.clean_laps[-3:]
            if kind in ("contact", "attaque", "gestion"):
                if len(clean) < 2:
                    continue
                f["base"] = statistics.median(clean)
            elif kind == "pneus_froids" and not (temps and min(temps) < 75):
                continue                     # deja chauds : la reponse de l'IA donne la mesure, rien a suivre
            elif kind == "pneus_chauds" and not (temps and max(temps) >= 98):
                continue
            elif kind == "freins_chauds" and not (self.cur_brake_t and max(self.cur_brake_t) >= 650):
                continue
            self.followups[kind] = f
            log(f"suivi enregistre : {kind}")

    def check_followups_live(self, now, p):
        self.cur_tyre_t = list(p.tyreCoreTemperature)
        self.cur_brake_t = list(p.brakeTemp) if self.tel.avail.status("temp_freins") == "mesure" else None
        if not self.followups:
            return
        for kind in list(self.followups):
            f = self.followups[kind]
            if now - f["t"] > 900:
                del self.followups[kind]
                continue
            if now - f["t"] < 12 or self.in_pitlane:
                continue
            t = self.cur_tyre_t
            if kind == "pneus_froids" and min(t) >= 75:
                del self.followups[kind]
                self.say_cat("fu_tyres_warm", 2, "follow", t=f"{round(statistics.mean(t))} degrés")
            elif kind == "pneus_chauds" and max(t) <= 95:
                del self.followups[kind]
                self.say_cat("fu_tyres_cool", 2, "follow", t=f"{round(max(t))} degrés")
            elif kind == "freins_chauds" and self.cur_brake_t and max(self.cur_brake_t) <= 550:
                del self.followups[kind]
                self.say_cat("fu_brakes_cool", 2, "follow", t=f"{round(max(self.cur_brake_t))} degrés")

    def check_followups_lap(self, my_lap):
        for kind in [k for k in ("contact", "attaque", "gestion") if k in self.followups]:
            f = self.followups[kind]
            need = 3 if kind == "gestion" else 2
            after = [ms for _, ms, lap in self.lap_clock if lap > f["lap"] + 1][-need:]   # tours complets apres la phrase
            if my_lap - f["lap"] < need + 1:
                continue
            del self.followups[kind]
            if len(after) < need or not f["base"]:
                continue
            med = statistics.median(after)
            d = (med - f["base"]) / 1000.0          # > 0 : plus lent qu'avant
            if kind == "contact":
                if abs(d) < 0.2:
                    self.say_cat("fu_contact_same", 2, "follow", t=say_lap(med))
                else:
                    self.say_cat("fu_contact_diff", 2, "follow", t=say_lap(med), d=say_gap(abs(d)),
                                 sens="de plus" if d > 0 else "de moins")
            elif kind == "attaque":
                if d <= -0.15:
                    self.say_cat("fu_push_gain", 2, "follow", t1=say_lap(after[-2]), t2=say_lap(after[-1]), d=say_gap(-d))
                else:
                    self.say_cat("fu_push_none", 2, "follow", t=say_lap(med), d=say_gap(abs(d)),
                                 sens="plus lent" if d > 0 else "plus rapide")
            else:
                self.say_cat("fu_manage", 2, "follow", t=say_lap(med), d=say_gap(abs(d)),
                             sens="plus lent" if d >= 0 else "plus rapide")

    def hourly_on(self):
        return (self.race_total_ms or 0) >= 1.4 * 3600000 and "bilans" not in self.ignored

    def human_lap(self, now, g, my_pos, my_lap, ahead, behind, laps_left, long_race):
        """Une fois par tour, en course longue : bilan de l'heure, boisson, petit point par relais."""
        if not long_race or self.phase != "course" or g.flag == 5 or not self.started or self.expired_at:
            return
        hours = int((now - self.start_time) // 3600)
        total_h = (self.race_total_ms or 0) / 3600000.0
        ending = (0 < g.sessionTimeLeft < 15 * 60000) or (laps_left is not None and laps_left <= 3)
        if hours > self.hour_said and total_h >= 1.4:
            self.hour_said = hours
            if ending:
                return                            # fin de course : on ne parle que de la fin
            if "bilans" not in self.ignored:
                self.hour_summary(now, g, my_pos, hours)
            if not self.cat_ignored("drink"):
                self.say_cat("drink", 2, "info:drink")
            return
        st = self.stint
        in_stint = (my_lap - st["start_lap"]) if st else 0
        calm = all(not r or r["_gap"] is None or r["_gap"] > 2.0 for r in (ahead, behind))
        dp = self.driver_plan
        nxt = [n for n in dp["laps"] if n not in dp["done"] and n > my_lap] if dp else []
        box_close = bool(nxt and nxt[0] - my_lap <= 2) or (self.fuel_est or {}).get("tours_avant_arret", 99) <= 2
        if not st.get("checkin") and in_stint >= 6 and calm and not box_close and not (laps_left and laps_left <= 3):
            st["checkin"] = True
            self.say_cat("checkin", 2, "checkin")

    def hour_summary(self, now, g, my_pos, hours):
        lap_ms_hour = [ms for t, ms, _ in self.lap_clock if now - t <= 3600]
        prev_hour = [ms for t, ms, _ in self.lap_clock if 3600 < now - t <= 7200]
        h_txt = "Une heure" if hours == 1 else f"{hours} heures"
        s1 = f"{h_txt} de course : P{my_pos}"
        sp = self.start_pos
        if sp and sp != my_pos:
            k = abs(sp - my_pos)
            s1 += f", {k} place{'s' if k > 1 else ''} {'gagnée' if my_pos < sp else 'perdue'}{'s' if k > 1 else ''} depuis le départ"
        if len(lap_ms_hour) >= 3:
            med = statistics.median(lap_ms_hour)
            s1 += f", {say_lap(med)} de moyenne"
            if len(prev_hour) >= 3:
                d = (med - statistics.median(prev_hour)) / 1000.0
                s1 += ", stable" if abs(d) < 0.2 else (f", {say_gap(abs(d))} plus lent que l'heure d'avant" if d > 0
                                                       else f", {say_gap(-d)} plus rapide que l'heure d'avant")
        left = g.sessionTimeLeft / 60000.0 if g.sessionTimeLeft > 0 else None
        s2 = ""
        if left:
            hh, mm = int(left // 60), int(left % 60)
            s2 = "Il reste " + (f"{hh} h {mm:02d}" if hh else f"{mm} minutes")
        dp = self.driver_plan
        todo = [n for n in dp["laps"] if n not in dp["done"]] if dp else []
        cur = self.last_laps
        todo = [n for n in todo if n > cur]
        est = self.fuel_est or {}
        if todo:
            s2 += (", " if s2 else "") + f"prochain arrêt au tour {todo[0]}"
        elif est.get("arrets_carburant"):
            k = est["arrets_carburant"]
            s2 += (", " if s2 else "") + f"encore {k} arrêt{'s' if k > 1 else ''} carburant"
        text = s1 + "." + (f" {s2[0].upper()}{s2[1:]}." if s2 else "")
        self.event("bilan horaire : " + text)
        self.voice.say(text, 2, kind="info:hour", emotion="neutre", topic="le bilan")

    # memoire du week-end : qualif, point faible, derniere course ici (uniquement des mesures, avec leur date)
    def weekend_memory(self, lap_ms, valid, my_pos, secs, g):
        if not self.mem_key:
            return
        today = datetime.date.today().isoformat()
        if g.session == 1 and valid and lap_ms > 0 and (self.best_ms is None or lap_ms <= self.best_ms):
            self.mem.put(self.mem_key, qualif_tour=fmt_lap(lap_ms), qualif_ms=int(lap_ms), qualif_pos=my_pos, qualif_jour=today)
        if g.session in (0, 1) and valid and secs:
            self.sec_hist.append(secs)
            best = self.sec["best"]
            if len(self.sec_hist) >= 4 and best and all(best):
                losses = [statistics.median(s[i] for s in self.sec_hist) - best[i] for i in range(len(best))]
                k = max(range(len(losses)), key=lambda i: losses[i])
                if losses[k] >= 150:
                    self.mem.put(self.mem_key, secteur_faible=k + 1, secteur_perte_s=round(losses[k] / 1000, 2),
                                 secteur_session=SESSION_NAMES.get(g.session, "essais"), secteur_jour=today)

    def memory_line(self, session):
        """Une phrase tiree de la memoire du circuit pour le debut de session (ou None)."""
        d = self.mem.get(self.mem_key) if self.mem_key else {}
        today = datetime.date.today().isoformat()
        if session == 2 and d.get("qualif_jour") == today and d.get("qualif_tour"):
            return f"En qualif, tu as fait {say_lap(d['qualif_ms'])}" + (f", P{d['qualif_pos']}" if d.get("qualif_pos") else "") + "."
        if session == 1 and d.get("secteur_jour") == today and d.get("secteur_faible"):
            return (f"Aux essais, c'est le secteur {d['secteur_faible']} qui te coûtait le plus : "
                    f"{say_gap(d['secteur_perte_s'])} en moyenne sur ton meilleur. C'est là qu'est le temps.")
        last = d.get("derniere_course")
        if session == 0 and last and last.get("jour") != today:
            j = last.get("jour", "")
            when = f"le {int(j[8:10])}/{int(j[5:7])}" if len(j) == 10 else "la dernière fois"
            if last.get("abandon"):
                txt = f"La dernière fois ici, {when}, tu avais dû abandonner" + (f", tu étais P{last['position']}" if last.get("position") else "") + "."
            else:
                txt = f"La dernière fois ici, {when}, tu as fini P{last['position']}"
                if last.get("depart"):
                    txt += f", parti P{last['depart']}"
                txt += f", en {last.get('tours', '?')} tours."
            if d.get("secteur_faible") and d.get("secteur_jour") != today:
                txt += f" Ton point faible ici : le secteur {d['secteur_faible']}."
            return txt
        return None

    def memory_for_ai(self):
        d = self.mem.get(self.mem_key) if self.mem_key else {}
        keep = {k: d[k] for k in ("qualif_tour", "qualif_pos", "qualif_jour", "secteur_faible", "secteur_perte_s",
                                  "secteur_session", "secteur_jour", "derniere_course", "meilleur_tour", "conso",
                                  "perte_stand_s", "date") if k in d}
        return keep

    # ---------------------------------------------------------------- consignes du pilote (appliquees pour de vrai)
    def cat_ignored(self, cat):
        return any(cat in IGNORE_CATS[k] for k in self.ignored)

    def reply(self, question, text, emotion="neutre"):
        """Reponse fixe a une consigne : dite, et gardee dans l'historique pour que l'IA sache ce qui a ete fait."""
        self.voice.say(text, 3, kind="answer", emotion=emotion)
        self.history.append((question, text))
        return True

    def consignes(self):
        """Ce que Jona applique vraiment (montre a l'IA : elle ne promet rien d'autre)."""
        dp = self.driver_plan
        out = {"niveau_silence": MUTE_LABELS.get(getattr(self.voice, "mute_level", 0), "radio normale"),
               "alertes_ignorees": [IGNORE_LABELS[k] for k in sorted(self.ignored)] or "aucune",
               "rappels": [(f"tour {r['lap']}" if r.get("lap") else "a l'heure prevue") + " : " + r["text"]
                           for r in self.reminders] or "aucun"}
        if dp:
            todo = [n for n in dp["laps"] if n not in dp["done"]]
            out["plan_d_arrets_du_pilote"] = {
                "arrets_prevus_aux_tours": todo or "tous faits", "arrets_faits_aux_tours": dp["done"] or "aucun",
                "a_chaque_arret": driver_plan_text(dp) or "rien de precise",
                "appels_au_box": "Jona appelle 2 tours avant puis au tour de l'arret, et verifie apres chaque passage"}
        return out

    def command(self, question, low):
        """Consignes vocales appliquees directement (sans l'IA) : silence, alertes a ignorer, plan d'arrets, rappels.
        Renvoie True si la phrase etait une consigne."""
        v = self.voice
        question_like = bool(QUESTION_RX.search(low.strip()))
        if self.abandon_command(question, low, question_like):
            return True
        if MEM_RESET.search(low):
            self.forget_day()
            self.event("memoire du jour effacee a la demande du pilote")
            return self.reply(question, "OK, j'efface ce que tu m'as dit aujourd'hui : consignes, plan, rappels et "
                                        "conversation. Je garde seulement mes mesures du circuit.")
        # -- plan d'arrets du pilote
        if re.search(r"(annule|oublie|supprime)[a-z]* (mon |le |ton )?plan", low):
            if self.driver_plan:
                self.driver_plan = None
                return self.reply(question, "Plan d'arrêts annulé. Je reprends mes propres calculs de carburant pour t'appeler.")
        if STOP_WORDS.search(low) and (not question_like or PLAN_INTENT.search(low)):
            laps = plan_laps(low, self.last_laps if self.last_laps >= 0 else 0)
            if laps:
                return self.set_driver_plan(question, low, laps)
        if self.driver_plan and not question_like and re.search(r"(à chaque|chaque) (arr[êe]t|fois)|pour (les|mes) arr[êe]ts", low):
            tyres, comp = plan_tyres(low)
            fuel = plan_fuel(low)
            if tyres is not None or fuel:
                if tyres is not None:
                    self.driver_plan["pneus"], self.driver_plan["gomme"] = tyres, comp
                if fuel:
                    self.driver_plan["carburant"] = fuel
                return self.reply(question, f"Noté pour chaque arrêt : {driver_plan_text(self.driver_plan)}.")
        # -- rappels
        m = re.search(r"(rappelle|pr[ée]viens)[- ]moi\s+(?:au tour (\d{1,3})|dans (\d{1,3}) tours?|dans (\d{1,3}) minutes?)"
                      r"\s*(?:de |d'|que |qu'|pour |:)?\s*(.*)", low)
        if m:
            what = to_second_person(m.group(5) or "") or "ce que tu m'as demandé"
            cur = self.last_laps if self.last_laps >= 0 else 0
            r = {"text": what}
            if m.group(2):
                r["lap"] = int(m.group(2))
                when = f"au tour {r['lap']}"
            elif m.group(3):
                r["lap"] = cur + int(m.group(3))
                when = f"au tour {r['lap']}"
            else:
                r["t"] = time.time() + int(m.group(4)) * 60
                when = f"dans {m.group(4)} minutes"
            self.reminders.append(r)
            return self.reply(question, f"C'est noté, je te le rappelle {when} : {what}.")
        # -- alertes a ignorer / a remettre (avant le silence : « arrete de me parler des positions » n'est pas « silence »)
        # une meme phrase peut demander les deux : « silence, je t'ai dit que c'etait un bug du circuit »
        said = []
        topic = next((k for k, rx in IGNORE_TOPICS if re.search(rx, low)), None)
        if UNIGNORE_RX.search(low) and topic and topic in self.ignored:
            self.ignored.discard(topic)
            return self.reply(question, f"OK, je te reparle des {IGNORE_LABELS[topic]}.")
        if IGNORE_RX.search(low) and not question_like:
            if topic is None and self.last_alert and time.time() - self.last_alert[0] < 90:
                topic = next((k for k, cats in IGNORE_CATS.items() if self.last_alert[1] in cats), None)
            if topic:
                self.ignored.add(topic)
                self.event(f"alertes ignorees a la demande du pilote : {topic}")
                extra = ""
                if topic == "positions":
                    extra = " Et je ne compte plus une chute de places comme un incident sans raison mesurée."
                said.append(f"Compris, je ne te parle plus des {IGNORE_LABELS[topic]}.{extra} "
                            f"Dis « reparle-moi des {IGNORE_WORD[topic]} » pour les remettre.")
            elif not MUTE_ON.search(low) and not MUTE_TOTAL.search(low):
                return self.reply(question, "Dis-moi quoi ignorer : positions, écarts, état de la voiture, trafic, pneus, "
                                            "économie de carburant ou temps restant.")
        # -- silence (plusieurs niveaux) : l'essentiel passe toujours, sauf en silence total
        level = None
        if MUTE_TOTAL.search(low):
            level = 3
        elif MUTE_OFF.search(low) and getattr(v, "mute_level", 0):
            level = 0
        elif MUTE_LESS.search(low):
            level = 1
        elif MUTE_ON.search(low):
            level = 2
        emo = "neutre"
        if level is not None:
            v.mute_level = level
            self.event(f"niveau de silence : {MUTE_LABELS[level]}")
            if level == 0:
                said.append("Je suis de retour, radio normale.")
                emo = "complice"
            elif level == 1:
                said.append("OK, je parle moins : plus de commentaires sur les écarts ni les positions, "
                            "je garde la stratégie, les stands et la sécurité.")
            elif level == 2:
                t, emo = self.phrases.pick("mute")
                said.append(f"{t} Je ne te dis plus que l'essentiel : stands, carburant, danger, drapeaux "
                            "et dernier tour. Dis « tu peux reparler » pour reprendre.")
            else:
                said.append("Silence total. Je ne parle plus que pour la sécurité et l'appel au stand. "
                            "Dis « tu peux reparler » pour reprendre.")
        if said:
            return self.reply(question, " ".join(said), emo)
        return False

    def set_driver_plan(self, question, low, laps):
        dp = self.driver_plan or {"laps": [], "done": [], "pneus": None, "gomme": None, "carburant": None}
        cur = self.last_laps if self.last_laps >= 0 else 0
        if self.driver_plan and len(laps) == 1 and re.search(r"plut[ôo]t|finalement|d[ée]cal|avanc|recul|change", low):
            todo = [n for n in dp["laps"] if n not in dp["done"] and n > cur]
            if todo:
                dp["laps"].remove(todo[0])          # le prochain arret est deplace
            dp["laps"] = sorted(set(dp["laps"]) | set(laps))
        else:
            dp["laps"] = sorted(set(n for n in dp["laps"] if n in dp["done"]) | set(laps))
        tyres, comp = plan_tyres(low)
        if tyres is not None:
            dp["pneus"], dp["gomme"] = tyres, comp
        fuel = plan_fuel(low)
        if fuel:
            dp["carburant"] = fuel
        self.driver_plan = dp
        todo = [n for n in dp["laps"] if n not in dp["done"]]
        what = driver_plan_text(dp)
        text = (f"Noté : arrêt{'s' if len(todo) > 1 else ''} au{'x' if len(todo) > 1 else ''} tour{'s' if len(todo) > 1 else ''} "
                f"{join_fr(todo)}" + (f", {what}" if what else "") + ". Je t'appelle deux tours avant et au tour de l'arrêt, "
                "puis je vérifie après chaque passage.")
        check = self.plan_fuel_check()
        if check:
            text += " " + check
        self.event(f"plan d'arrets du pilote : tours {todo}, {what or 'rien de precise'}")
        self.reply(question, text)
        if self.phase == "course" and self.started:
            self.driver_plan_calls(cur)
        return True

    def plan_fuel_check(self, at_stop=False):
        """Le plan du pilote tient-il en carburant ? Arrivee au prochain arret, puis litres prevus pour le relais suivant."""
        dp, est = self.driver_plan, self.fuel_est or {}
        if not dp:
            return None
        cons, fuel = est.get("conso_l_tour"), est.get("carburant_l")
        cur = self.last_laps if self.last_laps >= 0 else 0
        todo = [n for n in dp["laps"] if n not in dp["done"] and n > cur]
        if not todo:
            return None
        if not cons or fuel is None or est.get("tours_representatifs", 0) < 2 and not est.get("source_prior"):
            return None if at_stop else "Je vérifierai les litres dès que j'aurai mesuré ta conso."
        reserve = max(1.0, 0.4 * cons)
        frac = getattr(self, "lap_frac_cur", 0.0)
        nxt = todo[0]
        fuel_at = fuel - (nxt - cur - frac) * cons
        if fuel_at < reserve:
            reach = cur + max(0, math.floor((fuel - reserve) / cons + frac))
            return (f"Attention : avec {fr_num(cons, 2)} litres au tour, tu ne tiens que jusqu'au tour {reach}, pas jusqu'au "
                    f"{nxt}. Il faut avancer l'arrêt.")
        end = self.laps_total_cur
        if not end and est.get("distance_restante_tours") is not None:
            end = cur + frac + est["distance_restante_tours"]
        following = todo[1] if len(todo) > 1 else end
        f = dp.get("carburant")
        if not following or not f or f == "plein":
            return None if at_stop else f"Au tour {nxt}, il te restera environ {litres(max(0.0, fuel_at))}."
        need = max(0.0, (following - nxt) * cons + reserve - fuel_at)
        tank = est.get("capacite_reservoir_l")
        need_txt = f"{int(math.ceil(need))} litres"
        if f[1] + 0.5 < need:
            fin = "l'arrivée" if following == end else f"le tour {int(following)}"
            msg = (f"Attention : {f[0]} à {f[1]} litres ne suffisent pas pour aller jusqu'à {fin}, il en faut au moins {need_txt}."
                   if f[0] != f[1] else f"Attention : {f[0]} litres ne suffisent pas pour aller jusqu'à {fin}, il en faut au moins {need_txt}.")
            if tank and need > tank - fuel_at + 0.5:
                msg += " Le réservoir ne les prend pas : il faudra un arrêt de plus."
            return msg
        if tank and f[0] > tank - max(0.0, fuel_at) + 1:
            return f"Le réservoir ne prendra qu'environ {int(tank - max(0.0, fuel_at))} litres au tour {nxt}."
        return f"Côté carburant c'est bon : il te faut {need_txt} au tour {nxt}."

    def stop_need(self, nxt, after=None):
        """Litres a ajouter a l'arret du tour nxt pour aller jusqu'au tour 'after' (sinon l'arrivee), carburant restant a
        l'arret et place dans le reservoir. None si la conso n'est pas encore mesuree."""
        est = self.fuel_est or {}
        cons, fuel = est.get("conso_l_tour"), est.get("carburant_l")
        if not cons or fuel is None:
            return None
        cur = self.last_laps if self.last_laps >= 0 else 0
        frac = getattr(self, "lap_frac_cur", 0.0)
        fuel_at = max(0.0, fuel - (nxt - cur - frac) * cons)
        end = after
        if end is None:
            end = self.laps_total_cur
        if end is None and est.get("distance_restante_tours") is not None:
            end = cur + frac + est["distance_restante_tours"]
        if end is None:
            return None
        need = max(0.0, (end - nxt) * cons + max(1.0, 0.4 * cons) - fuel_at)
        tank = est.get("capacite_reservoir_l")
        return need, fuel_at, (max(0.0, tank - fuel_at) if tank else None)

    def driver_plan_calls(self, my_lap):
        """Appels au box selon le plan du pilote : 2 tours avant, puis au debut du tour de l'arret."""
        dp = self.driver_plan
        if not dp:
            return
        todo = [n for n in dp["laps"] if n not in dp["done"] and n > my_lap]
        if not todo:
            return
        nxt, k = todo[0], len(dp["done"])
        left = nxt - my_lap
        if left <= 2:
            plan = {"carburant_a_ajouter_l": 0, "pneus": bool(dp.get("pneus")), "gomme": dp.get("gomme"),
                    "reparer_carrosserie": False, "reparer_suspension": False, "reparer_moteur": False,
                    "raisons": ["plan du pilote"]}
            f = dp.get("carburant")
            est = self.fuel_est or {}
            if f == "plein":
                tank, fuel = est.get("capacite_reservoir_l"), est.get("carburant_l")
                if tank and fuel is not None and est.get("conso_l_tour"):
                    plan["carburant_a_ajouter_l"] = int(max(0, tank - (fuel - left * est["conso_l_tour"])))
                plan["plein"] = True
            elif f:
                plan["carburant_a_ajouter_l"] = int(round((f[0] + f[1]) / 2))
                plan["carburant_plage"] = list(f)
            mine = None
            if not f:
                # le pilote n'a pas dit combien de litres : Jona calcule ce qu'il faut pour le relais suivant
                r = self.stop_need(nxt, todo[1] if len(todo) > 1 else None)
                if r:
                    need, fuel_at, room = r
                    mine = int(math.ceil(min(need, room) if room is not None else need))
                    plan["carburant_a_ajouter_l"] = mine
                    plan["plein"] = bool(room is not None and need > room)
            self.pits.set(plan, manual=True)
            txt = ", ".join(x for x in (driver_plan_text(dp), f"plus {mine} litres, d'après mes calculs" if mine else "")
                            if x) or "comme prévu"
        if left == 2 and self.once(f"dplan_soon{nxt}"):
            check = self.plan_fuel_check(at_stop=True) or ""
            self.event(f"plan pilote : arret dans 2 tours (tour {nxt})")
            t, e = self.phrases.pick("plan_box_soon", l=laps_txt(2), n=nxt, plan=txt)
            self.voice.say((t + " " + check).strip(), 1, kind="pit:box", emotion=e, topic=TOPIC["pit"])
        elif left == 1 and self.once(f"dplan_now{nxt}"):
            self.event(f"plan pilote : box ce tour (tour {nxt})")
            self.say_cat("plan_box_now", 1, "pit:box", plan=txt)

    def plan_stop_done(self, my_lap):
        """Apres un arret : le prochain arret prevu par le pilote (a quelques tours pres) est fait."""
        dp = self.driver_plan
        if not dp:
            return
        todo = [n for n in dp["laps"] if n not in dp["done"]]
        near = [n for n in todo if abs(n - (my_lap + 1)) <= 6]
        if near:
            dp["done"].append(min(near, key=lambda n: abs(n - (my_lap + 1))))

    def check_reminders(self, my_lap=None):
        now = time.time()
        due = [r for r in self.reminders if (r.get("lap") and my_lap is not None and my_lap + 1 >= r["lap"])
               or (r.get("t") and now >= r["t"])]
        for r in due:
            self.reminders.remove(r)
            self.event(f"rappel : {r['text']}")
            self.voice.say(f"Rappel : {r['text']}.", 1, kind="reminder", emotion="neutre", topic="ton rappel")

    # ---------------------------------------------------------------- musique
    def music_answer(self, question, t_detect):
        """Demandes musicales (choix de playlist, lecture, volume de la musique). Renvoie True si traitee.
        Les commandes partent dans le fil Spotify : la reponse vocale arrive quand Spotify a confirme."""
        try:
            r = self.music.chat.handle(question)
        except Exception:
            log("musique :", traceback.format_exc())
            return False
        if r is None:
            return False
        log(f"musique : {r}")
        if r.say:
            self.voice.say(r.say, 3, kind="answer", emotion=r.emotion, t_detect=t_detect, topic="la musique")
        if r.action:
            self.music.run(r.action, utt=t_detect, reply=self._music_reply, ask_volume=r.then is None, then=r.then)
        elif r.then:
            self.music.run(r.then, utt=t_detect, reply=self._music_reply)
        return True

    def _music_reply(self, ok, text):
        self.voice.say(text, 3, kind="music", emotion="complice" if ok else "neutre", topic="la musique")

    def music_calm(self, race, speed, in_pit):
        """Moment calme : voiture arretee au stand ou au garage (preparation, attente) ou apres l'arrivee. Jamais pendant
        une course en cours (arret au stand compris), un incident, une reprise ou une bataille (charge intense)."""
        race_running = race and self.started and self.phase not in ("fini", "abandon")
        return (speed < 3 and self.load == "calme" and self.phase not in ("incident", "reprise") and not race_running
                and (in_pit or self.phase in ("fini", "abandon")))

    def music_moment(self, now, calm, min_s):
        """Proposition spontanee de musique, seulement apres min_s secondes de calme (aucun appel reseau ici)."""
        if self.music is None or "propositions_musique" in self.ignored:
            return
        try:
            if not calm:
                self.calm_since = None
                return
            self.calm_since = self.calm_since or now
            text = self.music.maybe_offer(now, now - self.calm_since >= min_s and not self.gentle())
            if text:
                self.event("proposition de musique (moment calme)")
                self.voice.say(text, 2, kind="music_offer", emotion="complice", topic="la musique")
        except Exception:
            log("musique :", traceback.format_exc())

    def _answer_whole(self, msgs, max_tok):
        t0 = time.time()
        try:
            text = clean_text(self.ai.chat(msgs, max_tokens=max_tok, temperature=0.85, timeout=8))
        except Exception as e:
            log("chat erreur:", e)
            text, _ = self.phrases.pick("not_received")
        log(f"reponse IA en {(time.time() - t0) * 1000:.0f} ms")
        return text

    def pick_model(self, t_detect, urgent):
        """Le modele le plus rigoureux dont la 1re phrase + le 1er son tiennent dans le budget restant ;
        en urgence, le plus rapide."""
        tts = getattr(self.voice, "tts_first", 0.6)
        left = t_detect + ANSWER_BUDGET["urgent" if urgent else "normal"] - time.time() - tts
        cands = [m for m in ANSWER_MODELS if m not in self.model_off] or [CFG["chat_model"]]
        fastest = min(cands, key=lambda m: self.model_first.get(m, 1.0))
        if urgent:
            return fastest, left
        fits = next((m for m in cands if self.model_first.get(m, 1.0) <= left), None)
        if fits:
            return fits, left
        # budget deja depasse : le plus rigoureux qui ne coute pas plus de 0,12 s de plus que le plus rapide
        limit = self.model_first.get(fastest, 1.0) + 0.12
        return next(m for m in cands if self.model_first.get(m, 1.0) <= limit), left

    def _answer_stream(self, msgs, max_tok, urgent, t_detect, src, meta):
        """Reponse ecrite en flux et decoupee en phrases : la premiere part a la voix des qu'elle est complete."""
        full, tried = [], []
        try:
            while not full and len(tried) < 2 and not src.cancelled:
                model, left = self.pick_model(t_detect, urgent)
                if model in tried:
                    break
                tried.append(model)
                meta.update({"modele": model, "budget_modele_ms": int(left * 1000)})
                t_req, info, buf = time.time(), {}, ""
                meta["avant_modele_ms"] = int((t_req - t_detect) * 1000)

                def emit(seg):
                    seg = clean_text(seg)
                    if not seg:
                        return
                    if not full:
                        dt = time.time() - t_req
                        meta["1re_phrase_ms"] = int(dt * 1000)
                        self.model_first[model] = 0.7 * self.model_first.get(model, dt) + 0.3 * dt
                    full.append(seg)
                    src.put(seg)
                # si le 1er mot tarde nettement plus que d'habitude, la meme demande repart sur une 2e connexion
                # et on garde la premiere qui repond (les delais du serveur varient d'une requete a l'autre)
                hedge_at = t_req + max(0.6, 1.3 * self.model_first.get(model, 0.8) - 0.1)
                runs, winner = [_ChatRun(self.ai, msgs, model, max_tok, "chat")], None
                while not src.cancelled:
                    if winner is None:
                        for r in runs:
                            if r.ended:
                                continue
                            d = r.get(0)
                            if d is _ChatRun.WAIT:
                                continue
                            if d is None:
                                r.ended = True
                                continue
                            winner = r
                            break
                        if winner is None:
                            if all(r.ended for r in runs):
                                break
                            if len(runs) == 1 and time.time() >= hedge_at:
                                runs.append(_ChatRun(self.ai, msgs, model, max_tok, "chat2"))
                                meta["relance_modele"] = "oui"
                            time.sleep(0.005)
                            continue
                        for r in runs:
                            if r is not winner:
                                r.cancel = True
                        if len(runs) > 1:
                            meta["relance_modele"] = "gagnante" if winner is runs[1] else "inutile"
                    else:
                        d = winner.get(0.05)
                        if d is _ChatRun.WAIT:
                            continue
                        if d is None:
                            break
                    if "1er_mot_ms" not in meta:
                        meta["1er_mot_ms"] = int((time.time() - t_req) * 1000)
                    buf += d
                    cut = cut_point(buf, len(full))
                    while cut:
                        emit(buf[:cut])
                        buf = buf[cut:].lstrip()
                        cut = cut_point(buf, len(full))
                for r in runs:
                    if r is not winner:
                        r.cancel = True
                info = winner.info if winner else {}
                err = (winner.err if winner else None) or next((r.err for r in runs if r.err), None)
                if src.cancelled:
                    if winner:
                        winner.cancel = True
                elif buf.strip() and not (winner and winner.err) and (info.get("finish") != "length" or not full):
                    emit(buf)                       # derniere phrase (jamais un bout de phrase coupe)
                if err and not full:
                    log(f"chat {model} erreur:", err)
                    self.model_first[model] = self.model_first.get(model, 1.0) + 0.5
                    if re.search(r"HTTP 40[034]", str(err)):
                        self.model_off.add(model)
            if not full and not src.cancelled:
                t, _ = self.phrases.pick("not_received")
                full.append(t)
                src.put(t)
        finally:
            src.close()
        return " ".join(full)

    def prepare(self):
        """Appui sur le bouton : pendant que le pilote parle, les connexions (transcription, modele, voix) sont
        ouvertes ou renouvelees, pour ne pas payer la poignee de main au moment de repondre."""
        pre = getattr(self.ai, "preconnect", None)
        if pre:
            try:
                pre()
            except Exception as e:
                log("preconnexion:", e)

    def handle_speech(self, wav, prompt, interrupted, t_rel):
        """Message du pilote : transcription rapide pour repondre tout de suite, transcription precise en parallele.
        Si la precise a compris autre chose et que la voix n'a pas encore parle, la reponse est relancee."""
        from concurrent.futures import wait as fwait, FIRST_COMPLETED
        ai, v = self.ai, self.voice
        t0 = time.time()
        echo = prompt.split(" | ")[0]       # noms des playlists (apres « | ») : vocabulaire pour la transcription, pas un echo
        fast = self.pool.submit(ai.transcribe, wav, prompt, CFG["stt_model"], "stt")
        check = self.pool.submit(ai.transcribe, wav, prompt, CFG["stt_check_model"], "stt2") if CFG.get("stt_check_model") else None
        text, pending = None, [f for f in (fast, check) if f is not None]
        errors, n_jobs = [], len(pending)
        while text is None and pending:
            done, _ = fwait(pending, timeout=12, return_when=FIRST_COMPLETED)
            if not done:
                break
            for f in done:
                pending.remove(f)
                try:
                    if text is None:
                        text = f.result()
                        if f is check:          # la precise est arrivee la premiere : rien a verifier
                            check = None
                            log("transcription precise arrivee la premiere")
                except Exception as e:
                    log("STT erreur:", e)
                    errors.append(e)
                    if f is check:
                        check = None
        if check is not None and check.done() and check.exception() is not None:
            check = None
        if text is None:
            if errors and len(errors) == n_jobs and hasattr(v, "net_failed"):
                v.net_failed()
                if self.cool("offline_said", 120):
                    v.say("Je n'ai plus de connexion : je ne comprends plus tes questions pour l'instant, mais je garde les "
                          "appels au stand, le carburant et les dangers.", 3, kind="net", emotion="calme")
                else:
                    v.say("Toujours pas de connexion.", 3, kind="net", emotion="calme")
            else:
                t, emo = self.phrases.pick("not_received")
                v.say(t, 3, kind="answer", emotion=emo)
            v.answer_ready()
            return
        log(f"STT {(time.time() - t0) * 1000:.0f} ms (relache->texte {(time.time() - t_rel) * 1000:.0f} ms) : {text}")
        if check is not None and (COMMAND_Q.search(text) or (self.music is not None and self.music.chat.wants(text))):
            # commande (stand, volume, silence, musique) : on agit sur la version precise, une seule fois
            try:
                precise = check.result(timeout=4)
                if useful_transcript(precise, echo):
                    if transcripts_differ(text, precise):
                        log(f"commande : transcription precise retenue : {precise}")
                    text = precise
            except Exception as e:
                log("STT precis erreur:", e)
            check = None
        if not useful_transcript(text, echo):
            log("transcription ignoree (vide ou echo)")
            v.answer_ready()
            return
        if check is not None and check.done():          # la precise est deja la : on choisit avant de repondre
            try:
                precise = check.result()
                if useful_transcript(precise, echo) and transcripts_differ(text, precise):
                    log(f"transcription precise retenue : « {text} » -> « {precise} »")
                    text = precise
            except Exception as e:
                log("STT precis erreur:", e)
            check = None
        radio("Pilote", text)
        if check is None:
            self.answer(text, interrupted, t_detect=t_rel)
            return
        better = {}
        self.cur_src = None

        def verify():
            try:
                precise = check.result(timeout=5)
            except Exception as e:
                log("STT precis erreur:", e)
                return
            if useful_transcript(precise, echo) and transcripts_differ(text, precise):
                end = time.time() + 3
                while self.cur_src is None and time.time() < end:
                    time.sleep(0.01)
                src = self.cur_src
                if src is not None and src.cancel_if_silent():
                    better["text"] = precise
                    log(f"transcription corrigee avant de parler : « {text} » -> « {precise} »")
                else:
                    log(f"transcription precise differente mais reponse deja dite : « {precise} »")
        th = threading.Thread(target=verify, daemon=True)
        th.start()
        self.answer(text, interrupted, t_detect=t_rel)
        th.join(6)
        if better:
            if self.history and self.history[-1][0] == text:
                self.history.pop()
            radio("Pilote (corrige)", better["text"])
            v.awaiting_until = time.time() + 10
            self.answer(better["text"], interrupted, t_detect=t_rel)

    def stt_prompt(self):
        st = self.snapshot()
        names = [surname(r.get("nom", "")) for r in st.get("classement", [])][:30]
        eng = self.profile.get("engineer_name") or "Jona"
        extra = self.music.stt_names() if self.music is not None else []
        # pas de liste de pourcentages ici : mesure reelle, elle fait transcrire un mot seul en mauvais volume (« Trente » ->
        # « plus fort », « Quarante » -> « 45 ») ; sans elle, un mot mal entendu n'agit pas et Jona redemande
        return f"{eng}, " + ", ".join(names) + (" | Spotify, playlist, " + ", ".join(extra) if extra else "")


MUSIC_WORDS = re.compile(r"musique|spotify|playlist|morceau|chanson|\bzik\b", re.I)
COMMAND_Q = re.compile(
    r"(tais[- ]toi|silence|\bchut\b|ferme[- ]la|tu peux (re)?parler|reparle|volume|plus fort|moins fort|parle moins|"
    r"ignore|ne (prends?|tiens?) pas en compte|rappelle[- ]moi|pr[ée]viens[- ]moi|tours? \d|m'arr[êe]terai|rentrerai|"
    r"(monte|augmente|baisse|diminue)[a-z]* (le )?son|(mets|ajoute|prends|remets|rajoute|pr[ée]vois)[a-z]* \d|"
    r"(pas de|sans|garde (les )?)pneus|(change|monte)[a-z]* (les |des |de nouveaux )?pneus|pneus neufs|"
    r"r[ée]pare|annule|(pr[ée]pare|planifie|programme)[a-z]* (un |l'|mon )?arr[êe]t|pit[- ]?stop|"
    r"(efface|vide)[a-z]* (toute |ta |la )?m[ée]moire|oublie[a-z]* tout|abandon|c'est fini pour|garage|je continue|on repart)", re.I)


def _norm_words(t):
    t = re.sub(r"[^\w\s']", " ", (t or "").lower())
    return [w.rstrip("sx") if len(w) > 3 else w for w in t.split()]


def transcripts_differ(a, b):
    """Vrai si deux transcriptions ne disent pas la meme chose (ponctuation, majuscules et pluriels ignores)."""
    import difflib
    return difflib.SequenceMatcher(None, _norm_words(a), _norm_words(b)).ratio() < 0.85


def useful_transcript(text, prompt):
    clean = re.sub(r"[^a-z0-9àâçéèêëîïôûùüÿœ ]", "", (text or "").lower()).strip()
    return len(clean) >= 3 and clean not in re.sub(r"[^a-z0-9àâçéèêëîïôûùüÿœ ]", "", prompt.lower())


def clean_text(t):
    t = re.sub(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*", "", t or "")
    return re.sub(r"\s{2,}", " ", t).strip().strip('"').strip()


# ============================================================================ push-to-talk
def ptt_loop(engineer, voice, mic, ai, stop_event=None):
    bit = 1 << (CFG["ptt_button"] - 1)
    pressed = False
    while not (stop_event and stop_event.is_set()):
        b = joy_buttons(CFG["joystick_id"])
        down = bool(b is not None and b & bit)
        if down and not pressed:
            pressed = True
            mic.start()
            voice.pilot_press()
            voice.sound("on")
            engineer.prepare()
        elif not down and pressed:
            pressed = False
            t_rel = time.time()              # le delai de reponse se mesure a partir du relachement
            time.sleep(0.12)                 # derniere syllabe
            wav, dur, level = mic.stop()
            voice.sound("off")
            ok = dur >= 0.75 and level >= 90
            voice.pilot_release(expect_answer=ok)
            log(f"PTT {dur:.1f}s, niveau {level:.0f}")
            if ok:
                interrupted = voice.take_interrupted()
                prompt = engineer.stt_prompt()

                engineer.pool.submit(engineer.handle_speech, wav, prompt, interrupted, t_rel)
            else:
                voice.take_interrupted()
        time.sleep(0.015)


