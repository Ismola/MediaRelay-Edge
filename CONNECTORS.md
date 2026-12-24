# Conectores

- **OpenCloud y WebDAV.** Usa la URL exacta del Space o colección y un token restringido. El conector crea las carpetas necesarias con WebDAV y escribe un archivo temporal y publica con `MOVE` y `Overwrite: F`. Con verificación descarga mediante streaming el objeto exacto y coteja SHA-256. Un conflicto con contenido distinto falla. Los archivos RAW y de vídeo se conservan como bytes.
- **Immich.** Configura una URL acabada en `/api` y una API key con `asset.upload`; para verificar concede también `asset.read`. Se usa el checksum SHA-1 del contrato de Immich y se coteja la metadata del identificador devuelto. Immich organiza su propia biblioteca.
- **Modos.** `PUSH_ONLY` exige confirmación del servidor. `PUSH_WITH_VERIFICATION` verifica el objeto específico y permite reconciliar resultados ambiguos. Read se habilita aparte para OpenCloud y WebDAV. Estos dos conectores e Immich reintentan la carga completa.

## S3

Configura el endpoint HTTPS, bucket, región, ID de clave y clave secreta.
Concede `s3:PutObject` sobre el prefijo elegido, `s3:GetObject` para
la verificación y `s3:AbortMultipartUpload` para cancelar cargas parciales.
`multipart_threshold_mib` activa la carga por partes a partir de 128 MiB
por defecto. SQLite guarda el identificador de carga y el ETag de cada parte
confirmada para reanudar después de un corte o reinicio. La pausa se aplica
al siguiente límite de parte. Edge reintenta la limpieza multipart de los
trabajos cancelados cuando la cola queda libre.

El PUT y la finalización multipart usan `If-None-Match: *`. El proveedor
debe admitir esa condición. Cuando la verificación está activada, Edge
transmite el objeto exacto de vuelta para cotejar SHA-256. Si se desconoce
el resultado de una finalización en modo `PUSH_ONLY`, el trabajo requiere
revisión. Una regla de ciclo de vida para abortar cargas incompletas permite
limpiar sesiones que quedaron fuera del registro local tras un corte.

## Lectura opcional de OpenCloud o WebDAV

Server mantiene el explorador desactivado salvo que el operador monte un
archivo privado y configure `MEDIARELAY_READ_CONFIG`. Usa un token de
solo lectura por destino y concede salida de red únicamente hacia el
servicio indicado. La cuenta de correo identifica al usuario que tiene acceso.

```json
[
  {
    "id": "photos",
    "owner": "photographer@example.org",
    "url": "https://cloud.example.org/dav/spaces/<space-id>",
    "username": "reader",
    "secret": "<read-only-app-token>"
  }
]
```

El listado se consulta bajo demanda. Las descargas pasan por Server como
streaming, con `Cache-Control: no-store`, y los bytes permanecen fuera de la
base de datos y de los volúmenes del servidor. El servidor solo inicia
conexiones a URLs aprobadas por el operador. Los usuarios pueden navegar
referencias relativas a esos destinos.
