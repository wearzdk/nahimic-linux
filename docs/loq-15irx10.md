# Lenovo LOQ 15IRX10 (83JE)

The built-in speakers use Realtek ALC257 (`HDA:10ec0257,17aa3dcb,00100001`)
on `analog-output-speaker`. The controller is `8086:7A50` with subsystem
`17AA:382B`. The selector uses the codec subsystem `17AA:3DCB`.

## OEM settings

[Lenovo DS575151](https://support.lenovo.com/np/en/downloads/ds575151-realtek-audio-driver-for-windows-11-64-bit-loq-15irx10)
(`Realtek_6.0.9879.1_SST12181`) maps `DEV_0257&SUBSYS_17AA3DCB` to
`NH3ProductSettings0.cab` and Nahimic APO 4 in `AVoluteNH3Ext.inf`.
The pinned Nahimic restore tool already contains byte-identical copies of
`17AA3DCB_InternalSpeakers.nsx`, Metadata and the Music, Movie, Gaming and
Communication profiles in `Drivers\EXT\Lenovo\APO4\NH3ProductSettings0.cab`.
Its Lenovo CAB has a different `Global.nsx`, so the build uses the shared
APO 4 copy that matches DS575151. All seven files in `factory-17AA3DCB/`
must match the original DS575151 hashes. Keeping this set separate preserves
Lenovo's Music default (`kSet_VoiceBoostState=0`).

## Validation

2026-09-28, earlier experimental build on the built-in speakers

**physical validation: audio processing operational and subjectively significant improvement**.

On 2026-12-21 the same LOQ ran 0.3.6-1 built from `b431a00`.
Restarting `nahimic.service` while idle preserved the enabled state, Gaming
profile and all 139 settings read back from that profile. After the restart,
music played through both built-in speakers at 48 kHz for over a minute.
The listener heard no dropouts or clicks. Both stereo links were present and
`pw-top` error counts stayed at 1 on the physical sink and 0 on the Nahimic nodes.

With 3.5 mm headphones plugged in, the same sink switched to
`analog-output-headphones`. The card reported `Headphones` as available.
Nahimic removed the speaker filter and waited for the speakers. Stereo music
played directly through the headphones at 48 kHz and the speakers stayed silent.
On both unplug events, the filter returned automatically. After the final
unplug, Gaming was selected and music played through both speaker channels
with effects active. No Windows OEM reference was available for comparison.
