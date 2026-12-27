import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'host'))
from desktop_audio import DesktopAudio, OutputUnavailable, device_settings, headphones_plugged, supported_speaker
from run_local import linked_channels, main, validate_session


class RoutingTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir='/tmp', prefix='nahimic-routing-')
        self.addCleanup(self.directory.cleanup)
        self.work = Path(self.directory.name)
        self.preference(True)
        self.physical = {'name': 'speaker', 'index': 10, 'description': 'Speaker',
                         'active_port': '[Out] Speaker', 'mute': False,
                         'volume': {ch: {'value': 32768} for ch in ('front-left', 'front-right')},
                         'properties': {'alsa.components': 'HDA:14f11f87,1d05e022,00100100',
                                        'device.bus_path': 'pci-0000:c1:00.6'}}
        self.card = {'name': 'card', 'properties': {'device.bus_path': 'pci-0000:c1:00.6'},
                     'ports': {
                         '[Out] Speaker': {'name': '[Out] Speaker', 'type': 'Speaker',
                                           'availability': 'availability unknown'},
                         '[Out] Headphones': {'name': '[Out] Headphones', 'type': 'Headphones',
                                              'availability': 'not available'},
                         '[In] Headset': {'name': '[In] Headset', 'type': 'Headset',
                                          'availability': 'available'}}}
        self.cards = [self.card]
        self.virtual = {'name': 'effect', 'index': 20, 'properties': {
            'object.id': '30', 'filter.smart': 'true', 'monitor.channel-volumes': 'false',
            'filter.smart.target': json.dumps({'node.name': 'speaker'})}}
        self.streams = [{'index': 1, 'sink': 10, 'properties': {'node.name': 'effect_render'}},
                        {'index': 2, 'sink': 20, 'properties': {'node.name': 'Music'}},
                        {'index': 3, 'sink': 40, 'properties': {'node.name': 'Headset call'}}]
        self.sinks = [self.physical, self.virtual]
        self.router = DesktopAudio(self.work, 'effect', 'speaker')
        self.calls = []
        def pulse(*args):
            self.calls.append(args)
            if args == ('--format=json', 'list', 'sinks'):
                return json.dumps(self.sinks)
            if args == ('--format=json', 'list', 'sink-inputs'):
                return json.dumps(self.streams)
            if args == ('--format=json', 'list', 'cards'):
                return json.dumps(self.cards)
            self.fail('Routing must not change defaults, stream targets or device volume: ' + str(args))
        self.pulse = patch('desktop_audio.pulse', side_effect=pulse)
        self.pulse.start()
        self.addCleanup(self.pulse.stop)
        self.command = patch('desktop_audio.subprocess.run')
        self.run = self.command.start()
        self.addCleanup(self.command.stop)

    def preference(self, enabled):
        (self.work / 'preferences.json').write_text(json.dumps({'enabled': enabled}))

    def test_wineserver_found_outside_path(self):
        import desktop_audio
        from unittest import mock
        with mock.patch.object(desktop_audio.shutil, 'which', return_value=None), \
             mock.patch.object(desktop_audio.os, 'access', side_effect=lambda p, m: str(p) == '/usr/lib/x86_64-linux-gnu/wine/wineserver'):
            self.assertEqual(desktop_audio.wineserver(), '/usr/lib/x86_64-linux-gnu/wine/wineserver')
        with mock.patch.object(desktop_audio.shutil, 'which', return_value='/usr/bin/wineserver'):
            self.assertEqual(desktop_audio.wineserver(), '/usr/bin/wineserver')

    def test_speaker_filter_preserves_other_device_streams_and_volume(self):
        before = copy.deepcopy(self.streams)
        self.router.tick()
        self.router.tick()
        state = json.loads((self.work / 'desktop-state.json').read_text())
        self.assertTrue(state['active'])
        self.assertEqual(state['applications'], 1)
        self.assertEqual(state['volume'], 50)
        self.assertEqual(self.streams, before)
        self.assertEqual(self.run.call_count, 1)

    def test_switch_and_shutdown_only_change_filter_policy(self):
        self.router.tick()
        self.preference(False)
        self.streams[1]['sink'] = 10  # WirePlumber's bypass result
        self.router.tick()
        self.assertFalse(json.loads((self.work / 'desktop-state.json').read_text())['active'])
        self.preference(True)
        self.router.tick()
        self.router.close()
        self.router.close()
        values = [c.args[0][5] for c in self.run.call_args_list]
        self.assertEqual(values, ['false', 'true', 'false', 'true'])

    def test_uses_actual_stream_destination_not_system_default(self):
        self.streams[1]['sink'] = 40
        self.router.tick()
        self.assertFalse(json.loads((self.work / 'desktop-state.json').read_text())['active'])

    def test_paused_stream_is_not_reported_as_active_playback(self):
        self.streams[1]['corked'] = True
        self.router.tick()
        state = json.loads((self.work / 'desktop-state.json').read_text())
        self.assertFalse(state['active'])
        self.assertEqual(state['applications'], 0)
        self.streams[1]['corked'] = False
        self.router.tick()
        self.assertTrue(json.loads((self.work / 'desktop-state.json').read_text())['active'])

    def test_headphones_hdmi_and_bluetooth_never_receive_speaker_rendering(self):
        before = copy.deepcopy(self.streams)
        self.router.tick()
        for name, port in (('headphones', 'analog-output-headphones'),
                           ('hdmi', 'hdmi-output-0'), ('bluez_output.test', None)):
            other = copy.deepcopy(self.physical)
            other.update(name=name, index=40, active_port=port)
            self.sinks.append(other)
            self.streams[1]['sink'] = 40
            self.router.tick()
            state = json.loads((self.work / 'desktop-state.json').read_text())
            self.assertFalse(state['active'])
            self.assertEqual(self.streams[0], before[0])
            self.assertEqual(self.streams[2], before[2])
            self.sinks.remove(other)
        self.streams[0]['sink'] = 40
        with self.assertRaises(RuntimeError): self.router.tick()

    def test_enabled_filter_is_disabled_after_speaker_port_disappears(self):
        self.router.tick()
        self.physical['active_port'] = 'analog-output-headphones'
        with self.assertRaises(OutputUnavailable): self.router.tick()
        self.router.close()
        self.assertEqual([c.args[0][5] for c in self.run.call_args_list], ['false', 'true'])

    def test_speaker_removal_and_port_change_are_not_processing_targets(self):
        self.sinks.remove(self.physical)
        with self.assertRaises(OutputUnavailable): self.router.tick()
        self.sinks.append(self.physical)
        self.physical['active_port'] = '[Out] Headphones'
        with self.assertRaises(OutputUnavailable): self.router.tick()
        self.run.assert_not_called()

    def test_plugged_headphone_jack_stops_effects_even_when_speaker_port_stays_active(self):
        # ALSA auto-mute can move playback to the headphone pin while the sink
        # still reports [Out] Speaker and keeps the effects attached.
        self.card['ports']['[Out] Headphones']['availability'] = 'available'
        self.assertTrue(headphones_plugged(self.physical, self.cards))
        self.assertFalse(supported_speaker(self.physical, self.cards))
        with self.assertRaises(OutputUnavailable): self.router.tick()
        self.run.assert_not_called()
        self.card['ports']['[Out] Headphones']['availability'] = 'not available'
        self.router.tick()

    def test_headphone_port_list_and_card_index_fallback(self):
        self.physical['properties'].pop('device.bus_path')
        self.physical['properties']['alsa.card'] = '0'
        self.card['properties'] = {'api.alsa.card': '0'}
        self.card['ports'] = [{'name': 'analog-output-headphones', 'type': 'Headphones',
                               'availability': 'available'}]
        with self.assertRaises(OutputUnavailable): self.router.tick()
        self.run.assert_not_called()

    def test_output_headset_blocks_effects_but_input_headset_does_not(self):
        self.router.tick()
        self.card['ports']['[Out] Headset'] = {'type': 'Headset', 'availability': 'available'}
        with self.assertRaises(OutputUnavailable): self.router.tick()

    def test_headphone_jack_on_a_different_card_does_not_stop_effects(self):
        usb = {'name': 'usb', 'properties': {'device.bus_path': 'usb-0000:00:14.0-1'},
               'ports': {'[Out] Headphones': {'name': '[Out] Headphones', 'type': 'Headphones',
                                              'availability': 'available'}}}
        self.cards.append(usb)
        self.assertTrue(supported_speaker(self.physical, self.cards))
        self.router.tick()
        self.assertTrue(json.loads((self.work / 'desktop-state.json').read_text())['active'])

    def test_each_verified_hardware_keeps_its_own_device_settings(self):
        alc256 = {'name': 'speaker', 'active_port': '[Out] Speaker',
                  'properties': {'alsa.components': 'HDA:10ec0256,1d05e004,00100002'}}
        self.assertEqual(device_settings(alc256), '1D05E004_InternalSpeakers.nsx')
        self.assertTrue(supported_speaker(alc256, self.cards))
        alc256['active_port'] = '[Out] Headphones'
        self.assertFalse(supported_speaker(alc256, self.cards))
        alc257 = {'name': 'speaker', 'active_port': 'analog-output-speaker',
                  'properties': {'alsa.components': 'HDA:10ec0257,17aa3cb2,00100001 HDA:80862818,80860101,00100000',
                                 'device.bus_path': 'pci-0000:00:1f.3'}}
        lenovo_card = {'name': 'lenovo-card', 'properties': {'device.bus_path': 'pci-0000:00:1f.3'},
                       'ports': {
                           'analog-output-speaker': {'name': 'analog-output-speaker', 'type': 'Speaker',
                                                     'availability': 'availability unknown'},
                           'analog-output-headphones': {'name': 'analog-output-headphones', 'type': 'Headphones',
                                                        'availability': 'not available'}}}
        self.assertEqual(device_settings(alc257), '17AA3CB2_InternalSpeakers.nsx')
        ideapad = {'name': 'speaker', 'active_port': 'analog-output-speaker',
                   'properties': {'alsa.components': 'HDA:10ec0257,17aa38d4,00100001',
                                  'device.bus_path': 'pci-0000:00:1f.3'}}
        self.assertEqual(device_settings(ideapad), '17AA38D4_InternalSpeakers.nsx')
        from desktop_audio import runtime_files
        self.assertEqual(runtime_files(ideapad)[2], 'factory')
        self.assertTrue(supported_speaker(ideapad, [lenovo_card]))
        self.assertTrue(supported_speaker(alc257, [lenovo_card]))
        lenovo_card['ports']['analog-output-headphones']['availability'] = 'available'
        self.assertFalse(supported_speaker(alc257, [lenovo_card]))
        lenovo_card['ports']['analog-output-headphones']['availability'] = 'not available'
        alc257['active_port'] = 'analog-output-headphones'
        self.assertFalse(supported_speaker(alc257, [lenovo_card]))
        alc274 = {'name': 'speaker', 'active_port': '[Out] Speaker',
                  'properties': {'alsa.components': 'HDA:80862818,80860101,00100000 HDA:10ec0274,146213e1,00100004 cfg-dmics:2',
                                 'device.bus_path': 'pci-0000:00:1f.3-platform-skl_hda_dsp_generic'}}
        msi_card = {'name': 'msi-card', 'properties': {'device.bus_path': 'pci-0000:00:1f.3-platform-skl_hda_dsp_generic'},
                    'ports': {
                        '[Out] Speaker': {'name': '[Out] Speaker', 'type': 'Speaker',
                                          'availability': 'availability unknown'},
                        '[Out] Headphones': {'name': '[Out] Headphones', 'type': 'Headphones',
                                             'availability': 'not available'}}}
        self.assertEqual(device_settings(alc274), '146213E1_InternalSpeakers.nsx')
        self.assertTrue(supported_speaker(alc274, [msi_card]))
        msi_card['ports']['[Out] Headphones']['availability'] = 'available'
        self.assertFalse(supported_speaker(alc274, [msi_card]))
        msi_card['ports']['[Out] Headphones']['availability'] = 'not available'
        alc274['active_port'] = '[Out] Headphones'
        self.assertFalse(supported_speaker(alc274, [msi_card]))
        self.assertEqual(device_settings(self.physical), '1D05E022_Speakers.nsx')
        hdmi = {'active_port': '[Out] Speaker',
                'properties': {'alsa.components': 'HDA:1002aa01,00aa0100,00100900'}}
        self.assertIsNone(device_settings(hdmi))
        self.assertFalse(supported_speaker(hdmi, self.cards))

    def test_loq_15irx10_uses_ds575151_only_on_speakers(self):
        from desktop_audio import runtime_files
        sink = self.physical
        sink['properties']['alsa.components'] = 'HDA:10ec0257,17aa3dcb,00100001 HDA:80862818,80860101,00100000'
        sink['active_port'] = 'analog-output-speaker'
        jack = {'type': 'Headphones', 'availability': 'not available'}
        self.card['ports'] = {'analog-output-headphones': jack}
        self.assertTrue(supported_speaker(sink, self.cards))
        self.assertEqual(device_settings(sink), '17AA3DCB_InternalSpeakers.nsx')
        self.assertEqual(runtime_files(sink), ('vendor/NahimicAPO4.dll',
                         'vendor/NahimicAPO4API.dll', 'factory-17AA3DCB'))
        jack['availability'] = 'available'
        self.assertFalse(supported_speaker(sink, self.cards))
        jack['availability'] = 'not available'
        self.assertTrue(supported_speaker(sink, self.cards))
        for port in ('analog-output-headphones', 'hdmi-output-0', 'headset-output', None):
            sink['active_port'] = port
            self.assertFalse(supported_speaker(sink, self.cards))
        sink['active_port'] = 'analog-output-speaker'
        sink['properties']['alsa.components'] = 'HDA:10ec0257,17aa3cb2,00100001'
        self.assertEqual(runtime_files(sink)[2], 'factory')

    def test_canglong_m6dr55xx_uses_uniwill_factory(self):
        from desktop_audio import runtime_files
        sink = {'name': 'speaker', 'active_port': 'analog-output-speaker',
                'properties': {'alsa.components': 'HDA:14f11f87,1d05304a,00100100',
                               'device.bus_path': 'pci-0000:05:00.6'}}
        card = {'name': 'card', 'properties': {'device.bus_path': 'pci-0000:05:00.6'},
                'ports': {
                    'analog-output-speaker': {'name': 'analog-output-speaker', 'type': 'Speaker',
                                              'availability': 'availability unknown'},
                    'analog-output-headphones': {'name': 'analog-output-headphones', 'type': 'Headphones',
                                                 'availability': 'not available'}}}
        self.assertEqual(device_settings(sink), '1D05304A_1D05304AB5500100_Speakers.nsx')
        self.assertEqual(runtime_files(sink), ('vendor/NahimicAPO4.dll',
                         'vendor/NahimicAPO4API.dll', 'factory-uniwill'))
        self.assertTrue(supported_speaker(sink, [card]))
        card['ports']['analog-output-headphones']['availability'] = 'available'
        self.assertFalse(supported_speaker(sink, [card]))

    def test_invalid_target_properties_are_rejected(self):
        self.virtual['properties']['filter.smart.target'] = '{}'
        with self.assertRaises(RuntimeError): self.router.tick()
        self.run.assert_not_called()

    def test_wrong_renderer_target_is_reported(self):
        self.streams[0]['sink'] = 40
        with self.assertRaises(RuntimeError): self.router.tick()

    def test_headphones_connected_between_detection_and_launch(self):
        self.card['ports']['[Out] Headphones']['availability'] = 'available'
        command = ['run_local.py', '--target', 'speaker', '--settings', str(self.work),
                   '--exe', __file__, '--dll', __file__, '--state-reader', __file__]
        self.run.side_effect = lambda args, **kwargs: Mock(
            stdout=json.dumps(self.sinks if args[-1] == 'sinks' else self.cards))
        with patch('sys.argv', command), patch('run_local.subprocess.Popen') as start, self.assertRaises(OutputUnavailable):
            main()
        start.assert_not_called()
        self.assertEqual([call.args[0][-1] for call in self.run.call_args_list], ['sinks', 'cards'])

    def test_session_requires_same_device_even_when_node_name_is_reused(self):
        saved = {'settings_initialized': True, 'target': 'speaker', 'target_before': self.physical,
                 'original_dll_sha256': 'original'}
        validate_session(saved, self.physical, 'original')
        other = self.physical | {'properties': {'alsa.components': 'HDA:10ec0257,17aa3cb2,00100001'}}
        with self.assertRaises(ValueError):
            validate_session(saved, other, 'original')
        for field, value in (('settings_initialized', False), ('target', 'other'),
                             ('target_before', {}), ('original_dll_sha256', 'different')):
            with self.assertRaises(ValueError):
                validate_session(saved | {field: value}, self.physical, 'original')

    def test_startup_waits_for_renderer_but_runtime_loss_is_reported(self):
        self.streams.pop(0)
        self.assertFalse(self.router.tick(initializing=True))
        with self.assertRaises(RuntimeError): self.router.tick()

    def test_bypass_still_requires_both_capture_channels(self):
        graph = ('effect:monitor_FL\n  |-> effect_capture:input_FL\n'
                 'effect:monitor_FR\n  |-> effect_capture:input_FR\n')
        self.assertTrue(linked_channels(graph, 'effect', 'speaker', render=False))
        self.assertFalse(linked_channels(graph, 'effect', 'speaker'))
        self.assertFalse(linked_channels(graph.replace('input_FR', 'input_FL'),
                                         'effect', 'speaker', render=False))


class MsiLineOutTest(unittest.TestCase):
    def sink(self, port='analog-output-lineout', components='HDA:10ec1220,1462cc35,00100101'):
        return {'active_port': port, 'properties': {'alsa.components': components},
                'ports': [{'name': 'analog-output-headphones', 'type': 'Headphones',
                           'availability': 'not available'}]}

    def test_exact_lineout_uses_apo3_external_profile(self):
        from desktop_audio import runtime_files
        sink = self.sink()
        self.assertTrue(supported_speaker(sink, []))
        self.assertEqual(device_settings(sink), 'Generic_ExternalSpeakers.nsx')
        self.assertEqual(runtime_files(sink), ('vendor-apo3/NAHIMICV3apo.dll',
                         'vendor-apo3/NAHIMICV3NSControl.dll', 'factory-apo3'))

    def test_headphones_and_other_boards_are_excluded(self):
        self.assertFalse(supported_speaker(self.sink('analog-output-headphones'), []))
        self.assertFalse(supported_speaker(self.sink(components='HDA:10ec1220,1462cc36,00100101'), []))
        sink = self.sink()
        sink['ports'][0]['availability'] = 'available'
        self.assertFalse(supported_speaker(sink, []))


if __name__ == '__main__': unittest.main()
