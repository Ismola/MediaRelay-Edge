# Hardware

Edge descubre cámaras mediante `gphoto2 --auto-detect` y abre sesiones por puerto USB de forma secuencial. Para cámaras reconocidas, instala la regla udev y monta el bus USB en el contenedor. Los medios masivos se montan por el anfitrión y se pasan como carpetas de solo lectura. Usa otro directorio para el estado y los archivos verificados.

La prueba inicial se dirige a Raspberry Pi 4B ARM64, Nikon D3000, JPEG y NEF. El funcionamiento simultáneo de capturas manuales y PTP depende de la cámara. Habilita importación manual cuando la sesión automática interrumpa el disparo.

## USB de almacenamiento con hotplug

Conecta el medio y obtén el UUID de su sistema de archivos con
`lsblk -o NAME,TRAN,FSTYPE,UUID`. Una vez identificado, registra
ese UUID con `sudo deploy/systemd/register-usb.sh card UUID`. El
registro concede a ese dispositivo un montaje de solo lectura bajo
`/srv/mediarelay/sources/usb-card` y restaura el montaje al reconectarlo.
En Docker, configura `MEDIARELAY_SOURCE_DIR=/srv/mediarelay/sources`
y `MEDIARELAY_SOURCE_PROPAGATION=rslave` en el stack. El servicio
`mediarelay-sources` convierte solo este directorio en un montaje compartido.

Para retirar el registro, detén la unidad de montaje del origen,
retira su unidad y regla de udev y vuelve a cargar ambos servicios.

## Inventario visual

El resumen y la pantalla de vinculación muestran el modelo y los periféricos USB que detecta Linux. El instalador captura el modelo de la placa en Raspberry Pi OS. Para un Compose personalizado, configura `MEDIARELAY_HARDWARE_MODEL` si el árbol de dispositivos no está visible desde el contenedor. El inventario enviado a Server incluye modelos y tipos de periférico. Los números de serie permanecen fuera del inventario.

## Eliminar un original después de enviarlo

Activa esta opción en **Configuración → Almacenamiento → Más opciones del dispositivo**. En **Galería → Original en dispositivo**, elige el archivo y confirma. Antes de borrar, Edge comprueba el SHA-256 y tamaño de la copia local, vuelve a leer cada destino ya enviado y vuelve a leer el original. Si hay envíos pendientes, un destino no permite leer el archivo, la copia cambió o el original no coincide, Edge lo conserva. La copia de la Pi permanece disponible.

La eliminación en cámara requiere un número de serie PTP y que la cámara acepte la operación con un nombre de archivo exacto. Los lectores USB siguen montándose en solo lectura por defecto. Un administrador puede registrar un medio dedicado con `sudo deploy/systemd/register-usb.sh NOMBRE UUID --writable`, permitir escritura al usuario del servicio y añadir su etiqueta exacta `usb-NOMBRE` a `MEDIARELAY_WRITABLE_USB_SOURCES`. En Docker también configura `MEDIARELAY_SOURCE_READ_ONLY=false` para ese directorio de orígenes. Para Linux nativo, configura la lista en `/etc/mediarelay/edge.env`. Ante un reemplazo concurrente del archivo en un USB, Edge conserva los bytes no verificados y puede dejar el archivo en una carpeta oculta `.mediarelay-…` del propio dispositivo.
