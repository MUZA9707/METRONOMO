"""Salidas de audio. Todas usan el mismo motor: le piden bloques con renderizar(n).

- ReproductorPC        PC/Mac/Linux con la librería sounddevice (pip install sounddevice)
- ReproductorAndroid   Android con pyjnius + AudioTrack (para apps Kivy / python-for-android)
- exportar_wav()       renderiza a un archivo WAV sin tocar el audio del sistema
"""
from __future__ import annotations

import threading
import time
import wave
from typing import Optional

import numpy as np

from .motor import Metronomo


class _Reproductor:
    """Base: arranca/detiene el audio y entrega los eventos a los suscriptores
    sincronizados con lo que realmente se oye (compensando la latencia de salida)."""

    def __init__(self, metronomo: Metronomo, bloque: int = 256):
        self.m = metronomo
        self.bloque = bloque
        self.latencia_s = 0.0          # la fija cada salida al abrir el dispositivo
        self._t0: Optional[float] = None
        self._corriendo = False
        self._hilo_eventos: Optional[threading.Thread] = None

    # --- API pública ---
    def iniciar(self, cuenta_previa: int = 0):
        self.m.iniciar(cuenta_previa)
        self._t0 = None
        self._corriendo = True
        self._abrir()
        self._hilo_eventos = threading.Thread(target=self._despachar, daemon=True)
        self._hilo_eventos.start()

    def detener(self):
        self._corriendo = False
        self.m.detener()
        self._cerrar()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.detener()

    # --- para las subclases ---
    def _abrir(self):
        raise NotImplementedError

    def _cerrar(self):
        raise NotImplementedError

    def _marcar_inicio(self):
        if self._t0 is None:
            self._t0 = time.perf_counter()

    def _despachar(self):
        pendientes = []
        while self._corriendo or pendientes:
            pendientes.extend(self.m.extraer_eventos())
            if self._t0 is None:
                time.sleep(0.002)
                continue
            ahora = time.perf_counter()
            limite = ahora - self._t0 - self.latencia_s
            listos = [e for e in pendientes if e.tiempo <= limite]
            pendientes = [e for e in pendientes if e.tiempo > limite]
            for e in listos:
                self.m._notificar(e)
            if not self._corriendo:
                break
            time.sleep(0.002)


class ReproductorPC(_Reproductor):
    """Salida para escritorio con sounddevice (PortAudio)."""

    def __init__(self, metronomo: Metronomo, bloque: int = 256, dispositivo=None):
        super().__init__(metronomo, bloque)
        self.dispositivo = dispositivo
        self._stream = None

    def _abrir(self):
        import sounddevice as sd

        def callback(outdata, frames, tiempo, estado):
            self._marcar_inicio()
            outdata[:, 0] = self.m.renderizar(frames)

        self._stream = sd.OutputStream(samplerate=self.m.sr, channels=1, dtype="float32",
                                       blocksize=self.bloque, latency="low",
                                       device=self.dispositivo, callback=callback)
        self.latencia_s = float(self._stream.latency)
        self._stream.start()

    def _cerrar(self):
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None


class ReproductorAndroid(_Reproductor):
    """Salida para Android vía pyjnius (AudioTrack en modo streaming, PCM 16 bits mono).

    Nunca deja que AudioTrack.write() se bloquee: espera con time.sleep() (que suelta el GIL)
    hasta que hay espacio en el búfer. Así la interfaz de Kivy no se congela.
    En buildozer.spec: requirements = python3,kivy,numpy,pyjnius
    """

    def __init__(self, metronomo: Metronomo, bloque: int = 512):
        super().__init__(metronomo, bloque)
        self._track = None
        self._hilo_audio: Optional[threading.Thread] = None
        self._frames_bufer = 0

    def _abrir(self):
        from jnius import autoclass

        AudioTrack = autoclass("android.media.AudioTrack")
        AudioFormat = autoclass("android.media.AudioFormat")
        AudioManager = autoclass("android.media.AudioManager")
        canal = AudioFormat.CHANNEL_OUT_MONO
        formato = AudioFormat.ENCODING_PCM_16BIT
        minimo = AudioTrack.getMinBufferSize(self.m.sr, canal, formato)
        tam = max(minimo * 2, self.bloque * 2 * 4)          # bytes
        self._frames_bufer = tam // 2
        self._track = AudioTrack(AudioManager.STREAM_MUSIC, self.m.sr, canal, formato, tam,
                                 AudioTrack.MODE_STREAM)
        self.latencia_s = self._frames_bufer / self.m.sr
        self._track.play()
        self._hilo_audio = threading.Thread(target=self._bucle_audio, daemon=True)
        self._hilo_audio.start()

    def _bucle_audio(self):
        escritos = 0
        try:
            while self._corriendo:
                # cabeza de reproducción: frames que ya sonaron (entero sin signo de 32 bits)
                reproducidos = self._track.getPlaybackHeadPosition() & 0xFFFFFFFF
                if escritos - reproducidos > self._frames_bufer - self.bloque:
                    time.sleep(0.003)
                    continue
                bloque = self.m.renderizar(self.bloque)
                pcm = (bloque * 32767).astype("<i2").tobytes()
                self._marcar_inicio()
                self._track.write(pcm, 0, len(pcm))
                escritos += self.bloque
        finally:
            try:
                from jnius import detach
                detach()  # obligatorio al terminar un hilo que usó Java
            except Exception:
                pass

    def _cerrar(self):
        self._corriendo = False
        if self._hilo_audio is not None:
            self._hilo_audio.join(timeout=1)
            self._hilo_audio = None
        if self._track is not None:
            self._track.stop()
            self._track.release()
            self._track = None


def exportar_wav(metronomo: Metronomo, ruta: str, segundos: Optional[float] = None,
                 cuenta_previa: int = 0, max_segundos: float = 600.0) -> float:
    """Renderiza a WAV 16 bits. Con segundos=None renderiza hasta que termine la secuencia
    (útil en modo canción). Devuelve la duración escrita en segundos."""
    metronomo.iniciar(cuenta_previa)
    limite = int((segundos if segundos is not None else max_segundos) * metronomo.sr)
    bloques = []
    total = 0
    cola = int(0.5 * metronomo.sr)  # medio segundo extra para que se apague el último golpe
    while total < limite:
        n = min(1024, limite - total)
        bloques.append(metronomo.renderizar(n))
        total += n
        if segundos is None and not metronomo.activo:
            cola -= n
            if cola <= 0:
                break
    metronomo.detener()
    audio = np.concatenate(bloques) if bloques else np.zeros(0, np.float32)
    with wave.open(ruta, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(metronomo.sr)
        w.writeframes((audio * 32767).astype("<i2").tobytes())
    return len(audio) / metronomo.sr
