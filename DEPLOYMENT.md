# Despliegue de Edge

La [guía rápida](README.md) instala el agente de hardware en el host y ejecuta Edge en Docker con un usuario sin privilegios. Es compatible con equipos Linux ARM64 y AMD64 con Docker y las dependencias descritas aquí. El catálogo y la cola se guardan en SQLite en el directorio de estado.

## Portainer

1. Prepara un directorio con UID/GID 10001, uno de fuentes con permisos de lectura y `/run/mediarelay-network` para el agente opcional. Ejecuta `sudo deploy/systemd/install.sh network INTERFACE` para instalar el agente y la regla de acceso a cámaras. Si solo quieres acceso a cámaras, omite la interfaz.
2. En Portainer crea un stack Git con `https://github.com/Ismola/MediaRelay-Edge.git` y `deploy/docker/edge.compose.yml`.
3. Define `MEDIARELAY_ROOT` y `MEDIARELAY_SOURCE_DIR`. Puedes fijar `MEDIARELAY_EDGE_IMAGE` a una versión o digest. El valor predeterminado sigue `main`.
4. Para actualizar automáticamente una etiqueta móvil, configura la fuente Git en **Sources** o activa un webhook y habilita la descarga de la imagen y la recreación. En Portainer 2.45 el intervalo se configura en **Sources**.

Al migrar desde el repositorio anterior, conserva las mismas variables y rutas. Comprueba la salud del contenedor nuevo y los datos del catálogo. Consulta [Hardware](HARDWARE.md) para registrar unidades USB por UUID.

## Linux nativo

En Debian compatible, ejecuta `sudo deploy/systemd/install.sh edge [interfaz-wifi]`. Edge y el agente se ejecutan mediante systemd. La clave local queda en `/var/lib/mediarelay/access-token`.

Para retirar el servicio nativo, ejecuta `sudo systemctl disable --now mediarelay-edge` y retira su archivo de unidad antes de ejecutar `sudo systemctl daemon-reload`. Para retirar el contenedor instalado con la guía rápida, ejecuta `sudo docker compose --project-name mediarelay-edge --project-directory /etc/mediarelay/docker down`. Deshabilita `mediarelay-network` por separado si la Pi deja de ofrecer hotspot. Estas operaciones conservan los datos en `/var/lib/mediarelay` y `/var/lib/mediarelay-network`.

Para hacer una copia, detén Edge y copia el directorio de estado junto con la configuración del host. Para volver a una imagen compatible, restaura la referencia anterior en el stack o ejecuta el instalador con `--image GHCR_REFERENCE`.
