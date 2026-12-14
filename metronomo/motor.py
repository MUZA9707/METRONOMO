"""Motor del metrónomo: genera el audio con precisión de muestra.

El motor no sabe nada del dispositivo de audio: cualquier salida le pide bloques con
`renderizar(n)` y recibe un array float32 mono. Así el tiempo nunca depende de sleep()
ni de la carga del sistema, y el mismo motor sirve en PC, Android o para exportar WAV.
"""
from __future__ import annotations

import json
import random
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Deque, List, Optional, Sequence, Union

import numpy as np

from .patrones import Entrenador, Golpe, Nivel, Patron, RampaTempo, Seccion, Tempo
from .sonidos import SR_PREDETERMINADA, KitSonidos, Sonido


@dataclass
class Capa:
    """Una voz del metrónomo con su propio patrón y sonidos.

    ajustar_a_compas=True estira o comprime el patrón de la capa para que dure exactamente
    un compás de la capa principal: así se hacen polirritmos (3 contra 4, 5 contra 4...).
    Con False la capa corre a su propio ciclo con el mismo tempo (polimetría: 5/4 contra 4/4).
    """

    patron: Patron
    kit: KitSonidos
    volumen: float = 1.0
    silenciada: bool = False
    ajustar_a_compas: bool = False
    nombre: str = ""

    def a_dict(self) -> dict:
        return {"patron": self.patron.a_dict(), "kit": self.kit.a_dict(), "volumen": self.volumen,
                "silenciada": self.silenciada, "ajustar_a_compas": self.ajustar_a_compas, "nombre": self.nombre}


@dataclass
class Evento:
    """Lo que el motor avisa a la interfaz.

    tipo: "golpe", "compas", "seccion" o "fin".
    muestra/tiempo: cuándo SUENA (en muestras / segundos desde iniciar()), no cuándo se calculó.
    """

    tipo: str
    muestra: int
    tiempo: float
    compas: int = 0
    pulso: int = 0
    sub: int = 0
    nivel: Nivel = Nivel.SILENCIO
    audible: bool = True
    capa: int = 0
    bpm: float = 0.0
    cuenta_previa: bool = False
    seccion: Optional[str] = None

    @property
    def es_subdivision(self) -> bool:
        return self.sub > 0


@dataclass
class _Programado:
    pos: float            # en redondas desde el inicio del compás
    sonido: Optional[Sonido]
    ganancia: float
    evento: Evento


class Metronomo:
    """API principal.

        m = Metronomo(bpm=100, patron=Patron(7, 8, agrupacion=[2, 2, 3]), kit="madera")
        m.suscribir(lambda e: print(e.compas, e.pulso) if e.tipo == "golpe" and not e.es_subdivision else None)
        m.iniciar(cuenta_previa=1)
        bloque = m.renderizar(512)   # lo llama la salida de audio
    """

    def __init__(self, bpm: float = 120.0, patron: Optional[Patron] = None,
                 kit: Union[str, KitSonidos] = "clasico", sr: int = SR_PREDETERMINADA,
                 figura: int = 4, puntillo: bool = False, volumen: float = 0.8):
        self.sr = sr
        self._lock = threading.RLock()
        self._tempo = Tempo(bpm, figura, puntillo)
        self.volumen = volumen
        kit_obj = KitSonidos.predefinido(kit, sr) if isinstance(kit, str) else kit.remuestreado(sr)
        self.capas: List[Capa] = [Capa(patron or Patron(), kit_obj, nombre="principal")]
        self._rampa: Optional[RampaTempo] = None
        self._rampa_inicio = 0
        self._rampa_bpm_base = bpm
        self.entrenador: Optional[Entrenador] = None
        self._rng = random.Random()
        self._secuencia: List[Seccion] = []
        self._repetir_secuencia = False
        self._suscriptores: List[Callable[[Evento], None]] = []
        self._eventos: Deque[Evento] = deque(maxlen=4096)
        self._reiniciar_estado()

    # ======================================================================
    # Configuración (todo es seguro de llamar mientras suena)
    # ======================================================================
    @property
    def bpm(self) -> float:
        """Tempo base. Durante una rampa, `bpm_actual` da el tempo que está sonando."""
        return self._tempo.bpm

    @bpm.setter
    def bpm(self, valor: float):
        self.establecer_tempo(valor)

    @property
    def bpm_actual(self) -> float:
        return self._bpm_compas

    def establecer_tempo(self, bpm: float, figura: Optional[int] = None,
                         puntillo: Optional[bool] = None, inmediato: bool = True):
        """Cambia el tempo. inmediato=True lo aplica en el golpe siguiente sin perder el lugar
        dentro del compás; False espera al siguiente compás."""
        with self._lock:
            self._tempo = Tempo(bpm, figura or self._tempo.figura,
                                self._tempo.puntillo if puntillo is None else puntillo)
            self._rampa_bpm_base = bpm
            self._rampa_inicio = self._compas_global + 1
            if inmediato and self._activo and self._compas_programado:
                self._retemporizar_compas_actual(self._tempo)

    @property
    def patron(self) -> Patron:
        return self.capas[0].patron

    @patron.setter
    def patron(self, p: Patron):
        """El nuevo patrón entra en el siguiente compás (nunca corta uno a la mitad)."""
        with self._lock:
            self.capas[0].patron = p

    @property
    def kit(self) -> KitSonidos:
        return self.capas[0].kit

    @kit.setter
    def kit(self, k: Union[str, KitSonidos]):
        with self._lock:
            self.capas[0].kit = KitSonidos.predefinido(k, self.sr) if isinstance(k, str) else k.remuestreado(self.sr)

    def cambiar_sonido(self, nivel: str, sonido: Sonido, capa: int = 0):
        """Cambia un solo sonido: m.cambiar_sonido("acento", Sonido.desde_wav("bombo.wav"))."""
        if nivel not in ("acento", "normal", "suave", "subdivision"):
            raise ValueError("nivel debe ser 'acento', 'normal', 'suave' o 'subdivision'")
        with self._lock:
            c = self.capas[capa]
            c.kit = c.kit.con(**{nivel: sonido.remuestreado(self.sr)})

    def agregar_capa(self, patron: Patron, kit: Union[str, KitSonidos] = "click", volumen: float = 0.8,
                     ajustar_a_compas: bool = True, nombre: str = "") -> Capa:
        with self._lock:
            kit_obj = KitSonidos.predefinido(kit, self.sr) if isinstance(kit, str) else kit.remuestreado(self.sr)
            capa = Capa(patron, kit_obj, volumen, False, ajustar_a_compas, nombre or f"capa{len(self.capas)}")
            self.capas.append(capa)
            return capa

    def quitar_capa(self, indice: int):
        if indice == 0:
            raise ValueError("La capa principal no se puede quitar")
        with self._lock:
            del self.capas[indice]

    def establecer_rampa(self, rampa: Optional[RampaTempo]):
        """Arranca una rampa desde el siguiente compás (None la quita y vuelve al tempo base)."""
        with self._lock:
            self._rampa = rampa
            self._rampa_inicio = self._compas_global + 1
            self._rampa_bpm_base = self._bpm_compas if self._activo else self._tempo.bpm

    def establecer_entrenador(self, entrenador: Optional[Entrenador]):
        with self._lock:
            self.entrenador = entrenador
            self._rng = random.Random(entrenador.semilla if entrenador else None)

    def establecer_secuencia(self, secciones: Sequence[Seccion], repetir: bool = False):
        """Modo canción/rutina. Al terminar (sin repetir) el metrónomo se detiene y emite 'fin'."""
        with self._lock:
            self._secuencia = list(secciones)
            self._repetir_secuencia = repetir

    # ======================================================================
    # Transporte
    # ======================================================================
    def iniciar(self, cuenta_previa: int = 0):
        """Empieza desde cero. cuenta_previa = compases de entrada (solo capa principal,
        sin rampa ni entrenador; los eventos llevan cuenta_previa=True y compás negativo)."""
        with self._lock:
            self._reiniciar_estado()
            self._cuenta_previa_restante = max(0, cuenta_previa)
            self._rampa_inicio = 0
            self._rampa_bpm_base = self._tempo.bpm
            self._activo = True

    def detener(self):
        with self._lock:
            self._activo = False
            self._pendientes.clear()

    @property
    def activo(self) -> bool:
        return self._activo

    @property
    def posicion(self) -> dict:
        """Dónde va: compás, sección, bpm y segundos transcurridos."""
        with self._lock:
            sec = self._secuencia[self._idx_seccion].nombre if self._secuencia and self._activo else None
            return {"compas": self._compas_global, "seccion": sec, "bpm": self._bpm_compas,
                    "segundos": self._muestra / self.sr, "activo": self._activo}

    # ======================================================================
    # Eventos
    # ======================================================================
    def suscribir(self, callback: Callable[[Evento], None]) -> Callable[[], None]:
        """Registra un callback. Lo llama la salida de audio (en su hilo de eventos) justo
        cuando el golpe suena. Devuelve una función para cancelar la suscripción."""
        self._suscriptores.append(callback)
        return lambda: self._suscriptores.remove(callback) if callback in self._suscriptores else None

    def extraer_eventos(self) -> List[Evento]:
        """Vacía la cola de eventos programados (para salidas de audio o para sondear desde la UI)."""
        with self._lock:
            ev = list(self._eventos)
            self._eventos.clear()
            return ev

    def _notificar(self, evento: Evento):
        for cb in list(self._suscriptores):
            try:
                cb(evento)
            except Exception as exc:  # un callback roto no debe tumbar el audio
                print(f"[metronomo] error en callback: {exc!r}")

    # ======================================================================
    # Render
    # ======================================================================
    def renderizar(self, n: int) -> np.ndarray:
        """Devuelve los siguientes `n` frames de audio (float32 mono, -1..1)."""
        salida = np.zeros(n, dtype=np.float32)
        with self._lock:
            fin = self._muestra + n
            while self._activo and self._siguiente_compas < fin:
                self._preparar_compas()
            # activar golpes que empiezan en este bloque
            while self._pendientes and self._pendientes[0][0] < fin:
                muestra, sonido, ganancia, ev = self._pendientes.pop(0)
                self._emitir(ev)  # se avisa solo cuando ya entra al audio
                if sonido is not None and ganancia > 0:
                    self._voces.append([sonido.datos, 0, max(0, muestra - self._muestra), ganancia])
            # mezclar voces
            vivas = []
            for voz in self._voces:
                datos, leido, desfase, ganancia = voz
                cuantos = min(len(datos) - leido, n - desfase)
                if cuantos > 0:
                    salida[desfase:desfase + cuantos] += datos[leido:leido + cuantos] * ganancia
                    voz[1] += cuantos
                    voz[2] = 0
                if voz[1] < len(datos):
                    vivas.append(voz)
            self._voces = vivas
            self._muestra = fin
            vol = self.volumen
        salida *= vol
        np.clip(salida, -1.0, 1.0, out=salida)
        return salida

    # ----------------------------------------------------------------------
    def _reiniciar_estado(self):
        self._activo = False
        self._muestra = 0
        self._siguiente_compas = 0.0       # muestra (float) donde empieza el próximo compás
        self._inicio_compas = 0.0
        self._compas_global = -1
        self._compas_en_seccion = -1
        self._idx_seccion = 0
        self._cuenta_previa_restante = 0
        self._bpm_compas = self._tempo.bpm
        self._tempo_compas = self._tempo
        self._dur_compas = self.capas[0].patron.duracion
        self._redondas_abs = 0.0          # posición absoluta (para capas en polimetría)
        self._compas_programado: List[_Programado] = []
        self._pendientes: List[tuple] = []  # (muestra, sonido, ganancia, evento) ordenados
        self._voces: List[list] = []
        self._eventos.clear()

    def _emitir(self, ev: Evento):
        self._eventos.append(ev)

    def _preparar_compas(self):
        inicio = self._siguiente_compas
        es_cuenta = self._cuenta_previa_restante > 0
        seccion: Optional[Seccion] = None

        if es_cuenta:
            self._cuenta_previa_restante -= 1
            numero = -(self._cuenta_previa_restante + 1)
            patron = self.capas[0].patron
            tempo = self._tempo
        else:
            self._compas_global += 1
            numero = self._compas_global
            if self._secuencia:
                self._compas_en_seccion += 1
                if self._compas_en_seccion >= self._secuencia[self._idx_seccion].compases:
                    self._idx_seccion += 1
                    self._compas_en_seccion = 0
                    if self._idx_seccion >= len(self._secuencia):
                        if not self._repetir_secuencia:
                            self._activo = False
                            self._emitir(Evento("fin", int(inicio), inicio / self.sr, compas=numero))
                            self._siguiente_compas = float("inf")
                            return
                        self._idx_seccion = 0
                seccion = self._secuencia[self._idx_seccion]
                if self._compas_en_seccion == 0:
                    self._emitir(Evento("seccion", int(round(inicio)), inicio / self.sr, compas=numero,
                                        seccion=seccion.nombre or f"seccion{self._idx_seccion + 1}"))
            patron = (seccion.patron if seccion and seccion.patron else self.capas[0].patron)
            tempo = self._calcular_tempo(seccion)

        self._tempo_compas = tempo
        self._bpm_compas = tempo.bpm
        self._dur_compas = patron.duracion
        self._inicio_compas = inicio
        mpr = tempo.segundos_por_redonda * self.sr  # muestras por redonda

        silenciado = (not es_cuenta and self.entrenador is not None
                      and self.entrenador.compas_silenciado(numero))
        self._emitir(Evento("compas", int(round(inicio)), inicio / self.sr, compas=numero, bpm=tempo.bpm,
                            audible=not silenciado, cuenta_previa=es_cuenta,
                            seccion=seccion.nombre if seccion else None))

        programados: List[_Programado] = []
        capas = [self.capas[0]] if es_cuenta else self.capas
        for i_capa, capa in enumerate(capas):
            p_capa = patron if i_capa == 0 else capa.patron
            for golpe, pos in self._golpes_de_capa(i_capa, p_capa, capa, patron.duracion):
                nivel = golpe.nivel
                if es_cuenta and golpe.sub == 0:
                    nivel = Nivel.ACENTO if golpe.pulso == 0 else Nivel.NORMAL
                audible = nivel != Nivel.SILENCIO and not capa.silenciada and not silenciado
                if audible and not es_cuenta and self.entrenador and self.entrenador.prob_silencio > 0:
                    audible = self._rng.random() >= self.entrenador.prob_silencio
                sonido = capa.kit.sonido_para(nivel, golpe.es_subdivision) if audible else None
                ev = Evento("golpe", 0, 0.0, compas=numero, pulso=golpe.pulso, sub=golpe.sub, nivel=nivel,
                            audible=sonido is not None, capa=i_capa, bpm=tempo.bpm, cuenta_previa=es_cuenta)
                programados.append(_Programado(pos, sonido, capa.volumen, ev))
        programados.sort(key=lambda x: x.pos)
        self._compas_programado = programados
        self._programar_desde(0.0, inicio, mpr)
        self._siguiente_compas = inicio + patron.duracion * mpr
        if not es_cuenta:
            self._redondas_abs += patron.duracion

    def _golpes_de_capa(self, i_capa: int, p_capa: Patron, capa: Capa, dur_principal: float):
        if i_capa == 0:
            return [(g, g.posicion) for g in p_capa.golpes()]
        if capa.ajustar_a_compas:
            escala = dur_principal / p_capa.duracion
            return [(g, g.posicion * escala) for g in p_capa.golpes()]
        # polimetría: la capa sigue su propio ciclo en tiempo absoluto
        resultado = []
        ciclo = p_capa.duracion
        ini, fin = self._redondas_abs, self._redondas_abs + dur_principal
        k = int(ini // ciclo)
        while k * ciclo < fin:
            for g in p_capa.golpes():
                abs_pos = k * ciclo + g.posicion
                if ini - 1e-9 <= abs_pos < fin - 1e-9:
                    resultado.append((g, abs_pos - ini))
            k += 1
        return resultado

    def _programar_desde(self, pos_min: float, inicio: float, mpr: float):
        """Pasa los golpes del compás actual (pos >= pos_min) a la cola de muestras."""
        nuevos = []
        for p in self._compas_programado:
            if p.pos + 1e-9 < pos_min:
                continue
            m = int(round(inicio + p.pos * mpr))
            p.evento.muestra = m
            p.evento.tiempo = m / self.sr
            p.evento.bpm = self._bpm_compas
            nuevos.append((m, p.sonido, p.ganancia, p.evento))
        self._pendientes.extend(nuevos)
        self._pendientes.sort(key=lambda x: x[0])

    def _retemporizar_compas_actual(self, tempo: Tempo):
        """Cambio de tempo inmediato: conserva la posición dentro del compás."""
        mpr_viejo = self._tempo_compas.segundos_por_redonda * self.sr
        pos_actual = (self._muestra - self._inicio_compas) / mpr_viejo
        if pos_actual >= self._dur_compas:
            return
        mpr_nuevo = tempo.segundos_por_redonda * self.sr
        nuevo_inicio = self._muestra - pos_actual * mpr_nuevo
        self._pendientes = [x for x in self._pendientes if x[0] < self._muestra]
        self._tempo_compas = tempo
        self._bpm_compas = tempo.bpm
        self._inicio_compas = nuevo_inicio
        self._programar_desde(pos_actual, nuevo_inicio, mpr_nuevo)
        self._siguiente_compas = nuevo_inicio + self._dur_compas * mpr_nuevo

    def _calcular_tempo(self, seccion: Optional[Seccion]) -> Tempo:
        if seccion is not None:
            base = seccion.bpm if seccion.bpm is not None else self._tempo.bpm
            if seccion.rampa:
                return self._tempo.con_bpm(seccion.rampa.bpm_en(self._compas_en_seccion, base))
            if seccion.bpm is not None:
                return self._tempo.con_bpm(base)
        if self._rampa:
            return self._tempo.con_bpm(
                self._rampa.bpm_en(self._compas_global - self._rampa_inicio, self._rampa_bpm_base))
        return self._tempo

    # ======================================================================
    # Presets
    # ======================================================================
    def a_dict(self) -> dict:
        with self._lock:
            return {
                "version": 1, "sr": self.sr, "volumen": self.volumen,
                "tempo": {"bpm": self._tempo.bpm, "figura": self._tempo.figura, "puntillo": self._tempo.puntillo},
                "capas": [c.a_dict() for c in self.capas],
                "rampa": self._rampa.a_dict() if self._rampa else None,
                "entrenador": self.entrenador.a_dict() if self.entrenador else None,
                "secuencia": [s.a_dict() for s in self._secuencia],
                "repetir_secuencia": self._repetir_secuencia,
            }

    @classmethod
    def desde_dict(cls, d: dict) -> "Metronomo":
        sr = d.get("sr", SR_PREDETERMINADA)
        capas = d["capas"]
        t = d["tempo"]
        m = cls(t["bpm"], Patron.desde_dict(capas[0]["patron"]), KitSonidos.desde_dict(capas[0]["kit"], sr),
                sr=sr, figura=t["figura"], puntillo=t["puntillo"], volumen=d.get("volumen", 0.8))
        m.capas[0].volumen = capas[0]["volumen"]
        m.capas[0].silenciada = capas[0]["silenciada"]
        for c in capas[1:]:
            capa = m.agregar_capa(Patron.desde_dict(c["patron"]), KitSonidos.desde_dict(c["kit"], sr),
                                  c["volumen"], c["ajustar_a_compas"], c["nombre"])
            capa.silenciada = c["silenciada"]
        if d.get("rampa"):
            m.establecer_rampa(RampaTempo(**d["rampa"]))
        if d.get("entrenador"):
            m.establecer_entrenador(Entrenador(**d["entrenador"]))
        if d.get("secuencia"):
            m.establecer_secuencia([Seccion.desde_dict(s) for s in d["secuencia"]], d.get("repetir_secuencia", False))
        return m

    def guardar_preset(self, ruta: str):
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(self.a_dict(), f, ensure_ascii=False, indent=2)

    @classmethod
    def cargar_preset(cls, ruta: str) -> "Metronomo":
        with open(ruta, encoding="utf-8") as f:
            return cls.desde_dict(json.load(f))


class TapTempo:
    """Marca el tempo tocando: cada tap() devuelve el BPM estimado (o None con un solo toque)."""

    def __init__(self, max_toques: int = 6, reinicio_s: float = 2.0):
        self.max_toques = max_toques
        self.reinicio_s = reinicio_s
        self._toques: Deque[float] = deque(maxlen=max_toques)

    def tap(self, ahora: Optional[float] = None) -> Optional[float]:
        ahora = time.perf_counter() if ahora is None else ahora
        if self._toques and ahora - self._toques[-1] > self.reinicio_s:
            self._toques.clear()
        self._toques.append(ahora)
        if len(self._toques) < 2:
            return None
        intervalos = np.diff(np.array(self._toques))
        return round(60.0 / float(np.median(intervalos)), 1)

    def reiniciar(self):
        self._toques.clear()
