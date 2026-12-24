from mediarelay import hardware


def test_inventory_uses_usb_classes_without_serials(tmp_path, monkeypatch):
    model = tmp_path / "model"
    model.write_bytes(b"Raspberry Pi 4 Model B Rev 1.5\x00")
    monkeypatch.delenv("MEDIARELAY_HARDWARE_MODEL", raising=False)
    monkeypatch.setattr(hardware, "MODEL_FILES", (model,))
    monkeypatch.setattr(hardware, "USB_DEVICES", tmp_path)

    for address, name, usb_class in [
        ("1-1", "Hub", "09"),
        ("1-1.1", "Memory card", "08"),
        ("1-1.2", "NIKON DSC D3000", "06"),
    ]:
        device = tmp_path / address
        device.mkdir()
        (device / "product").write_text(name)
        (device / "bDeviceClass").write_text("09" if usb_class == "09" else "00")
        (device / "serial").write_text("not-shared")
        interface = tmp_path / (address + ":1.0")
        interface.mkdir()
        (interface / "bInterfaceClass").write_text(usb_class)

    snapshot = hardware.inventory().model_dump()
    assert snapshot == {
        "model": "Raspberry Pi 4 Model B Rev 1.5",
        "peripherals": [
            {"kind": "storage", "name": "Memory card"},
            {"kind": "camera", "name": "NIKON DSC D3000"},
        ],
    }
    monkeypatch.setenv("MEDIARELAY_HARDWARE_MODEL", "Custom test device")
    assert hardware.inventory().model == "Custom test device"
