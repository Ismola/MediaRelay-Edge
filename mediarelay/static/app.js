import {hardwareView} from "./hardware.js";

const auth = document.querySelector("#auth");
const authContent = document.querySelector("#auth-content");
const workspace = document.querySelector("#workspace");
const feedback = document.querySelector("#feedback");
const authFeedback = document.querySelector("#auth-feedback");
const view = document.querySelector("#view");
const nav = document.querySelector("#nav");
const logout = document.querySelector("#logout");
let access = sessionStorage.getItem("mediarelayAccess") || "";
let active = "Resumen";
let hardwareTimer = null;

function node(tag, value, className) {
  const item = document.createElement(tag);
  if (value !== undefined) item.textContent = value;
  if (className) item.className = className;
  return item;
}

async function api(path, method = "GET", data, authenticated = true) {
  const headers = {};
  if (authenticated && access) headers.Authorization = "Bearer " + access;
  if (data !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch("/api/v1/" + path, {
    method, headers, body: data === undefined ? undefined : JSON.stringify(data)
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || "Error " + response.status);
  }
  return response;
}
async function data(...args) {
  return (await api(...args)).json();
}
function action(label, run, primary = false) {
  const button = node("button", label, primary ? "primary" : "");
  button.type = "button";
  button.addEventListener("click", async () => {
    button.disabled = true;
    feedback.textContent = "";
    try {
      await run();
    } catch (error) {
      feedback.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
  return button;
}
function panel(title, ...children) {
  const section = node("section", undefined, "panel");
  section.append(node("h2", title), ...children);
  return section;
}
function field(name, label, type, value = "") {
  const item = node("label", label);
  const input = node(type === "textarea" ? "textarea" : "input");
  if (type !== "textarea") input.type = type;
  input.name = name;
  input.value = value;
  item.append(input);
  return item;
}
function form(fields, label, submit, message = feedback) {
  const result = node("form");
  const button = node("button", label, "primary");
  button.type = "submit";
  result.append(...fields, button);
  result.addEventListener("submit", async event => {
    event.preventDefault();
    message.textContent = "";
    button.disabled = true;
    try {
      await submit(Object.fromEntries(new FormData(result)));
    } catch (error) {
      message.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
  return result;
}
function entries(items, render, empty) {
  const listing = node("div");
  if (!items.length) listing.append(node("p", empty));
  for (const item of items) listing.append(render(item));
  return listing;
}
function entry(title, subtitle, actions = []) {
  const row = node("div", undefined, "entry row");
  const label = node("div");
  label.append(node("strong", title), node("small", subtitle));
  const buttons = node("div", undefined, "actions");
  buttons.append(...actions);
  row.append(label, buttons);
  return row;
}
function metrics(values) {
  const grid = node("div", undefined, "grid");
  for (const [label, value] of values) {
    const box = node("div", undefined, "metric");
    box.append(node("small", label), node("strong", value));
    grid.append(box);
  }
  return grid;
}
function showSession(value) {
  access = value;
  if (value) sessionStorage.setItem("mediarelayAccess", value);
  else sessionStorage.removeItem("mediarelayAccess");
  auth.hidden = !!value;
  workspace.hidden = !value;
  logout.hidden = !value;
}
async function signIn(values) {
  access = values.password;
  await data("status");
  showSession(access);
  await render();
}

function loginView() {
  authContent.replaceChildren(node("h1", "MediaRelay"), node("p", "Acceso al dispositivo local"),
    form([field("password", "Clave de acceso", "password")], "Entrar", signIn, authFeedback));
}

function selectField(name, label, options, value) {
  const wrapper = node("label", label);
  const control = node("select");
  control.name = name;
  for (const [optionValue, text] of options) {
    const option = node("option", text);
    option.value = optionValue;
    control.append(option);
  }
  control.value = value;
  wrapper.append(control);
  return wrapper;
}

function checkField(name, label, value) {
  const wrapper = node("label", label, "check-label");
  const input = node("input");
  input.type = "checkbox";
  input.name = name;
  input.value = "1";
  input.checked = value;
  wrapper.prepend(input);
  return wrapper;
}

const hotspotOptions = [["no_internet", "Solo sin acceso a Internet"], ["always", "Siempre encendido"]];

function formatBytes(bytes) {
  return new Intl.NumberFormat("es", { maximumFractionDigits: 1 }).format(bytes / 1073741824) + " GB";
}
const galleryQuery = { source: "", extension: "", offset: 0 };
const galleryPageSize = 24;

async function downloadAsset(asset) {
  const response = await api("assets/" + asset.sha256);
  const object = URL.createObjectURL(await response.blob());
  const link = node("a");
  link.href = object;
  link.download = asset.name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(object), 10_000);
}

async function gallery() {
  const query = new URLSearchParams({offset: galleryQuery.offset, limit: galleryPageSize});
  for (const key of ["source", "extension"]) {
    if (galleryQuery[key]) query.set(key, galleryQuery[key]);
  }
  const [assets, settings] = await Promise.all([data("assets?" + query), data("settings")]);
  const selection = new Set();
  const destination = node("select");
  for (const item of settings.destinations) {
    const option = node("option", item.id);
    option.value = item.id;
    destination.append(option);
  }
  const send = action("Enviar selección", async () => {
    const result = await data("transfers/manual", "POST", {
      destination: destination.value, assets: [...selection]
    });
    feedback.textContent = `${result.queued} en cola · ${result.existing} ya registrados`;
  }, true);
  send.disabled = true;
  const detail = node("div");
  const rows = entries(assets, asset => {
    const buttons = [
      action("Descargar", () => downloadAsset(asset)),
      action("Ver transferencias", async () => {
        const jobs = await data("jobs?asset=" + asset.sha256);
        detail.replaceChildren(panel(asset.name, entries(jobs, job => entry(
          job.destination, job.status + (job.error ? " · " + job.error : "")
        ), "Sin trabajos registrados.")));
      })
    ];
    if (/\.(jpe?g|png|webp)$/i.test(asset.name)) {
      buttons.unshift(action("Vista previa", async () => {
        const response = await api("assets/" + asset.sha256 + "/thumbnail");
        const object = URL.createObjectURL(await response.blob());
        const image = node("img", undefined, "preview-image");
        image.alt = asset.name;
        image.addEventListener("load", () => URL.revokeObjectURL(object), {once: true});
        image.addEventListener("error", () => URL.revokeObjectURL(object), {once: true});
        image.src = object;
        detail.replaceChildren(panel(asset.name, image));
      }));
    }
    const description = [asset.source, asset.metadata.camera_model,
      asset.metadata.capture_date || new Date(asset.imported_at).toLocaleString()].filter(Boolean).join(" · ");
    const row = entry(asset.name, description, buttons);
    if (settings.destinations.length) {
      const checkbox = node("input");
      checkbox.type = "checkbox";
      checkbox.setAttribute("aria-label", "Seleccionar " + asset.name);
      checkbox.addEventListener("change", () => {
        if (checkbox.checked) selection.add(asset.sha256);
        else selection.delete(asset.sha256);
        send.disabled = selection.size === 0;
      });
      row.prepend(checkbox);
    }
    return row;
  }, "No hay archivos para estos filtros.");
  const navigation = node("div", undefined, "actions");
  if (galleryQuery.offset > 0) navigation.append(action("Anterior", async () => {
    galleryQuery.offset -= galleryPageSize;
    await render();
  }));
  if (assets.length === galleryPageSize) navigation.append(action("Siguiente", async () => {
    galleryQuery.offset += galleryPageSize;
    await render();
  }));
  const actions = node("div", undefined, "actions");
  if (settings.destinations.length) {
    destination.setAttribute("aria-label", "Destino del envío");
    actions.append(destination, send);
  }
  view.replaceChildren(panel("Archivos locales", form([
    field("source", "Origen", "text", galleryQuery.source),
    field("extension", "Extensión", "text", galleryQuery.extension)
  ], "Filtrar", async values => {
    galleryQuery.source = values.source.trim();
    galleryQuery.extension = values.extension.trim();
    galleryQuery.offset = 0;
    await render();
  }), rows, navigation, actions), detail);
}

function edgeHardware(status, onStatus) {
  const hardware = node("div");
  let previous = JSON.stringify(status.hardware);
  hardware.append(hardwareView(status.hardware));
  hardwareTimer = setInterval(async () => {
    try {
      const state = await data("status");
      if (!hardware.isConnected) return;
      if (onStatus) onStatus(state);
      const current = state.hardware;
      const snapshot = JSON.stringify(current);
      if (previous !== snapshot) {
        hardware.replaceChildren(hardwareView(current));
        previous = snapshot;
      }
    } catch {
      // Preserve the last successful inventory during a temporary connection loss.
    }
  }, 5_000);
  return panel("Hardware", hardware);
}

function pairingMessage(status) {
  const link = status.pairing;
  if (link.paired) return (status.server_connected ? "Conectado a " : "Vinculado, sin conexión con ") + link.url;
  if (link.code) return "Código temporal " + link.code;
  return link.url ? "El código aparecerá cuando Edge pueda conectar con Server." : "Sin vincular";
}

async function edgeView() {
  if (active === "Resumen") {
    const status = await data("status");
    view.replaceChildren(edgeHardware(status), metrics([
      ["Cámaras", status.cameras], ["Espacio disponible", formatBytes(status.storage_free)],
      ["Completadas", status.queue.COMPLETED || 0], ["En cola", status.queue.QUEUED || 0]
    ]), panel("Importación", node("p", status.import_error || status.sources.join(", ")),
      action("Buscar archivos", async () => {
        await data("import", "POST", {});
        feedback.textContent = "Importación programada.";
      }, true)));
  } else if (active === "Galería") {
    await gallery();
  } else if (active === "Transferencias") {
    const jobs = await data("jobs");
    view.replaceChildren(panel("Cola de transferencias", entries(jobs, job => {
      const choices = {QUEUED: ["pause", "cancel"], RETRY_SCHEDULED: ["pause", "cancel"], PAUSED: ["resume", "cancel"], FAILED: ["resume", "cancel"], UPLOADING: job.multipart_active ? ["pause", "cancel"] : []};
      const labels = {pause: "Pausar", resume: "Reintentar", cancel: "Cancelar"};
      const actions = (choices[job.status] || []).map(command => action(labels[command], async () => {
        await data("jobs/" + job.id, "POST", {action: command});
        await render();
      }));
      return entry(job.destination + " · " + job.status, job.error || "Intentos " + job.attempts, actions);
    }, "Todavía no hay transferencias.")));
  } else if (active === "Destinos y reglas") {
    const settings = await data("settings");
    const typeLabel = node("label", "Tipo");
    const type = node("select");
    type.name = "kind";
    for (const [value, name] of [["opencloud", "OpenCloud"], ["immich", "Immich"], ["webdav", "WebDAV"], ["s3", "S3"]]) {
      const option = node("option", name);
      option.value = value;
      type.append(option);
    }
    typeLabel.append(type);
    const list = entries(settings.destinations, dest => entry(dest.id, dest.url), "Sin destinos configurados.");
    const add = form([
      typeLabel, field("id", "Identificador", "text"), field("url", "URL del destino", "url"),
      field("username", "Usuario o ID de clave S3", "text"), field("secret", "Token o clave secreta S3", "password"),
      field("bucket", "Bucket S3, si corresponde", "text")
    ], "Añadir destino", async values => {
      settings.destinations.push({...values, mode: "PUSH_WITH_VERIFICATION"});
      settings.rules.push({destination: values.id});
      await data("settings?apply_existing=false", "PUT", settings);
      await render();
      feedback.textContent = "Destino añadido para futuras importaciones.";
    });
    const configField = field("config", "Política, destinos y reglas", "textarea", JSON.stringify(settings, null, 2));
    const applyLabel = node("label", "Evaluar también los archivos importados");
    const applyExisting = node("input");
    applyExisting.type = "checkbox";
    applyLabel.prepend(applyExisting);
    const preview = node("div");
    const sample = node("select");
    const example = node("option", "JPEG de ejemplo");
    example.value = "";
    sample.append(example);
    for (const asset of await data("assets?limit=24")) {
      const option = node("option", asset.name);
      option.value = asset.sha256;
      sample.append(option);
    }
    sample.setAttribute("aria-label", "Archivo para simular reglas");
    view.replaceChildren(panel("Destinos", list), panel("Conectar un destino", add),
      panel("Configuración avanzada", form(
        [configField, applyLabel],
        "Guardar", async values => {
          await data("settings?apply_existing=" + applyExisting.checked, "PUT", JSON.parse(values.config));
          await render();
          feedback.textContent = "Configuración guardada.";
        }
      ), sample, action("Simular reglas", async () => {
        const config = JSON.parse(configField.querySelector("textarea").value);
        const simulation = await data("rules/preview", "POST", {rules: config.rules, asset: sample.value || null});
        preview.replaceChildren(entries(simulation.decisions, item => entry(
          item.destination, [item.action, item.target ? decodeURIComponent(item.target) : item.error].filter(Boolean).join(" · ")
        ), "Las reglas no seleccionan ningún destino para el ejemplo."));
      }), preview));
  } else if (active === "Almacenamiento") {
    const [storage, settings] = await Promise.all([data("storage"), data("settings")]);
    view.replaceChildren(metrics([
      ["Archivos", storage.assets], ["Ocupado por el catálogo", formatBytes(storage.used_bytes)],
      ["Espacio libre", formatBytes(storage.free_bytes)]
    ]), panel("Límites de importación", form([
      field("quota", "Cuota del catálogo en MiB (0 = sin cuota)", "number", storage.quota_mib),
      field("reserve", "Reserva de espacio libre en MiB", "number", storage.reserve_mib)
    ], "Guardar límites", async values => {
      settings.storage_quota_mib = Number(values.quota);
      settings.policy.min_free_mib = Number(values.reserve);
      await data("settings?apply_existing=false", "PUT", settings);
      await render();
      feedback.textContent = "Límites guardados.";
    })));
  } else if (active === "Red") {
    const network = await data("network");
    const known = await data("network/known").catch(() => ({networks: []}));
    const policy = network.desired_hotspot_mode || network.hotspot_mode || "no_internet";
    const state = network.hotspot_active ? "Punto de acceso activo" : "Punto de acceso apagado";
    const internet = network.internet === true ? "Internet disponible" : network.internet === false ? "Sin acceso a Internet" : "Conectividad en comprobación";
    const control = panel("Punto de acceso", node("p", state + " · " + internet), form([
      selectField("mode", "Cuándo activar el hotspot", hotspotOptions, policy),
      node("p", "El modo permanente dedica esta radio al hotspot. Usa Ethernet u otra interfaz para tener Internet a la vez.")
    ], "Guardar modo", async values => {
      await data("network/policy", "POST", values);
      feedback.textContent = "Modo guardado. La Pi está aplicando el cambio.";
    }));
    view.replaceChildren(control, panel("Redes guardadas", entries(known.networks, item => entry(
      item.ssid, "Prioridad " + item.priority
    ), "Todavía no hay redes añadidas en Edge.")), panel("Conectividad local", node("p", network.state), action("Buscar redes", async () => {
      const networks = await data("network/scan");
      feedback.textContent = networks.ssids.join(", ") || "No se detectaron redes.";
    })), panel("Añadir Wi-Fi", node("p", "Al aplicar el cambio puede interrumpirse el punto de acceso."),
      form([field("ssid", "Nombre de la red", "text"), field("password", "Contraseña", "password"),
        field("priority", "Prioridad (0 a 100)", "number", 10),
        checkField("save_only", "Guardar para más tarde", false)], "Guardar red",
        async values => {
          await data("network", "POST", {...values, priority: Number(values.priority), save_only: values.save_only === "1"});
          feedback.textContent = values.save_only ? "Red guardada para el próximo intento de conexión." : "Conexión programada.";
        })
    ));
  } else {
    const status = await data("status");
    const link = status.pairing;
    const message = node("p", pairingMessage(status));
    message.setAttribute("aria-live", "polite");
    view.replaceChildren(panel("Vinculación", message, form([
      field("url", "URL de MediaRelay Server", "url", link.url || status.default_server_url),
      field("name", "Nombre del dispositivo", "text", link.name || "")
    ], link.paired ? "Cambiar servidor" : "Solicitar código", async values => {
      values.url = values.url.trim().replace(/\/+$/, "") || status.default_server_url;
      if (link.paired && values.url !== link.url &&
          !confirm("Al cambiar de servidor, tendrás que vincular la Raspberry Pi en la nueva instancia. ¿Continuar?")) return;
      const result = await data("link", "POST", values);
      await render();
      feedback.textContent = result.status === "paired" ? "La Raspberry Pi ya está vinculada a este servidor." :
        "Solicitud de vinculación guardada.";
    }), action("Desvincular localmente", async () => { await data("link", "DELETE"); await render(); })), edgeHardware(status, next => {
      const text = pairingMessage(next);
      if (text !== message.textContent) message.textContent = text;
    }));
    if (status.config_conflict) view.append(panel("Conflicto de configuración", action("Aplicar configuración de Server", async () => {
      await data("settings/accept-remote", "POST", {});
      feedback.textContent = "Actualización pendiente.";
    })));
  }
}
async function render() {
  clearInterval(hardwareTimer);
  feedback.textContent = "";
  nav.replaceChildren();
  const tabs = ["Resumen", "Galería", "Transferencias", "Destinos y reglas", "Almacenamiento", "Red", "Vinculación"];
  for (const tab of tabs) {
    const control = action(tab, async () => { active = tab; await render(); });
    if (tab === active) control.setAttribute("aria-current", "page");
    nav.append(control);
  }
  try {
    await edgeView();
  } catch (error) {
    view.replaceChildren(node("p", error.message));
  }
}
logout.addEventListener("click", () => {
  clearInterval(hardwareTimer);
  showSession("");
  loginView();
});
document.querySelector("#refresh").addEventListener("click", render);
if (access) {
  showSession(access);
  await render();
} else {
  loginView();
}
