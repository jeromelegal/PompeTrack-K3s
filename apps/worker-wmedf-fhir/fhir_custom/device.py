from __future__ import annotations

from typing import Any
import xml.etree.ElementTree as ET

DEVICE_SERIAL_SYSTEM = "https://medplum.phylcero.fr/identifier/vni-device-serial"


def device_details_from_xml(xml_bytes: bytes) -> dict[str, str]:
    root = ET.fromstring(xml_bytes)

    def value(name: str) -> str:
        element = root.find(name)
        return (element.text or "").strip() if element is not None else ""

    details = {
        "serial_number": value("Device_sn"),
        "manufacturer": value("Device_branding_str") or value("Device_branding"),
        "model": value("Device_type_str") or value("Device_type"),
        "firmware": value("Device_fw"),
        "device_type": value("Device_type"),
    }
    if not details["serial_number"]:
        raise ValueError("device.xml ne contient pas Device_sn; définir MEDPLUM_DEVICE_ID_VNI dans la configuration")
    return details


def to_fhir_device(details: dict[str, str], patient_id: str) -> dict[str, Any]:
    serial_number = details.get("serial_number", "").strip()
    if not serial_number:
        raise ValueError("Le numéro de série du ventilateur est obligatoire")

    resource: dict[str, Any] = {
        "resourceType": "Device",
        "identifier": [{"system": DEVICE_SERIAL_SYSTEM, "value": serial_number}],
        "status": "active",
        "type": {"text": details.get("model") or "Ventilateur VNI"},
        "serialNumber": serial_number,
        "patient": {"reference": f"Patient/{patient_id}"},
    }
    if details.get("manufacturer"):
        resource["manufacturer"] = details["manufacturer"]
    if details.get("model"):
        resource["model"] = details["model"]
    if details.get("firmware"):
        resource["version"] = [{"value": details["firmware"]}]
    return resource
