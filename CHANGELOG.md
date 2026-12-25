# Changelog

## 0.3.0

- Acceso, navegación y ajustes renovados para móvil y escritorio.
- Redes WPA2/WPA3, WPA3, abiertas y ocultas. Escaneo y conexión a redes guardadas.
- Hotspot privado con contraseña editable y modo abierto opcional.
- Ajustes y transferencias gestionables desde Server, con cambios pendientes durante las desconexiones.
- Eliminación manual opcional tras verificar el original y las copias con SHA-256.

## 0.2.5

- El agente detiene DHCP y DNS del portal al recuperar Internet, antes de apagar el hotspot.

## 0.2.4

- Instalación con un comando en Docker y en Linux nativo.
- Portal de configuración en el hotspot con una URL de respaldo.
- Solicitud inicial de vinculación con código visible en la web y el registro local.
- Lista de redes Wi-Fi guardadas, con prioridad y opción de preparar una red para más tarde.

## 0.2.3

- Inventario visual de la placa y de cámaras, lectores y otros periféricos USB detectados.
- Actualización del inventario local y transmisión al servidor cuando admite esta función.

## 0.2.2

- Vinculación propone el servidor público y permite elegir otra instancia HTTPS.
- Volver a guardar la URL de una vinculación activa conserva la credencial del dispositivo.

## 0.2.1

- La pantalla de acceso local enlaza al repositorio de Edge en GitHub.
- Docker Compose utiliza una versión fija y la documentación explica cómo actualizar manualmente.

## 0.2.0

- Edge now ships from its own repository with a Raspberry Pi installer.
- Import JPEG and NEF through the PTP stream, with verification and persistent deduplication.
- Configure the hotspot to run only without Internet or stay on with an independent uplink.
- Preview files and rules, queue selected assets and resume supported S3 multipart uploads.
- Recover device settings from Server after reconnect while keeping local operation independent.

Earlier releases are in the [original repository](https://github.com/Ismola/MediaRelay/releases).
