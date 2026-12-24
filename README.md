# MediaRelay Edge

*Distributed media delivery*

Importa fotos y vídeos desde cámaras USB y carpetas Linux. Consulta tus archivos en una web local y envía copias directamente a OpenCloud, Immich, WebDAV o S3. Puedes usar Edge desde el móvil aunque la Raspberry esté sin Internet.

## Instalar en una Raspberry Pi

Necesitas Raspberry Pi OS Lite de **64 bits**, conexión a Internet durante la instalación y acceso a una terminal con `sudo`. En Raspberry Pi OS actual se pueden instalar Docker y Compose desde los paquetes del sistema. Conecta la Pi a tu red antes de empezar.

```sh
curl -fL https://github.com/Ismola/MediaRelay-Edge/archive/refs/tags/v0.2.2.tar.gz -o mediarelay-edge.tar.gz
tar -xzf mediarelay-edge.tar.gz
cd MediaRelay-Edge-0.2.2
sudo ./deploy/install-edge.sh
```

1. Abre en el móvil u ordenador la dirección que muestra el instalador, por ejemplo `http://raspberrypi.local:8080`.
2. En la terminal de la Pi ejecuta `sudo cat /var/lib/mediarelay/access-token`. Copia esa clave en la pantalla de acceso local.
3. Conecta la cámara por USB, pulsa **Buscar archivos** y abre **Galería**.
4. Si quieres enviar copias, entra en **Destinos y reglas**, añade un destino y selecciona las fotos de la galería o define una regla automática.

La web local usa HTTP. Accede desde una red de confianza y mantén el puerto fuera de Internet. Los archivos, la configuración, la identidad y la cola se guardan en `/var/lib/mediarelay`. Las actualizaciones se aplican manualmente. Descarga el archivo de la versión que quieras instalar y vuelve a ejecutar el instalador.

### Wi-Fi y acceso sin Internet

Con una radio gestionada por NetworkManager, el instalador activa el agente de red. Cuando la Pi se quede sin Internet, busca una red Wi-Fi llamada `MediaRelay-…` y abre `http://192.168.50.1:8080`. La contraseña Wi-Fi individual está en `/var/lib/mediarelay-network/hotspot-password`. En **Red** puedes dejar el hotspot siempre encendido. En ese modo, usa Ethernet u otra radio para la salida a Internet.

Si hay varias radios, elige una con `--wifi INTERFACE`. Puedes instalar solo con la red existente usando `--wifi none`.

### Vincular varias Raspberry Pi

Edge funciona por sí solo. Para ver y configurar tus dispositivos desde Internet, usa [MediaRelay Server](https://github.com/Ismola/MediaRelay-Server). En **Vinculación** aparece `https://mediarelay.ismola.dev` como URL predeterminada. Puedes sustituirla por la URL HTTPS de tu propio Server. Genera un código temporal y autorízalo una vez con tu cuenta del servidor elegido. Repite el paso para cada Pi. Podrás volver a iniciar sesión y gestionar todas, incluso cuando haya configuraciones pendientes de aplicar.

Consulta [Actualizaciones manuales e instalación nativa](DEPLOYMENT.md), [hardware](HARDWARE.md), [red y hotspot](NETWORKING.md), [destinos](CONNECTORS.md) y [reglas](CONFIGURATION.md) y [pruebas](TESTING.md).
