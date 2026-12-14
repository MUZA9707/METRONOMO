import os, sys, json, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
from metronomo import *

SR = 44100

def correr(m, seg, cuenta=0):
    m.iniciar(cuenta)
    eventos, audio = [], []
    for _ in range(int(seg * SR / 512)):
        audio.append(m.renderizar(512)); eventos += m.extraer_eventos()
    return np.concatenate(audio), eventos

def golpes(ev, capa=0, subs=False, audibles=True):
    return [e for e in ev if e.tipo == "golpe" and e.capa == capa and (subs or e.sub == 0) and (e.audible or not audibles)]

def test_4_4_120():
    a, ev = correr(Metronomo(120), 4.2)
    t = [e.tiempo for e in golpes(ev)]
    assert np.allclose(np.diff(t), 0.5, atol=1/SR), np.diff(t)
    assert [e.nivel for e in golpes(ev)][:4] == [Nivel.ACENTO] + [Nivel.NORMAL]*3
    # el audio empieza realmente donde dice el evento
    on = np.flatnonzero(np.abs(a) > 0.01)
    assert on[0] < 20 and np.abs(a[int(0.5*SR)-2]) < 0.01 and np.abs(a[int(0.5*SR)+5]) > 0.01

def test_7_8_agrupado():
    p = Patron.desde_cadena("Xx|xx|xxx", denominador=8)
    assert p.agrupacion == [2,2,3] and p.num_pulsos == 3
    m = Metronomo(120, p)  # negra=120 -> corchea=0.25 s
    _, ev = correr(m, 1.8)
    t = [round(e.tiempo, 3) for e in golpes(ev, subs=True)][:7]
    assert t == [0, .25, .5, .75, 1.0, 1.25, 1.5], t
    assert [e.sub for e in golpes(ev, subs=True)][:7] == [0,1,0,1,0,1,2]

def test_6_8_puntillo():
    m = Metronomo(60, Patron(6, 8, agrupacion=[3,3]), figura=8, puntillo=False)
    _, ev = correr(m, 3.1)
    assert np.allclose(np.diff([e.tiempo for e in golpes(ev)]), 3.0)   # 3 corcheas a 60
    m = Metronomo(60, Patron(6, 8, agrupacion=[3,3]), figura=4, puntillo=True)
    _, ev = correr(m, 2.1)
    assert np.allclose(np.diff([e.tiempo for e in golpes(ev)]), 1.0)   # negra con puntillo a 60

def test_subdivision_swing():
    p = Patron(4, 4, subdivision=2, swing=1.0)
    _, ev = correr(Metronomo(60, p), 2.1)
    t = [e.tiempo for e in golpes(ev, subs=True)]
    assert abs(t[1] - 2/3) < 1e-3, t[:3]
    p = Patron(4, 4, subdivision=3, patron_subdivision="x.o")
    _, ev = correr(Metronomo(60, p), 1.1)
    assert [e.nivel for e in golpes(ev, subs=True, audibles=False)][:3] == [Nivel.ACENTO, Nivel.SILENCIO, Nivel.SUAVE]

def test_polirritmo_y_polimetria():
    m = Metronomo(120)
    m.agregar_capa(Patron(3, 4), "madera", ajustar_a_compas=True)
    _, ev = correr(m, 2.05)
    t = [round(e.tiempo, 4) for e in golpes(ev, capa=1)]
    assert t == [0, 0.6667, 1.3333, 2.0], t
    m = Metronomo(120)
    m.agregar_capa(Patron(5, 4), ajustar_a_compas=False)
    _, ev = correr(m, 5.1)
    acentos = [e.tiempo for e in golpes(ev, capa=1) if e.nivel == Nivel.ACENTO]
    assert acentos == [0.0, 2.5, 5.0], acentos

def test_cambio_tempo_inmediato():
    m = Metronomo(60)
    m.iniciar()
    ev = []
    for _ in range(int(1.2*SR/256)):  # pasa el 2º pulso (t=1.0)
        m.renderizar(256); ev += m.extraer_eventos()
    pos = m._muestra / SR
    m.establecer_tempo(120)
    for _ in range(int(2*SR/256)):
        m.renderizar(256); ev += m.extraer_eventos()
    t = [e.tiempo for e in golpes(ev)]
    # siguiente golpe (pulso 3, a la mitad del compás 2..3 en negras) llega antes que a 60
    assert t[:2] == [0.0, 1.0] and abs(t[2] - (pos + (2 - pos) / 2)) < 2/SR, t[:4]
    assert np.allclose(np.diff(t[2:5]), 0.5, atol=2/SR)

def test_rampas():
    m = Metronomo(100); m.establecer_rampa(RampaTempo.escalonada(10, 2, 130))
    _, ev = correr(m, 25)
    bpms = [e.bpm for e in ev if e.tipo == "compas"][:9]
    assert bpms == [100,100,110,110,120,120,130,130,130], bpms
    m = Metronomo(100); m.establecer_rampa(RampaTempo(hasta=80, compases=4))
    _, ev = correr(m, 15)
    assert [e.bpm for e in ev if e.tipo == "compas"][:6] == [100,95,90,85,80,80]

def test_entrenador_y_cuenta():
    m = Metronomo(120); m.establecer_entrenador(Entrenador(2, 1))
    a, ev = correr(m, 8.1, cuenta=1)
    c = [(e.compas, e.audible, e.cuenta_previa) for e in ev if e.tipo == "compas"]
    assert c[:5] == [(-1,True,True),(0,True,False),(1,True,False),(2,False,False),(3,True,False)], c
    ini, fin = int(6*SR), int(8*SR)  # compás 2 (tras 1 de cuenta) = 6..8 s
    a2, _ = correr(m, 8.5, cuenta=1)
    assert np.max(np.abs(a2[ini+int(0.2*SR):fin])) < 1e-6
    m = Metronomo(240); m.establecer_entrenador(Entrenador(prob_silencio=0.5, semilla=1))
    _, ev = correr(m, 30)
    g = golpes(ev, audibles=False); frac = sum(not e.audible for e in g)/len(g)
    assert 0.35 < frac < 0.65, frac

def test_secuencia():
    m = Metronomo(120)
    m.establecer_secuencia([Seccion(2, nombre="intro"), Seccion(1, Patron(3, 4), bpm=60, nombre="puente")])
    _, ev = correr(m, 12)
    tipos = [(e.tipo, e.seccion) for e in ev if e.tipo in ("seccion", "fin")]
    assert tipos == [("seccion","intro"),("seccion","puente"),("fin",None)], tipos
    fin = [e for e in ev if e.tipo == "fin"][0]
    assert abs(fin.tiempo - (4 + 3)) < 1e-3 and not m.activo

def test_sonidos_y_preset():
    d = tempfile.mkdtemp()
    for tipo in ["beep","click","madera","cencerro","hihat","bombo","clave"]:
        s = Sonido.sintetizado(tipo); assert s.datos.dtype == np.float32 and np.max(np.abs(s.datos)) <= 1.0001
    for k in KitSonidos.disponibles(): KitSonidos.predefinido(k)
    m = Metronomo(90, Patron.desde_cadena("X o x o", subdivision=2), kit="electronico")
    exportar_wav(m, os.path.join(d, "x.wav"), 1)
    wavs = Sonido.desde_wav(os.path.join(d, "x.wav"), sr=22050)
    assert abs(wavs.duracion - 1) < 0.01
    m.cambiar_sonido("acento", Sonido.sintetizado("cencerro").con_tono(3).con_volumen(0.7))
    m.agregar_capa(Patron(3,4), "click")
    m.establecer_rampa(RampaTempo(140, 8)); m.establecer_entrenador(Entrenador(4, 4))
    m.establecer_secuencia([Seccion(4, bpm=80, nombre="a")], repetir=True)
    ruta = os.path.join(d, "p.json"); m.guardar_preset(ruta)
    m2 = Metronomo.cargar_preset(ruta)
    assert m2.a_dict() == m.a_dict()
    a1, _ = correr(m, 3); a2, _ = correr(m2, 3)
    assert np.allclose(a1, a2, atol=1e-5)

def test_tap():
    t = TapTempo()
    assert t.tap(0) is None
    for i in range(1, 5): bpm = t.tap(i * 0.5)
    assert bpm == 120.0
    assert t.tap(10) is None

if __name__ == "__main__":
    fallos = 0
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            try: f(); print("OK  ", n)
            except Exception as e:
                fallos += 1; import traceback; print("FALLA", n); traceback.print_exc()
    sys.exit(fallos)
