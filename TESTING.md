# Pruebas de Edge

```sh
docker build --target test -t mediarelay-edge-test .
docker run --rm mediarelay-edge-test
```

Para trabajar con Python local, instala `.[edge,dev]` y ejecuta `ruff check .`, `ruff format --check .` y `python -m pytest`. Comprueba la interfaz con `node --check mediarelay/static/app.js`.

## Validación de 0.2.0

- Los tests cubren SQLite, gestión de red simulada, reglas, catálogo, miniaturas, recuperación de PTP y partes S3.
- En Raspberry Pi 4B de 2 GB con Portainer, Edge importó ocho JPEG y ocho NEF de una Nikon D3000. Se comparó el tamaño y SHA-256 de una descarga local de cada formato.
- Un ordenador se conectó por Wi-Fi al hotspot y abrió Edge con la Pi en modo permanente y conectada por Ethernet. En modo de respaldo se repitió la prueba simulando el fallo de las comprobaciones HTTPS y se observó el apagado del hotspot al restaurarlas.
- Una instancia temporal de Edge en la Pi subió una imagen sintética a OpenCloud. Se comprobó su contenido, el reintento sin duplicados y el rechazo de un conflicto.
- La instalación desde una imagen limpia de Raspberry Pi OS y la escritura en una instancia real de Immich siguen pendientes de validación.

## Validación de la instalación y la recuperación

Los comandos de Docker y Linux nativo se ejecutaron en una Raspberry Pi 4B ARM64. La prueba nativa usó un directorio de estado y un puerto separados. Docker Compose mantuvo la identidad del dispositivo y los archivos importados al actualizar.

En una prueba física se retiró temporalmente la ruta a Internet de la Pi. Un ordenador se conectó por Wi-Fi al hotspot, recibió una IP por DHCP, resolvió la sonda de portal en el DNS local y recibió la redirección HTTP a Edge. Server guardó una cuota nueva para un Edge de prueba mientras estaba desconectado. Tras restaurar la ruta, se comprobó que la cuota se aplicó y el hotspot se apagó.

La prueba verificó que el código de vinculación aparece en el registro local y en la web. En el navegador se comprobó la selección de Server, la lista de destinos, el guardado de una Wi-Fi y el inventario en modo claro y oscuro. La apertura automática en un iPhone o Android y la instalación sobre Raspberry Pi OS de 32 bits siguen pendientes de prueba física.

## Validación de Edge 0.3.0

- Revisé el acceso y los ajustes en Chromium a 320, 390 y 1180 píxeles. Comprobé los botones, el modo oscuro y la navegación entre red, destinos, transferencias y dispositivo.
- La Raspberry Pi rechazó una contraseña incorrecta y se conectó al hotspot de prueba del ordenador cuando se introdujo la correcta. Cambié la contraseña del propio hotspot de la Pi, comprobé la redirección y repetí la conexión en modo abierto. Volví a aplicar la contraseña y el modo anteriores.
- Para simular un viaje, usé un Edge de prueba en la Pi y un destino WebDAV temporal. Guardé la cuota, el destino y su regla desde Server mientras Edge estaba desconectado. Al reconectar, el archivo de prueba se envió automáticamente.
- Modifiqué la copia WebDAV y comprobé que Edge rechazó el borrado. Tras restaurar el contenido correcto, borré el original de un volumen desechable y verifiqué que la copia local seguía en la Pi. La eliminación PTP se comprobó con un adaptador simulado.
