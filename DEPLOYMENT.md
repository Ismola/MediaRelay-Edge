# Despliegue de Edge

La [guía rápida](README.md) instala el agente de hardware en el host y ejecuta Edge en Docker Compose con un usuario sin privilegios. El catálogo y la cola se guardan en SQLite en el directorio de estado.

## Actualización manual

El instalador deja la configuración de Docker Compose en `/etc/mediarelay/docker` y la referencia de la imagen en el archivo `.env` de esa carpeta. Edge arranca automáticamente al reiniciar el equipo y sigue usando la versión instalada.

Para actualizar Edge y su agente de hardware, descarga el código de la versión elegida en [GitHub Releases](https://github.com/Ismola/MediaRelay-Edge/releases), extráelo y vuelve a ejecutar `sudo ./deploy/install-edge.sh`. El instalador conserva el directorio de datos.

Si solo quieres actualizar la imagen de Edge, cambia `MEDIARELAY_EDGE_IMAGE` a la versión elegida con `sudoedit /etc/mediarelay/docker/.env` y ejecuta:

```sh
sudo docker compose -f /etc/mediarelay/docker/compose.yml up -d --pull always --wait
```

Para volver a una imagen compatible, restaura la referencia anterior y repite el comando.

## Docker Compose personalizado

Usa [edge.compose.yml](deploy/docker/edge.compose.yml) con las variables `MEDIARELAY_ROOT` y `MEDIARELAY_SOURCE_DIR`. Prepara el estado con UID/GID 10001, el directorio de fuentes con permisos de lectura y `/run/mediarelay-network` para el agente opcional. Ejecuta `sudo deploy/systemd/install.sh network INTERFACE` para instalar el agente y la regla de acceso a cámaras. Si solo quieres acceso a cámaras, omite la interfaz.

Al migrar un despliegue existente, conserva las mismas variables y rutas. Comprueba la salud del contenedor nuevo y los datos del catálogo. Consulta [Hardware](HARDWARE.md) para registrar unidades USB por UUID.

## Linux nativo

En Debian compatible, ejecuta `sudo deploy/systemd/install.sh edge [interfaz-wifi]`. Edge y el agente se ejecutan mediante systemd. La clave local queda en `/var/lib/mediarelay/access-token`.

Para retirar el servicio nativo, ejecuta `sudo systemctl disable --now mediarelay-edge` y retira su archivo de unidad antes de ejecutar `sudo systemctl daemon-reload`. Para retirar el contenedor instalado con la guía rápida, ejecuta `sudo docker compose -f /etc/mediarelay/docker/compose.yml down`. Deshabilita `mediarelay-network` por separado si la Pi deja de ofrecer hotspot. Estas operaciones conservan los datos en `/var/lib/mediarelay` y `/var/lib/mediarelay-network`.

Para hacer una copia, detén Edge y copia el directorio de estado junto con la configuración del host.
