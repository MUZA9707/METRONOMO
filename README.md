# metronomo — API de metrónomo en Python

Un motor de metrónomo que **genera el audio muestra por muestra**, sin `sleep()`. Por eso el tiempo es exacto aunque el sistema esté cargado. La misma API funciona en PC, en Android (Kivy / python-for-android) y para exportar a WAV.

```
pip install numpy               # obligatorio
pip install sounddevice         # solo para sonar en PC
```

## Arquitectura

```
Patron / Tempo / RampaTempo / Entrenador / Seccion   →  qué y cuándo suena
Sonido / KitSonidos                                  →  cómo suena
Metronomo.renderizar(n)  →  bloque float32 mono      →  motor (sin dependencias de audio)
ReproductorPC | ReproductorAndroid | exportar_wav     →  salidas intercambiables
Metronomo.suscribir(cb)  →  eventos sincronizados con lo que se oye (para la UI)
```

## Inicio rápido

```python
from metronomo import *

m = Metronomo(bpm=120, patron=Patron(4, 4), kit="madera")
with ReproductorPC(m) as r:
    r.iniciar(cuenta_previa=1)
    ...
    m.bpm = 140          # cambio inmediato, conserva el lugar dentro del compás
```

## Referencia

### Metronomo
| Miembro | Qué hace |
|---|---|
| `Metronomo(bpm=120, patron=None, kit="clasico", sr=44100, figura=4, puntillo=False, volumen=0.8)` | Crea el motor |
| `.bpm` / `.establecer_tempo(bpm, figura, puntillo, inmediato=True)` | Tempo base. `inmediato=False` espera al siguiente compás |
| `.bpm_actual` | Tempo que está sonando (cambia con la rampa) |
| `.patron` | Patrón de la capa principal (el cambio entra en el siguiente compás) |
| `.kit` | Kit completo: un nombre o un `KitSonidos` |
| `.cambiar_sonido(nivel, sonido, capa=0)` | Cambia `"acento"`, `"normal"`, `"suave"` o `"subdivision"` |
| `.volumen` | Volumen general 0–1 |
| `.agregar_capa(patron, kit, volumen, ajustar_a_compas=True)` / `.quitar_capa(i)` | Capas extra: polirritmos o polimetría |
| `.capas[i].volumen`, `.capas[i].silenciada` | Mezcla por capa |
| `.establecer_rampa(RampaTempo \| None)` | Accelerando/ritardando |
| `.establecer_entrenador(Entrenador \| None)` | Compases en silencio / golpes al azar |
| `.establecer_secuencia([Seccion...], repetir=False)` | Modo canción o rutina |
| `.iniciar(cuenta_previa=0)` / `.detener()` / `.activo` / `.posicion` | Control de reproducción |
| `.renderizar(n) -> np.ndarray` | Lo llaman las salidas de audio |
| `.suscribir(cb) -> cancelar` / `.extraer_eventos()` | Eventos para la interfaz |
| `.guardar_preset(ruta)` / `Metronomo.cargar_preset(ruta)` / `.a_dict()` / `desde_dict()` | Presets en JSON |

### Patron — compás, acentos y subdivisiones
```python
Patron(4, 4)                                         # 4/4, acento en el 1
Patron(3, 4, acentos="X.x")                          # X acento, x normal, o suave, . silencio
Patron(7, 8, agrupacion=[2, 2, 3])                   # compases irregulares
Patron.desde_cadena("Xx|xx|xxx", denominador=8)      # lo mismo escrito como texto
Patron(4, 4, subdivision=2, swing=0.6)               # corcheas con swing (0 = recto, 1 = tresillo)
Patron(4, 4, subdivision=3, patron_subdivision="x.o")# nivel de cada golpe dentro del pulso
Patron(4, 4, subdivision=4, nivel_subdivision=Nivel.SILENCIO)  # semicorcheas mudas (solo para la UI)
```

### Tempo y figura
BPM referidos a una figura: `figura=4` es negra, `8` corchea y `2` blanca. Con `puntillo=True` el 6/8 se marca a la negra con puntillo:
`Metronomo(60, Patron(6, 8, agrupacion=[3, 3]), figura=4, puntillo=True)`.

### Sonidos
```python
Sonido.sintetizado("beep" | "click" | "madera" | "cencerro" | "hihat" | "bombo" | "clave",
                   frecuencia=None, duracion=None, volumen=1.0)
Sonido.desde_wav("bombo.wav", recortar=0.3)          # 8/16/24/32 bits, mono o estéreo; se remuestrea solo
Sonido.desde_array(muestras)                         # tus propias muestras (no se guardan en presets)
sonido.con_volumen(0.5).con_tono(+3)                 # semitonos

KitSonidos.predefinido("clasico" | "click" | "madera" | "cencerro" | "electronico")
KitSonidos(acento=..., normal=..., suave=..., subdivision=...)
kit.con(acento=Sonido.desde_wav("x.wav"))            # copia cambiando un sonido
```

### Rampas, entrenador y secciones
```python
RampaTempo(hasta=160, compases=32)                   # lineal, compás a compás (también sirve para bajar)
RampaTempo.escalonada(paso=5, cada=4, hasta=180)     # +5 BPM cada 4 compases
Entrenador(compases_sonando=3, compases_silencio=1)  # practicar el tiempo interno
Entrenador(prob_silencio=0.3, semilla=None)          # quita golpes al azar
Seccion(8, patron=Patron(6, 8), bpm=90, rampa=None, nombre="puente")
```

### Eventos para la interfaz
`suscribir(cb)` recibe un `Evento` justo cuando el golpe **se oye**: la salida descuenta su propia latencia.

| Campo | |
|---|---|
| `tipo` | `"golpe"`, `"compas"`, `"seccion"`, `"fin"` |
| `compas`, `pulso`, `sub`, `es_subdivision` | Posición (el compás es negativo durante la cuenta previa) |
| `nivel`, `audible`, `capa` | Qué golpe es y si sonó (el entrenador lo marca `audible=False`) |
| `bpm`, `seccion`, `cuenta_previa`, `tiempo`, `muestra` | Contexto |

En Kivy, mueve la actualización de pantalla al hilo principal: `Clock.schedule_once(lambda dt: actualizar(e))`.

### Tap tempo
```python
t = TapTempo(); bpm = t.tap()     # None con el primer toque; se reinicia tras 2 s sin tocar
```

## Android (Kivy)
```python
r = ReproductorAndroid(m, bloque=512)
r.iniciar(); ...; r.detener()
```
En `buildozer.spec`: `requirements = python3,kivy,numpy,pyjnius`. Esta salida usa `AudioTrack` en modo streaming. **No la he probado en un dispositivo real.** Si notas latencia, sube o baja `bloque`.

## Pruebas
`python pruebas/test_metronomo.py` revisa el tiempo exacto del audio: 4/4, 7/8 agrupado, 6/8 con puntillo, swing, polirritmo 3:4, polimetría 5/4 contra 4/4, cambio de tempo a mitad del compás, rampas, entrenador, cuenta previa, secciones, presets y tap tempo.

## Programa de escritorio y .exe para Windows
`app_metronomo.py` es una app con ventana (tkinter) que usa esta API: tempo, tap, compás y agrupación, acentos por clic, subdivisión, swing, kits, WAV propios, polirritmo, cuenta previa, subida de tempo, entrenador y presets.
Atajos: **Espacio** inicia y detiene, **T** marca el tempo con toques (tap) y **↑/↓** cambian ±1 BPM (con Shift, ±5).

**Generar `Metronomo.exe`:** necesitas Python 3.10 o más reciente de python.org (marca "Add python.exe to PATH" al instalar). Luego haz doble clic en `construir_exe.bat`. El script crea un entorno aislado, instala dependencias, corre las pruebas y deja el ejecutable en `dist\Metronomo.exe`, un solo archivo que funciona sin Python.

**Sin Python en tu PC:** sube la carpeta a un repositorio de GitHub y ejecuta el workflow *Construir exe* (pestaña Actions). El `.exe` queda para descargar como artefacto.

## App de Android (APK)
`main.py` es la app de Kivy para el teléfono: tempo grande con −/+, deslizador y TAP, pulsos que se iluminan, compás y agrupación, acentos tocando cada pulso, subdivisión, swing, kits, volumen, polirritmo, cuenta previa, subir tempo, entrenador y presets. La pantalla no se apaga mientras suena, y el metrónomo sigue sonando si cambias de app.

El APK se compila con **Buildozer**, que solo corre en Linux. Tienes dos caminos:

**A. GitHub, sin instalar nada (recomendado)**
1. Crea un repositorio en github.com (puede ser privado) y sube todo el contenido de esta carpeta, incluida `.github`.
2. Entra a **Actions → Construir APK → Run workflow**.
3. Cuando termine (la primera vez tarda unos 30–40 min), abre la ejecución y descarga **Metronomo-android**. Adentro viene el `.apk`.

**B. En tu PC con WSL (Ubuntu dentro de Windows)**
```bash
wsl --install -d Ubuntu-22.04          # en PowerShell como administrador; reinicia
# ya dentro de Ubuntu:
sudo apt update && sudo apt install -y git zip unzip openjdk-17-jdk python3-pip autoconf libtool \
  pkg-config zlib1g-dev libncurses5-dev libncursesw5-dev libtinfo5 cmake libffi-dev libssl-dev
pip3 install --user --upgrade buildozer Cython==0.29.33 virtualenv
export PATH=$PATH:~/.local/bin
cd /mnt/c/ruta/a/metronomo && buildozer -v android debug
```
El APK queda en `bin/`.

**Instalar en el teléfono:** copia el `.apk` al teléfono y ábrelo. Android te pedirá permitir "instalar apps de origen desconocido" para el explorador de archivos o el navegador que uses. Es un APK de depuración (`debug`), firmado con una llave de prueba: sirve para instalarlo directamente, pero no para subirlo a Play Store.

Probar la interfaz en la PC: `pip install kivy numpy sounddevice` y luego `python main.py`.
