<p align="center"><img src="app/web/icon.png" width="112" alt="Ícono de Musa: una lira"></p>
<h1 align="center">Musa</h1>
<p align="center"><strong>Descarga tu inspiración</strong></p>

Musa convierte tus playlists de Spotify en carpetas con archivos de audio, listas para copiar a audífonos con memoria, reproductores o un pendrive. Es una app gratis y de código abierto para Windows.

![Pantalla de inicio de Musa](docs/capturas/inicio.png)

## Qué hace

- **Tus playlists, directo de Spotify.** Conectas tu cuenta, marcas una o varias y las descargas juntas. Musa solo puede leer tus playlists.
- **Una carpeta por playlist.** Las canciones quedan en una carpeta con el nombre de la lista. También funciona con un CSV de Exportify.
- **La versión correcta.** Compara título, artista, duración y vistas, y vuelve a medir cada archivo descargado. Así no terminas con un concierto de una hora en vez de la canción.
- **Varias fuentes.** Busca en YouTube Music, YouTube y SoundCloud. Si una versión falla o tiene restricción de edad, prueba la siguiente.
- **Repara lo que ya tienes.** Detecta las canciones con una duración distinta a la de Spotify y te deja reemplazarlas. Las anteriores van a la Papelera.
- **Copia a tu dispositivo.** Pasa solo lo que falta y nunca borra nada del dispositivo.
- **Se mantiene sola.** Descarga y actualiza las herramientas que necesita.

| Tus playlists | Descargas |
| --- | --- |
| ![Lista de playlists con dos marcadas](docs/capturas/playlists.png) | ![Descargas en curso](docs/capturas/descargas.png) |

![Biblioteca en modo oscuro](docs/capturas/biblioteca.png)

## Instalar

1. Baja `Musa-Windows.zip` desde [la última versión](https://github.com/estebi-jr/musa/releases/latest).
2. Haz clic derecho en el archivo y elige **Extraer todo**.
3. Abre `Musa.exe` dentro de la carpeta que se creó. No la separes de `_internal`.

La primera vez, Musa descarga sus herramientas y puede tardar un par de minutos.

**Si Windows muestra «Windows protegió su PC»:** pasa porque Musa no tiene firma digital, que es pagada. Elige **Más información** y luego **Ejecutar de todas formas**. Hazlo solo si bajaste Musa desde este repositorio.

Necesitas Windows 10 u 11 de 64 bits. En Windows 10 podría faltar [WebView2](https://developer.microsoft.com/microsoft-edge/webview2/), que es gratis.

## Usar

### Con tu cuenta de Spotify

1. En Inicio, toca **Conectar con Spotify**.
2. La primera vez, Musa te guía para crear tu propia app en Spotify y pegar su Client ID. Toma unos minutos y se hace una sola vez.
3. Acepta el permiso en tu navegador.
4. Marca tus playlists y toca **Descargar**.

**Por qué pide un Client ID:** Spotify limita las apps personales a su dueño y cinco personas más. Con el tuyo no dependes de nadie. Crear la app requiere Spotify Premium; si no lo tienes, usa un CSV. Spotify puede limitar o cerrar una app que no cumpla [sus términos](https://developer.spotify.com/terms).

**Privacidad:** escribes tu contraseña en la página de Spotify, nunca en Musa. El permiso es solo para leer playlists. La sesión queda cifrada en tu PC y puedes borrarla con **Desconectar** en Ajustes. Para quitar el permiso del todo, hazlo en [las apps de tu cuenta de Spotify](https://www.spotify.com/account/apps/).

### Con un CSV

1. Entra a [exportify.net](https://exportify.net), conecta tu Spotify y toca **Export** en la lista que quieras.
2. Suelta el archivo CSV en Musa. Si quedó en tu carpeta Descargas, aparece solo en Inicio.
3. Revisa las canciones y toca **Descargar**.

### Con un link

Puedes pegar el link de una playlist pública de Spotify (hasta 100 canciones), de un video o de una lista de YouTube.

## Si algo falla

| Problema | Qué hacer |
| --- | --- |
| Una canción queda en «Con problemas» | Toca **Elegir versión** y escoge otra a mano. |
| Fallan todas | En Ajustes, toca **Actualizar** en Herramientas. |
| Spotify no autoriza la cuenta | Revisa que el Client ID sea de una app tuya, o que su dueño te agregó en **User Management**. |
| YouTube pide calma | Espera unos minutos o baja menos canciones a la vez en Ajustes. |

Musa guarda sus datos en `C:\Users\tu-usuario\.musa`. El registro `musa.log` de esa carpeta ayuda a entender un error. Puede incluir títulos de canciones y rutas de tu PC, así que revísalo antes de compartirlo.

## Uso responsable

Musa no incluye música ni la aloja. Usa la app solo con contenido que tengas derecho a descargar y respeta los términos de cada servicio. No tiene relación con Spotify, YouTube, SoundCloud ni Exportify.

## Para desarrollar

```powershell
pip install -r requirements.txt
python musa.py                          # abrir la app
python dev_ui.py                        # abrir la interfaz en el navegador
python -m unittest discover -s tests
pyinstaller --noconfirm Musa.spec       # crear dist/Musa/Musa.exe
```

El motor está en `app/` y la interfaz en `app/web/`, sin frameworks.

## Créditos

Musa la desarrolló [Esteban](https://estebi-jr.github.io/). Nació como una versión de [HARMONI](https://github.com/Ssenseii/harmoni), de Ssenseii, y mantiene su licencia [MIT](LICENSE).

Funciona gracias a [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org), [Deno](https://deno.com), [ytmusicapi](https://github.com/sigma67/ytmusicapi) y [pywebview](https://pywebview.flowrl.com). Las letras son [Gabarito](https://github.com/naipefoundry/gabarito) y [Plus Jakarta Sans](https://github.com/tokotype/PlusJakartaSans), y los íconos son de [Lucide](https://lucide.dev). Sus licencias están en [app/web/licencias](app/web/licencias).
