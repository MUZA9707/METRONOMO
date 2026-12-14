"""Sonidos del metrónomo: síntesis integrada, carga de WAV y kits por nivel de acento."""
from __future__ import annotations

import wave
from dataclasses import dataclass, field
from typing import Dict, Optional

import numpy as np

from .patrones import Nivel

SR_PREDETERMINADA = 44100

# Parámetros por defecto de cada sonido sintetizado: (frecuencia Hz, duración s)
TIPOS_SINTETIZADOS = {
    "beep": (1000.0, 0.08),
    "click": (3000.0, 0.03),
    "madera": (1200.0, 0.06),
    "cencerro": (800.0, 0.25),
    "hihat": (8000.0, 0.06),
    "bombo": (60.0, 0.25),
    "clave": (2500.0, 0.04),
}


def _envolvente(n: int, sr: int, caida: float, ataque: float = 0.001) -> np.ndarray:
    t = np.arange(n) / sr
    env = np.exp(-t / max(caida, 1e-4))
    a = int(ataque * sr)
    if 0 < a < n:
        env[:a] *= np.linspace(0.0, 1.0, a)
    return env


def _sintetizar(tipo: str, frecuencia: float, duracion: float, sr: int) -> np.ndarray:
    n = max(1, int(duracion * sr))
    t = np.arange(n) / sr
    rng = np.random.default_rng(1234)  # determinista: el mismo sonido siempre
    if tipo == "beep":
        y = np.sin(2 * np.pi * frecuencia * t) * _envolvente(n, sr, duracion / 4, 0.002)
    elif tipo == "click":
        y = (0.6 * np.sin(2 * np.pi * frecuencia * t) + 0.4 * rng.uniform(-1, 1, n))
        y *= _envolvente(n, sr, duracion / 6, 0.0003)
    elif tipo == "madera":
        y = (np.sin(2 * np.pi * frecuencia * t) + 0.5 * np.sin(2 * np.pi * frecuencia * 2.76 * t))
        y *= _envolvente(n, sr, duracion / 5, 0.0005)
    elif tipo == "cencerro":
        r = frecuencia / 800.0
        y = np.sign(np.sin(2 * np.pi * 540 * r * t)) + np.sign(np.sin(2 * np.pi * 800 * r * t))
        y *= 0.5 * _envolvente(n, sr, duracion / 4, 0.001)
    elif tipo == "hihat":
        ruido = rng.uniform(-1, 1, n)
        y = np.diff(ruido, prepend=0.0)  # filtro paso-altos sencillo
        y *= _envolvente(n, sr, duracion / 4, 0.0005)
    elif tipo == "bombo":
        f = frecuencia + (frecuencia * 2.5) * np.exp(-t / 0.03)  # barrido de tono
        fase = 2 * np.pi * np.cumsum(f) / sr
        y = np.sin(fase) * _envolvente(n, sr, duracion / 3, 0.001)
    elif tipo == "clave":
        y = np.sin(2 * np.pi * frecuencia * t) * _envolvente(n, sr, duracion / 5, 0.0003)
    else:
        raise ValueError(f"Tipo de sonido desconocido: {tipo!r}. Opciones: {sorted(TIPOS_SINTETIZADOS)}")
    pico = np.max(np.abs(y)) or 1.0
    return (y / pico).astype(np.float32)


def _remuestrear(datos: np.ndarray, factor: float) -> np.ndarray:
    """Cambia la longitud por `factor` (factor < 1 acorta = sube el tono)."""
    n_nuevo = max(1, int(round(len(datos) * factor)))
    x_viejo = np.arange(len(datos))
    x_nuevo = np.linspace(0, len(datos) - 1, n_nuevo)
    return np.interp(x_nuevo, x_viejo, datos).astype(np.float32)


def _leer_wav(ruta: str) -> tuple[np.ndarray, int]:
    with wave.open(ruta, "rb") as w:
        canales, ancho, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        crudo = w.readframes(n)
    if ancho == 1:
        datos = (np.frombuffer(crudo, np.uint8).astype(np.float32) - 128) / 128
    elif ancho == 2:
        datos = np.frombuffer(crudo, "<i2").astype(np.float32) / 32768
    elif ancho == 3:
        b = np.frombuffer(crudo, np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        datos = v.astype(np.float32) / (1 << 23)
    elif ancho == 4:
        datos = np.frombuffer(crudo, "<i4").astype(np.float32) / (1 << 31)
    else:
        raise ValueError(f"Ancho de muestra no soportado: {ancho} bytes")
    if canales > 1:
        datos = datos.reshape(-1, canales).mean(axis=1)
    return datos.astype(np.float32), sr


@dataclass
class Sonido:
    """Un sonido mono en float32 listo para mezclar.

    Créalo con `Sonido.sintetizado(...)`, `Sonido.desde_wav(...)` o `Sonido.desde_array(...)`.
    Las transformaciones (`con_volumen`, `con_tono`) devuelven un sonido nuevo.
    """

    datos: np.ndarray
    sr: int = SR_PREDETERMINADA
    origen: Optional[dict] = field(default=None, repr=False)  # para guardar en presets

    @property
    def duracion(self) -> float:
        return len(self.datos) / self.sr

    # --- constructores -------------------------------------------------
    @classmethod
    def sintetizado(cls, tipo: str = "beep", frecuencia: Optional[float] = None,
                    duracion: Optional[float] = None, volumen: float = 1.0,
                    sr: int = SR_PREDETERMINADA) -> "Sonido":
        f_def, d_def = TIPOS_SINTETIZADOS.get(tipo, (1000.0, 0.08))
        f = float(frecuencia or f_def)
        d = float(duracion or d_def)
        s = cls(_sintetizar(tipo, f, d, sr) * volumen, sr,
                {"fuente": "sintetizado", "tipo": tipo, "frecuencia": f, "duracion": d})
        if volumen != 1.0:
            s.origen["volumen"] = volumen
        return s

    @classmethod
    def desde_wav(cls, ruta: str, sr: int = SR_PREDETERMINADA, volumen: float = 1.0,
                  recortar: Optional[float] = None) -> "Sonido":
        """Carga un WAV (8/16/24/32 bits, mono o estéreo) y lo convierte a la frecuencia del motor."""
        datos, sr_archivo = _leer_wav(ruta)
        if sr_archivo != sr:
            datos = _remuestrear(datos, sr / sr_archivo)
        if recortar:
            datos = datos[: int(recortar * sr)]
        s = cls(datos * volumen, sr, {"fuente": "wav", "ruta": ruta})
        if volumen != 1.0:
            s.origen["volumen"] = volumen
        if recortar:
            s.origen["recortar"] = recortar
        return s

    @classmethod
    def desde_array(cls, datos, sr: int = SR_PREDETERMINADA) -> "Sonido":
        """Usa muestras propias (float en -1..1). No se puede guardar en un preset."""
        return cls(np.asarray(datos, dtype=np.float32).ravel(), sr, None)

    # --- transformaciones ---------------------------------------------
    def con_volumen(self, volumen: float) -> "Sonido":
        o = dict(self.origen) if self.origen else None
        if o is not None:
            o["volumen"] = o.get("volumen", 1.0) * volumen
        return Sonido(self.datos * volumen, self.sr, o)

    def con_tono(self, semitonos: float) -> "Sonido":
        """Sube o baja el tono (también cambia la duración, como un sampler clásico)."""
        o = dict(self.origen) if self.origen else None
        if o is not None:
            o["semitonos"] = o.get("semitonos", 0.0) + semitonos
        return Sonido(_remuestrear(self.datos, 2 ** (-semitonos / 12)), self.sr, o)

    def remuestreado(self, sr: int) -> "Sonido":
        if sr == self.sr:
            return self
        return Sonido(_remuestrear(self.datos, sr / self.sr), sr, self.origen)

    # --- presets --------------------------------------------------------
    def a_dict(self) -> dict:
        if self.origen is None:
            raise ValueError("Este sonido viene de un array y no se puede guardar en un preset; "
                             "guárdalo como WAV y cárgalo con Sonido.desde_wav().")
        return dict(self.origen)

    @classmethod
    def desde_dict(cls, d: dict, sr: int = SR_PREDETERMINADA) -> "Sonido":
        if d["fuente"] == "sintetizado":
            s = cls.sintetizado(d["tipo"], d["frecuencia"], d["duracion"], sr=sr)
        elif d["fuente"] == "wav":
            s = cls.desde_wav(d["ruta"], sr=sr, recortar=d.get("recortar"))
        else:
            raise ValueError(f"Fuente de sonido desconocida: {d['fuente']}")
        if d.get("semitonos"):
            s = s.con_tono(d["semitonos"])
        if d.get("volumen", 1.0) != 1.0:
            s = s.con_volumen(d["volumen"])
        return s


# Kits predefinidos: nivel -> (tipo, frecuencia, volumen)
KITS_PREDEFINIDOS = {
    "clasico": {"acento": ("beep", 1500, 1.0), "normal": ("beep", 1000, 0.8),
                "suave": ("beep", 800, 0.5), "subdivision": ("beep", 800, 0.4)},
    "click": {"acento": ("click", 4000, 1.0), "normal": ("click", 2500, 0.8),
              "suave": ("click", 2000, 0.5), "subdivision": ("click", 2000, 0.4)},
    "madera": {"acento": ("madera", 1500, 1.0), "normal": ("madera", 1100, 0.8),
               "suave": ("madera", 900, 0.55), "subdivision": ("madera", 900, 0.45)},
    "cencerro": {"acento": ("cencerro", 900, 1.0), "normal": ("cencerro", 800, 0.7),
                 "suave": ("cencerro", 700, 0.45), "subdivision": ("cencerro", 700, 0.35)},
    "electronico": {"acento": ("bombo", 60, 1.0), "normal": ("clave", 2500, 0.8),
                    "suave": ("hihat", 8000, 0.5), "subdivision": ("hihat", 8000, 0.4)},
}


@dataclass
class KitSonidos:
    """Asigna un sonido a cada nivel: ACENTO, NORMAL, SUAVE y a las subdivisiones.

    Si a un nivel no se le asigna sonido, se usa el de NORMAL.
    """

    acento: Optional[Sonido] = None
    normal: Optional[Sonido] = None
    suave: Optional[Sonido] = None
    subdivision: Optional[Sonido] = None
    nombre: str = "personalizado"

    @classmethod
    def predefinido(cls, nombre: str = "clasico", sr: int = SR_PREDETERMINADA) -> "KitSonidos":
        if nombre not in KITS_PREDEFINIDOS:
            raise ValueError(f"Kit desconocido: {nombre!r}. Opciones: {sorted(KITS_PREDEFINIDOS)}")
        partes = {k: Sonido.sintetizado(t, f, volumen=v, sr=sr)
                  for k, (t, f, v) in KITS_PREDEFINIDOS[nombre].items()}
        return cls(nombre=nombre, **partes)

    @staticmethod
    def disponibles() -> list[str]:
        return sorted(KITS_PREDEFINIDOS)

    def sonido_para(self, nivel: Nivel, es_subdivision: bool) -> Optional[Sonido]:
        if nivel == Nivel.SILENCIO:
            return None
        if es_subdivision and self.subdivision is not None and nivel == Nivel.SUAVE:
            return self.subdivision
        s = {Nivel.ACENTO: self.acento, Nivel.NORMAL: self.normal, Nivel.SUAVE: self.suave}[nivel]
        return s or self.normal or self.acento

    def con(self, **cambios: Sonido) -> "KitSonidos":
        """Copia del kit cambiando algunos sonidos: kit.con(acento=Sonido.desde_wav('bombo.wav'))."""
        d = {k: getattr(self, k) for k in ("acento", "normal", "suave", "subdivision")}
        d.update(cambios)
        return KitSonidos(nombre=self.nombre + "*", **d)

    def remuestreado(self, sr: int) -> "KitSonidos":
        d = {k: (getattr(self, k).remuestreado(sr) if getattr(self, k) else None)
             for k in ("acento", "normal", "suave", "subdivision")}
        return KitSonidos(nombre=self.nombre, **d)

    def a_dict(self) -> dict:
        d: Dict[str, object] = {"nombre": self.nombre}
        for k in ("acento", "normal", "suave", "subdivision"):
            s = getattr(self, k)
            d[k] = s.a_dict() if s else None
        return d

    @classmethod
    def desde_dict(cls, d: dict, sr: int = SR_PREDETERMINADA) -> "KitSonidos":
        partes = {k: (Sonido.desde_dict(d[k], sr) if d.get(k) else None)
                  for k in ("acento", "normal", "suave", "subdivision")}
        return cls(nombre=d.get("nombre", "personalizado"), **partes)
