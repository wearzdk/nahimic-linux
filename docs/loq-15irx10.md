# Lenovo LOQ 15IRX10 (83JE)

The built-in speakers use Realtek ALC257 (`HDA:10ec0257,17aa3dcb,00100001`)
on `analog-output-speaker`. The controller is `8086:7A50` with subsystem
`17AA:382B`. The selector uses the codec subsystem `17AA:3DCB`.

## OEM settings

[Lenovo DS575151](https://support.lenovo.com/np/en/downloads/ds575151-realtek-audio-driver-for-windows-11-64-bit-loq-15irx10)
(`Realtek_6.0.9879.1_SST12181`) maps `DEV_0257&SUBSYS_17AA3DCB` to
`NH3ProductSettings0.cab` and Nahimic APO 4 in `AVoluteNH3Ext.inf`.
The package verifies all seven files from that CAB against the SHA-256 manifest.
It keeps `17AA3DCB_InternalSpeakers.nsx`, Global, Metadata and the Music,
Movie, Gaming and Communication profiles together in `factory-17AA3DCB/`.
Music differs from the shared APO 4 profile. Keep the OEM settings unchanged.

## Validation

2026-09-28, earlier experimental build on the built-in speakers

**physical validation: audio processing operational and subjectively significant improvement**.

2026-12-21, the same LOQ reported the codec and active speaker port above.
Playback, service restart and wired jack switching still need physical validation
on the updated build. No Windows OEM reference was available for comparison.
