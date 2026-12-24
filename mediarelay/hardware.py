import os
import platform
from pathlib import Path

from .contracts import DeviceHardware, Peripheral

USB_DEVICES = Path("/sys/bus/usb/devices")
MODEL_FILES = (
    Path("/sys/firmware/devicetree/base/model"),
    Path("/proc/device-tree/model"),
    Path("/sys/class/dmi/id/product_name"),
)


def read_label(path):
    try:
        return path.read_text(errors="replace").strip("\x00\r\n ")[:128]
    except OSError:
        return ""


def inventory():
    model = os.environ.get("MEDIARELAY_HARDWARE_MODEL", "").strip()[:128]
    if not model:
        model = next(
            (label for path in MODEL_FILES if (label := read_label(path))),
            f"Linux {platform.machine()}",
        )
    peripherals = []
    for device in sorted(USB_DEVICES.glob("[0-9]*-[0-9]*")):
        device_class = read_label(device / "bDeviceClass")
        if not device_class or device_class == "09":
            continue
        classes = {device_class} | {
            read_label(interface / "bInterfaceClass")
            for interface in USB_DEVICES.glob(device.name + ":*")
        }
        if classes & {"06", "0e"}:
            kind, label = "camera", "Cámara USB"
        elif "08" in classes:
            kind, label = "storage", "Almacenamiento USB"
        else:
            kind, label = "usb", "Dispositivo USB"
        peripherals.append(
            Peripheral(kind=kind, name=read_label(device / "product") or label)
        )
        if len(peripherals) == 24:
            break
    return DeviceHardware(model=model, peripherals=peripherals)
