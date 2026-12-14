"""Metrónomo de escritorio (tkinter) sobre la API `metronomo`.

Ejecutar:   python app_metronomo.py
Generar el .exe en Windows: doble clic en construir_exe.bat
Atajos: Espacio = iniciar/detener, T = tap tempo, flechas ↑/↓ = ±1 BPM (Shift = ±5)
"""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from metronomo import (Entrenador, KitSonidos, Metronomo, Nivel, Patron, RampaTempo,
                       Sonido, TapTempo)
from metronomo.patrones import NIVEL_A_CARACTER
from metronomo.salidas import _Reproductor

CICLO_NIVEL = [Nivel.ACENTO, Nivel.NORMAL, Nivel.SUAVE, Nivel.SILENCIO]
COLOR = {"fondo": "#1e1f24", "panel": "#2a2c33", "texto": "#e8e8ea", "tenue": "#8b8d96",
         "acento": "#ff7a45", "normal": "#4fa3ff", "suave": "#3d5f86", "apagado": "#3a3c44"}
SUBDIVISIONES = {"Ninguna": 1, "Corcheas (2)": 2, "Tresillos (3)": 3, "Semicorcheas (4)": 4,
                 "Quintillos (5)": 5, "Seisillos (6)": 6}


def ruta_recurso(nombre: str) -> str:
    """Funciona igual desde el .py que desde el .exe de PyInstaller."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, nombre)


class ReproductorSinAudio(_Reproductor):
    """Corre el motor en tiempo real sin tarjeta de sonido (pruebas / equipos sin salida)."""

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


def crear_reproductor(m: Metronomo):
    if os.environ.get("METRONOMO_SIN_AUDIO"):
        return ReproductorSinAudio(m)
    from metronomo import ReproductorPC
    return ReproductorPC(m, bloque=256)


class App:
    def __init__(self, raiz: tk.Tk):
        self.raiz = raiz
        raiz.title("Metrónomo")
        raiz.configure(bg=COLOR["fondo"])
        raiz.minsize(560, 640)
        try:
            raiz.iconbitmap(ruta_recurso("icono.ico"))
        except Exception:
            pass
        self._estilos()

        self.m = Metronomo(120, kit="clasico")
        self.m.suscribir(self._evento_desde_audio)
        self.cola: "queue.Queue" = queue.Queue()
        self.rep = None
        self.tap = TapTempo()
        self.acentos = list(self.m.patron.acentos)
        self._evitar_bucle = False

        self._construir()
        self._aplicar_patron()
        self._dibujar_pulsos()
        self.raiz.after(10, self._procesar_eventos)
        self.raiz.protocol("WM_DELETE_WINDOW", self._cerrar)
        for tecla, fn in (("<space>", lambda e: self.alternar()), ("<t>", lambda e: self._tap()),
                          ("<Up>", lambda e: self._sumar_bpm(1)), ("<Down>", lambda e: self._sumar_bpm(-1)),
                          ("<Shift-Up>", lambda e: self._sumar_bpm(5)), ("<Shift-Down>", lambda e: self._sumar_bpm(-5))):
            raiz.bind(tecla, fn)

    # ------------------------------------------------------------------ UI
    def _estilos(self):
        s = ttk.Style(self.raiz)
        s.theme_use("clam")
        s.configure(".", background=COLOR["fondo"], foreground=COLOR["texto"], fieldbackground=COLOR["panel"],
                    bordercolor=COLOR["apagado"], font=("Segoe UI", 10))
        s.configure("TLabelframe", background=COLOR["fondo"], bordercolor=COLOR["apagado"])
        s.configure("TLabelframe.Label", foreground=COLOR["tenue"], background=COLOR["fondo"])
        s.configure("TButton", background=COLOR["panel"], padding=6)
        s.map("TButton", background=[("active", COLOR["apagado"])])
        s.configure("Play.TButton", font=("Segoe UI", 14, "bold"), padding=10, background=COLOR["acento"],
                    foreground="#111")
        s.map("Play.TButton", background=[("active", "#ff9a6c")])
        s.configure("TCheckbutton", background=COLOR["fondo"])
        s.configure("Tenue.TLabel", foreground=COLOR["tenue"])
        s.configure("TCombobox", arrowcolor=COLOR["texto"], background=COLOR["panel"])
        s.map("TCombobox", fieldbackground=[("readonly", COLOR["panel"])],
              foreground=[("readonly", COLOR["texto"])], selectbackground=[("readonly", COLOR["panel"])],
              selectforeground=[("readonly", COLOR["texto"])])
        s.configure("TSpinbox", arrowcolor=COLOR["texto"], background=COLOR["panel"], foreground=COLOR["texto"])
        s.configure("TEntry", foreground=COLOR["texto"], insertcolor=COLOR["texto"])
        s.configure("Horizontal.TScale", troughcolor=COLOR["panel"], background=COLOR["normal"],
                    bordercolor=COLOR["fondo"], lightcolor=COLOR["normal"], darkcolor=COLOR["normal"])
        s.configure("TNotebook", background=COLOR["fondo"], bordercolor=COLOR["apagado"])
        s.configure("TNotebook.Tab", background=COLOR["panel"], foreground=COLOR["tenue"], padding=(12, 5))
        s.map("TNotebook.Tab", background=[("selected", COLOR["apagado"])], foreground=[("selected", COLOR["texto"])])
        s.configure("TFrame", background=COLOR["fondo"])
        self.raiz.option_add("*TCombobox*Listbox.background", COLOR["panel"])
        self.raiz.option_add("*TCombobox*Listbox.foreground", COLOR["texto"])
        self.raiz.option_add("*TCombobox*Listbox.selectBackground", COLOR["normal"])

    def _construir(self):
        r = self.raiz
        cab = tk.Frame(r, bg=COLOR["fondo"])
        cab.pack(fill="x", padx=16, pady=(14, 4))

        # --- tempo grande ---
        self.var_bpm = tk.DoubleVar(value=120)
        tk.Button(cab, text="−", command=lambda: self._sumar_bpm(-1), bg=COLOR["panel"], fg=COLOR["texto"],
                  font=("Segoe UI", 18), bd=0, width=3, activebackground=COLOR["apagado"]).pack(side="left")
        self.lbl_bpm = tk.Label(cab, text="120", font=("Segoe UI", 44, "bold"), bg=COLOR["fondo"], fg=COLOR["texto"],
                                width=4)
        self.lbl_bpm.pack(side="left")
        tk.Button(cab, text="+", command=lambda: self._sumar_bpm(1), bg=COLOR["panel"], fg=COLOR["texto"],
                  font=("Segoe UI", 18), bd=0, width=3, activebackground=COLOR["apagado"]).pack(side="left")
        info = tk.Frame(cab, bg=COLOR["fondo"])
        info.pack(side="left", padx=14)
        tk.Label(info, text="BPM", bg=COLOR["fondo"], fg=COLOR["tenue"]).pack(anchor="w")
        self.lbl_estado = tk.Label(info, text="Detenido", bg=COLOR["fondo"], fg=COLOR["tenue"])
        self.lbl_estado.pack(anchor="w")
        ttk.Button(cab, text="Tap (T)", command=self._tap).pack(side="right")

        self.esc_bpm = ttk.Scale(r, from_=20, to=300, variable=self.var_bpm, command=self._bpm_desde_escala)
        self.esc_bpm.pack(fill="x", padx=16)

        # --- indicador de pulsos ---
        self.lienzo = tk.Canvas(r, height=70, bg=COLOR["fondo"], highlightthickness=0)
        self.lienzo.pack(fill="x", padx=16, pady=8)
        self.lienzo.bind("<Configure>", lambda e: self._dibujar_pulsos())

        self.btn_play = ttk.Button(r, text="▶  Iniciar", style="Play.TButton", command=self.alternar)
        self.btn_play.pack(fill="x", padx=16, pady=(0, 8))

        cuaderno = ttk.Notebook(r)
        cuaderno.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        cuaderno.add(self._pestana_compas(cuaderno), text="Compás")
        cuaderno.add(self._pestana_sonido(cuaderno), text="Sonido")
        cuaderno.add(self._pestana_practica(cuaderno), text="Práctica")

        pie = tk.Frame(r, bg=COLOR["fondo"])
        pie.pack(fill="x", padx=16, pady=(0, 12))
        ttk.Button(pie, text="Guardar preset…", command=self._guardar).pack(side="left")
        ttk.Button(pie, text="Abrir preset…", command=self._abrir).pack(side="left", padx=6)
        ttk.Label(pie, text="Espacio: play/stop · ↑↓: tempo", style="Tenue.TLabel").pack(side="right")

    def _fila(self, padre, texto, fila):
        ttk.Label(padre, text=texto).grid(row=fila, column=0, sticky="w", pady=4, padx=(0, 10))

    def _pestana_compas(self, padre):
        f = ttk.Frame(padre, padding=12)
        self.var_num = tk.IntVar(value=4)
        self.var_den = tk.StringVar(value="4")
        self.var_agr = tk.StringVar(value="")
        self.var_sub = tk.StringVar(value="Ninguna")
        self.var_swing = tk.DoubleVar(value=0.0)
        self.var_figura = tk.StringVar(value="Negra")

        self._fila(f, "Compás", 0)
        c = ttk.Frame(f)
        c.grid(row=0, column=1, sticky="w")
        ttk.Spinbox(c, from_=1, to=32, width=4, textvariable=self.var_num, command=self._cambio_compas).pack(side="left")
        ttk.Label(c, text=" / ").pack(side="left")
        ttk.Combobox(c, values=["2", "4", "8", "16"], width=4, state="readonly",
                     textvariable=self.var_den).pack(side="left")
        self._fila(f, "Agrupación", 1)
        e = ttk.Entry(f, textvariable=self.var_agr, width=16)
        e.grid(row=1, column=1, sticky="w")
        ttk.Label(f, text="ej. 2+2+3 para 7/8 (vacío = normal)", style="Tenue.TLabel").grid(row=1, column=2, sticky="w")
        self._fila(f, "Acentos", 2)
        self.marco_acentos = ttk.Frame(f)
        self.marco_acentos.grid(row=2, column=1, columnspan=2, sticky="w")
        ttk.Label(f, text="Clic en cada pulso: X acento · x normal · o suave · . silencio",
                  style="Tenue.TLabel").grid(row=3, column=1, columnspan=2, sticky="w")
        self._fila(f, "Subdivisión", 4)
        ttk.Combobox(f, values=list(SUBDIVISIONES), state="readonly", width=16,
                     textvariable=self.var_sub).grid(row=4, column=1, sticky="w")
        self._fila(f, "Swing", 5)
        ttk.Scale(f, from_=0, to=1, variable=self.var_swing,
                  command=lambda v: self._aplicar_patron()).grid(row=5, column=1, sticky="we")
        self.lbl_swing = ttk.Label(f, text="0 %", style="Tenue.TLabel")
        self.lbl_swing.grid(row=5, column=2, sticky="w")
        self._fila(f, "El BPM cuenta", 6)
        ttk.Combobox(f, values=["Negra", "Corchea", "Blanca", "Negra con puntillo"], state="readonly", width=16,
                     textvariable=self.var_figura).grid(row=6, column=1, sticky="w")

        for v in (self.var_den, self.var_sub):
            v.trace_add("write", lambda *a: self._cambio_compas())
        self.var_num.trace_add("write", lambda *a: self._cambio_compas())
        self.var_agr.trace_add("write", lambda *a: self._cambio_compas())
        self.var_figura.trace_add("write", lambda *a: self._aplicar_tempo())
        f.columnconfigure(1, weight=1)
        return f

    def _pestana_sonido(self, padre):
        f = ttk.Frame(padre, padding=12)
        self.var_kit = tk.StringVar(value="clasico")
        self.var_vol = tk.DoubleVar(value=0.8)
        self.var_poli = tk.BooleanVar(value=False)
        self.var_poli_n = tk.IntVar(value=3)
        self.var_poli_kit = tk.StringVar(value="madera")

        self._fila(f, "Kit", 0)
        ttk.Combobox(f, values=KitSonidos.disponibles(), state="readonly", width=16,
                     textvariable=self.var_kit).grid(row=0, column=1, sticky="w")
        self.var_kit.trace_add("write", lambda *a: self._cambio_kit())
        self._fila(f, "Volumen", 1)
        ttk.Scale(f, from_=0, to=1, variable=self.var_vol,
                  command=lambda v: setattr(self.m, "volumen", float(v))).grid(row=1, column=1, columnspan=2, sticky="we")

        self._fila(f, "Sonidos propios", 2)
        b = ttk.Frame(f)
        b.grid(row=2, column=1, columnspan=2, sticky="w")
        for i, nivel in enumerate(("acento", "normal", "suave", "subdivision")):
            ttk.Button(b, text=nivel.capitalize() + "…", width=12,
                       command=lambda n=nivel: self._cargar_wav(n)).grid(row=i // 2, column=i % 2, padx=(0, 4), pady=2)
        self.lbl_wavs = ttk.Label(f, text="Carga un .wav para reemplazar un nivel del kit", style="Tenue.TLabel")
        self.lbl_wavs.grid(row=3, column=1, columnspan=2, sticky="w")

        ttk.Separator(f).grid(row=4, column=0, columnspan=3, sticky="we", pady=10)
        ttk.Checkbutton(f, text="Polirritmo: tocar", variable=self.var_poli,
                        command=self._aplicar_capas).grid(row=5, column=0, sticky="w")
        p = ttk.Frame(f)
        p.grid(row=5, column=1, columnspan=2, sticky="w")
        ttk.Spinbox(p, from_=2, to=16, width=4, textvariable=self.var_poli_n,
                    command=self._aplicar_capas).pack(side="left")
        ttk.Label(p, text=" golpes por compás con ").pack(side="left")
        ttk.Combobox(p, values=KitSonidos.disponibles(), state="readonly", width=12,
                     textvariable=self.var_poli_kit).pack(side="left")
        self.var_poli_kit.trace_add("write", lambda *a: self._aplicar_capas())
        f.columnconfigure(1, weight=1)
        return f

    def _pestana_practica(self, padre):
        f = ttk.Frame(padre, padding=12)
        self.var_cuenta = tk.IntVar(value=0)
        self.var_rampa = tk.BooleanVar(value=False)
        self.var_r_paso = tk.DoubleVar(value=5)
        self.var_r_cada = tk.IntVar(value=4)
        self.var_r_hasta = tk.DoubleVar(value=160)
        self.var_ent = tk.BooleanVar(value=False)
        self.var_e_suena = tk.IntVar(value=3)
        self.var_e_calla = tk.IntVar(value=1)
        self.var_e_azar = tk.IntVar(value=0)

        self._fila(f, "Cuenta previa", 0)
        c = ttk.Frame(f)
        c.grid(row=0, column=1, sticky="w")
        ttk.Spinbox(c, from_=0, to=4, width=4, textvariable=self.var_cuenta).pack(side="left")
        ttk.Label(c, text=" compases").pack(side="left")

        ttk.Separator(f).grid(row=1, column=0, columnspan=2, sticky="we", pady=8)
        ttk.Checkbutton(f, text="Subir tempo", variable=self.var_rampa,
                        command=self._aplicar_practica).grid(row=2, column=0, sticky="w")
        r = ttk.Frame(f)
        r.grid(row=2, column=1, sticky="w")
        for txt, var, lo, hi, w in ((" ±", self.var_r_paso, -50, 50, 4), (" BPM cada", self.var_r_cada, 1, 64, 4),
                                    (" compases hasta", self.var_r_hasta, 20, 300, 5)):
            ttk.Label(r, text=txt).pack(side="left")
            ttk.Spinbox(r, from_=lo, to=hi, width=w, textvariable=var, command=self._aplicar_practica).pack(side="left")
        ttk.Label(f, text="Usa un paso negativo y un tope menor para bajar el tempo",
                  style="Tenue.TLabel").grid(row=3, column=1, sticky="w")

        ttk.Separator(f).grid(row=4, column=0, columnspan=2, sticky="we", pady=8)
        ttk.Checkbutton(f, text="Entrenador", variable=self.var_ent,
                        command=self._aplicar_practica).grid(row=5, column=0, sticky="w")
        e = ttk.Frame(f)
        e.grid(row=5, column=1, sticky="w")
        ttk.Label(e, text="Suena ").pack(side="left")
        ttk.Spinbox(e, from_=0, to=32, width=4, textvariable=self.var_e_suena, command=self._aplicar_practica).pack(side="left")
        ttk.Label(e, text=" y calla ").pack(side="left")
        ttk.Spinbox(e, from_=0, to=32, width=4, textvariable=self.var_e_calla, command=self._aplicar_practica).pack(side="left")
        ttk.Label(e, text=" compases").pack(side="left")
        self._fila(f, "Quitar golpes al azar", 6)
        a = ttk.Frame(f)
        a.grid(row=6, column=1, sticky="w")
        ttk.Spinbox(a, from_=0, to=90, increment=10, width=4, textvariable=self.var_e_azar,
                    command=self._aplicar_practica).pack(side="left")
        ttk.Label(a, text=" %  (requiere activar Entrenador)", style="Tenue.TLabel").pack(side="left")
        f.columnconfigure(1, weight=1)
        return f

    # ------------------------------------------------------------ lógica
    def _leer_int(self, var, defecto):
        try:
            return int(var.get())
        except (tk.TclError, ValueError):
            return defecto

    def _agrupacion(self, numerador):
        texto = self.var_agr.get().replace(" ", "")
        if not texto:
            return None
        try:
            grupos = [int(x) for x in texto.replace(",", "+").split("+") if x]
        except ValueError:
            return None
        return grupos if grupos and sum(grupos) == numerador and min(grupos) > 0 else None

    def _cambio_compas(self):
        if self._evitar_bucle:
            return
        n = self._leer_int(self.var_num, 4)
        agr = self._agrupacion(n)
        pulsos = len(agr) if agr else n
        if len(self.acentos) != pulsos:
            self.acentos = [Nivel.ACENTO] + [Nivel.NORMAL] * (pulsos - 1)
        self._aplicar_patron()

    def _construir_patron(self) -> Patron:
        n = max(1, min(32, self._leer_int(self.var_num, 4)))
        agr = self._agrupacion(n)
        swing = round(float(self.var_swing.get()), 2)
        self.lbl_swing.config(text=f"{int(swing * 100)} %")
        sub = SUBDIVISIONES.get(self.var_sub.get(), 1)
        return Patron(n, int(self.var_den.get()), acentos=self.acentos, agrupacion=agr,
                      subdivision=sub, swing=swing)

    def _aplicar_patron(self):
        try:
            p = self._construir_patron()
        except ValueError as exc:
            self.lbl_estado.config(text=str(exc))
            return
        self.m.patron = p
        self._dibujar_botones_acentos()
        self._dibujar_pulsos()

    def _dibujar_botones_acentos(self):
        for w in self.marco_acentos.winfo_children():
            w.destroy()
        for i, nivel in enumerate(self.acentos):
            tk.Button(self.marco_acentos, text=NIVEL_A_CARACTER[nivel], width=2, font=("Consolas", 12, "bold"),
                      bg=self._color_nivel(nivel), fg="#111" if nivel != Nivel.SILENCIO else COLOR["tenue"], bd=0,
                      command=lambda k=i: self._ciclar_acento(k)).pack(side="left", padx=2)

    def _ciclar_acento(self, i):
        actual = CICLO_NIVEL.index(self.acentos[i])
        self.acentos[i] = CICLO_NIVEL[(actual + 1) % len(CICLO_NIVEL)]
        self._aplicar_patron()

    def _color_nivel(self, nivel):
        return {Nivel.ACENTO: COLOR["acento"], Nivel.NORMAL: COLOR["normal"],
                Nivel.SUAVE: COLOR["suave"], Nivel.SILENCIO: COLOR["apagado"]}[nivel]

    def _dibujar_pulsos(self, activo: int = -1, audible: bool = True):
        c = self.lienzo
        c.delete("all")
        n = len(self.acentos)
        ancho = max(c.winfo_width(), 400)
        paso = min(60, ancho / max(n, 1))
        radio = paso * 0.32
        x0 = (ancho - paso * n) / 2 + paso / 2
        for i, nivel in enumerate(self.acentos):
            x, y = x0 + i * paso, 35
            r = radio * (1.0 if nivel == Nivel.ACENTO else 0.8)
            color = self._color_nivel(nivel)
            if i == activo:
                if audible:
                    c.create_oval(x - r - 5, y - r - 5, x + r + 5, y + r + 5, fill=color, outline="")
                else:
                    c.create_oval(x - r - 5, y - r - 5, x + r + 5, y + r + 5, outline=color, width=3)
            else:
                c.create_oval(x - r, y - r, x + r, y + r, fill=COLOR["panel"], outline=color, width=2)

    def _bpm_desde_escala(self, valor):
        if self._evitar_bucle:
            return
        self._aplicar_tempo(round(float(valor)))

    def _sumar_bpm(self, delta):
        self._aplicar_tempo(round(self.m.bpm) + delta)

    def _aplicar_tempo(self, bpm=None):
        bpm = max(20, min(300, bpm if bpm is not None else self.m.bpm))
        figura = self.var_figura.get()
        fig, punt = {"Negra": (4, False), "Corchea": (8, False), "Blanca": (2, False),
                     "Negra con puntillo": (4, True)}.get(figura, (4, False))
        self.m.establecer_tempo(bpm, figura=fig, puntillo=punt)
        self._evitar_bucle = True
        self.var_bpm.set(bpm)
        self._evitar_bucle = False
        self.lbl_bpm.config(text=str(int(bpm)))
        if self.var_rampa.get():
            self._aplicar_practica()

    def _tap(self):
        bpm = self.tap.tap()
        if bpm:
            self._aplicar_tempo(round(bpm))

    def _cambio_kit(self):
        if self._evitar_bucle:
            return
        self.m.kit = self.var_kit.get()
        self.lbl_wavs.config(text="Carga un .wav para reemplazar un nivel del kit")

    def _cargar_wav(self, nivel):
        ruta = filedialog.askopenfilename(title=f"Sonido para {nivel}", filetypes=[("Audio WAV", "*.wav")])
        if not ruta:
            return
        try:
            self.m.cambiar_sonido(nivel, Sonido.desde_wav(ruta, sr=self.m.sr, recortar=1.0))
            self.lbl_wavs.config(text=f"{nivel}: {os.path.basename(ruta)}")
        except Exception as exc:
            messagebox.showerror("No se pudo cargar", f"{os.path.basename(ruta)}\n\n{exc}")

    def _aplicar_capas(self):
        while len(self.m.capas) > 1:
            self.m.quitar_capa(1)
        if self.var_poli.get():
            n = max(2, self._leer_int(self.var_poli_n, 3))
            self.m.agregar_capa(Patron(n, 4), kit=self.var_poli_kit.get(), volumen=0.7, ajustar_a_compas=True)

    def _aplicar_practica(self):
        if self.var_rampa.get():
            try:
                paso = float(self.var_r_paso.get())
                hasta = float(self.var_r_hasta.get())
                self.m.establecer_rampa(RampaTempo.escalonada(paso, max(1, self._leer_int(self.var_r_cada, 4)), hasta))
            except (tk.TclError, ValueError):
                pass
        else:
            self.m.establecer_rampa(None)
        if self.var_ent.get():
            self.m.establecer_entrenador(Entrenador(self._leer_int(self.var_e_suena, 3),
                                                    self._leer_int(self.var_e_calla, 1),
                                                    self._leer_int(self.var_e_azar, 0) / 100))
        else:
            self.m.establecer_entrenador(None)

    # ------------------------------------------------------- transporte
    def alternar(self):
        if self.rep:
            self.detener()
        else:
            self.iniciar()

    def iniciar(self):
        try:
            self.rep = crear_reproductor(self.m)
            self.rep.iniciar(cuenta_previa=self._leer_int(self.var_cuenta, 0))
        except Exception as exc:
            self.rep = None
            messagebox.showerror("Sin audio", f"No se pudo abrir la salida de audio.\n\n{exc}")
            return
        self.btn_play.config(text="■  Detener")

    def detener(self):
        if self.rep:
            self.rep.detener()
            self.rep = None
        self.btn_play.config(text="▶  Iniciar")
        self.lbl_estado.config(text="Detenido")
        self.lbl_bpm.config(text=str(int(self.m.bpm)))
        self._dibujar_pulsos()

    def _evento_desde_audio(self, e):
        self.cola.put(e)  # llega desde otro hilo: la UI lo procesa en _procesar_eventos

    def _procesar_eventos(self):
        try:
            while True:
                e = self.cola.get_nowait()
                if e.tipo == "golpe" and e.capa == 0 and e.sub == 0:
                    self._dibujar_pulsos(e.pulso, e.audible)
                elif e.tipo == "compas":
                    if e.cuenta_previa:
                        txt = f"Cuenta previa {e.compas}"
                    else:
                        txt = f"Compás {e.compas + 1}" + ("  (silencio)" if not e.audible else "")
                    self.lbl_estado.config(text=txt)
                    self.lbl_bpm.config(text=str(int(round(e.bpm))))
                elif e.tipo == "fin":
                    self.detener()
        except queue.Empty:
            pass
        self.raiz.after(8, self._procesar_eventos)

    # ----------------------------------------------------------- presets
    def _guardar(self):
        ruta = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("Preset", "*.json")])
        if ruta:
            try:
                self.m.guardar_preset(ruta)
            except Exception as exc:
                messagebox.showerror("No se pudo guardar", str(exc))

    def _abrir(self):
        ruta = filedialog.askopenfilename(filetypes=[("Preset", "*.json")])
        if not ruta:
            return
        try:
            nuevo = Metronomo.cargar_preset(ruta)
        except Exception as exc:
            messagebox.showerror("No se pudo abrir", str(exc))
            return
        estaba = self.rep is not None
        self.detener()
        self.m = nuevo
        self.m.suscribir(self._evento_desde_audio)
        p = self.m.patron
        self._evitar_bucle = True
        self.var_num.set(p.numerador)
        self.var_den.set(str(p.denominador))
        self.var_agr.set("+".join(map(str, p.agrupacion)) if p.agrupacion else "")
        self.var_sub.set(next((k for k, v in SUBDIVISIONES.items() if v == p.subdivision), "Ninguna"))
        self.var_swing.set(p.swing)
        self.var_vol.set(self.m.volumen)
        self.var_poli.set(len(self.m.capas) > 1)
        if self.m.kit.nombre in KitSonidos.disponibles():
            self.var_kit.set(self.m.kit.nombre)
        rampa, ent = self.m._rampa, self.m.entrenador
        self.var_rampa.set(rampa is not None)
        if rampa and rampa.paso is not None:
            self.var_r_paso.set(rampa.paso if rampa.hasta >= self.m.bpm else -rampa.paso)
            self.var_r_cada.set(rampa.cada)
            self.var_r_hasta.set(rampa.hasta)
        self.var_ent.set(ent is not None)
        if ent:
            self.var_e_suena.set(ent.compases_sonando)
            self.var_e_calla.set(ent.compases_silencio)
            self.var_e_azar.set(int(ent.prob_silencio * 100))
        self._evitar_bucle = False
        self.acentos = list(p.acentos)
        self._dibujar_botones_acentos()
        self._dibujar_pulsos()
        self.lbl_bpm.config(text=str(int(self.m.bpm)))
        self.var_bpm.set(self.m.bpm)
        if estaba:
            self.iniciar()

    def _cerrar(self):
        self.detener()
        self.raiz.destroy()


def main():
    raiz = tk.Tk()
    App(raiz)
    raiz.mainloop()


if __name__ == "__main__":
    main()
