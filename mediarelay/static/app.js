import {destinationSettings, deviceSettings, transferSettings, jobLabels} from "./preferences.js";
import {hardwareView} from "./hardware.js";
import {connectionLabel, networkPanel} from "./network-panel.js";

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
let networkTimer = null;
let settingsTab = "Red";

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
  const controls = node("div", undefined, "form-actions");
  controls.append(button);
  result.append(...fields, controls);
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
  if (!items.length) listing.append(node("p", empty, "empty"));
  for (const item of items) listing.append(render(item));
  return listing;
}
function entry(title, subtitle, actions = []) {
  const row = node("div", undefined, "entry row");
  const label = node("div");
  label.append(node("strong", title), node("small", subtitle));
  const buttons = node("div", undefined, "actions");
  buttons.append(...actions);
  row.append(label);
  if (actions.length) row.append(buttons);
  return row;
}
function toolbar(...buttons) {
  const group = node("div", undefined, "actions");
  group.append(...buttons);
  return group;
}

function heading(title, description) {
  const group = node("div", undefined, "auth-heading");
  group.append(node("h1", title), node("p", description));
  return group;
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
  authContent.replaceChildren(heading("Entra en tu dispositivo", "Usa la clave de acceso local de tu Raspberry Pi."),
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

const ui = {node, panel, toolbar, form, field, checkField, selectField, action, entries, entry, metrics, feedback};
const settingsTabs = ["Red", "Destinos y reglas", "Almacenamiento", "Vinculación"];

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
          job.destination, jobLabels[job.status] || job.status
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
    if (settings.allow_original_delete && /^(ptp-|usb-)/.test(asset.source)) {
      buttons.push(action("Original en dispositivo", async () => {
        const response = await data("assets/" + asset.sha256 + "/originals");
        const originals = entries(response.originals, item => entry(item.path,
          item.kind === "camera" ? "Cámara" : "Almacenamiento USB", [action("Verificar y eliminar", async () => {
            if (!confirm("¿Eliminar este original del dispositivo? MediaRelay volverá a verificar las copias y conservará el archivo en la Pi.")) return;
            feedback.textContent = "Comprobando las copias antes de eliminar el original.";
            await data("assets/" + asset.sha256 + "/originals/remove", "POST", {path: item.path, confirmed: true});
            detail.replaceChildren();
            feedback.textContent = "Original eliminado del dispositivo. La copia sigue en la Pi.";
          })]), response.reason || "No hay un original asociado disponible.");
        detail.replaceChildren(panel(asset.name, originals));
        detail.scrollIntoView({block: "nearest"});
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
    const [status, settings, network] = await Promise.all([
      data("status"), data("settings"), data("network").catch(() => null)
    ]);
    const hasDestination = settings.destinations.length > 0;
    const next = !network?.internet ? ["Configurar Wi-Fi", "Red"] :
      hasDestination ? ["Ver transferencias", "Transferencias"] : ["Añadir un destino", "Destinos y reglas"];
    const summary = panel(connectionLabel(network), node("p", hasDestination ?
      "Tus destinos están configurados. Las fotos en espera se enviarán al tener conexión." :
      "Conecta tu servicio de subida para enviar las fotos que importes.", "secondary"),
      toolbar(action(next[0], () => navigate(next[1]), true)));
    summary.classList.add("hero");
    view.replaceChildren(summary, metrics([
      ["Cámaras", status.cameras], ["Espacio disponible", formatBytes(status.storage_free)],
      ["Completadas", status.queue.COMPLETED || 0], ["En cola", status.queue.QUEUED || 0]
    ]), edgeHardware(status), panel("Importar fotos", node("p", status.import_error ? "La Pi encontró un problema al leer una fuente." : "Conecta una cámara o un lector USB para importar.", "secondary"),
      action("Buscar archivos", async () => {
        await data("import", "POST", {});
        feedback.textContent = "Importación programada.";
      }, true)));
  } else if (active === "Galería") {
    await gallery();
  } else if (active === "Transferencias") {
    view.replaceChildren(transferSettings(ui, data, await data("jobs"), showSaved));
  } else if (active === "Destinos y reglas") {
    view.replaceChildren(destinationSettings(ui, data, await data("settings"), showSaved));
  } else if (active === "Almacenamiento") {
    const [storage, settings] = await Promise.all([data("storage"), data("settings")]);
    view.replaceChildren(deviceSettings(ui, data, settings, storage, showSaved));
  } else if (active === "Red") {
    const network = await networkPanel(ui, data);
    view.replaceChildren(network.root);
    networkTimer = setInterval(() => network.refresh().catch(() => {}), 4000);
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
async function showSaved(message) {
  await render();
  feedback.textContent = message;
}

async function navigate(tab) {
  active = tab;
  if (settingsTabs.includes(tab)) settingsTab = tab;
  await render();
}

async function render() {
  clearInterval(hardwareTimer);
  clearInterval(networkTimer);
  feedback.textContent = "";
  nav.replaceChildren();
  const inSettings = settingsTabs.includes(active);
  const tabs = ["Resumen", "Galería", "Transferencias", "Configuración"];
  const description = {
    Resumen: "Importación, conectividad y estado de tus fotos.",
    Red: "Conecta la Pi a Internet y prepara las redes que usarás.",
    Galería: "Revisa las fotos guardadas en la Pi.",
    Transferencias: "Sigue los envíos a tus servicios de subida."
  };
  document.querySelector("#page-title").textContent = active === "Resumen" ? "Tu Raspberry Pi" : active;
  document.querySelector("#page-description").textContent = description[active] || "";
  for (const tab of tabs) {
    const control = action(tab, () => navigate(tab === "Configuración" ? settingsTab : tab));
    if (tab === active || (tab === "Configuración" && inSettings)) control.setAttribute("aria-current", "page");
    nav.append(control);
  }
  const sectionNav = document.querySelector("#settings-nav");
  sectionNav.hidden = !inSettings;
  sectionNav.replaceChildren();
  if (inSettings) {
    for (const tab of settingsTabs) {
      const control = action(tab, () => navigate(tab));
      if (tab === active) control.setAttribute("aria-current", "page");
      sectionNav.append(control);
    }
  }
  try {
    await edgeView();
  } catch (error) {
    view.replaceChildren(node("p", error.message, "note attention"));
  }
}
logout.addEventListener("click", () => {
  clearInterval(hardwareTimer);
  clearInterval(networkTimer);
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
