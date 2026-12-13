# -*- coding: utf-8 -*-
"""
Telemetrie Assetto Corsa : structures completes de la memoire partagee officielle (v1.6 garantie,
extensions v1.7 lues a part et seulement si elles existent), donnees internes de l'app
SimulatorController (vie moteur, suspensions, gonflage), suivi de disponibilite de chaque donnee
et historique recent (30 s a 20 Hz) pour expliquer un evenement.

Statuts : "mesure" (valeur lue et plausible), "estime" (calcule a partir de mesures),
"indisponible" (jamais fournie ou figee) -- une donnee absente n'est JAMAIS interpretee comme zero.
"""
import collections, ctypes, math, time
from ctypes import wintypes, c_float, c_int32, c_wchar, c_char


class vec3(ctypes.Structure):
    _pack_ = 4
    _fields_ = [("x", c_float), ("y", c_float), ("z", c_float)]


class Physics(ctypes.Structure):
    """Structure officielle AC (identique a celle de Simulator Controller)."""
    _pack_ = 4
    _fields_ = [("packetId", c_int32), ("gas", c_float), ("brake", c_float), ("fuel", c_float), ("gear", c_int32),
                ("rpms", c_int32), ("steerAngle", c_float), ("speedKmh", c_float), ("velocity", c_float * 3),
                ("accG", c_float * 3), ("wheelSlip", c_float * 4), ("wheelLoad", c_float * 4),
                ("wheelsPressure", c_float * 4), ("wheelAngularSpeed", c_float * 4), ("tyreWear", c_float * 4),
                ("tyreDirtyLevel", c_float * 4), ("tyreCoreTemperature", c_float * 4), ("camberRAD", c_float * 4),
                ("suspensionTravel", c_float * 4), ("drs", c_float), ("tc", c_float), ("heading", c_float),
                ("pitch", c_float), ("roll", c_float), ("cgHeight", c_float), ("carDamage", c_float * 5),
                ("numberOfTyresOut", c_int32), ("pitLimiterOn", c_int32), ("abs", c_float), ("kersCharge", c_float),
                ("kersInput", c_float), ("autoShifterOn", c_int32), ("rideHeight", c_float * 2), ("turboBoost", c_float),
                ("ballast", c_float), ("airDensity", c_float), ("airTemp", c_float), ("roadTemp", c_float),
                ("localAngularVel", c_float * 3), ("finalFF", c_float), ("performanceMeter", c_float),
                ("engineBrake", c_int32), ("ersRecoveryLevel", c_int32), ("ersPowerLevel", c_int32),
                ("ersHeatCharging", c_int32), ("ersIsCharging", c_int32), ("kersCurrentKJ", c_float),
                ("drsAvailable", c_int32), ("drsEnabled", c_int32), ("brakeTemp", c_float * 4), ("clutch", c_float),
                ("tyreTempI", c_float * 4), ("tyreTempM", c_float * 4), ("tyreTempO", c_float * 4),
                ("isAIControlled", c_int32), ("tyreContactPoint", vec3 * 4), ("tyreContactNormal", vec3 * 4),
                ("tyreContactHeading", vec3 * 4), ("brakeBias", c_float), ("localVelocity", c_float * 3)]


class PhysicsExt(ctypes.Structure):
    """Champs ajoutes en v1.7 (lus via une vue separee : absents -> indisponibles)."""
    _pack_ = 4
    _fields_ = [("base", Physics), ("P2PActivations", c_int32), ("P2PStatus", c_int32), ("currentMaxRpm", c_int32),
                ("mz", c_float * 4), ("fx", c_float * 4), ("fy", c_float * 4), ("slipRatio", c_float * 4),
                ("slipAngle", c_float * 4), ("tcinAction", c_int32), ("absInAction", c_int32),
                ("suspensionDamage", c_float * 4), ("tyreTemp", c_float * 4)]


class Graphics(ctypes.Structure):
    _pack_ = 4
    _fields_ = [("packetId", c_int32), ("status", c_int32), ("session", c_int32), ("currentTime", c_wchar * 15),
                ("lastTime", c_wchar * 15), ("bestTime", c_wchar * 15), ("split", c_wchar * 15),
                ("completedLaps", c_int32), ("position", c_int32), ("iCurrentTime", c_int32), ("iLastTime", c_int32),
                ("iBestTime", c_int32), ("sessionTimeLeft", c_float), ("distanceTraveled", c_float), ("isInPit", c_int32),
                ("currentSectorIndex", c_int32), ("lastSectorTime", c_int32), ("numberOfLaps", c_int32),
                ("tyreCompound", c_wchar * 33), ("replayTimeMultiplier", c_float), ("normalizedCarPosition", c_float),
                ("carCoordinates", c_float * 3), ("penaltyTime", c_float), ("flag", c_int32), ("idealLineOn", c_int32),
                ("isInPitLane", c_int32), ("surfaceGrip", c_float), ("mandatoryPitDone", c_int32)]


class Static(ctypes.Structure):
    _pack_ = 4
    _fields_ = [("smVersion", c_wchar * 15), ("acVersion", c_wchar * 15), ("numberOfSessions", c_int32),
                ("numCars", c_int32), ("carModel", c_wchar * 33), ("track", c_wchar * 33), ("playerName", c_wchar * 33),
                ("playerSurname", c_wchar * 33), ("playerNick", c_wchar * 33), ("sectorCount", c_int32),
                ("maxTorque", c_float), ("maxPower", c_float), ("maxRpm", c_int32), ("maxFuel", c_float),
                ("suspensionMaxTravel", c_float * 4), ("tyreRadius", c_float * 4), ("maxTurboBoost", c_float),
                ("deprecated_1", c_float), ("deprecated_2", c_float), ("penaltiesEnabled", c_int32),
                ("aidFuelRate", c_float), ("aidTireRate", c_float), ("aidMechanicalDamage", c_float),
                ("aidAllowTyreBlankets", c_int32), ("aidStability", c_float), ("aidAutoClutch", c_int32),
                ("aidAutoBlip", c_int32), ("hasDRS", c_int32), ("hasERS", c_int32), ("hasKERS", c_int32),
                ("kersMaxJ", c_float), ("engineBrakeSettingsCount", c_int32), ("ersPowerControllerCount", c_int32),
                ("trackSPlineLength", c_float), ("trackConfiguration", c_wchar * 33), ("ersMaxJ", c_float),
                ("isTimedRace", c_int32), ("hasExtraLap", c_int32), ("carSkin", c_wchar * 33),
                ("reversedGridPositions", c_int32), ("pitWindowStart", c_int32), ("pitWindowEnd", c_int32)]


class Veh(ctypes.Structure):
    _pack_ = 4
    _fields_ = [("carId", c_int32), ("driverName", c_char * 64), ("carModel", c_char * 64), ("speedMS", c_float),
                ("bestLapMS", c_int32), ("lapCount", c_int32), ("currentLapInvalid", c_int32),
                ("currentLapTimeMS", c_int32), ("lastLapTimeMS", c_int32), ("worldPosition", vec3),
                ("isCarInPitline", c_int32), ("isCarInPit", c_int32), ("carLeaderboardPosition", c_int32),
                ("carRealTimeLeaderboardPosition", c_int32), ("splinePosition", c_float), ("isConnected", c_int32),
                ("suspensionDamage", c_float * 4), ("engineLifeLeft", c_float), ("tyreInflation", c_float * 4)]


class Cars(ctypes.Structure):
    _pack_ = 4
    _fields_ = [("packetID", c_int32), ("numVehicles", c_int32), ("focusVehicle", c_int32), ("serverName", c_char * 512),
                ("vehicleInfo", Veh * 64), ("acInstallPath", c_char * 512), ("isInternalMemoryModuleLoaded", c_int32),
                ("pluginVersion", c_char * 32)]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.OpenFileMappingW.restype = wintypes.HANDLE
_k32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_k32.MapViewOfFile.restype = ctypes.c_void_p
_k32.MapViewOfFile.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]
_k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]


class SharedMap:
    """Memoire partagee EXISTANTE ouverte en lecture seule ; si la vue est plus grande que la memoire
    reelle, l'ouverture echoue proprement (-> donnees indisponibles)."""

    def __init__(self, name, struct):
        self.name, self.struct, self.handle, self.view, self.failed_at = name, struct, None, None, 0

    def read(self):
        if not self.view:
            if time.time() - self.failed_at < 5:
                return None
            h = _k32.OpenFileMappingW(4, False, self.name)
            if not h:
                self.failed_at = time.time()
                return None
            v = _k32.MapViewOfFile(h, 4, 0, 0, ctypes.sizeof(self.struct))
            if not v:
                _k32.CloseHandle(h)
                self.failed_at = time.time()
                return None
            self.handle, self.view = h, v
        return self.struct.from_buffer_copy(ctypes.string_at(self.view, ctypes.sizeof(self.struct)))

    def close(self):
        if self.view:
            _k32.UnmapViewOfFile(self.view)
            _k32.CloseHandle(self.handle)
        self.handle = self.view = None


# ============================================================================ disponibilite
class Availability:
    """Une donnee est 'mesure' des qu'elle varie de facon plausible ; 'indisponible' si elle reste figee
    (souvent a 0) alors que la voiture a roule plus de 30 s, ou si la source n'existe pas."""

    def __init__(self):
        self.seen, self.declared = {}, {}

    def declare(self, name, present):
        """Donnees qui restent normalement constantes (degats...) : disponibles si leur source existe."""
        self.declared[name] = bool(present)

    def feed(self, name, value, moving_time):
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return
        s = self.seen.setdefault(name, {"min": value, "max": value, "n": 0})
        s["min"], s["max"], s["n"] = min(s["min"], value), max(s["max"], value), s["n"] + 1
        s["moving"] = moving_time

    def status(self, name):
        if name in self.declared:
            return "mesure" if self.declared[name] else "indisponible"
        s = self.seen.get(name)
        if not s:
            return "indisponible"
        if s["max"] != s["min"]:
            return "mesure"
        return "indisponible" if s.get("moving", 0) > 30 else "en attente"


# ============================================================================ historique
Sample = collections.namedtuple("Sample", "t speed gas brake clutch steer gear rpm ax ay az yaw vx vz dmg susp engine infl "
                                          "tyres_out spl x z in_pit")


class History:
    def __init__(self, seconds=30, hz=20):
        self.buf = collections.deque(maxlen=seconds * hz)
        self.period, self.last = 1.0 / hz, 0.0

    def add(self, s):
        if s.t - self.last >= self.period * 0.9:
            self.buf.append(s)
            self.last = s.t

    def window(self, now, seconds):
        return [s for s in self.buf if now - s.t <= seconds]

    def clear(self):
        self.buf.clear()


class OppHistory:
    """Historique court des adversaires (vitesse, position sur la piste, coordonnees) et reference de vitesse
    par portion de piste (tour precedent) pour reperer un freinage inhabituel."""
    BINS = 250

    def __init__(self):
        self.buf = collections.defaultdict(lambda: collections.deque(maxlen=200))
        self.ref = collections.defaultdict(dict)    # idx -> bin -> vitesse au tour precedent
        self.cur = collections.defaultdict(dict)    # idx -> bin -> vitesse ce tour
        self.lap = {}
        self.pit = collections.defaultdict(lambda: {"stops": 0, "in_t": None, "durations": [], "laps": []})
        self.last = 0.0

    def add(self, now, idx, v):
        if idx not in self.lap or v.lapCount != self.lap[idx]:
            if idx in self.lap:
                self.ref[idx] = self.cur[idx]
                self.cur[idx] = {}
            self.lap[idx] = v.lapCount
        b = int((v.splinePosition % 1.0) * self.BINS)
        self.cur[idx][b] = v.speedMS * 3.6
        self.buf[idx].append((now, v.speedMS * 3.6, v.splinePosition, v.worldPosition.x, v.worldPosition.z))
        p = self.pit[idx]
        inpit = bool(v.isCarInPitline or v.isCarInPit)
        if inpit and p["in_t"] is None:
            p["in_t"], p["spl_in"] = now, v.splinePosition
        elif not inpit and p["in_t"] is not None:
            dur = now - p["in_t"]
            if dur > 8:
                p["stops"] += 1
                p["durations"].append(dur)
                p["laps"].append(v.lapCount)
                p.setdefault("events", []).append((dur, p.get("spl_in", 0.0), v.splinePosition))
            p["in_t"] = None

    def ref_speed(self, idx, spl):
        b = int((spl % 1.0) * self.BINS)
        r = self.ref.get(idx, {})
        for k in (b, b - 1, b + 1):
            if k % self.BINS in r:
                return r[k % self.BINS]
        return None

    def window(self, idx, now, seconds):
        return [x for x in self.buf.get(idx, []) if now - x[0] <= seconds]


# ============================================================================ lecteur
class Telemetry:
    def __init__(self):
        self.maps = {"phy": SharedMap("Local\\acpmf_physics", Physics), "ext": SharedMap("Local\\acpmf_physics", PhysicsExt),
                     "gfx": SharedMap("Local\\acpmf_graphics", Graphics), "sta": SharedMap("Local\\acpmf_static", Static),
                     "cars": SharedMap("acpmf_cars", Cars)}
        self.avail = Availability()
        self.hist = History()
        self.opp = OppHistory()
        self.moving_time, self.last_t = 0.0, None
        self.ext_ok = None
        self.base = {}          # valeurs de reference en debut de session (moteur, suspensions, gonflage)

    def close(self):
        for m in self.maps.values():
            m.close()

    def reset(self):
        self.hist.clear()
        self.opp = OppHistory()
        self.base = {}
        self.moving_time = 0.0

    def read(self):
        g, p, s, c = (self.maps[k].read() for k in ("gfx", "phy", "sta", "cars"))
        x = self.maps["ext"].read()
        if x is not None and self.ext_ok is None:
            # les champs v1.7 doivent etre plausibles (dommages suspension 0..1, temperatures pneus credibles)
            plaus = all(0 <= d <= 1.0001 for d in x.suspensionDamage) and all(-30 < t < 300 for t in x.tyreTemp)
            self.ext_ok = plaus
        return g, p, s, c, (x if self.ext_ok else None)

    def sample(self, now, g, p, x, car0, internal_ok):
        """car0 = donnees internes de l'app (uniquement si son module memoire interne est charge)."""
        if self.last_t is not None and p.speedKmh > 5:
            self.moving_time += now - self.last_t
        self.last_t = now
        car0 = car0 if internal_ok else None
        susp = list(car0.suspensionDamage) if car0 is not None else (list(x.suspensionDamage) if x is not None else None)
        eng = car0.engineLifeLeft if car0 is not None else None
        infl = list(car0.tyreInflation) if car0 is not None else None
        self.avail.declare("carrosserie", True)
        self.avail.declare("suspensions", susp is not None)
        self.avail.declare("vie_moteur", eng is not None)
        self.avail.declare("gonflage_pneus", infl is not None)
        lv = p.localVelocity
        smp = Sample(now, p.speedKmh, p.gas, p.brake, p.clutch, p.steerAngle, p.gear, p.rpms, p.accG[0], p.accG[1], p.accG[2],
                     p.localAngularVel[1], lv[0], lv[2], tuple(p.carDamage), tuple(susp) if susp else None, eng,
                     tuple(infl) if infl else None, p.numberOfTyresOut, g.normalizedCarPosition, g.carCoordinates[0],
                     g.carCoordinates[2], bool(g.isInPitLane or g.isInPit))
        self.hist.add(smp)
        mt = self.moving_time
        for name, val in (("accelerateur", p.gas), ("frein", p.brake), ("embrayage", p.clutch), ("rapport", p.gear),
                          ("regime", p.rpms), ("direction", p.steerAngle), ("vitesse", p.speedKmh), ("carburant", p.fuel),
                          ("temp_freins", sum(p.brakeTemp)), ("temp_pneus_coeur", sum(p.tyreCoreTemperature)),
                          ("temp_pneus_IMO", sum(p.tyreTempI) + sum(p.tyreTempO)), ("pression_pneus", sum(p.wheelsPressure)),
                          ("usure_pneus", sum(p.tyreWear)), ("repartiteur", p.brakeBias)):
            self.avail.feed(name, val, mt)
        if not self.base and p.speedKmh > 1:
            self.base = {"engine": eng, "susp": susp, "infl": infl, "dmg": list(p.carDamage)}
        return smp
