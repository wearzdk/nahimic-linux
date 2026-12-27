"""Desktop routing and real endpoint volume for the installed application."""
import json
import os
from pathlib import Path
import shutil
import subprocess


def pulse(*args):
    return subprocess.run(["pactl", *args], check=True, capture_output=True,
                          text=True, timeout=5).stdout.strip()


def atomic_json(path, value):
    path = Path(path)
    pending = path.with_suffix(".pending")
    pending.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    pending.replace(path)


WINESERVER_DIRS = ("/usr/lib/wine", "/usr/lib64/wine", "/usr/lib32/wine",
                   "/usr/lib/x86_64-linux-gnu/wine", "/usr/lib/i386-linux-gnu/wine")


def wineserver():
    """Path of wineserver. Debian and Ubuntu keep it outside PATH."""
    found = shutil.which("wineserver")
    if found:
        return found
    for directory in WINESERVER_DIRS:
        candidate = Path(directory) / "wineserver"
        if os.access(candidate, os.X_OK):
            return str(candidate)
    return "wineserver"


def wine_env(prefix):
    """Environment for every Wine process in the dedicated prefix.

    winebth.sys records each Bluetooth device BlueZ reports under
    Enum\\WINEBTH; rotating BLE addresses make system.reg grow without bound.
    """
    return os.environ | {"WINEPREFIX": str(prefix), "WINEDEBUG": "-all",
                         "WINEDLLOVERRIDES": "mscoree,mshtml,winebth.sys="}


def level(sink):
    return (tuple(sink["volume"][ch]["value"] for ch in ("front-left", "front-right")), sink["mute"])


class OutputUnavailable(RuntimeError):
    """The configured speaker endpoint is temporarily unavailable."""


# Hardware-matched built-in speakers and the factory device settings each one
# imports. Adding an entry requires a verified hardware ID, output port and
# local playback test; see AGENTS.md.
SUPPORTED_SPEAKERS = {
    "hda:14f11f87,1d05e022,": "1D05E022_Speakers.nsx",
    "hda:14f11f87,1d05304a,": "1D05304A_1D05304AB5500100_Speakers.nsx",
    "hda:10ec0256,1d05e004,": "1D05E004_InternalSpeakers.nsx",
    "hda:10ec0257,17aa38d4,": "17AA38D4_InternalSpeakers.nsx",
    "hda:10ec0257,17aa3cb2,": "17AA3CB2_InternalSpeakers.nsx",
    "hda:10ec0257,17aa3dcb,": "17AA3DCB_InternalSpeakers.nsx",
    "hda:10ec0274,146213e1,": "146213E1_InternalSpeakers.nsx",
}


# Exact desktop codec/subsystem and Line Out only; never apply laptop tuning.
LINE_OUT_COMPONENT = "hda:10ec1220,1462cc35,"

# Models whose factory settings differ from the shared APO4 set.
DEVICE_FACTORIES = {
    "17AA3DCB_InternalSpeakers.nsx": "factory-17AA3DCB",
    "1D05304A_1D05304AB5500100_Speakers.nsx": "factory-uniwill",
}

def runtime_generation(sink):
    return "apo3" if LINE_OUT_COMPONENT in sink.get("properties", {}).get("alsa.components", "").lower() else "apo4"


def runtime_files(sink):
    if runtime_generation(sink) == "apo3":
        return "vendor-apo3/NAHIMICV3apo.dll", "vendor-apo3/NAHIMICV3NSControl.dll", "factory-apo3"
    factory = DEVICE_FACTORIES.get(device_settings(sink), "factory")
    return "vendor/NahimicAPO4.dll", "vendor/NahimicAPO4API.dll", factory


def device_settings(sink):
    components = sink.get("properties", {}).get("alsa.components", "").lower()
    if LINE_OUT_COMPONENT in components:
        return "Generic_ExternalSpeakers.nsx"
    return next((settings for prefix, settings in SUPPORTED_SPEAKERS.items()
                 if prefix in components), None)


def speaker_endpoint(sink):
    if device_settings(sink) is None:
        return False
    port = sink.get("active_port")
    if runtime_generation(sink) == "apo3":
        return port == "analog-output-lineout"
    return port in ("[Out] Speaker", "analog-output-speaker")


def card_ports(card):
    """Return (name, port) pairs for both pactl JSON shapes."""
    ports = card.get("ports") or []
    if isinstance(ports, dict):
        return list(ports.items())
    return [(port.get("name", ""), port) for port in ports]


def card_for(sink, cards):
    properties = sink.get("properties", {})
    bus = properties.get("device.bus_path")
    index = properties.get("alsa.card")
    if bus:
        for card in cards:
            if card.get("properties", {}).get("device.bus_path") == bus:
                return card
    if index:
        for card in cards:
            if card.get("properties", {}).get("api.alsa.card") == index:
                return card
    return None


def headphones_plugged(sink, cards):
    """A headphone or headset output jack is physically connected.

    ALSA auto-mute and shared codec pins can route playback to the headphone
    output without changing the sink's active port, so the jack state on the
    same card is authoritative. Effects must never reach that output.
    """
    card = card_for(sink, cards)
    for name, port in card_ports(card if card is not None else sink):
        if port.get("availability") != "available":
            continue
        kind = str(port.get("type", "")).lower()
        if kind in ("headphone", "headphones") or (kind == "headset" and name.startswith("[Out]")):
            return True
    return False


def supported_speaker(sink, cards):
    return speaker_endpoint(sink) and not headphones_plugged(sink, cards)


class DesktopAudio:
    def __init__(self, work, sink, target):
        self.work, self.sink, self.target = Path(work), sink, target
        self.enabled = None
        self.node_id = None
        self.last_status = None

    def sinks(self):
        return {s["name"]: s for s in json.loads(pulse("--format=json", "list", "sinks"))}

    def cards(self):
        return json.loads(pulse("--format=json", "list", "cards"))

    def set_enabled(self, enabled):
        subprocess.run(["pw-metadata", "-n", "filters", str(self.node_id),
                        "filter.smart.disabled", json.dumps(not enabled), "Spa:String:JSON"],
                       check=True, capture_output=True, text=True, timeout=5)
        self.enabled = enabled

    def tick(self, initializing=False):
        preferences = json.loads((self.work / "preferences.json").read_text())
        if type(preferences.get("enabled")) is not bool:
            raise ValueError("Missing boolean enabled preference")
        enabled = preferences["enabled"]
        sinks = self.sinks()
        physical = sinks.get(self.target)
        if physical is None or not supported_speaker(physical, self.cards()):
            raise OutputUnavailable("Waiting for the configured speaker output")
        virtual = sinks[self.sink]
        properties = virtual["properties"]
        if (properties.get("filter.smart") != "true"
                or json.loads(properties["filter.smart.target"]) != {"node.name": self.target}
                or properties.get("monitor.channel-volumes") != "false"):
            raise RuntimeError("Speaker filter properties were not applied correctly")
        self.node_id = int(properties["object.id"])
        if enabled != self.enabled:
            self.set_enabled(enabled)
        actual = level(physical)
        streams = json.loads(pulse("--format=json", "list", "sink-inputs"))
        applications = [s for s in streams
                        if s.get("properties", {}).get("node.name") != self.sink + "_render"
                        and not s.get("corked", False)
                        and s["sink"] == virtual["index"]]
        # Report the actual filter connection, including streams explicitly
        # assigned to speakers while another device is the system default.
        renderers = [s for s in streams
                     if s.get("properties", {}).get("node.name") == self.sink + "_render"]
        if initializing and not renderers:
            return False
        if len(renderers) != 1:
            raise RuntimeError("Original audio playback stream is missing")
        linked = renderers[0]["sink"] == physical["index"]
        if renderers[0]["sink"] not in (physical["index"], 4294967295):
            raise RuntimeError("Effect playback is linked to an unexpected device")
        active = enabled and linked and bool(applications)
        status = {"enabled": enabled, "active": active, "volume": round(max(actual[0]) / 65536 * 100),
                  "muted": actual[1], "applications": len(applications), "output": physical["description"]}
        if status != self.last_status:
            atomic_json(self.work / "desktop-state.json", status)
            self.last_status = status
        return True

    def close(self):
        # WirePlumber restores each stream's own target when the filter is
        # disabled. Never rewrite the system default or individual app targets.
        if self.node_id is not None and self.enabled:
            self.set_enabled(False)
