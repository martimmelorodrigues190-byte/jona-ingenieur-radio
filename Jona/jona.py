# -*- coding: utf-8 -*-
"""
Application de l'ingenieur radio (interface). Lancer avec pythonw jona.py
Options : --selftest (verifie volant, micro, OpenAI, AC) ; --detect (affiche les boutons du volant).
"""
import ctypes, os, subprocess, sys, threading, time, webbrowser
from ctypes import wintypes

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jona_core as J
import jona_phrases as PH
import jona_spotify as S

CM_EXE = r"C:\Users\marti\Desktop\Jeux\Launcher\Content Manager.exe"


def single_instance():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = wintypes.HANDLE
    h = k32.CreateMutexW(None, False, "Local\\JonaRaceEngineer")
    return None if ctypes.get_last_error() == 183 else h


class App:
    def __init__(self):
        import tkinter as tk
        from tkinter import ttk, messagebox
        self.tk, self.ttk, self.messagebox = tk, ttk, messagebox
        self.profile = J.Profile()
        self.root = tk.Tk()
        self.root.title(f"{self.profile.get('engineer_name')} – ingénieur radio")
        self.root.geometry("880x940")
        self.root.protocol("WM_DELETE_WINDOW", lambda: os._exit(0))
        try:
            self.ai = J.OpenAI(J.load_api_key())
        except Exception as e:
            messagebox.showerror("Clé OpenAI", f"Clé OpenAI introuvable : {e}\nLance Saisir-Cle-OpenAI.ps1.")
            os._exit(1)
        self.voice = J.Voice(self.ai, self.profile)
        self.phrases = J.Phrases()
        self.eng = J.Engineer(self.ai, self.voice, self.profile, self.phrases, day_file=J.DAY_FILE)
        # musique : fils Spotify a part ; l'ingenieur et la voix ne lisent qu'un etat en cache
        S.set_logger(J.log)
        self.music = S.Music(self.profile, self.voice)
        self.music.hold_fn = lambda: self.eng.phase == "incident"
        self.eng.music = self.music
        self.mu_last, self._mu_devs, self._mu_pls = "", None, None
        threading.Thread(target=self.eng.run, daemon=True).start()
        self.mic_ok = True
        try:
            self.mic = J.Microphone()
            threading.Thread(target=J.ptt_loop, args=(self.eng, self.voice, self.mic, self.ai), daemon=True).start()
        except Exception as e:
            self.mic_ok = False
            J.log("micro:", e)
        statics = [(p.lstrip("~"), PH.EMOTION[c]) for c in ("start", "crash_confirmed", "crash_probable", "spin", "stop",
                                                            "clear", "last_lap", "yellow", "blue", "pileup", "off",
                                                            "repeat_error", "mute", "volume", "not_received")
                   for p in PH.C[c] if "{" not in p]
        self.voice.prewarm(statics)
        self.save_job = None
        self.build()
        if self.profile.get("launch_cm") and not J.process_running("Content Manager.exe"):
            self.launch_cm()
        self.refresh()

    # ------------------------------------------------------------------ interface
    def build(self):
        tk, ttk = self.tk, self.ttk
        pad = {"padx": 8, "pady": 4}
        style = ttk.Style()
        style.configure("Big.TLabel", font=("Segoe UI", 11, "bold"))

        f = ttk.LabelFrame(self.root, text="Profil et relation pilote–ingénieur")
        f.pack(fill="x", **pad)
        ttk.Label(f, text="Prénom de ton ingénieur :").grid(row=0, column=0, sticky="w", **pad)
        self.eng_name = tk.StringVar(value=self.profile.get("engineer_name"))
        ttk.Entry(f, textvariable=self.eng_name, width=24).grid(row=0, column=1, sticky="w", **pad)
        ttk.Label(f, text="Contexte personnel (prénom, expérience, objectifs, préférences, ce qu'il doit savoir de toi) :"
                  ).grid(row=1, column=0, columnspan=3, sticky="w", padx=8)
        self.ctx = tk.Text(f, height=6, wrap="word", font=("Segoe UI", 10))
        self.ctx.grid(row=2, column=0, columnspan=3, sticky="we", **pad)
        self.ctx.insert("1.0", self.profile.get("personal_context") or "")
        f.columnconfigure(2, weight=1)
        self.launch_cm_var = tk.BooleanVar(value=bool(self.profile.get("launch_cm")))
        ttk.Checkbutton(f, text="Ouvrir Content Manager au lancement", variable=self.launch_cm_var).grid(row=3, column=0, sticky="w", **pad)
        ttk.Button(f, text="Enregistrer le profil", command=self.save_profile).grid(row=3, column=1, sticky="w", **pad)
        self.save_status = ttk.Label(f, text="")
        self.save_status.grid(row=3, column=2, sticky="w", **pad)

        v = ttk.LabelFrame(self.root, text="Voix")
        v.pack(fill="x", **pad)
        ttk.Label(v, text="Volume de l'ingénieur").grid(row=0, column=0, sticky="w", **pad)
        self.vol = tk.IntVar(value=int(self.profile.get("volume")))
        # chaque curseur recoit son action APRES sa valeur initiale (sinon l'action part avant que l'etiquette existe)
        self.vol_scale = ttk.Scale(v, from_=0, to=100, orient="horizontal", length=300)
        self.vol_scale.set(self.vol.get())
        self.vol_scale.config(command=lambda x: self.on_volume(int(float(x))))
        self.vol_scale.grid(row=0, column=1, **pad)
        self.vol_label = ttk.Label(v, text=f"{self.vol.get()} %", style="Big.TLabel", width=6)
        self.vol_label.grid(row=0, column=2, **pad)
        self.mute_btn = ttk.Button(v, text="Muet", command=self.toggle_mute)
        self.mute_btn.grid(row=0, column=3, **pad)
        ttk.Button(v, text="Tester la voix", command=self.test_voice).grid(row=0, column=4, **pad)
        ttk.Label(v, text="Amplification").grid(row=1, column=0, sticky="w", **pad)
        self.amp_scale = ttk.Scale(v, from_=0, to=6, orient="horizontal", length=300)
        self.amp_scale.set(float(self.profile.get("amp_db")))
        self.amp_scale.config(command=lambda x: self.on_amp(round(float(x))))
        self.amp_scale.grid(row=1, column=1, **pad)
        self.amp_label = ttk.Label(v, text=f"+{int(float(self.profile.get('amp_db')))} dB", style="Big.TLabel", width=6)
        self.amp_label.grid(row=1, column=2, **pad)
        ttk.Label(v, text="(limiteur anti-saturation)").grid(row=1, column=3, columnspan=2, sticky="w", **pad)
        ttk.Label(v, text="Vitesse d'élocution").grid(row=2, column=0, sticky="w", **pad)
        self.spd_scale = ttk.Scale(v, from_=0.8, to=1.6, orient="horizontal", length=300)
        self.spd_scale.set(float(self.profile.get("speech_speed")))
        self.spd_scale.config(command=lambda x: self.on_speed(round(float(x), 2)))
        self.spd_scale.grid(row=2, column=1, **pad)
        self.spd_label = ttk.Label(v, text=f"x{float(self.profile.get('speech_speed')):.2f}", style="Big.TLabel", width=6)
        self.spd_label.grid(row=2, column=2, **pad)
        ttk.Label(v, text="(urgent : plus vif ; explication : plus posé)").grid(row=2, column=3, columnspan=2, sticky="w", **pad)

        pf = ttk.LabelFrame(self.root, text="Plan d'arrêt (préparé par l'ingénieur, à saisir dans le menu des stands d'AC)")
        pf.pack(fill="x", **pad)
        self.pit_fuel = tk.IntVar(value=0)
        ttk.Label(pf, text="Carburant à ajouter (L) :").grid(row=0, column=0, sticky="w", **pad)
        ttk.Spinbox(pf, from_=0, to=150, textvariable=self.pit_fuel, width=6).grid(row=0, column=1, sticky="w", **pad)
        self.pit_vars = {k: tk.BooleanVar(value=False) for k in ("pneus", "reparer_carrosserie", "reparer_suspension", "reparer_moteur")}
        for i, (k, lab) in enumerate((("pneus", "Pneus neufs"), ("reparer_carrosserie", "Carrosserie"),
                                      ("reparer_suspension", "Suspension"), ("reparer_moteur", "Moteur"))):
            ttk.Checkbutton(pf, text=lab, variable=self.pit_vars[k]).grid(row=0, column=2 + i, sticky="w", padx=4)
        ttk.Button(pf, text="Appliquer mon plan", command=self.apply_pit).grid(row=1, column=0, sticky="w", **pad)
        ttk.Button(pf, text="Laisser l'ingénieur recalculer", command=self.reset_pit).grid(row=1, column=1, columnspan=2, sticky="w", **pad)
        self.pit_status = ttk.Label(pf, text="Aucun arrêt prévu.", wraplength=700)
        self.pit_status.grid(row=2, column=0, columnspan=6, sticky="w", **pad)
        self.pit_dirty = False
        self.pit_fuel.trace_add("write", lambda *a: setattr(self, "pit_dirty", True))
        for var in self.pit_vars.values():
            var.trace_add("write", lambda *a: setattr(self, "pit_dirty", True))

        c = ttk.LabelFrame(self.root, text="Course (lu en direct dans le jeu)")
        c.pack(fill="x", **pad)
        self.info = {}
        for i, (k, lab) in enumerate((("ac", "Assetto Corsa"), ("session", "Session"), ("circuit", "Circuit"),
                                      ("voiture", "Voiture"), ("categorie", "Catégorie"), ("duree", "Durée"),
                                      ("position", "Position"), ("phase", "Situation"), ("charge", "Charge de pilotage"))):
            ttk.Label(c, text=lab + " :").grid(row=i // 3, column=(i % 3) * 2, sticky="w", padx=8, pady=2)
            self.info[k] = ttk.Label(c, text="–", style="Big.TLabel")
            self.info[k].grid(row=i // 3, column=(i % 3) * 2 + 1, sticky="w", padx=4, pady=2)

        # barre du bas placee avant les onglets : toujours visible, meme sur un ecran peu haut
        b = ttk.Frame(self.root)
        b.pack(side="bottom", fill="x", **pad)
        ttk.Button(b, text="Lancer Content Manager", command=self.launch_cm).pack(side="left", padx=8)
        self.mic_label = ttk.Label(b, text=("Micro + bouton 4 prêts" if self.mic_ok else "MICRO INDISPONIBLE"))
        self.mic_label.pack(side="left", padx=8)
        self.mu_bar = ttk.Label(b, text="")
        self.mu_bar.pack(side="left", padx=8)
        ttk.Label(b, text="Fermer cette fenêtre arrête l'ingénieur.").pack(side="right", padx=8)

        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, **pad)
        self.nb = nb
        r = ttk.Frame(nb)
        nb.add(r, text="Radio (délais mesurés)")
        self.radio_box = tk.Text(r, height=10, wrap="word", font=("Consolas", 9), state="disabled")
        self.radio_box.pack(fill="both", expand=True, **pad)
        self.perf = ttk.Label(r, text="")
        self.perf.pack(anchor="w", **pad)
        an = ttk.Frame(nb)
        nb.add(an, text="Analyses internes")
        self.an_box = tk.Text(an, height=10, wrap="word", font=("Consolas", 9), state="disabled")
        self.an_box.pack(fill="both", expand=True, **pad)
        dv = ttk.Frame(nb)
        nb.add(dv, text="Voiture et données")
        self.data_box = tk.Text(dv, height=10, wrap="word", font=("Consolas", 9), state="disabled")
        self.data_box.pack(fill="both", expand=True, **pad)
        mu = ttk.Frame(nb)
        nb.add(mu, text="Musique (Spotify)")
        self.build_music(mu)

    def build_music(self, mu):
        """Onglet compact : la partie « connexion » n'apparait que tant que Spotify n'est pas connecte, la partie
        « lecture » seulement une fois connecte (la fenetre doit tenir sur un ecran de 845 px de haut)."""
        tk, ttk = self.tk, self.ttk
        pad = {"padx": 6, "pady": 2}
        top = ttk.Frame(mu)
        top.grid(row=0, column=0, sticky="we")
        self.mu_status = ttk.Label(top, text="", style="Big.TLabel")
        self.mu_status.grid(row=0, column=0, sticky="nw", **pad)
        self.mu_detail = ttk.Label(top, text="", wraplength=560, justify="left")
        self.mu_detail.grid(row=0, column=1, sticky="w", **pad)
        # --- connexion (non connecte)
        self.mu_setup = ttk.Frame(mu)
        ttk.Label(self.mu_setup, text="Client ID de ton app Spotify :").grid(row=0, column=0, sticky="w", **pad)
        self.mu_cid = tk.StringVar(value=self.profile.get("spotify_client_id") or "")
        ttk.Entry(self.mu_setup, textvariable=self.mu_cid, width=38).grid(row=0, column=1, sticky="w", **pad)
        self.mu_connect_btn = ttk.Button(self.mu_setup, text="Connecter Spotify", command=self.music_connect)
        self.mu_connect_btn.grid(row=0, column=2, sticky="w", **pad)
        ttk.Label(self.mu_setup, text=(f"Une seule fois : sur le tableau de bord Spotify, crée une app (API « Web API », Redirect URI "
                                       f"{S.REDIRECT_URI}), puis colle son Client ID ici. Spotify exige un compte Premium."),
                  wraplength=600, justify="left").grid(row=1, column=0, columnspan=2, sticky="w", **pad)
        ttk.Button(self.mu_setup, text="Ouvrir le tableau de bord", command=lambda: webbrowser.open(S.DASHBOARD)).grid(row=1, column=2, sticky="w", **pad)
        # --- lecture (connecte)
        self.mu_play = ttk.Frame(mu)
        p = self.mu_play
        ttk.Label(p, text="Appareil :").grid(row=0, column=0, sticky="w", **pad)
        self.mu_dev = tk.StringVar()
        self.mu_dev_box = ttk.Combobox(p, textvariable=self.mu_dev, state="readonly", width=34)
        self.mu_dev_box.grid(row=0, column=1, sticky="w", **pad)
        self.mu_dev_box.bind("<<ComboboxSelected>>", self.music_pick_device)
        ttk.Button(p, text="Actualiser", command=self.music.refresh).grid(row=0, column=2, sticky="w", **pad)
        self.mu_offers = tk.BooleanVar(value=bool(self.profile.get("music_offers")))
        ttk.Checkbutton(p, text="Propositions spontanées", variable=self.mu_offers,
                        command=self.music_offers_changed).grid(row=0, column=3, sticky="w", **pad)
        # volume de la musique : c'est toi qui le regles (ici ou a la voix) ; Jona ne le change jamais tout seul
        ttk.Label(p, text="Volume musique :").grid(row=1, column=0, sticky="w", **pad)
        self.mu_vol = ttk.Scale(p, from_=0, to=100, orient="horizontal", length=230)
        self.mu_vol.grid(row=1, column=1, sticky="w", **pad)
        self.mu_vol_label = ttk.Label(p, text="– %")
        self.mu_vol_label.grid(row=1, column=2, sticky="w", **pad)
        self.mu_vol.config(command=lambda x: self.mu_vol_label.config(text=f"{int(float(x))} %"))
        self._mu_vol_drag, self._mu_vol_sent = False, 0.0
        self.mu_vol.bind("<ButtonPress-1>", lambda e: setattr(self, "_mu_vol_drag", True))
        self.mu_vol.bind("<ButtonRelease-1>", self.music_volume_set)          # envoye a Spotify au lacher
        cf = ttk.Frame(p)
        cf.grid(row=1, column=3, sticky="w", **pad)
        self.mu_crit = tk.BooleanVar(value=self.profile.get("music_crit_pause") is not False)
        ttk.Checkbutton(cf, text="Pause si info critique", variable=self.mu_crit, command=self.music_opts_changed).pack(side="left")
        self.mu_duck_on = tk.BooleanVar(value=bool(self.profile.get("music_duck")))
        ttk.Checkbutton(cf, text="Baisser quand Jona parle", variable=self.mu_duck_on,
                        command=self.music_opts_changed).pack(side="left", padx=(8, 0))
        self.mu_now = ttk.Label(p, text="", wraplength=820, justify="left")
        self.mu_now.grid(row=2, column=0, columnspan=4, sticky="w", **pad)
        self.mu_list = tk.Listbox(p, height=3, font=("Segoe UI", 9))
        self.mu_list.grid(row=3, column=0, columnspan=3, sticky="nsew", **pad)
        bf = ttk.Frame(p)
        bf.grid(row=3, column=3, sticky="nw", **pad)
        ttk.Button(bf, text="Lancer la sélection", command=self.music_play_selected).grid(row=0, column=0, columnspan=2, sticky="we")
        ttk.Button(bf, text="Déconnecter", width=11, command=self.music_disconnect).grid(row=0, column=2, sticky="we")
        for i, (lab, act) in enumerate((("Pause", "pause"), ("Reprendre", "resume"), ("Suivant", "next"))):
            ttk.Button(bf, text=lab, width=9, command=lambda a=act: self.music.run((a,), reply=self.music_ui_reply)).grid(row=1, column=i)
        p.columnconfigure(2, weight=1)
        p.rowconfigure(3, weight=1)
        mu.columnconfigure(0, weight=1)
        mu.rowconfigure(1, weight=1)
        self._mu_shown = None

    # ------------------------------------------------------------------ musique
    def music_connect(self):
        self.music.connect(self.mu_cid.get())

    def music_disconnect(self):
        self.music.disconnect()

    def music_pick_device(self, _evt=None):
        i = self.mu_dev_box.current()
        if 0 <= i < len(self.music.devices):
            self.music.choose_device(self.music.devices[i])

    def music_offers_changed(self):
        self.profile.set("music_offers", bool(self.mu_offers.get()))
        self.profile.save()

    def music_opts_changed(self):
        self.profile.set("music_crit_pause", bool(self.mu_crit.get()))
        self.profile.set("music_duck", bool(self.mu_duck_on.get()))
        self.profile.save()

    def music_volume_set(self, _evt=None):
        self._mu_vol_drag, self._mu_vol_sent = False, time.time()
        self.music.run(("vol", int(round(float(self.mu_vol.get())))), reply=self.music_ui_reply)

    def music_play_selected(self):
        sel = self.mu_list.curselection()
        if sel and sel[0] < len(self.music.playlists):
            self.music.run(("play", self.music.playlists[sel[0]]), reply=self.music_ui_reply)

    def music_ui_reply(self, ok, text):
        self.mu_last = ("OK : " if ok else "Échec : ") + text      # affiche par refresh() (fil de l'interface)

    def refresh_music(self):
        m = self.music
        self.mu_status.config(text=f"Spotify : {m.status}")
        self.mu_detail.config(text=m.detail)
        self.mu_bar.config(text=f"Spotify : {m.status}")
        self.mu_connect_btn.config(state="disabled" if m.connecting else "normal")
        shown = "play" if m.connected else "setup"
        if shown != self._mu_shown:
            self._mu_shown = shown
            (self.mu_setup if shown == "play" else self.mu_play).grid_remove()
            (self.mu_play if shown == "play" else self.mu_setup).grid(row=1, column=0, sticky="nsew")
        devs = [f"{d.get('name')} ({d.get('type')})" for d in m.devices]
        if devs != self._mu_devs:
            self._mu_devs = devs
            self.mu_dev_box["values"] = devs
        cur, pref = m._find_device(m.devices), m.preferred()
        label = f"{cur.get('name')} ({cur.get('type')})" if cur else (f"{pref.get('name')} (introuvable)" if pref else "")
        if self.mu_dev.get() != label and self.root.focus_get() is not self.mu_dev_box:
            self.mu_dev.set(label)
        pls = [p["name"] + ("" if p["own"] else f"   (de {p['owner']})") + (f"   {p['total']} titres" if p.get("total") is not None else "")
               for p in m.playlists]
        if pls != self._mu_pls:
            self._mu_pls = pls
            self.mu_list.delete(0, "end")
            for line in pls:
                self.mu_list.insert("end", line)
        st, txt = m.st, ""
        vol = st.get("volume") if m.connected else None
        if vol is None:
            self.mu_vol_label.config(text="– %")
        elif not self._mu_vol_drag and time.time() - self._mu_vol_sent > 5 and int(round(float(self.mu_vol.get()))) != vol:
            self.mu_vol.set(vol)                      # suit le volume reel de Spotify (sauf pendant que tu le regles)
        if m.connected:
            pl = m.playlist_by_uri(st.get("context_uri"))
            if st.get("track"):
                txt = (f"En cours : « {st['track']} »" + (f" – {st['artist']}" if st.get("artist") else "")
                       + (f" (playlist {pl['name']})" if pl else "") + f" sur {st.get('device_name')}"
                       + (f", volume {st.get('volume')} %" if st.get("volume") is not None else "")
                       + ("" if st.get("is_playing") else " — en pause"))
            else:
                txt = "Aucune lecture en cours."
            txt += {"normal": "", "duck": "   |   Musique baissée pendant la radio",
                    "pause": "   |   Musique en pause : information critique"}.get(m.applied, "")
        if self.mu_last:
            txt += f"\nDernière commande : {self.mu_last}"
        self.mu_now.config(text=txt)

    # ------------------------------------------------------------------ actions
    def save_profile(self):
        name = self.eng_name.get().strip() or "Jona"
        self.profile.set("engineer_name", name)
        self.profile.set("personal_context", self.ctx.get("1.0", "end").strip())
        self.profile.set("launch_cm", bool(self.launch_cm_var.get()))
        self.profile.save()
        self.root.title(f"{name} – ingénieur radio")
        self.save_status.config(text="Enregistré ✓")
        self.root.after(2500, lambda: self.save_status.config(text=""))

    def on_volume(self, val):
        self.profile.set("volume", val)
        self.vol_label.config(text=f"{val} %")
        self.voice.apply_volume()  # effet immediat, y compris sur la phrase en cours
        if self.save_job:
            self.root.after_cancel(self.save_job)
        self.save_job = self.root.after(700, self.profile.save)

    def on_amp(self, val):
        self.profile.set("amp_db", val)
        self.amp_label.config(text=f"+{val} dB")
        if self.save_job:
            self.root.after_cancel(self.save_job)
        self.save_job = self.root.after(700, self.profile.save)

    def on_speed(self, val):
        self.profile.set("speech_speed", val)
        self.spd_label.config(text=f"x{val:.2f}")
        if self.save_job:
            self.root.after_cancel(self.save_job)
        self.save_job = self.root.after(700, self.profile.save)

    def apply_pit(self):
        plan = {"carburant_a_ajouter_l": int(self.pit_fuel.get() or 0), "raisons": ["choix du pilote"]}
        plan.update({k: bool(v.get()) for k, v in self.pit_vars.items()})
        self.eng.pits.set(plan, manual=True)
        self.pit_dirty = False
        txt = J.plan_text(self.eng.pits.plan, self.eng.state.get("telemetrie", {}).get("carburant_l"), self.eng.pits.fuel_semantics)
        t, e = self.phrases.pick("pit_manual_ack", plan=txt)
        self.voice.say(t, 3, kind="answer", emotion=e)

    def reset_pit(self):
        self.eng.pits.plan = None
        self.pit_dirty = False
        self.eng.propose_pit("demande")

    def show(self, box, text):
        box.config(state="normal")
        box.delete("1.0", "end")
        box.insert("end", text)
        box.config(state="disabled")

    def toggle_mute(self):
        self.voice.ui_muted = not self.voice.ui_muted
        self.voice.apply_volume()
        self.mute_btn.config(text="Son" if self.voice.ui_muted else "Muet")

    def test_voice(self):
        t, e = self.phrases.pick("test_voice", e=self.profile.get("engineer_name"))
        self.voice.say(t, 3, kind="test", emotion=e)

    def launch_cm(self):
        if os.path.exists(CM_EXE) and not J.process_running("Content Manager.exe"):
            subprocess.Popen([CM_EXE], cwd=os.path.dirname(CM_EXE))

    # ------------------------------------------------------------------ rafraichissement
    def refresh(self):
        st = self.eng.snapshot()
        cs, sit, pil = st.get("contexte_sportif", {}), st.get("situation", {}), st.get("pilote", {})
        connected = self.eng.connected and bool(cs)
        self.info["ac"].config(text="connecté" if connected else "en attente")
        if connected:
            self.info["session"].config(text=cs.get("session", "–"))
            self.info["circuit"].config(text=(cs.get("circuit") or "–") + (f" ({cs['configuration']})" if cs.get("configuration") else ""))
            self.info["voiture"].config(text=cs.get("voiture", "–"))
            self.info["categorie"].config(text=cs.get("categorie", "–"))
            self.info["duree"].config(text=cs.get("duree", "–"))
            self.info["position"].config(text=f"P{pil.get('position')} / {cs.get('voitures')}" if pil.get("position") else "–")
            self.info["phase"].config(text={"attente": "avant départ", "course": "en course", "incident": "INCIDENT",
                                            "reprise": "reprise", "fini": "arrivée", "abandon": "abandon"}.get(sit.get("phase"), "–"))
            self.info["charge"].config(text=sit.get("charge_pilotage", "–"))
        ms = list(self.voice.metrics)
        if ms:
            def label(m):
                if m["kind"] == "answer" and m.get("meta"):
                    return f"réponse ({m['meta'].get('modele', '?')})"
                return "cache " if m["cache"] else "généré"
            lines = [f"{time.strftime('%H:%M:%S', time.localtime(m['t']))}  {m['lat_ms']:>5} ms  {label(m)}  {m['text']}"
                     for m in ms[-14:]]
            self.radio_box.config(state="normal")
            self.radio_box.delete("1.0", "end")
            self.radio_box.insert("end", "\n".join(lines))
            self.radio_box.config(state="disabled")
            ev = [m for m in ms if m["kind"] not in ("answer", "test")][-20:]
            ans = sorted([m["lat_ms"] for m in ms if m["kind"] == "answer" and m.get("meta")][-20:])
            parts = []
            if ans:
                parts.append(f"Réponses : bouton relâché → voix {ans[len(ans) // 2]} ms (médiane sur {len(ans)})")
            if ev:
                avg = sum(m["lat_ms"] for m in ev) / len(ev)
                gen = [m["gen_ms"] for m in ev if not m["cache"]]
                parts.append(f"Annonces : délai moyen {avg:.0f} ms sur {len(ev)} ; {sum(1 for m in ev if m['cache'])} en cache ; "
                             f"synthèse moyenne {(sum(gen) / len(gen)) if gen else 0:.0f} ms")
            if parts:
                self.perf.config(text="\n".join(parts))
        # plan d'arret
        plan = self.eng.pits.plan
        if not self.pit_dirty:
            if plan:
                self.pit_fuel.set(int(plan.get("carburant_a_ajouter_l", 0)))
                for k, var in self.pit_vars.items():
                    var.set(bool(plan.get(k)))
                self.pit_dirty = False
        last = self.eng.pits.results[-1] if self.eng.pits.results else None
        txt = (f"Plan {'(le tien)' if plan and plan.get('manuel') else '(ingénieur)'} : "
               f"{J.plan_text(plan, st.get('telemetrie', {}).get('carburant_l'), self.eng.pits.fuel_semantics)}"
               + (f" — raisons : {', '.join(plan.get('raisons', []))}" if plan else "")) if plan else "Aucun arrêt prévu."
        if last:
            txt += (f"\nDernier arrêt vérifié : +{last['carburant_ajoute_l']} L, pneus {'changés' if last['pneus_changes'] else 'gardés'}, "
                    f"{'conforme' if last['verdict'] == 'conforme' else 'écarts : ' + '; '.join(last['ecarts'])}"
                    + (f" ; {'; '.join(last.get('en_plus', []))}" if last.get("en_plus") else ""))
        sem = self.eng.pits.fuel_semantics
        txt += f"\nMenu des stands : {'ajoute la quantité' if sem == 'ajout' else 'fixe le total' if sem == 'total' else 'sens du réglage carburant pas encore observé'}."
        self.pit_status.config(text=txt)
        # analyses internes
        lines = [f"[{a['source']}] {a['sujet']} : {a['conclusion']} (certitude {a['certitude']}, il y a {a['age_s']} s)"
                 for a in st.get("analyses_internes", [])]
        lines += ["", "Décisions du coordinateur :"] + [l for _, l in list(self.eng.coord.log)[-8:]]
        fe = st.get("carburant") or {}
        if fe:
            lines += ["", f"Carburant : {fe.get('carburant_l')} L, conso {fe.get('conso_l_tour', '?')} L/tour ({fe.get('conso_statut')}), "
                          f"besoin {fe.get('besoin_l', '?')} L, marge {fe.get('marge_l', '?')} L -> {fe.get('reco', 'en attente')}"]
        self.show(self.an_box, "\n".join(lines) or "Aucune analyse active.")
        # voiture et disponibilite des donnees
        car = st.get("voiture", {})
        dl = [f"État : {car.get('niveau_txt', '–')}", f"Éléments : {', '.join(car.get('elements', [])) or 'aucun'}",
              f"Conséquences : {'; '.join(car.get('consequences', [])) or 'aucune'}",
              f"Moteur : {car.get('moteur_pct', '–')} %   Suspensions : {car.get('suspensions', '–')}   Gonflage : {car.get('gonflage_pct', '–')}",
              f"Comportement estimé : {car.get('comportement_estime', '–')}", "", "Disponibilité des données :"]
        dl += [f"  {k} : {v}" for k, v in st.get("disponibilite_donnees", {}).items()]
        self.show(self.data_box, "\n".join(dl))
        try:
            self.refresh_music()
        except Exception as e:
            J.log("affichage musique :", e)
        self.root.after(500, self.refresh)

    def run(self):
        self.root.mainloop()


def selftest():
    print("Volant :", "OK" if J.joy_buttons(J.CFG["joystick_id"]) is not None else "INTROUVABLE")
    for name, st in (("Local\\acpmf_graphics", J.Graphics), ("acpmf_cars", J.Cars)):
        m = J.SharedMap(name, st)
        print(name, "OK" if m.read() is not None else "absente (AC ferme)")
        m.close()
    mic = J.Microphone()
    mic.start()
    time.sleep(1.5)
    print("Micro : niveau", round(mic.stop()[2]))
    ai = J.OpenAI(J.load_api_key())
    t = time.time()
    print("OpenAI :", ai.chat([{"role": "user", "content": "Dis juste: radio ok"}], max_tokens=10), f"{time.time() - t:.1f}s")


def detect():
    last = None
    print("Appuie sur des boutons du volant (Ctrl+C pour quitter)")
    while True:
        for j in range(16):
            b = J.joy_buttons(j)
            if b and b != last:
                print("joystick", j, "boutons", [i + 1 for i in range(32) if b & (1 << i)])
                last = b
        time.sleep(0.05)


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--detect" in sys.argv:
        detect()
    else:
        if not single_instance():
            import tkinter.messagebox as mb
            mb.showinfo("Ingénieur radio", "L'ingénieur radio est déjà ouvert.")
            sys.exit(0)
        open(J.LOG_FILE, "w", encoding="utf-8").close()
        App().run()
