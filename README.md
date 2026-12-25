# MediaRelay Edge

*Distributed media delivery*

Importa fotos y vídeos desde cámaras USB y carpetas Linux. Consulta tus archivos en una web local y envía copias directamente a OpenCloud, Immich, WebDAV o S3. Puedes usar Edge desde el móvil aunque la Raspberry esté sin Internet.

## Instalar con un comando

Usa Raspberry Pi OS Lite de 64 bits o un Linux basado en Debian con systemd. La instalación inicial necesita acceso a Internet y `sudo`. En Pi usa una radio Wi-Fi compatible con modo punto de acceso y gestionada por NetworkManager.

**Docker**

```sh
curl -fsSL https://raw.githubusercontent.com/Ismola/MediaRelay-Edge/v0.3.0/deploy/bootstrap.sh | sudo sh -s -- docker
```

**Linux nativo**

```sh
curl -fsSL https://raw.githubusercontent.com/Ismola/MediaRelay-Edge/v0.3.0/deploy/bootstrap.sh | sudo sh -s -- native
```

Si hay varias radios, añade `--wifi INTERFAZ` al final del comando. Con `--wifi none` puedes utilizar solo la red disponible en el equipo.

### Configurar desde el móvil

1. Si la Pi está en tu red, abre la URL que muestra el instalador. Si la Pi pierde Internet, busca el hotspot **MediaRelay-…**. Consulta su contraseña individual con `sudo cat /var/lib/mediarelay-network/hotspot-password`.
2. Al conectarte al hotspot, el portal ofrece la pantalla local de Edge. Si el móvil no la presenta, abre `http://192.168.50.1:8080`.
3. Introduce la clave de acceso local. Puedes leerla en la Pi con `sudo cat /var/lib/mediarelay/access-token`.
4. En **Configuración → Red** añade una Wi-Fi o elige una red cercana. Guarda por adelantado la de casa, la compartida por el móvil o la de tu alojamiento. Puedes elegir WPA2/WPA3, WPA3, red abierta y, en opciones avanzadas, redes con nombre oculto. Edge recupera su hotspot si pierde Internet. También puedes dejarlo siempre encendido y usar Ethernet u otra radio para la salida a Internet.
5. Conecta la cámara por USB. En **Configuración → Destinos y reglas** configura OpenCloud, S3, Immich o WebDAV y elige qué quieres enviar.

La web local usa HTTP y está pensada para redes locales de confianza y el hotspot protegido. Los archivos, la configuración, la identidad y la cola se guardan en `/var/lib/mediarelay`. Las actualizaciones se aplican manualmente con el comando correspondiente a la versión que quieras instalar.

### Vincular varias Raspberry Pi

Edge funciona por sí solo. Para ver y configurar tus dispositivos desde Internet, usa [MediaRelay Server](https://github.com/Ismola/MediaRelay-Server). En **Vinculación** aparece `https://mediarelay.ismola.dev` como URL predeterminada. Puedes sustituirla por la URL HTTPS de tu propio Server. Cuando Edge consigue conexión, muestra un código temporal en la web local y lo escribe en el registro del servicio. Entra en Server con tu cuenta y autoriza el código en **Añadir Raspberry Pi**. Repite el paso para cada Pi.

En Docker puedes consultar el código con:

```sh
sudo docker compose -f /etc/mediarelay/docker/compose.yml logs edge
```

En Linux nativo:

```sh
sudo journalctl -u mediarelay-edge
```

Desde **Gestionar** en Server puedes usar las pestañas **Red**, **Destinos y reglas**, **Transferencias** y **Dispositivo**. Server conserva el estado conocido y registra los cambios pendientes. Edge recibe los cambios al reconectar, guarda las credenciales aplicadas y envía los archivos directamente al destino.

Consulta [Actualizaciones manuales e instalación nativa](DEPLOYMENT.md), [hardware](HARDWARE.md), [red y hotspot](NETWORKING.md), [destinos](CONNECTORS.md) y [reglas](CONFIGURATION.md) y [pruebas](TESTING.md).
