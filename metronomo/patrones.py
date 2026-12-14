"""Modelos de tiempo: niveles, patrones de compás, tempo, rampas, entrenador y secciones.

Las posiciones dentro del compás se miden en "redondas" (1 = redonda, 0.25 = negra),
así cualquier compás (4/4, 7/8, 5/16...) se describe igual.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import List, Optional, Sequence


class Nivel(IntEnum):
    SILENCIO = 0
    SUAVE = 1
    NORMAL = 2
    ACENTO = 3


# Notación de texto para patrones: X acento, x normal, o suave, . o - silencio
CARACTERES_NIVEL = {"X": Nivel.ACENTO, "x": Nivel.NORMAL, "o": Nivel.SUAVE, ".": Nivel.SILENCIO, "-": Nivel.SILENCIO}
NIVEL_A_CARACTER = {Nivel.ACENTO: "X", Nivel.NORMAL: "x", Nivel.SUAVE: "o", Nivel.SILENCIO: "."}


def _niveles(valores: Optional[Sequence]) -> Optional[List[Nivel]]:
    if valores is None:
        return None
    if isinstance(valores, str):
        return [CARACTERES_NIVEL[c] for c in valores if not c.isspace()]
    return [v if isinstance(v, Nivel) else (Nivel[v] if isinstance(v, str) else Nivel(int(v))) for v in valores]


@dataclass(frozen=True)
class Golpe:
    """Un golpe dentro del compás."""

    posicion: float        # en redondas desde el inicio del compás
    nivel: Nivel
    pulso: int             # índice del pulso (0 = primero)
    sub: int               # índice de subdivisión dentro del pulso (0 = el pulso mismo)

    @property
    def es_subdivision(self) -> bool:
        return self.sub > 0


@dataclass
class Patron:
    """Describe un compás.

    numerador/denominador   compás (4/4, 3/4, 6/8, 7/8...)
    agrupacion              compases irregulares: 7/8 como [2, 2, 3]; cada grupo es un pulso
    acentos                 nivel de cada pulso: "Xxxx", [Nivel.ACENTO, ...] o ["ACENTO", ...]
    subdivision             golpes por pulso (2 = corcheas en 4/4, 3 = tresillos, 4 = semicorcheas)
    nivel_subdivision       nivel de los golpes intermedios
    patron_subdivision      nivel de cada golpe dentro de un pulso, p. ej. "x.o" (tresillo shuffle);
                            sustituye a nivel_subdivision y se repite si el pulso tiene más golpes
    swing                   0 = recto, 1 = swing de tresillo completo (retrasa los golpes impares)
    """

    numerador: int = 4
    denominador: int = 4
    acentos: Optional[Sequence] = None
    agrupacion: Optional[Sequence[int]] = None
    subdivision: int = 1
    nivel_subdivision: Nivel = Nivel.SUAVE
    patron_subdivision: Optional[Sequence] = None
    swing: float = 0.0

    def __post_init__(self):
        if self.numerador < 1:
            raise ValueError("El numerador debe ser >= 1")
        if self.denominador not in (1, 2, 4, 8, 16, 32):
            raise ValueError("El denominador debe ser 1, 2, 4, 8, 16 o 32")
        if self.subdivision < 1:
            raise ValueError("La subdivisión debe ser >= 1")
        if not 0.0 <= self.swing <= 1.0:
            raise ValueError("El swing va de 0.0 a 1.0")
        if self.agrupacion is not None:
            self.agrupacion = [int(g) for g in self.agrupacion]
            if sum(self.agrupacion) != self.numerador or min(self.agrupacion) < 1:
                raise ValueError(f"La agrupación {self.agrupacion} debe sumar {self.numerador}")
        self.nivel_subdivision = _niveles([self.nivel_subdivision])[0]
        self.patron_subdivision = _niveles(self.patron_subdivision)
        n = self.num_pulsos
        if self.acentos is None:
            self.acentos = [Nivel.ACENTO] + [Nivel.NORMAL] * (n - 1)
        else:
            self.acentos = _niveles(self.acentos)
            if len(self.acentos) != n:
                raise ValueError(f"Se esperaban {n} acentos (uno por pulso) y hay {len(self.acentos)}")

    # --- constructores rápidos -----------------------------------------
    @classmethod
    def desde_cadena(cls, cadena: str, denominador: int = 4, subdivision: int = 1, **kw) -> "Patron":
        """Patron.desde_cadena("X x o x") -> 4/4 con acento, normal, suave, normal.
        Los grupos separados por '|' definen la agrupación: "Xx|xx|xxx" con denominador 8 = 7/8 (2+2+3);
        en ese caso el primer carácter de cada grupo es el acento del pulso y el resto
        solo marca cuántas unidades dura el grupo (suenan con nivel_subdivision)."""
        if "|" in cadena:
            grupos = [g.replace(" ", "") for g in cadena.split("|") if g.strip()]
            agr = [len(g) for g in grupos]
            acentos = [CARACTERES_NIVEL[g[0]] for g in grupos]
            return cls(sum(agr), denominador, acentos=acentos, agrupacion=agr, subdivision=subdivision, **kw)
        niveles = _niveles(cadena)
        return cls(len(niveles), denominador, acentos=niveles, subdivision=subdivision, **kw)

    # --- propiedades ------------------------------------------------------
    @property
    def num_pulsos(self) -> int:
        return len(self.agrupacion) if self.agrupacion else self.numerador

    @property
    def duracion(self) -> float:
        """Duración del compás en redondas."""
        return self.numerador / self.denominador

    def longitudes_pulsos(self) -> List[float]:
        if self.agrupacion:
            return [g / self.denominador for g in self.agrupacion]
        return [1 / self.denominador] * self.numerador

    def golpes(self) -> List[Golpe]:
        resultado: List[Golpe] = []
        inicio = 0.0
        for p, largo in enumerate(self.longitudes_pulsos()):
            unidades = self.agrupacion[p] if self.agrupacion else 1
            n_sub = unidades * self.subdivision
            paso = largo / n_sub
            for i in range(n_sub):
                if i == 0:
                    nivel = self.acentos[p]
                elif self.patron_subdivision:
                    nivel = self.patron_subdivision[i % len(self.patron_subdivision)]
                else:
                    nivel = self.nivel_subdivision
                pos = inicio + i * paso
                if self.swing and n_sub % 2 == 0 and i % 2 == 1:
                    pos += paso * self.swing / 3
                resultado.append(Golpe(pos, nivel, p, i))
            inicio += largo
        return resultado

    def como_texto(self) -> str:
        return " ".join(NIVEL_A_CARACTER[n] for n in self.acentos)

    # --- presets -----------------------------------------------------------
    def a_dict(self) -> dict:
        return {
            "numerador": self.numerador, "denominador": self.denominador,
            "acentos": [n.name for n in self.acentos],
            "agrupacion": list(self.agrupacion) if self.agrupacion else None,
            "subdivision": self.subdivision, "nivel_subdivision": self.nivel_subdivision.name,
            "patron_subdivision": [n.name for n in self.patron_subdivision] if self.patron_subdivision else None,
            "swing": self.swing,
        }

    @classmethod
    def desde_dict(cls, d: dict) -> "Patron":
        return cls(**d)


@dataclass
class Tempo:
    """BPM referidos a una figura: figura=4 negra, 8 corchea, 2 blanca; puntillo para 6/8, 12/8..."""

    bpm: float = 120.0
    figura: int = 4
    puntillo: bool = False

    def __post_init__(self):
        if not 10 <= self.bpm <= 1000:
            raise ValueError("El tempo debe estar entre 10 y 1000 BPM")

    @property
    def segundos_por_redonda(self) -> float:
        unidad = (1 / self.figura) * (1.5 if self.puntillo else 1.0)
        return (60.0 / self.bpm) / unidad

    def con_bpm(self, bpm: float) -> "Tempo":
        return Tempo(max(10.0, min(1000.0, bpm)), self.figura, self.puntillo)


@dataclass
class RampaTempo:
    """Cambia el tempo compás a compás.

    Lineal:      RampaTempo(hasta=160, compases=32)          -> sube poco a poco hasta 160 en 32 compases
    Escalonada:  RampaTempo.escalonada(paso=5, cada=4, hasta=180) -> +5 BPM cada 4 compases
    También sirve para bajar (hasta < bpm inicial).
    """

    hasta: float
    compases: int = 16
    paso: Optional[float] = None
    cada: int = 1

    @classmethod
    def escalonada(cls, paso: float, cada: int, hasta: float) -> "RampaTempo":
        return cls(hasta=hasta, compases=0, paso=abs(paso), cada=max(1, cada))

    def bpm_en(self, indice_compas: int, bpm_inicial: float) -> float:
        if indice_compas <= 0:
            return bpm_inicial
        direccion = 1 if self.hasta >= bpm_inicial else -1
        if self.paso is not None:
            bpm = bpm_inicial + direccion * self.paso * (indice_compas // self.cada)
        else:
            fraccion = min(indice_compas / max(1, self.compases), 1.0)
            bpm = bpm_inicial + (self.hasta - bpm_inicial) * fraccion
        return min(bpm, self.hasta) if direccion > 0 else max(bpm, self.hasta)

    def a_dict(self) -> dict:
        return {"hasta": self.hasta, "compases": self.compases, "paso": self.paso, "cada": self.cada}


@dataclass
class Entrenador:
    """Entrenamiento de tiempo interno.

    compases_sonando / compases_silencio: suena N compases y calla M (los eventos siguen llegando
    para la interfaz, marcados como no audibles).
    prob_silencio: probabilidad (0-1) de silenciar cada golpe al azar.
    """

    compases_sonando: int = 0
    compases_silencio: int = 0
    prob_silencio: float = 0.0
    semilla: Optional[int] = None

    def compas_silenciado(self, indice_compas: int) -> bool:
        if self.compases_sonando <= 0 or self.compases_silencio <= 0:
            return False
        ciclo = self.compases_sonando + self.compases_silencio
        return indice_compas % ciclo >= self.compases_sonando

    def a_dict(self) -> dict:
        return {"compases_sonando": self.compases_sonando, "compases_silencio": self.compases_silencio,
                "prob_silencio": self.prob_silencio, "semilla": self.semilla}


@dataclass
class Seccion:
    """Una parte de una canción o rutina: N compases con su propio patrón, tempo o rampa.
    Lo que se deje en None hereda la configuración actual del metrónomo."""

    compases: int
    patron: Optional[Patron] = None
    bpm: Optional[float] = None
    rampa: Optional[RampaTempo] = None
    nombre: str = ""

    def a_dict(self) -> dict:
        return {"compases": self.compases, "patron": self.patron.a_dict() if self.patron else None,
                "bpm": self.bpm, "rampa": self.rampa.a_dict() if self.rampa else None, "nombre": self.nombre}

    @classmethod
    def desde_dict(cls, d: dict) -> "Seccion":
        return cls(d["compases"], Patron.desde_dict(d["patron"]) if d.get("patron") else None,
                   d.get("bpm"), RampaTempo(**d["rampa"]) if d.get("rampa") else None, d.get("nombre", ""))
