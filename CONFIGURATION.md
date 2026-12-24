# Configuración

Edge acepta un JSON inicial en la ruta indicada por `MEDIARELAY_CONFIG`. La edición en la interfaz guarda la configuración en SQLite. El JSON exportado por la API omite claves y conserva la credencial existente si no cambia de usuario. Para rotarla, introduce una clave nueva.

```json
{
  "version": 1,
  "enable_ptp": true,
  "destinations": [
    {
      "id": "photos",
      "kind": "opencloud",
      "url": "https://cloud.example.org/dav/spaces/<space-id>",
      "username": "uploader",
      "secret": "<app-token>",
      "mode": "PUSH_WITH_VERIFICATION"
    }
  ],
  "rules": [
    {
      "destination": "photos",
      "extensions": ["nef", "jpg", "jpeg"],
      "path": "Photos/{year}/{month}/{checksum}/{original_filename}",
      "priority": 10
    }
  ]
}
```

Edge evalúa cada destino por separado. Gana la primera regla habilitada de mayor
prioridad que coincide. Los filtros de nivel superior se combinan con AND.
Cuando hay un `any_of`, basta con que coincida una alternativa completa.
Dentro de cada alternativa se combinan con AND `extensions`, `sources`,
`devices`, `camera_models`, `min_bytes`, `max_bytes`, `imported_from`,
`imported_before`, `captured_from` y `captured_before`. Las fechas de
importación llevan zona horaria. Las fechas de captura son fechas de cámara.
El límite `*_before` es exclusivo.

La acción `upload` pone el archivo en cola. `ignore` excluye ese destino.
`confirm` crea un trabajo pausado para que el operador lo apruebe desde
Transferencias. Los trabajos ya existentes conservan destino, ruta y estado.

Los campos de plantilla incluyen `year`, `month`, `day`, `date`,
`import_date`, `capture_date`, `camera_model`, `camera_serial`, `device_id`,
`original_filename`, `extension`, `checksum` y `source`.
Los componentes de calendario existentes usan la fecha de importación UTC.
`capture_date` usa EXIF cuando está disponible y la fecha de importación como
respaldo para la ruta. Los filtros de captura requieren una fecha EXIF real.
Edge registra los metadatos de las nuevas importaciones de forma local.

`storage_quota_mib` limita el tamaño de los objetos únicos del catálogo.
El valor cero desactiva la cuota. `policy.min_free_mib` reserva espacio
libre en el sistema de archivos. Llegar a un límite conserva los originales.

La galería puede enviar una selección al destino elegido usando la plantilla
segura predeterminada. Las miniaturas JPEG se generan a demanda para archivos
JPEG, PNG y WebP. Guarda una copia de la configuración antes de usar opciones
de 0.2.0 si necesitas recuperar un binario anterior con el esquema 0.1.x.

| Variable | Uso |
| --- | --- |
| `MEDIARELAY_STATE` | Directorio de datos de Edge |
| `MEDIARELAY_SOURCES` | Rutas de fuentes separadas por `:` |
| `MEDIARELAY_PTP` | Habilita PTP inicial cuando vale `1` |
| `MEDIARELAY_DATABASE_URL` | DSN de PostgreSQL para Server y migraciones |
| `MEDIARELAY_REGISTRATION` | `closed`, `invite` u `open` |
| `MEDIARELAY_INVITE` | Invitación para registro protegido |
| `MEDIARELAY_METRICS_TOKEN` | Credencial exclusiva del recolector de métricas |

## Servidor de vinculación

En **Vinculación** puedes elegir la URL HTTPS de Server. La dirección predeterminada es `https://mediarelay.ismola.dev`. Los administradores pueden cambiar el valor inicial con `MEDIARELAY_DEFAULT_SERVER_URL` en el archivo de entorno de Docker Compose o del servicio nativo. Una vinculación activa conserva su URL. Al elegir otra, autoriza el nuevo código en la cuenta del servidor elegido.

Los instaladores habilitan `MEDIARELAY_AUTO_PAIR=1` para solicitar el primer código cuando Edge pueda alcanzar Server. Puedes elegir otro Server en la web local o mediante `MEDIARELAY_DEFAULT_SERVER_URL` antes de instalar. Usa `MEDIARELAY_AUTO_PAIR=0` para arrancar sin solicitar ese primer código.
