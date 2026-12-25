# Red y hotspot

El agente usa NetworkManager sobre una interfaz asignada. Consulta
`nmcli device status` para elegirla. Desde **Red** en la interfaz local de
Edge o **Configuración remota** en Server puedes elegir el modo.

| Modo | Comportamiento |
| --- | --- |
| Solo sin acceso a Internet | Activa el hotspot cuando fallan las comprobaciones HTTPS consecutivas y lo apaga cuando se recupera Internet. |
| Siempre encendido | Dedica la interfaz asignada al hotspot aun cuando Internet esté disponible por Ethernet u otra interfaz. |

En una Pi con una sola radio, usa Ethernet para disponer de hotspot
permanente e Internet a la vez. Para conectar esa misma radio como cliente
Wi-Fi, elige primero el modo automático. La configuración persiste en el
agente y en Edge. Si modificas el modo desde Server con Edge desconectado,
la revisión queda pendiente. Al recibirla, Edge actualiza el agente
local y registra el modo efectivo en el siguiente estado.

El hotspot predeterminado usa `192.168.50.1` y una clave aleatoria de
instalación disponible al administrador en
`/var/lib/mediarelay-network/hotspot-password`. La conexión local a Edge
usa su clave de acceso propia. El portal ofrece esa pantalla a los sistemas
que detectan portales cautivos por HTTP. También puedes abrir
`http://192.168.50.1:8080` desde el navegador del móvil. El código temporal
de vinculación se usa una vez por dispositivo y servidor.

Configura el valor inicial con `MEDIARELAY_HOTSPOT_MODE`, cuyo valor
predeterminado es `no_internet`. Los ajustes posteriores tienen prioridad.
Los intervalos se configuran mediante `MEDIARELAY_PROBE_INTERVAL` y
`MEDIARELAY_WIFI_RETRY_INTERVAL` en `/etc/mediarelay/network.env`.

El portal usa DHCP y DNS limitados a la interfaz asignada mientras el hotspot
está activo. Para conservar el DHCP de NetworkManager y usar el acceso web
manual, configura `MEDIARELAY_CAPTIVE_PORTAL=0` en `/etc/mediarelay/network.env`.

En **Configuración → Red**, la búsqueda lista las redes disponibles. El modo privado del hotspot conserva su contraseña y permite cambiarla. El modo público es opcional, requiere el portal local y permite conectarse al Wi-Fi sin contraseña. La web sigue pidiendo la clave local. Utiliza una red protegida para introducir credenciales si estás en un lugar público, porque el modo abierto y el HTTP local no cifran esa comunicación.

Con una sola radio, la Pi puede salir brevemente del hotspot al probar otra Wi-Fi. Si no obtiene acceso a Internet, vuelve al punto de acceso. Para un hotel que pide iniciar sesión en una página, una alternativa es compartir Internet desde el móvil. Puedes guardar esa red antes del viaje y darle preferencia.
