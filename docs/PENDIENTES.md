# Pendientes de Musa

## Versión 2: conectar con Spotify

**Idea:** iniciar sesión con Spotify dentro de Musa, ver todas tus playlists y elegir cuáles descargar, sin pasar por Exportify.

**Cómo se usaría**

1. En Inicio, tocar **Conectar con Spotify**. Se abre el navegador en la página oficial de Spotify.
2. Aceptar un permiso de solo lectura de playlists. Musa nunca ve la contraseña.
3. Elegir una o varias playlists. Cada una entra a la cola y termina en una carpeta con su nombre, igual que ahora.

No hace falta crear un CSV: Musa puede leer la lista directo y usar el mismo camino que ya existe después de importar.

**Seguridad**

- Inicio de sesión OAuth con PKCE, que no necesita guardar ninguna clave secreta en la app.
- Solo los permisos `playlist-read-private` y `playlist-read-collaborative`.
- La sesión se guarda cifrada con Windows (DPAPI) y se borra con un botón **Desconectar**.

**Límites de Spotify** (revisados el 29 de diciembre de 2026)

- Una app personal admite a su dueño y hasta cinco personas más, agregadas a mano. El dueño necesita Premium.
- El acceso ampliado es solo para empresas verificadas.
- Por eso, en la versión pública cada persona tendría que usar su propio Client ID. El CSV de Exportify seguirá disponible.
- Los términos prohíben facilitar copias permanentes del contenido de Spotify. Musa no descarga audio de Spotify, pero igual podrían bloquear el Client ID. Hay que releerlos antes de empezar.

**Avance**

- [x] Conexión de solo lectura, con la sesión cifrada (`app/account.py`).
- [x] Prueba con una cuenta real: se leen completas las playlists propias, privadas, colaborativas y de otras personas, también con más de 100 canciones. El resultado es igual al CSV de Exportify, salvo el género, que Spotify no entrega aquí.
- [x] Pantalla para conectar, ver las playlists y elegir varias. Probada con 69 playlists y con una de 7.441 canciones.
- [x] Pasos dentro de Musa para que cada persona use su propio Client ID.
- [x] Aviso de cuántas canciones de una lista ya no están en Spotify.
- [ ] Hacer el inicio de sesión completo desde el botón de Musa, con el navegador de verdad.
- [ ] Actualizar el README y el número de versión al publicar.

Referencias: [niveles de acceso](https://developer.spotify.com/documentation/web-api/concepts/access-tiers), [términos](https://developer.spotify.com/terms) y [política](https://developer.spotify.com/policy) para desarrolladores.

## Por comprobar

- Copiar a audífonos o a un reproductor real por USB.
- La opción **Usar mi sesión de YouTube** con Firefox, Edge y Chrome.
