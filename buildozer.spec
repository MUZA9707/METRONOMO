[app]
title = Metronomo
package.name = metronomo
package.domain = mx.sistemasi
source.dir = .
source.include_exts = py,png,json
source.exclude_dirs = pruebas,.github,bin,.buildozer,.venv,dist,build,__pycache__
source.exclude_patterns = app_metronomo.py,ejemplos.py,*.bat,*.ico
version = 1.0.0
requirements = python3,kivy,numpy,pyjnius,android
orientation = portrait
fullscreen = 0
icon.filename = %(source.dir)s/icono.png
presplash.color = #1e1f24

android.api = 34
android.minapi = 24
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True
android.permissions = WAKE_LOCK
android.allow_backup = True

[buildozer]
log_level = 2
warn_on_root = 0
