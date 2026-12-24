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
