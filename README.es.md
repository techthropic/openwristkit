# openwristkit

[English](README.md) · **Español**

**Un solo lugar para lo que un reloj con Zepp OS puede hacer sin la app del celular, que crece función por función.**

Tus entrenamientos con la ruta completa, música, podcasts, plantillas de entrenamiento y capturas de pantalla, desde Linux por Bluetooth, para relojes Amazfit. Todo se queda en tu computador.

![Terminal que baja una corrida del reloj y sube una canción, mientras la ruta aparece en un mapa de Home Assistant](docs/demo.gif)

<sub>Comandos reales con el reloj simulado de las pruebas y una corrida inventada. Tarjeta de mapa: [ha-map-card](https://github.com/nathan-gs/ha-map-card); mapa © colaboradores de OpenStreetMap.</sub>

> **Estado: 0.1, beta, comprobado en un solo reloj.** Este paquete es una reescritura de un cliente privado que usa un Amazfit Active 3 Premium desde octubre de 2026. Esta versión se probó en ese reloj el 26 de diciembre de 2026: se conectó, bajó 27 entrenamientos con el mismo resultado que el cliente anterior, subió y borró una canción, mandó una plantilla de fuerza, subió y borró un episodio de podcast, y tomó una foto de la pantalla. Las corridas al aire libre y las rutas largas están sin verificar. Sin relación con Zepp Health ni Amazfit.

## Cómo funciona

![Diagrama. Una vez: sacar la clave y emparejar. Cada día: los entrenamientos van del reloj a archivos en tu computador con Linux, y de ahí a Home Assistant, intervals.icu, Endurain o una carpeta; la música, los podcasts y las plantillas van al reloj. Cómo crece: mirar, entender, comprobar, compartir](docs/how-it-works-es.png)

## Qué puede hacer

✅ visto funcionando en un Active 3 Premium con esta versión o con el cliente del que sale · ❓ sin comprobar todavía

| Función | Comando | |
|---|---|---|
| Entrenamientos: resumen, frecuencia cardiaca, vueltas, series, esfuerzo | `owk sync` | ✅ fuerza, una clase sin GPS, una caminata corta |
| Ruta GPS completa de una **caminata**: posición, altitud, ritmo, frecuencia cardiaca | `owk sync` | ✅ una de 107 segundos |
| Ruta GPS completa de una **corrida**, y rutas largas | `owk sync` | ❓ todavía no se ha bajado una corrida real |
| Ruta en GPX, GeoJSON o dibujo | `owk export` | ✅ archivos válidos; ❓ sin comparar con Strava ni Garmin |
| Subir, listar y borrar música | `owk music` | ✅ |
| Espacio libre, por tipo | `owk storage` | ✅ |
| Subir episodios de podcast | `owk podcast upload` | ✅ |
| Llenar el reloj desde [Audiobookshelf](https://www.audiobookshelf.org/) | `owk podcast bridge` | ✅ |
| Borrar episodios | `owk podcast delete` | ✅ abres la app Podcast en el reloj |
| Borrar los episodios terminados al abrir la app Podcast | `owk podcast tidy` | ❓ |
| Plantillas de fuerza propias | `owk template` | ✅ |
| Plantillas de carrera propias | `owk template` | ❓ formato visto en el tráfico de Zepp |
| Captura de la pantalla del reloj | `owk screenshot` | ✅ |
| Sacar tu clave sin escribir la contraseña | `owk get-key` | ✅ el método; ❓ este script |
| Leer una captura Bluetooth, para hallar funciones nuevas | `owk capture` | ✅ |

## Qué relojes

**Probado en uno: el Amazfit Active 3 Premium**, firmware 3.24.0.1, 6.6.14.5 y 6.6.23.1.

**Es probable que funcione en otros con Zepp OS**, porque Gadgetbridge les habla con el mismo protocolo: las familias Active, Balance, Bip 5 y 6, Cheetah, Falcon, GTR 3 y 4, GTS 3 y 4, T-Rex 2 y 3 y T-Rex Ultra, la Band 7 y la Xiaomi Smart Band 7. Nadie los ha probado con este proyecto. [La lista completa y qué esperar](docs/watches.md) (en inglés).

**¿Tienes uno? [Manda un reporte](https://github.com/techthropic/openwristkit/issues/new?template=device-report.md)**, funcione o no. Toma cinco minutos y es la única forma de saberlo. Cada reporte entra a la lista.

## ¿Es para ti?

- **Quieres dejar de usar Zepp en Android**: usa [Gadgetbridge](https://gadgetbridge.org/). Es maduro, admite muchos más relojes, y buena parte de lo que se sabe aquí viene de allá.
- **Quieres tus datos y archivos en un computador o servidor propio, sin un celular en medio**: es para ti.
- No hace notificaciones, llamadas, sueño, pasos ni carátulas.
- Solo Linux. En Windows no arranca, y nadie lo ha probado en macOS.

## Empezar

Linux con BlueZ, Python 3.11 o más nuevo, y un reloj ya configurado con Zepp.

```bash
git clone https://github.com/techthropic/openwristkit && cd openwristkit
python3 -m venv .venv && . .venv/bin/activate
pip install '.[mqtt,png]'
```

Pruébalo sin reloj, con la corrida inventada:

```bash
owk export examples/sample-workout/2026-01-10T120000Z --format svg -o route.svg
```

Para tu reloj, sigue **[docs/setup.md](docs/setup.md)** (en inglés): la clave, el Bluetooth, el emparejamiento y cómo dejarlo corriendo. Después:

```bash
owk info
owk sync
owk music upload cancion.mp3 --title "Canción" --artist "Artista"
owk template examples/templates/strength.json      # la muestra; --upload la envía
```

<img src="docs/route.svg" width="560" alt="Dibujo de la corrida inventada, con colores según el ritmo">

## Más cosas que hace, sin foto

**Arma tus entrenamientos en el computador y mándalos al reloj.** Una plantilla es un archivo de texto pequeño: ejercicios con los nombres que quieras, repeticiones o tiempo, peso, series, descansos y alertas de frecuencia cardiaca. Un descanso también puede terminar cuando tu corazón se calma.

```bash
owk template examples/templates/leg-day.json             # primero mírala
owk template examples/templates/leg-day.json --upload    # aparece en el reloj
```

Cinco para copiar: [jalón, pierna, abdomen, flexiones por frecuencia cardiaca e intervalos de carrera](examples/templates) · [cómo escribir una](docs/templates.md) · [números de los ejercicios, en inglés y español](docs/exercises.md). Al terminar, cada vuelta vuelve con su ejercicio, su parte del entrenamiento y su frecuencia cardiaca.

**Lleva podcasts sin el celular.** Desde un archivo o desde tu propio Audiobookshelf: `owk podcast bridge` convierte los episodios más nuevos sin terminar a un formato liviano y los sube, y para antes de llenar el reloj.

**Mira y limpia el espacio.** `owk storage` dice cuánto queda libre y qué lo ocupa; `owk music list` y `owk music delete` manejan las canciones una por una.

**Mira el reloj desde el computador.** `owk screenshot` guarda lo que hay en su pantalla: sirve para documentar y para comprobar que algo llegó.

**Guarda todo lo que el reloj registró.** Segundo a segundo: posición, altitud, frecuencia cardiaca, cadencia, zancada, ritmo y temperatura; también zonas, vueltas, efecto del entrenamiento, carga, VO2max y el esfuerzo que marcaste. [Todos los campos](docs/workout-format.md). Los registros originales también se quedan: cuando alguien entienda un campo nuevo, tus entrenamientos viejos lo ganan.

**Mira por dentro.** `owk capture` lee el registro Bluetooth de un celular Android: qué mensajes manda la app y qué archivos sube. Así se encontraron las funciones de arriba.

## Conéctalo con otras cosas

`owk sync` puede correr un comando tuyo por cada entrenamiento nuevo, con su carpeta.

| Destino | Ejemplo | |
|---|---|---|
| Home Assistant, por MQTT, con mapa | [`examples/home-assistant`](examples/home-assistant) | ✅ Home Assistant 2026.11.3, map-card 2.3.1, Mushroom 5.5.1 |
| intervals.icu | [`intervals_icu.py`](examples/uploaders/intervals_icu.py) | ❓ escrito con la documentación de su API |
| Endurain | [`endurain.py`](examples/uploaders/endurain.py) | ❓ igual |
| Una carpeta que lea Wanderer, Dawarich… | [`copy_gpx.sh`](examples/uploaders/copy_gpx.sh) | ✅ la copia; ❓ esos programas |
| Cada 15 minutos, solo | [`examples/systemd`](examples/systemd) | ❓ |

⚠ Una ruta muestra dónde vives. El ejemplo de Home Assistant no la manda, salvo que lo pidas.

## El tablero de Home Assistant

El ejemplo manda el último entrenamiento por MQTT y trae dos tableros, en inglés. No tocas el YAML de tu configuración: los sensores aparecen solos.

**[`dashboard.yaml`](examples/home-assistant/dashboard.yaml)**, completo. La ruta va en verde donde ibas rápido y en rojo donde ibas lento. Necesita las tarjetas Mushroom y map-card.

![Tablero de una corrida: distancia, duración, ritmo, frecuencia cardiaca, pasos, ascenso, efecto del entrenamiento, mapa con colores según el ritmo, zonas y vueltas](docs/dashboard-run.png)

Lo que un entrenamiento no tiene se oculta solo. En fuerza, las partes de tu plantilla ocupan el lugar de los kilómetros:

![Tablero de un entrenamiento de fuerza, sin mapa ni ritmo, con vueltas de calentamiento, trabajo y recuperación](docs/dashboard-strength.png)

| Tema claro | [`dashboard-simple.yaml`](examples/home-assistant/dashboard-simple.yaml), en un celular |
|---|---|
| <img src="docs/dashboard-run-light.png" width="480" alt="El mismo tablero de una corrida en el tema claro"> | <img src="docs/dashboard-simple.png" width="260" alt="Tablero pequeño con el mapa y ocho cifras"> |

<sub>Todos los entrenamientos son inventados. Mapa © colaboradores de OpenStreetMap.</sub>

## Haz tu app con esto, o usa la nuestra

**La tuya:** `openwristkit` también es una librería de Python, y cada entrenamiento es un archivo JSON documentado. Puede ser la base de un diario de entrenamiento, un entrenador, un tablero o una app móvil con su propio servidor. Ten en cuenta la licencia: si la distribuyes o la ofreces por una red, también compartes tu código.

```python
import asyncio

from openwristkit.config import Config
from openwristkit.sync import sync

carpetas = asyncio.run(sync(Config.load()))   # entrenamientos nuevos, ya decodificados
```

**La nuestra: Bitácora Health**, una plataforma abierta para tus datos de salud que corre en tu propio servidor, sin servicios de terceros. Reúne varios dispositivos, como este reloj, una báscula inteligente y un glucómetro, con tus entrenamientos y objetivos. Está en construcción y pronto estará en línea.

## Qué puede salir mal

- **Un cliente a la vez.** Mientras el computador tiene el reloj, el celular no, y al revés.
- **Tus entrenamientos se quedan en el reloj**: cada descarga se confirma con «conservar», así que Zepp todavía puede bajarlos. No hay forma de que esta herramienta haga lo contrario.
- **`owk music delete` y `owk podcast delete` no se deshacen.** No hacen nada sin `--yes`. `owk podcast tidy` no pregunta: borrar es su trabajo.
- **La clave es una contraseña.** Restablecer el reloj, o desvincularlo en Zepp, la cambia.
- **La configuración de Bluetooth puede apagar el Bluetooth clásico** de ese adaptador: audífonos, teclados. [Detalles](docs/setup.md#bluetooth).
- Una actualización del firmware puede dañar cualquiera de estas funciones.

## Qué sigue

- Comprobar corridas reales y rutas largas.
- Para la 0.2: mandar una ruta GPX al reloj, batería, pasos, frecuencia cardiaca en reposo y su variabilidad.
- Revisado y hasta ahora no posible en este modelo: subir más rápido por WiFi, que no respondió.

Es un proyecto personal, sin plazos. Los reportes son bienvenidos; la respuesta puede tardar.

Las funciones nuevas salen de mirar lo que hace la app, o de leerla, y llevan ❓ hasta que alguien las ve en un reloj. **[Cómo encontrar y agregar una](docs/adding-features.md)** · [el protocolo](docs/protocol.md) · [archivos de un entrenamiento](docs/workout-format.md) · [plantillas](docs/templates.md) · [cambios](CHANGELOG.md) (en inglés)

## Quién lo hace

> El reloj mide tu corazón en tu propia muñeca. Para verlo, le pides permiso a una nube.

¿Quién guarda el registro de tu propio cuerpo? Es una de las preguntas de **Techthropic**, un canal documental sobre cómo la tecnología transforma la cultura, el poder, la economía y la vida diaria. Los primeros documentales están en camino: **[suscríbete en YouTube para ver el primero](https://www.youtube.com/@Techthropic)**.

También en [Instagram](https://www.instagram.com/techthropic) · [TikTok](https://www.tiktok.com/@techthropic) · [X](https://x.com/techthropic)

## Licencia

Código: [AGPL-3.0-or-later](LICENSE). El código del protocolo es un port parcial de [Gadgetbridge](https://codeberg.org/Freeyourgadget/Gadgetbridge), con sus autores nombrados en cada archivo; la curva elíptica viene de [tiny-ECDH-c](https://github.com/kokke/tiny-ECDH-c) (Unlicense). Documentos de `docs/`: [CC BY-SA 4.0](docs/LICENSE).

Parte del formato se aprendió decompilando la app Zepp. No se incluye código, imágenes ni catálogos de la app.

Hecho con ayuda de un asistente de IA (Claude).
