const securityLabels = {
  personal: "Con contraseña (WPA2/WPA3)",
  sae: "Con contraseña (solo WPA3)",
  open: "Abierta, sin contraseña",
  unsupported: "Acceso especial",
};

export function connectionLabel(network) {
  if (!network) return "Estado de Internet sin comprobar";
  if (network.state === "connecting") return "Conectando";
  if (network.internet === true) return "Internet disponible";
  if (network.internet === false) return "Sin Internet";
  return "Comprobando Internet";
}

export async function networkPanel(ui, data, {remote = false} = {}) {
  const {node, panel, toolbar, form, field, checkField, selectField, action, entries, entry, feedback} = ui;
  const [initial, known] = await Promise.all([
    data("network"), data("network/known").catch(() => ({networks: []}))
  ]);
  const badge = node("span", "", "status-indicator");
  const connection = node("p", "", "secondary");
  const result = node("p", "", "note");
  result.setAttribute("role", "status");
  const hotspotState = node("p", "", "secondary");
  const saved = node("div");
  let activeNetwork = initial;
  let savedKey = null;

  function status(network) {
    activeNetwork = network;
    const label = connectionLabel(network);
    badge.textContent = label;
    badge.className = "status-indicator " + (network.internet === true ? "online" : "attention");
    connection.textContent = network.active_ssid ? "Conectada a " + network.active_ssid :
      network.internet === true ? "La Pi tiene acceso a Internet." : "Las fotos pendientes se conservarán en la Pi.";
    hotspotState.textContent = [
      network.hotspot_ssid || "MediaRelay",
      network.hotspot_active ? "Activo" : "Apagado",
      network.hotspot_security === "open" ? "Abierto" : "Protegido"
    ].join(" · ");
    const messages = {
      cannot_connect: "La Pi no pudo conectarse. Comprueba la contraseña y que la red esté cerca.",
      no_internet: "La Wi-Fi no dio acceso a Internet. Si pide iniciar sesión en una página, prueba a compartir Internet desde tu móvil.",
    };
    result.textContent = messages[network.join_issue] ||
      (network.hotspot_issue ? "El punto de acceso mantuvo el ajuste anterior." : "");
    result.hidden = !result.textContent;
  }

  function showSaved(networks) {
    const key = JSON.stringify(networks);
    if (key === savedKey) return;
    savedKey = key;
    saved.replaceChildren(entries(networks, item => entry(item.ssid,
      item.active ? "En uso" : item.priority > 10 ? "Preferida" : item.priority < 10 ? "De respaldo" : "Guardada",
      item.id && !item.active ? [action("Usar ahora", async () => {
        await data("network/select", "POST", {identifier: item.id});
        feedback.textContent = remote ? "Solicitud enviada a la Pi." : "Intentando conectar. La web puede desconectarse unos segundos.";
      })] : []), "Guarda redes de casa, del móvil o del alojamiento para reconectarte más rápido."));
  }

  const ssid = field("ssid", "Nombre de la Wi-Fi", "text");
  const ssidInput = ssid.querySelector("input");
  ssidInput.required = true;
  ssidInput.maxLength = 32;
  const password = field("password", "Contraseña Wi-Fi", "password");
  const passwordInput = password.querySelector("input");
  passwordInput.autocomplete = "new-password";
  const security = selectField("security", "Tipo de red", [
    ["personal", securityLabels.personal], ["sae", securityLabels.sae], ["open", securityLabels.open]
  ], "personal");
  const securitySelect = security.querySelector("select");
  function showPassword() {
    password.hidden = securitySelect.value === "open";
    passwordInput.disabled = password.hidden;
    passwordInput.required = !password.hidden;
    passwordInput.minLength = password.hidden ? 0 : 8;
    passwordInput.maxLength = 63;
  }
  securitySelect.addEventListener("change", showPassword);
  showPassword();
  const priority = selectField("priority", "Preferencia de conexión", [["10", "Normal"], ["50", "Preferida"], ["2", "De respaldo"]], "10");
  const hidden = checkField("hidden", "La red no muestra su nombre", false);
  const advanced = node("details");
  advanced.append(node("summary", "Opciones avanzadas"), node("div", undefined, "fields"));
  advanced.lastElementChild.append(priority, hidden);
  const saveOnly = checkField("save_only", "Guardar para más tarde, sin conectar ahora", initial.hotspot_mode === "always");
  const join = form([ssid, security, password, saveOnly, advanced], "Guardar Wi-Fi", async values => {
    await data("network", "POST", {
      ssid: values.ssid.trim(), security: values.security, password: values.password || "",
      priority: Number(values.priority), hidden: values.hidden === "1", save_only: values.save_only === "1"
    });
    passwordInput.value = "";
    feedback.textContent = remote ? "Cambio guardado para la Raspberry Pi." :
      (values.save_only ? "Red enviada a la lista de Wi-Fi guardadas." : "La Pi está probando la conexión.");
  });

  const nearby = node("div", undefined, "network-scan");
  function showNearby(scan) {
    const found = scan.networks?.length ? scan.networks :
      (scan.ssids || []).map(ssid => ({ssid, security: "personal", signal: null}));
    nearby.replaceChildren(entries(found.slice(0, 15), item => entry(item.ssid,
      [securityLabels[item.security], item.signal === null ? "" : `Señal ${item.signal}%`].filter(Boolean).join(" · "),
      item.security === "unsupported" ? [] : [action("Elegir", () => {
        ssidInput.value = item.ssid;
        securitySelect.value = item.security;
        hidden.querySelector("input").checked = false;
        showPassword();
        (password.hidden ? ssidInput : passwordInput).focus();
      })]), "No hay redes visibles en la última búsqueda. Puedes introducir el nombre a mano."));
  }
  const scan = action("Buscar redes", async () => {
    const response = await data("network/scan");
    if (response.scheduled) feedback.textContent = "Búsqueda solicitada a la Raspberry Pi.";
    if (!response.scheduled || response.networks) showNearby(response);
  });
  const activation = form([
    selectField("mode", "Cuándo encenderlo", [["no_internet", "Cuando la Pi pierde Internet"], ["always", "Siempre"]], initial.desired_hotspot_mode || initial.hotspot_mode),
    node("p", "Con una sola radio, el modo permanente necesita Ethernet u otra interfaz para tener Internet a la vez.", "note")
  ], "Guardar horario", async values => {
    await data("network/policy", "POST", values);
    feedback.textContent = "Activación guardada.";
  });

  const apSecurity = selectField("security", "Acceso al punto de acceso", [
    ["personal", "Privado, con contraseña"],
    ...(initial.open_hotspot_available || initial.hotspot_security === "open" ? [["open", "Público, sin contraseña"]] : [])
  ], initial.hotspot_security || "personal");
  const apSecret = field("password", "Nueva contraseña del hotspot", "password");
  const apInput = apSecret.querySelector("input");
  apInput.autocomplete = "new-password";
  apInput.placeholder = "Déjala vacía para conservar la actual";
  apInput.minLength = 8;
  apInput.maxLength = 63;
  const apNote = node("p", "", "note");
  const apControl = apSecurity.querySelector("select");
  function showAccess() {
    const open = apControl.value === "open";
    apSecret.hidden = open;
    apInput.disabled = open;
    apNote.textContent = open
      ? "Cualquiera cerca puede conectarse a esta Wi-Fi y el tráfico local va sin cifrar. Para introducir contraseñas, usa una red protegida."
      : "Si cambias la contraseña con el punto de acceso encendido, vuelve a conectar con la nueva.";
    apNote.classList.toggle("attention", open);
  }
  apControl.addEventListener("change", showAccess);
  showAccess();
  const hotspot = form([apSecurity, apSecret, apNote], "Guardar acceso", async values => {
    if (values.security === "open" && activeNetwork.hotspot_security !== "open" &&
        !confirm("¿Abrir el punto de acceso sin contraseña Wi-Fi?")) return;
    await data("network/hotspot", "POST", {security: values.security, password: values.password || ""});
    apInput.value = "";
    feedback.textContent = remote ? "Acceso guardado para la Raspberry Pi." :
      "Cambio solicitado. Si el punto de acceso estaba encendido, vuelve a conectarte.";
  });
  const guides = node("details");
  guides.append(node("summary", "Si te vas de viaje"), node("div", undefined, "stack"));
  guides.lastElementChild.append(
    node("p", "Móvil. Activa Compartir Internet y guarda esa Wi-Fi en la Pi antes de salir."),
    node("p", "Alojamiento. Elige la red, introduce la contraseña y comprueba la conexión antes de importar."),
    node("p", "Hotel con pantalla de inicio de sesión. Si la Pi no obtiene Internet, usa el hotspot de tu móvil para enviar las fotos.")
  );

  status(initial);
  showSaved(known.networks);
  const columns = node("div", undefined, "network-layout");
  const left = node("div");
  const right = node("div");
  left.append(panel("Añadir Wi-Fi", toolbar(scan), nearby, join), panel("Redes guardadas", saved));
  right.append(panel("Punto de acceso de configuración", hotspotState, activation, hotspot),
    panel("Conexión fuera de casa", guides));
  columns.append(left, right);
  const top = panel("Conexión de la Raspberry Pi", badge, connection, result);
  top.classList.add("hero");
  const root = node("div", undefined, "stack");
  root.append(top, columns);
  return {
    root,
    async refresh() {
      if (!root.isConnected) return;
      const [current, savedNetworks] = await Promise.all([
        data("network"), data("network/known").catch(() => ({networks: []}))
      ]);
      if (!root.isConnected) return;
      status(current);
      showSaved(savedNetworks.networks);
      if (remote && current.scan) showNearby(current.scan);
    }
  };
}
