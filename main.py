"""Metrónomo para Android (Kivy) sobre la API `metronomo`.

En PC también corre para probarlo:  pip install kivy numpy sounddevice  y  python main.py
El APK se genera con buildozer (ver buildozer.spec y README).
"""
from __future__ import annotations

import json
import os
import queue
import threading
import time

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Ellipse, Line
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.slider import Slider
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.uix.togglebutton import ToggleButton
from kivy.uix.widget import Widget
from kivy.utils import get_color_from_hex as hexc, platform

from metronomo import Entrenador, KitSonidos, Metronomo, Nivel, Patron, RampaTempo, TapTempo
from metronomo.patrones import NIVEL_A_CARACTER
from metronomo.salidas import _Reproductor

C = {"fondo": hexc("#1e1f24"), "panel": hexc("#2a2c33"), "texto": hexc("#e8e8ea"), "tenue": hexc("#8b8d96"),
     "acento": hexc("#ff7a45"), "normal": hexc("#4fa3ff"), "suave": hexc("#3d5f86"), "apagado": hexc("#3a3c44")}
CICLO = [Nivel.ACENTO, Nivel.NORMAL, Nivel.SUAVE, Nivel.SILENCIO]
COLOR_NIVEL = {Nivel.ACENTO: C["acento"], Nivel.NORMAL: C["normal"], Nivel.SUAVE: C["suave"], Nivel.SILENCIO: C["apagado"]}
SUBDIVISIONES = {"Ninguna": 1, "Corcheas": 2, "Tresillos": 3, "Semicorcheas": 4, "Quintillos": 5, "Seisillos": 6}
FIGURAS = {"Negra": (4, False), "Corchea": (8, False), "Blanca": (2, False), "Negra con puntillo": (4, True)}


class ReproductorSinAudio(_Reproductor):
    """Para probar la interfaz sin tarjeta de sonido (variable METRONOMO_SIN_AUDIO=1)."""

    def _abrir(self):
        def bucle():
            t0, n = time.perf_counter(), 0
            while self._corriendo:
                self._marcar_inicio()
                self.m.renderizar(self.bloque)
                n += self.bloque
                time.sleep(max(0.0, t0 + n / self.m.sr - time.perf_counter()))
        threading.Thread(target=bucle, daemon=True).start()

    def _cerrar(self):
        pass


def crear_reproductor(m):
    if os.environ.get("METRONOMO_SIN_AUDIO"):
        return ReproductorSinAudio(m)
    if platform == "android":
        from metronomo import ReproductorAndroid
        return ReproductorAndroid(m, bloque=512)
    from metronomo import ReproductorPC
    return ReproductorPC(m, bloque=256)


# ---------------------------------------------------------------- widgets base
def boton(texto, al_tocar=None, color=None, **kw):
    kw.setdefault("font_size", sp(16))
    b = Button(text=texto, background_normal="", background_down="", background_color=color or C["panel"],
               color=C["texto"], **kw)
    if al_tocar:
        b.bind(on_release=lambda *_: al_tocar())
    return b


def etiqueta(texto, tenue=False, **kw):
    kw.setdefault("font_size", sp(15))
    l = Label(text=texto, color=C["tenue"] if tenue else C["texto"], halign="left", valign="middle", **kw)
    l.bind(size=lambda w, s: setattr(w, "text_size", s))
    return l


def selector(valores, valor, al_cambiar, **kw):
    s = Spinner(text=valor, values=valores, background_normal="", background_color=C["apagado"],
                color=C["texto"], font_size=sp(15), **kw)
    s.bind(text=lambda w, v: al_cambiar(v))
    return s


def interruptor(texto, al_cambiar):
    t = ToggleButton(text=texto, background_normal="", background_down="", background_color=C["apagado"],
                     color=C["texto"], font_size=sp(15))

    def cambio(w, estado):
        w.background_color = C["normal"] if estado == "down" else C["apagado"]
        al_cambiar(estado == "down")
    t.bind(state=cambio)
    return t


def numeros(desde, hasta, paso=1):
    return [str(x) for x in range(desde, hasta + 1, paso)]


class Pulsos(Widget):
    """Fila de círculos: se ilumina el pulso que está sonando."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.niveles = [Nivel.ACENTO] + [Nivel.NORMAL] * 3
        self.activo, self.audible = -1, True
        self.bind(size=self.dibujar, pos=self.dibujar)

    def poner(self, niveles=None, activo=-1, audible=True):
        if niveles is not None:
            self.niveles = list(niveles)
        self.activo, self.audible = activo, audible
        self.dibujar()

    def dibujar(self, *_):
        self.canvas.clear()
        n = max(1, len(self.niveles))
        paso = min(dp(56), self.width / n)
        x0 = self.x + (self.width - paso * n) / 2 + paso / 2
        cy = self.center_y
        with self.canvas:
            for i, nivel in enumerate(self.niveles):
                r = paso * (0.34 if nivel == Nivel.ACENTO else 0.27)
                cx = x0 + i * paso
                Color(*COLOR_NIVEL[nivel])
                if i == self.activo and self.audible:
                    r += dp(4)
                    Ellipse(pos=(cx - r, cy - r), size=(2 * r, 2 * r))
                else:
                    Line(circle=(cx, cy, r), width=dp(3) if i == self.activo else dp(1.5))


class Seccion(BoxLayout):
    """Bloque con título y filas etiqueta + control."""

    def __init__(self, titulo, **kw):
        super().__init__(orientation="vertical", size_hint_y=None, spacing=dp(6), padding=(0, dp(10), 0, 0), **kw)
        self.bind(minimum_height=self.setter("height"))
        self.add_widget(etiqueta(titulo.upper(), tenue=True, size_hint_y=None, height=dp(24), font_size=sp(13)))

    def fila(self, texto, *controles, alto=44):
        f = BoxLayout(size_hint_y=None, height=dp(alto), spacing=dp(6))
        if texto:
            f.add_widget(etiqueta(texto, size_hint_x=None, width=dp(118)))
        for c in controles:
            f.add_widget(c)
        self.add_widget(f)
        return f


# ---------------------------------------------------------------- pantalla
class Pantalla(BoxLayout):
    def __init__(self, app, **kw):
        super().__init__(orientation="vertical", padding=dp(12), spacing=dp(8), **kw)
        self.app = app
        self.m = Metronomo(120, kit="clasico")
        self.m.suscribir(self._evento_audio)
        self.cola = queue.Queue()
        self.rep = None
        self.tap = TapTempo()
        self.acentos = list(self.m.patron.acentos)
        self.cfg = {"num": 4, "den": 4, "agr": "", "sub": "Ninguna", "swing": 0.0, "figura": "Negra",
                    "cuenta": 0, "poli": False, "poli_n": 3, "poli_kit": "madera",
                    "rampa": False, "r_paso": 5, "r_cada": 4, "r_hasta": 160,
                    "ent": False, "e_suena": 3, "e_calla": 1, "e_azar": 0}
        self._construir()
        self._aplicar_patron()
        Clock.schedule_interval(self._procesar_eventos, 1 / 120)

    # ---------- construcción
    def _construir(self):
        cab = BoxLayout(size_hint_y=None, height=dp(84), spacing=dp(8))
        cab.add_widget(boton("−", lambda: self.sumar_bpm(-1), size_hint_x=None, width=dp(60), font_size=sp(30)))
        centro = BoxLayout(orientation="vertical")
        self.lbl_bpm = Label(text="120", font_size=sp(52), bold=True, color=C["texto"])
        self.lbl_estado = Label(text="BPM · Detenido", font_size=sp(14), color=C["tenue"], size_hint_y=None, height=dp(20))
        centro.add_widget(self.lbl_bpm)
        centro.add_widget(self.lbl_estado)
        cab.add_widget(centro)
        cab.add_widget(boton("+", lambda: self.sumar_bpm(1), size_hint_x=None, width=dp(60), font_size=sp(30)))
        self.add_widget(cab)

        fila = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        self.slider = Slider(min=20, max=300, value=120, step=1, cursor_size=(dp(28), dp(28)),
                             value_track=True, value_track_color=C["normal"])
        self.slider.bind(value=lambda w, v: self._bpm_desde_slider(v))
        fila.add_widget(self.slider)
        fila.add_widget(boton("TAP", self.tocar_tap, size_hint_x=None, width=dp(72)))
        self.add_widget(fila)

        self.pulsos = Pulsos(size_hint_y=None, height=dp(70))
        self.add_widget(self.pulsos)
        self.btn_play = boton("INICIAR", self.alternar, color=C["acento"], size_hint_y=None, height=dp(64),
                              font_size=sp(22), bold=True)
        self.btn_play.color = (0.07, 0.07, 0.07, 1)
        self.add_widget(self.btn_play)

        scroll = ScrollView(do_scroll_x=False, bar_width=dp(4))
        cont = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(4), padding=(0, 0, 0, dp(20)))
        cont.bind(minimum_height=cont.setter("height"))
        scroll.add_widget(cont)
        self.add_widget(scroll)

        # Compás
        s = Seccion("Compás")
        self.sp_num = selector(numeros(1, 16), "4", lambda v: self._set("num", int(v), compas=True))
        self.sp_den = selector(["2", "4", "8", "16"], "4", lambda v: self._set("den", int(v), compas=True))
        s.fila("Compás", self.sp_num, etiqueta("/", size_hint_x=None, width=dp(14)), self.sp_den)
        self.txt_agr = TextInput(hint_text="ej. 2+2+3", multiline=False, font_size=sp(16),
                                 background_color=C["apagado"], foreground_color=C["texto"],
                                 hint_text_color=C["tenue"], cursor_color=C["texto"], input_filter=None)
        self.txt_agr.bind(text=lambda w, v: self._set("agr", v, compas=True))
        s.fila("Agrupación", self.txt_agr)
        s.add_widget(etiqueta("Acentos: toca cada pulso (X acento · x normal · o suave · . silencio)",
                              tenue=True, size_hint_y=None, height=dp(36), font_size=sp(13)))
        self.fila_acentos = GridLayout(rows=1, size_hint_y=None, height=dp(48), spacing=dp(4))
        s.add_widget(self.fila_acentos)
        self.sp_sub = selector(list(SUBDIVISIONES), "Ninguna", lambda v: self._set("sub", v, compas=True))
        s.fila("Subdivisión", self.sp_sub)
        self.sl_swing = Slider(min=0, max=1, value=0, step=0.05, cursor_size=(dp(24), dp(24)))
        self.lbl_swing = etiqueta("0 %", tenue=True, size_hint_x=None, width=dp(52))
        self.sl_swing.bind(value=lambda w, v: self._set("swing", round(v, 2), compas=True))
        s.fila("Swing", self.sl_swing, self.lbl_swing)
        self.sp_fig = selector(list(FIGURAS), "Negra", lambda v: (self._set("figura", v), self.poner_bpm(self.m.bpm)))
        s.fila("El BPM cuenta", self.sp_fig)
        cont.add_widget(s)

        # Sonido
        s = Seccion("Sonido")
        self.sp_kit = selector(KitSonidos.disponibles(), "clasico", self._cambiar_kit)
        s.fila("Kit", self.sp_kit)
        sl_vol = Slider(min=0, max=1, value=0.8, cursor_size=(dp(24), dp(24)))
        sl_vol.bind(value=lambda w, v: setattr(self.m, "volumen", v))
        s.fila("Volumen", sl_vol)
        self.tg_poli = interruptor("Polirritmo", lambda on: self._set("poli", on, capas=True))
        self.sp_poli = selector(numeros(2, 9), "3", lambda v: self._set("poli_n", int(v), capas=True))
        self.sp_poli_kit = selector(KitSonidos.disponibles(), "madera", lambda v: self._set("poli_kit", v, capas=True))
        s.fila("", self.tg_poli, self.sp_poli, self.sp_poli_kit)
        s.add_widget(etiqueta("Polirritmo: N golpes repartidos en cada compás (3 contra 4, etc.)",
                              tenue=True, size_hint_y=None, height=dp(22), font_size=sp(13)))
        cont.add_widget(s)

        # Práctica
        s = Seccion("Práctica")
        s.fila("Cuenta previa", selector(["0", "1", "2", "4"], "0", lambda v: self._set("cuenta", int(v))),
               etiqueta("compases", tenue=True))
        self.tg_rampa = interruptor("Subir tempo", lambda on: self._set("rampa", on, practica=True))
        s.fila("", self.tg_rampa)
        s.fila("Cambio", selector(numeros(-20, 20), "5", lambda v: self._set("r_paso", int(v), practica=True)),
               etiqueta("BPM cada", tenue=True, size_hint_x=0.6),
               selector(numeros(1, 16), "4", lambda v: self._set("r_cada", int(v), practica=True)),
               etiqueta("comp.", tenue=True, size_hint_x=0.5))
        s.fila("Hasta", selector(numeros(20, 300, 5), "160", lambda v: self._set("r_hasta", int(v), practica=True)),
               etiqueta("BPM", tenue=True))
        self.tg_ent = interruptor("Entrenador", lambda on: self._set("ent", on, practica=True))
        s.fila("", self.tg_ent)
        s.fila("Suena", selector(numeros(1, 16), "3", lambda v: self._set("e_suena", int(v), practica=True)),
               etiqueta("calla", tenue=True, size_hint_x=0.5),
               selector(numeros(1, 16), "1", lambda v: self._set("e_calla", int(v), practica=True)))
        s.fila("Golpes al azar", selector(numeros(0, 90, 10), "0", lambda v: self._set("e_azar", int(v), practica=True)),
               etiqueta("% en silencio", tenue=True))
        cont.add_widget(s)

        # Presets
        s = Seccion("Presets")
        s.fila("", boton("Guardar…", self._dialogo_guardar), boton("Abrir…", self._dialogo_abrir))
        cont.add_widget(s)

    # ---------- configuración
    def _set(self, clave, valor, compas=False, capas=False, practica=False):
        self.cfg[clave] = valor
        if compas:
            self._cambio_compas()
        if capas:
            self._aplicar_capas()
        if practica:
            self._aplicar_practica()

    def _agrupacion(self):
        texto = self.cfg["agr"].replace(" ", "").replace(",", "+")
        if not texto:
            return None
        try:
            g = [int(x) for x in texto.split("+") if x]
        except ValueError:
            return None
        return g if g and min(g) > 0 and sum(g) == self.cfg["num"] else None

    def _cambio_compas(self):
        agr = self._agrupacion()
        pulsos = len(agr) if agr else self.cfg["num"]
        if len(self.acentos) != pulsos:
            self.acentos = [Nivel.ACENTO] + [Nivel.NORMAL] * (pulsos - 1)
        self._aplicar_patron()

    def _aplicar_patron(self):
        try:
            p = Patron(self.cfg["num"], self.cfg["den"], acentos=self.acentos, agrupacion=self._agrupacion(),
                       subdivision=SUBDIVISIONES[self.cfg["sub"]], swing=self.cfg["swing"])
        except ValueError as exc:
            self.lbl_estado.text = str(exc)
            return
        self.m.patron = p
        self.lbl_swing.text = f"{int(self.cfg['swing'] * 100)} %"
        self.fila_acentos.clear_widgets()
        for i, nivel in enumerate(self.acentos):
            b = boton(NIVEL_A_CARACTER[nivel], lambda k=i: self._ciclar(k), color=COLOR_NIVEL[nivel], bold=True,
                      font_size=sp(18))
            b.color = (0.07, 0.07, 0.07, 1) if nivel != Nivel.SILENCIO else C["tenue"]
            self.fila_acentos.add_widget(b)
        self.pulsos.poner(self.acentos)

    def _ciclar(self, i):
        self.acentos[i] = CICLO[(CICLO.index(self.acentos[i]) + 1) % len(CICLO)]
        self._aplicar_patron()

    def _cambiar_kit(self, nombre):
        self.m.kit = nombre

    def _aplicar_capas(self):
        while len(self.m.capas) > 1:
            self.m.quitar_capa(1)
        if self.cfg["poli"]:
            self.m.agregar_capa(Patron(self.cfg["poli_n"], 4), kit=self.cfg["poli_kit"], volumen=0.7,
                                ajustar_a_compas=True)

    def _aplicar_practica(self):
        if self.cfg["rampa"] and self.cfg["r_paso"] != 0:
            self.m.establecer_rampa(RampaTempo.escalonada(self.cfg["r_paso"], self.cfg["r_cada"], self.cfg["r_hasta"]))
        else:
            self.m.establecer_rampa(None)
        if self.cfg["ent"]:
            self.m.establecer_entrenador(Entrenador(self.cfg["e_suena"], self.cfg["e_calla"], self.cfg["e_azar"] / 100))
        else:
            self.m.establecer_entrenador(None)

    # ---------- tempo
    def poner_bpm(self, bpm):
        bpm = int(max(20, min(300, round(bpm))))
        fig, punt = FIGURAS[self.cfg["figura"]]
        self.m.establecer_tempo(bpm, figura=fig, puntillo=punt)
        self.lbl_bpm.text = str(bpm)
        if int(self.slider.value) != bpm:
            self.slider.value = bpm
        if self.cfg["rampa"]:
            self._aplicar_practica()

    def _bpm_desde_slider(self, v):
        if int(v) != int(self.m.bpm):
            self.poner_bpm(v)

    def sumar_bpm(self, d):
        self.poner_bpm(self.m.bpm + d)

    def tocar_tap(self):
        bpm = self.tap.tap()
        if bpm:
            self.poner_bpm(bpm)

    # ---------- transporte
    def alternar(self):
        self.detener() if self.rep else self.iniciar()

    def iniciar(self):
        try:
            self.rep = crear_reproductor(self.m)
            self.rep.iniciar(cuenta_previa=self.cfg["cuenta"])
        except Exception as exc:
            self.rep = None
            self._aviso("Sin audio", f"No se pudo abrir la salida de audio:\n{exc}")
            return
        self.btn_play.text = "DETENER"
        self.app.pantalla_encendida(True)

    def detener(self):
        if self.rep:
            self.rep.detener()
            self.rep = None
        self.btn_play.text = "INICIAR"
        self.lbl_estado.text = "BPM · Detenido"
        self.lbl_bpm.text = str(int(self.m.bpm))
        self.pulsos.poner(activo=-1)
        self.app.pantalla_encendida(False)

    def _evento_audio(self, e):
        self.cola.put(e)  # llega desde el hilo de audio

    def _procesar_eventos(self, _dt):
        try:
            while True:
                e = self.cola.get_nowait()
                if e.tipo == "golpe" and e.capa == 0 and e.sub == 0:
                    self.pulsos.poner(activo=e.pulso, audible=e.audible)
                elif e.tipo == "compas":
                    if e.cuenta_previa:
                        self.lbl_estado.text = f"Cuenta previa {e.compas}"
                    else:
                        self.lbl_estado.text = f"BPM · Compás {e.compas + 1}" + ("  (silencio)" if not e.audible else "")
                    self.lbl_bpm.text = str(int(round(e.bpm)))
                elif e.tipo == "fin":
                    self.detener()
        except queue.Empty:
            pass

    # ---------- presets (se guardan en la carpeta privada de la app)
    def _carpeta_presets(self):
        ruta = os.path.join(self.app.user_data_dir, "presets")
        os.makedirs(ruta, exist_ok=True)
        return ruta

    def _dialogo_guardar(self):
        caja = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(8))
        txt = TextInput(hint_text="Nombre del preset", multiline=False, font_size=sp(18), size_hint_y=None, height=dp(48))
        caja.add_widget(txt)
        pop = Popup(title="Guardar preset", content=caja, size_hint=(0.9, None), height=dp(200))

        def guardar():
            nombre = "".join(c for c in txt.text.strip() if c.isalnum() or c in " -_") or "preset"
            datos = {"metronomo": self.m.a_dict(), "ui": self.cfg, "acentos": [n.name for n in self.acentos]}
            with open(os.path.join(self._carpeta_presets(), nombre + ".json"), "w", encoding="utf-8") as f:
                json.dump(datos, f, ensure_ascii=False, indent=1)
            pop.dismiss()
        caja.add_widget(boton("Guardar", guardar, color=C["normal"], size_hint_y=None, height=dp(48)))
        pop.open()

    def _dialogo_abrir(self):
        nombres = sorted(f[:-5] for f in os.listdir(self._carpeta_presets()) if f.endswith(".json"))
        if not nombres:
            self._aviso("Presets", "Todavía no hay presets guardados.")
            return
        caja = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(8), size_hint_y=None)
        caja.bind(minimum_height=caja.setter("height"))
        scroll = ScrollView()
        scroll.add_widget(caja)
        pop = Popup(title="Abrir preset", content=scroll, size_hint=(0.9, 0.7))
        for n in nombres:
            caja.add_widget(boton(n, lambda n=n: (pop.dismiss(), self._cargar_preset(n)), size_hint_y=None, height=dp(48)))
        pop.open()

    def _cargar_preset(self, nombre):
        with open(os.path.join(self._carpeta_presets(), nombre + ".json"), encoding="utf-8") as f:
            datos = json.load(f)
        estaba = self.rep is not None
        self.detener()
        self.m = Metronomo.desde_dict(datos["metronomo"])
        self.m.suscribir(self._evento_audio)
        self.cfg.update(datos.get("ui", {}))
        self.acentos = [Nivel[n] for n in datos.get("acentos", [])] or list(self.m.patron.acentos)
        # reflejar en los controles principales
        self.sp_num.text, self.sp_den.text = str(self.cfg["num"]), str(self.cfg["den"])
        self.txt_agr.text = self.cfg["agr"]
        self.sp_sub.text = self.cfg["sub"]
        self.sl_swing.value = self.cfg["swing"]
        self.sp_fig.text = self.cfg["figura"]
        self.acentos = [Nivel[n] for n in datos.get("acentos", [])] or list(self.m.patron.acentos)
        for tg, clave in ((self.tg_poli, "poli"), (self.tg_rampa, "rampa"), (self.tg_ent, "ent")):
            tg.state = "down" if self.cfg[clave] else "normal"
        self._aplicar_patron()
        self.lbl_bpm.text = str(int(self.m.bpm))
        self.slider.value = self.m.bpm
        if estaba:
            self.iniciar()

    def _aviso(self, titulo, texto):
        Popup(title=titulo, content=etiqueta(texto), size_hint=(0.85, None), height=dp(220)).open()


class MetronomoApp(App):
    title = "Metrónomo"
    icon = "icono.png"

    def build(self):
        Window.clearcolor = C["fondo"]
        self.pantalla = Pantalla(self)
        return self.pantalla

    def pantalla_encendida(self, encendida: bool):
        """Evita que el teléfono apague la pantalla mientras suena."""
        if platform != "android":
            return
        try:
            from android.runnable import run_on_ui_thread
            from jnius import autoclass

            @run_on_ui_thread
            def aplicar():
                actividad = autoclass("org.kivy.android.PythonActivity").mActivity
                FLAG = autoclass("android.view.WindowManager$LayoutParams").FLAG_KEEP_SCREEN_ON
                ventana = actividad.getWindow()
                ventana.addFlags(FLAG) if encendida else ventana.clearFlags(FLAG)
            aplicar()
        except Exception:
            pass

    def on_pause(self):
        return True  # sigue sonando si cambias de app o bloqueas la pantalla

    def on_stop(self):
        self.pantalla.detener()


if __name__ == "__main__":
    MetronomoApp().run()
