function element(tag, className, text) {
  const item = document.createElement(tag);
  item.className = className;
  if (text) item.textContent = text;
  return item;
}

function drawing(width, height) {
  const art = element("canvas", "hardware-art");
  art.width = width * 2;
  art.height = height * 2;
  art.setAttribute("aria-hidden", "true");
  const ctx = art.getContext("2d");
  ctx.scale(2, 2);
  const theme = getComputedStyle(document.documentElement);
  ctx.strokeStyle = theme.getPropertyValue("--art-line").trim();
  ctx.lineWidth = 1.65;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  return {art, ctx};
}

function rectangle(ctx, x, y, width, height, radius = 3) {
  ctx.beginPath();
  ctx.roundRect(x, y, width, height, radius);
  ctx.stroke();
}

function circle(ctx, x, y, radius) {
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, 2 * Math.PI);
  ctx.stroke();
}

function lines(ctx, points) {
  ctx.beginPath();
  ctx.moveTo(...points[0]);
  for (const point of points.slice(1)) ctx.lineTo(...point);
  ctx.stroke();
}

function board(model) {
  const {art, ctx} = drawing(300, 180);
  const pi = /raspberry pi/i.test(model);
  const small = /raspberry pi (zero|compute module)/i.test(model);
  const accent = getComputedStyle(document.documentElement).getPropertyValue("--art-accent").trim();
  ctx.save();
  ctx.shadowColor = accent;
  ctx.shadowBlur = 12;
  rectangle(ctx, 32, small ? 48 : 25, 238, small ? 84 : 130, 10);
  ctx.restore();

  for (const x of [44, 257]) {
    for (const y of small ? [60, 120] : [37, 143]) circle(ctx, x, y, 4);
  }
  ctx.globalAlpha = .6;
  for (const y of [small ? 58 : 36, small ? 64 : 42]) {
    for (let x = 68; x <= 226; x += 7) circle(ctx, x, y, 1.35);
  }
  ctx.globalAlpha = 1;
  const chipY = small ? 82 : 73;
  rectangle(ctx, 99, chipY, 42, 34, 3);
  ctx.strokeStyle = accent;
  rectangle(ctx, 106, chipY + 7, 28, 20, 2);
  lines(ctx, [[99, chipY + 17], [77, chipY + 17], [67, chipY + 27], [52, chipY + 27]]);
  lines(ctx, [[141, chipY + 13], [161, chipY + 13], [171, chipY + 3], [192, chipY + 3]]);
  circle(ctx, 51, chipY + 27, 1.8);
  circle(ctx, 194, chipY + 3, 1.8);
  ctx.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue("--art-line").trim();

  if (small) {
    for (const x of [151, 185, 218]) rectangle(ctx, x, 124, 22, 14, 2);
    rectangle(ctx, 29, 82, 16, 29, 2);
  } else {
    rectangle(ctx, 186, 98, 29, 27, 2);
    rectangle(ctx, 60, 63, 24, 12, 2);
    for (const x of [68, 105, 145]) rectangle(ctx, x, 146, 23, 15, 2);
    if (pi) {
      for (const y of [53, 85, 117]) {
        rectangle(ctx, 239, y, 36, 25, 2);
        rectangle(ctx, 251, y + 5, 19, 15, 2);
        if (y !== 117) lines(ctx, [[252, y + 12], [269, y + 12]]);
      }
    } else {
      rectangle(ctx, 249, 62, 25, 21, 2);
      rectangle(ctx, 249, 97, 25, 21, 2);
    }
  }
  return art;
}

function peripheralArt(kind) {
  const {art, ctx} = drawing(48, 48);
  if (kind === "camera") {
    rectangle(ctx, 6, 15, 36, 25, 4);
    lines(ctx, [[15, 15], [20, 9], [29, 9], [33, 15]]);
    circle(ctx, 24, 28, 8);
    circle(ctx, 24, 28, 4.5);
    lines(ctx, [[33, 21], [37, 21]]);
  } else if (kind === "storage") {
    lines(ctx, [[11, 6], [30, 6], [37, 13], [37, 41], [11, 41], [11, 6]]);
    for (const x of [16, 21, 26, 31]) lines(ctx, [[x, 17], [x, 24]]);
    lines(ctx, [[16, 34], [31, 34]]);
  } else {
    rectangle(ctx, 14, 19, 20, 22, 4);
    lines(ctx, [[18, 19], [18, 8], [30, 8], [30, 19]]);
    lines(ctx, [[22, 12], [22, 15]]);
    lines(ctx, [[26, 12], [26, 15]]);
  }
  return art;
}

export function hardwareView(hardware, lastKnown = false) {
  if (!hardware) return element("p", "secondary", "A la espera del inventario de hardware.");
  const layout = element("div", "hardware-layout");
  const figure = element("figure", "hardware-board");
  figure.append(board(hardware.model));
  const caption = element("figcaption", "hardware-caption");
  caption.append(element("strong", "", hardware.model));
  if (lastKnown) caption.append(element("small", "", "Último hardware detectado"));
  figure.append(caption);
  const devices = element("div", "hardware-peripherals");
  devices.append(element("h3", "", lastKnown ? "Conexiones detectadas" : "Dispositivos conectados"));
  if (!hardware.peripherals.length) {
    devices.append(element("p", "secondary", "Sin periféricos USB detectados."));
  } else {
    const list = element("ul", "peripheral-list");
    const labels = {camera: "Cámara", storage: "Almacenamiento USB", usb: "Periférico USB"};
    for (const device of hardware.peripherals) {
      const row = element("li", "peripheral");
      const icon = element("span", "peripheral-icon");
      icon.append(peripheralArt(device.kind));
      const labelsBox = element("div", "peripheral-labels");
      labelsBox.append(element("strong", "", device.name), element("small", "", labels[device.kind]));
      row.append(icon, labelsBox);
      list.append(row);
    }
    devices.append(list);
  }
  layout.append(figure, devices);
  return layout;
}
