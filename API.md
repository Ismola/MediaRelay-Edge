# API v1

Ambos servicios exponen `/openapi.json`, `/healthz` y `/readyz`. Las operaciones HTTP que escriben usan JSON. Usa `Authorization: Bearer <token>` para solicitudes autenticadas.

Edge acepta su clave local en `/api/v1/status`, `/import`, `/assets`, `/jobs`, `/settings`, `/link` y `/network` bajo el mismo prefijo v1. Server expone cuentas y sesiones, listado y revocación de dispositivos, configuración deseada, órdenes y auditoría. La aprobación de pareado pertenece a una cuenta; la credencial individual se conserva en Edge.

El protocolo WSS comienza con el mensaje de telemetría v1. El servidor responde con revisión, política, conflicto y órdenes pendientes. Edge confirma las órdenes por identificador. La política deseada se aplica cuando no hay conflictos. Los ajustes locales pendientes usan la última revisión conocida para detectar ediciones concurrentes. Si la revisión diverge, el usuario puede aplicar la política remota desde Edge. Las órdenes iniciales son `camera.scan` y `sync.retry`, con identificador de idempotencia y caducidad. La ruta REST `/api/v1/device/heartbeat` usa el mismo esquema.

El explorador de Server usa `GET /api/v1/read` para destinos aprobados,
`GET /api/v1/read/{id}?path=...` para listar y
`GET /api/v1/read/{id}/download?path=...` para transferir un original por
streaming. Cada operación exige la sesión del propietario configurado.

## Galería, reglas y almacenamiento de Edge

- `GET /api/v1/assets` admite `source`, `extension`, `offset` y `limit`.
- `GET /api/v1/assets/{sha256}/thumbnail` devuelve una miniatura JPEG de una copia local compatible.
- `GET /api/v1/jobs?asset={sha256}` consulta el estado de cada destino.
- `POST /api/v1/rules/preview` simula `rules` sobre el checksum `asset` o un JPEG de ejemplo. Devuelve las decisiones y las rutas sin persistir cambios.
- `POST /api/v1/transfers/manual` acepta `destination` y `assets`. Informa cuántos trabajos se crearon y cuántos existían.
- `GET /api/v1/storage` devuelve uso, reserva, cuota y estado de importación.
- `PUT /api/v1/settings?apply_existing=false` guarda la configuración para futuras importaciones. El valor predeterminado de la API mantiene la reevaluación del catálogo existente.

`POST /api/v1/network/policy` guarda `mode` con valor
`no_internet` o `always`. `GET /api/v1/network` muestra el modo deseado,
el modo aplicado y el estado de conectividad del agente.

Server anuncia la extensión compatible mediante
`GET /api/v1/info` y `device_settings: 1`. Edge envía `settings`
y `activity` únicamente cuando Server admite la extensión. Cada cuenta
puede vincular varios dispositivos. `GET /api/v1/devices` muestra el
estado y las revisiones por dispositivo. `PUT /api/v1/devices/{id}/desired`
conserva la revisión aunque Edge esté desconectado. El objeto `policy.edge`
admite el modo de hotspot, la habilitación PTP y la cuota. La telemetría
de actividad incluye conteos y estado general. Las credenciales y los
metadatos individuales permanecen en Edge.
