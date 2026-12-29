# Pendientes de Musa

## Versión 3

Se empieza cuando Esteban haya usado un tiempo la V2. Todos los cambios se hacen juntos.

**Progreso de la copia siempre a la vista**

- Al cerrar la ventana de copia, mostrar una barra pequeña al pie de la barra lateral, del mismo ancho que ella, con el dispositivo y cuántas canciones van.
- Tocarla vuelve a abrir la ventana de copia. Hoy no hay forma de volver a verla.
- Al terminar, que quede un aviso fijo del tipo «Copia lista, ya puedes expulsar los audífonos». Hoy sale un aviso que dura unos 3 segundos y es fácil no verlo.
- Las descargas ya tienen esa barra (`#mini`), pero desaparece con la ventana angosta. Revisar si se nota lo suficiente y resolver qué se ve si hay copia y descarga a la vez.

**Instalar con menos pasos**

- Hoy: bajar un ZIP de GitHub, extraerlo, abrir `Musa.exe` y aceptar la advertencia de Windows.
- Idea: un instalador `Instalar-Musa.exe`, sin pedir permisos de administrador, que cree el acceso directo y permita desinstalar. Mantener el ZIP para quien lo prefiera.
- La advertencia de Windows seguiría apareciendo sin firma digital. Averiguar opciones de firma para código abierto y la Microsoft Store.

**Conectar con menos pasos**

Decisión (29 de diciembre de 2026): se queda como está. Cada persona usa su propio Client ID, y quien no quiera hacerlo usa el CSV de Exportify.

Hoy cada persona crea una app en Spotify y pega su Client ID. En Exportify basta con iniciar sesión y aceptar, porque usa una sola app para todos. Opciones por si se retoma:

- Incluir un Client ID en Musa: solo se inicia sesión. Con el acceso personal sirve para el dueño y cinco personas agregadas a mano, y el Client ID quedaría a la vista en el código.
- Una versión para familia y amigos con el Client ID ya puesto, y la pública como está ahora.
- Pedir el acceso ampliado a Spotify, si algún día lo abren a proyectos personales.

**Límites de Spotify** (revisados el 29 de diciembre de 2026)

- Una app personal admite a su dueño, que necesita Premium, y hasta cinco personas más, agregadas a mano.
- El acceso ampliado es solo para empresas verificadas.
- Los términos prohíben facilitar copias permanentes del contenido de Spotify. Musa no descarga audio de Spotify, pero igual podrían bloquear un Client ID.

Referencias: [niveles de acceso](https://developer.spotify.com/documentation/web-api/concepts/access-tiers), [términos](https://developer.spotify.com/terms) y [política](https://developer.spotify.com/policy) para desarrolladores.

**Correcciones del uso diario**

Lo que Esteban encuentre usando la V2 se anota aquí.

## Por comprobar

- La opción **Usar mi sesión de YouTube** con Firefox, Edge y Chrome.
