"""Metrónomo programable: sonidos, compases, acentos, subdivisiones, swing, polirritmos,
rampas de tempo, entrenador de silencios, modo canción y presets."""
from .motor import Capa, Evento, Metronomo, TapTempo
from .patrones import Entrenador, Golpe, Nivel, Patron, RampaTempo, Seccion, Tempo
from .salidas import ReproductorAndroid, ReproductorPC, exportar_wav
from .sonidos import KitSonidos, Sonido

__all__ = [
    "Metronomo", "Capa", "Evento", "TapTempo",
    "Patron", "Nivel", "Golpe", "Tempo", "RampaTempo", "Entrenador", "Seccion",
    "Sonido", "KitSonidos",
    "ReproductorPC", "ReproductorAndroid", "exportar_wav",
]
__version__ = "1.0.0"
