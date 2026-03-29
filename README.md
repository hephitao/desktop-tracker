# Desktop Time Tracker 🖥️⏱️

Contador de tiempo en tiempo real para escritorios virtuales de Windows 11.

## ¿Qué hace?

- Muestra un overlay siempre visible en pantalla
- **Escritorio 1** → contador en **azul cyan** (`▶` activo)
- **Escritorio 2** → contador en **naranja** (`▶` activo)
- Solo el escritorio activo incrementa su contador
- El contador pausado muestra `⏸`
- Arrastrable con el ratón
- Minimizable a la bandeja del sistema

## Instalación (Poetry)

### Requisitos
- Windows 10 / 11
- Python 3.11 → https://python.org
- Poetry → `pip install --user poetry`

### Pasos

```bash
# Instalar dependencias
poetry install

# Ejecutar la app
poetry run desktop-tracker
```

## Detener la app

| Método | Cómo |
|--------|------|
| Desde el overlay | Clic derecho → **Salir** |
| Desde la bandeja del sistema | Clic derecho en el icono → **Salir** |
| Desde la terminal | `Ctrl + C` en la consola donde se lanzó |
| Desde el Administrador de tareas | Buscar `python.exe` o `DesktopTracker.exe` → Finalizar tarea |

## Uso

| Acción | Resultado |
|--------|-----------|
| Cambiar escritorio (Win+Ctrl+←/→) | El contador cambia de color y el activo sigue contando |
| Arrastrar la ventana | Reposicionar el overlay |
| Clic derecho en overlay | Menú: reiniciar / salir |
| Icono en bandeja | Mostrar/ocultar / reiniciar / salir |

## Generar ejecutable (.exe)

```bash
# Generar un .exe único (sin consola)
poetry run pyinstaller --onefile --windowed --name DesktopTracker src\desktop_tracker\desktop_tracker.py

# O usar el script incluido
scripts\build.bat
```

El ejecutable se genera en `dist\DesktopTracker.exe`. Para detenerlo, usa el menú del overlay, la bandeja del sistema, o el Administrador de tareas.

## Registro de sesiones

Cada vez que cierras la app o reinicias los contadores, se guarda automáticamente un registro de la sesión en:

```
%APPDATA%\DesktopTracker\sessions\
```

Se crea un archivo `.txt` por día (ej. `2026-03-29.txt`) con el formato:

```
=== Sesión 1 (14:30 - 15:45) ===
Desktop 1 (Mi Trabajo): 00:45:12
Desktop 2: 00:29:48
Total: 01:15:00
---
```

## Arranque automático con Windows

1. Presiona `Win + R` → escribe `shell:startup`
2. Copia un acceso directo de `DesktopTracker.exe` (o `ejecutar.bat`) en esa carpeta

---

> Hecho con PyQt6 + Windows Virtual Desktop API (IVirtualDesktopManager)
