"""Ejemplos de uso. En PC: pip install numpy sounddevice  y luego  python ejemplos.py"""
import time

from metronomo import (Entrenador, KitSonidos, Metronomo, Nivel, Patron, RampaTempo,
                       ReproductorPC, Seccion, Sonido, TapTempo, exportar_wav)


def basico():
    m = Metronomo(bpm=100)                       # 4/4, kit "clasico"
    with ReproductorPC(m) as r:
        r.iniciar(cuenta_previa=1)
        time.sleep(4)
        m.bpm = 140                              # cambia al vuelo sin perder el pulso
        time.sleep(4)


def compases_y_acentos():
    m = Metronomo(120, kit="madera")
    m.patron = Patron.desde_cadena("X x o x")                 # acento, normal, suave, normal
    m.patron = Patron(7, 8, agrupacion=[2, 2, 3])              # 7/8 como 2+2+3
    m.patron = Patron.desde_cadena("Xxx|xxx|xx", denominador=8)  # 8/8 como 3+3+2
    m.patron = Patron(4, 4, subdivision=2, swing=0.6)          # corcheas con swing
    m.patron = Patron(4, 4, subdivision=3, patron_subdivision="x.o")  # shuffle de tresillo
    m.patron = Patron(3, 4, acentos=[Nivel.ACENTO, Nivel.SILENCIO, Nivel.NORMAL])
    return m


def sonidos_propios():
    m = Metronomo(90, kit="electronico")
    m.kit = "cencerro"                                         # cambiar todo el kit
    m.cambiar_sonido("acento", Sonido.sintetizado("bombo"))    # un solo nivel
    m.cambiar_sonido("normal", Sonido.sintetizado("madera", frecuencia=900).con_volumen(0.7))
    # m.cambiar_sonido("acento", Sonido.desde_wav("mi_bombo.wav"))   # tus propios samples
    m.kit = KitSonidos(acento=Sonido.sintetizado("beep", 2000),
                       normal=Sonido.sintetizado("beep", 1000).con_tono(-2),
                       subdivision=Sonido.sintetizado("hihat", volumen=0.4))
    return m


def polirritmo():
    m = Metronomo(80)
    m.agregar_capa(Patron(3, 4), kit="madera", ajustar_a_compas=True)   # 3 contra 4
    return m


def estudio_velocidad():
    m = Metronomo(80, Patron(4, 4, subdivision=4))
    m.establecer_rampa(RampaTempo.escalonada(paso=5, cada=4, hasta=140))  # +5 BPM cada 4 compases
    m.establecer_entrenador(Entrenador(compases_sonando=3, compases_silencio=1))
    return m


def cancion():
    m = Metronomo(120, kit="click")
    m.establecer_secuencia([
        Seccion(4, nombre="intro", bpm=100),
        Seccion(16, nombre="verso"),
        Seccion(8, Patron(6, 8, agrupacion=[3, 3]), nombre="puente"),
        Seccion(8, nombre="final", rampa=RampaTempo(hasta=90, compases=8)),
    ])
    m.suscribir(lambda e: print("→", e.seccion) if e.tipo == "seccion" else None)
    return m


def interfaz():
    """Cómo conectar la UI: cada evento llega cuando el golpe se OYE."""
    m = Metronomo(100)

    def al_evento(e):
        if e.tipo == "golpe" and e.capa == 0 and not e.es_subdivision:
            print(f"compás {e.compas} pulso {e.pulso + 1} {'●' if e.nivel == Nivel.ACENTO else '○'}")
        elif e.tipo == "fin":
            print("terminó")

    cancelar = m.suscribir(al_evento)   # cancelar() para dejar de recibir
    return m


def tap():
    t = TapTempo()
    for _ in range(4):
        input("Enter para marcar…")
        bpm = t.tap()
        print(bpm)


if __name__ == "__main__":
    # Sin tarjeta de sonido: genera un WAV para escuchar el resultado
    exportar_wav(polirritmo(), "polirritmo.wav", segundos=6)
    m = estudio_velocidad()
    m.guardar_preset("estudio.json")          # y Metronomo.cargar_preset("estudio.json")
    basico()
