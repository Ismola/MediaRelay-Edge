export const jobLabels = {
  QUEUED: "En espera", UPLOADING: "Subiendo", COMPLETED: "Enviado",
  RETRY_SCHEDULED: "Reintento pendiente", PAUSED: "En pausa",
  FAILED: "Requiere atención", CANCELLED: "Cancelado"
};

export function destinationSettings(ui, data, settings, onSaved, {remote = false} = {}) {
  const {node, panel, toolbar, form, field, checkField, selectField, action, entries, entry, feedback} = ui;
  const root = node("div", undefined, "stack");
  const services = [["opencloud", "OpenCloud"], ["immich", "Immich"], ["webdav", "WebDAV"], ["s3", "Amazon S3 o compatible"]];
  const nameFor = kind => services.find(([value]) => value === kind)?.[1] || kind;
  function showEditor(original) {
    const chosen = original || {kind: "opencloud", mode: "PUSH_WITH_VERIFICATION"};
    const type = selectField("kind", "Servicio", services, chosen.kind);
    const id = field("id", "Nombre para identificarlo", "text", chosen.id);
    const url = field("url", "Dirección del servicio", "url", chosen.url);
    const username = field("username", "Usuario o identificador de acceso", "text", chosen.username);
    const secret = field("secret", "Clave de acceso", "password");
    const bucket = field("bucket", "Bucket", "text", chosen.bucket);
    const region = field("region", "Región", "text", chosen.region || "us-east-1");
    const verification = selectField("mode", "Comprobación de la subida", [
      ["PUSH_WITH_VERIFICATION", "Verificar cada copia"], ["PUSH_ONLY", "Confirmación del servicio"]
    ], chosen.mode);
    const timeout = field("timeout_seconds", "Tiempo de espera (segundos)", "number", chosen.timeout_seconds ?? 90);
    const multipart = field("multipart_threshold_mib", "Umbral de envío por partes (MiB)", "number", chosen.multipart_threshold_mib ?? 128);
    const automatic = checkField("automatic", "Enviar automáticamente las nuevas importaciones a este destino",
      original ? settings.rules.some(rule => rule.destination === original.id && rule.enabled && rule.action === "upload") : true);
    for (const selector of [id, url]) selector.querySelector("input").required = true;
    secret.querySelector("input").autocomplete = "new-password";
    secret.querySelector("input").required = !original;
    if (original) {
      secret.querySelector("input").placeholder = "Déjala vacía para conservar la actual";
      for (const label of [type, id, url, bucket, region]) {
        label.querySelector("input, select").disabled = true;
      }
    }
    const advanced = node("details");
    advanced.append(node("summary", "Configuración avanzada del destino"));
    const extra = node("div", undefined, "fields");
    extra.append(region, verification, timeout, multipart);
    advanced.append(extra);
    const kind = type.querySelector("select");
    const explanatory = node("p", "", "secondary");
    function configureFields() {
      const storage = kind.value === "s3";
      bucket.hidden = region.hidden = multipart.hidden = !storage;
      bucket.querySelector("input").required = storage && !original;
      explanatory.textContent = kind.value === "immich" ? "Usa la URL de la API de Immich y una clave de API." :
        storage ? "Para servicios compatibles con S3, usa la URL de su API de objetos." :
        "Usa la dirección WebDAV de tu espacio y su clave de aplicación.";
    }
    kind.addEventListener("change", configureFields);
    configureFields();
    const editor = form([explanatory, type, id, url, username, secret, bucket, automatic, advanced],
      original ? "Guardar destino" : "Añadir destino", async values => {
      const destination = {
        ...(original || {}), ...Object.fromEntries(Object.entries(values)
          .filter(([key]) => !["automatic", "timeout_seconds", "multipart_threshold_mib"].includes(key))),
        id: (original?.id || values.id).trim(), timeout_seconds: Number(values.timeout_seconds),
        multipart_threshold_mib: Number(values.multipart_threshold_mib)
      };
      if (destination.kind !== "s3") {
        destination.bucket = "";
        destination.region = "us-east-1";
      }
      const next = structuredClone(settings);
      next.destinations = next.destinations.filter(item => item.id !== destination.id);
      if (!original && settings.destinations.some(item => item.id === destination.id)) {
        throw new Error("Ya existe un destino con ese nombre.");
      }
      next.destinations.push(destination);
      const hasRule = next.rules.some(rule => rule.destination === destination.id && rule.action === "upload");
      next.rules = next.rules.map(rule => rule.destination === destination.id && rule.action === "upload"
        ? {...rule, enabled: values.automatic === "1"} : rule);
      if (!hasRule && values.automatic === "1") next.rules.push({destination: destination.id});
      await data("settings?apply_existing=false", "PUT", next);
      secret.querySelector("input").value = "";
      await onSaved(remote ? "Configuración guardada para la Pi." : "Destino guardado.");
    });
    const holder = panel(original ? "Editar " + original.id : "Conectar un destino", editor,
      action("Cancelar", () => { root.lastElementChild.replaceChildren(); }));
    root.lastElementChild.replaceChildren(holder);
    if (root.isConnected) holder.scrollIntoView({block: "nearest"});
  }
  const add = action("Conectar un destino", () => showEditor(null), true);
  const items = entries(settings.destinations, dest => entry(dest.id,
    nameFor(dest.kind) + (settings.rules.some(rule => rule.destination === dest.id && rule.enabled && rule.action === "upload") ?
      " · Envíos automáticos" : " · Envíos manuales"),
    [action("Editar", () => showEditor(dest))]), "Añade un destino para copiar tus fotos fuera de la Pi.");
  const rules = node("details");
  rules.append(node("summary", "Reglas de envío avanzadas"));
  const textarea = field("rules", "Reglas (JSON)", "textarea", JSON.stringify(settings.rules, null, 2));
  rules.append(form([node("p", "Usa reglas para elegir tipos de archivo, destinos y carpetas.", "secondary"), textarea,
    checkField("apply", "Evaluar también las fotos ya importadas", false)],
  "Guardar reglas", async values => {
    await data("settings?apply_existing=" + (values.apply === "1"), "PUT", {...settings, rules: JSON.parse(values.rules)});
    await onSaved(remote ? "Reglas guardadas para la Pi." : "Reglas guardadas.");
  }));
  if (!remote) {
    const result = node("div", undefined, "note");
    result.hidden = true;
    rules.append(toolbar(action("Probar reglas con una foto de ejemplo", async () => {
      const simulation = await data("rules/preview", "POST", {rules: JSON.parse(textarea.querySelector("textarea").value)});
      result.hidden = false;
      result.textContent = simulation.decisions.map(item => item.destination + (item.target ? " · " + decodeURIComponent(item.target) : "")).join(" / ") ||
        "La foto de ejemplo no tiene un destino asignado.";
    })), result);
  }
  root.append(panel("Servicios de subida", items, toolbar(add), rules), node("div"));
  return root;
}

export function deviceSettings(ui, data, settings, storage, onSaved, {remote = false} = {}) {
  const {node, panel, form, field, checkField, metrics} = ui;
  const advanced = node("details");
  const fields = node("div", undefined, "fields");
  fields.append(
    field("reserve", "Espacio mínimo libre (MiB)", "number", settings.policy.min_free_mib),
    field("interval", "Intervalo de importación (segundos)", "number", settings.policy.poll_seconds),
    field("max_asset", "Tamaño máximo por archivo (MiB)", "number", settings.policy.max_asset_mib),
    field("extensions", "Tipos de archivo (separados por comas)", "text", settings.policy.extensions.join(", ")),
    checkField("allow_original_delete", "Permitir eliminar originales después de verificar las copias", settings.allow_original_delete),
    node("p", "Cada eliminación se confirma en la web local para un solo original.", "note")
  );
  advanced.append(node("summary", "Más opciones del dispositivo"), fields);
  const config = form([
    checkField("automatic", "Importar fotos al conectar una cámara o lector", settings.policy.automatic_import),
    checkField("ptp", "Importar desde cámaras conectadas por USB", settings.enable_ptp),
    field("quota", "Límite de espacio para fotos (MiB, 0 para usar el espacio disponible)", "number", settings.storage_quota_mib),
    advanced
  ], "Guardar ajustes", async values => {
    const next = {...settings, enable_ptp: values.ptp === "1", storage_quota_mib: Number(values.quota),
      allow_original_delete: values.allow_original_delete === "1",
      policy: {...settings.policy, automatic_import: values.automatic === "1", min_free_mib: Number(values.reserve),
        poll_seconds: Number(values.interval), max_asset_mib: Number(values.max_asset),
        extensions: values.extensions.split(",").map(value => value.trim()).filter(Boolean)}
    };
    await data("settings?apply_existing=false", "PUT", next);
    await onSaved(remote ? "Ajustes guardados para la Raspberry Pi." : "Ajustes guardados.");
  });
  const result = panel("Importación y espacio", config);
  if (!storage) return result;
  const bytes = size => new Intl.NumberFormat("es", {maximumFractionDigits: 1}).format(size / 1073741824) + " GB";
  const root = node("div", undefined, "stack");
  root.append(metrics([["Archivos", storage.assets], ["Ocupado", bytes(storage.used_bytes)], ["Espacio libre", bytes(storage.free_bytes)]]), result);
  return root;
}

export function transferSettings(ui, data, jobs, onSaved, {remote = false} = {}) {
  const {node, panel, action, entries, entry} = ui;
  const choices = {
    QUEUED: ["pause", "cancel"], RETRY_SCHEDULED: ["pause", "cancel"],
    PAUSED: ["resume", "cancel"], FAILED: ["resume", "cancel"],
    UPLOADING: ["pause", "cancel"]
  };
  const labels = {pause: "Pausar", resume: "Reanudar", cancel: "Cancelar"};
  return panel("Cola de transferencias", entries(jobs, job => {
    const controls = job.status === "UPLOADING" && !job.multipart_active ? [] : choices[job.status] || [];
    const detail = job.error && job.status !== "CANCELLED" ? " · Revisa el destino y la conexión." : "";
    return entry(job.destination, (jobLabels[job.status] || job.status) + detail, controls.map(command =>
      action(labels[command], async () => {
        await data("jobs/" + job.id, "POST", {action: command});
        await onSaved(remote ? "Orden guardada para la Pi." : "Transferencia actualizada.");
      })));
  }, "Los envíos aparecerán aquí cuando importes fotos o las selecciones en la galería."));
}
