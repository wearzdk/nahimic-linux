"""Extract and verify the runtime data required by supported hardware."""
import hashlib
import io
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile


def extract(swc, settings, output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(Path(__file__).with_name("runtime-sha256.json").read_text())
    with tempfile.TemporaryDirectory(prefix="nahimic-runtime-", dir=output) as temporary:
        work = Path(temporary)
        subprocess.run(["cabextract", "-q", "-d", str(work / "swc"), str(swc)], check=True)
        data = Path(settings).read_bytes()
        start = data.find(b"PK\x03\x04")
        end = data.find(b"PK\x05\x06", start)
        if start < 0 or end < 0:
            raise ValueError("Runtime settings archive is absent")
        comment = struct.unpack_from("<H", data, end + 20)[0]
        with zipfile.ZipFile(io.BytesIO(data[start:end + 22 + comment])) as archive:
            # Extract the MSI and Lenovo cabinets first, then the AIstone APO4
            # cabinets last so the shared global, metadata and profile files keep
            # matching the pinned SHA-256 manifest while adding verified Devices/*.nsx.
            settings_cabs = {
                "settings-msi1.cab": "Drivers\\EXT\\MSI\\APO4\\NH3ProductSettings1.cab",
                "settings-lenovo0.cab": "Drivers\\EXT\\Lenovo\\APO4\\NH3ProductSettings0.cab",
                "settings-nh3.cab": "Drivers\\EXT\\AIstone\\APO4\\NH3ProductSettings.cab",
                "settings-cnxt.cab": "Drivers\\EXT\\AIstone\\APO4\\NH3CNXTProductSettings.cab",
            }
            (work / "settings-msi-apo3.cab").write_bytes(archive.read("Drivers\\EXT\\MSI\\APO3\\NH3ProductSettings.cab"))
            subprocess.run(["cabextract", "-q", "-d", str(work / "factory-apo3"), str(work / "settings-msi-apo3.cab")], check=True)
            for member in archive.namelist():
                if member.startswith("Drivers\\APO3\\") and member.endswith(".dll"):
                    target = work / "vendor-apo3" / member.split("\\")[-1]
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(archive.read(member))
            for name, member in settings_cabs.items():
                (work / name).write_bytes(archive.read(member))
                subprocess.run(["cabextract", "-q", "-d", str(work / "factory"), str(work / name)], check=True)
            (work / "settings-uniwill.cab").write_bytes(
                archive.read("Drivers\\EXT\\Uniwill\\APO4\\NH3CNXTProductSettings0.cab"))
        # Uniwill models ship their own factory settings set.
        uniwill = work / "factory-uniwill"
        subprocess.run(["cabextract", "-q", "-d", str(uniwill), str(work / "settings-uniwill.cab")], check=True)
        # Match DS575151 by pairing Lenovo's Music profile with the shared APO4 Global.nsx.
        loq = work / "factory-17AA3DCB"
        subprocess.run(["cabextract", "-q", "-d", str(loq), str(work / "settings-lenovo0.cab")], check=True)
        shutil.copyfile(work / "factory/Global.nsx", loq / "Global.nsx")
        for name, expected in manifest.items():
            group, relative = name.split("/", 1)
            source = work / ("swc" if group == "vendor" else group) / relative
            if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
                raise ValueError("Runtime checksum mismatch: " + name)
            target = output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)


if __name__ == "__main__":
    extract(*sys.argv[1:])
