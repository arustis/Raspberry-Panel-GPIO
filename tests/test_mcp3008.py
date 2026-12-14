import unittest
from unittest.mock import Mock, patch
import sys
from types import SimpleNamespace

from gpio_hardware import HardwareBackend, DemoBackend, adc_voltage, read_mcp3008
from panel_gpios import GPIOPanel, RED, GRAY


class MCP3008Tests(unittest.TestCase):
    def test_nominal_conversion(self):
        self.assertEqual(adc_voltage(0), 0)
        self.assertAlmostEqual(adc_voltage(512), 7.819148936)
        self.assertAlmostEqual(adc_voltage(1023), 15.623026097)
        for raw in (-1, 1024):
            with self.assertRaises(ValueError):
                adc_voltage(raw)

    def test_single_ended_commands_and_decode(self):
        spi = Mock()
        spi.xfer2.side_effect = [[0, 2, 0], [0, 3, 255]]
        self.assertEqual(read_mcp3008(spi, 0), 512)
        self.assertEqual(read_mcp3008(spi, 1), 1023)
        self.assertEqual([call.args[0] for call in spi.xfer2.call_args_list],
                         [[1, 128, 0], [1, 144, 0]])
        for channel in range(2, 8):
            with self.assertRaises(ValueError):
                read_mcp3008(spi, channel)
        self.assertEqual(spi.xfer2.call_count, 2)

    def test_channel_failure_and_recovery(self):
        backend = HardwareBackend()
        backend.spi = Mock()
        backend.spi.xfer2.side_effect = [OSError('SPI falló'), [0, 1, 0]]
        state = backend.snapshot()
        self.assertEqual(state['adc'], {0: None, 1: 256})
        self.assertIn('MCP3008 CH0', state['errors'])
        backend.spi.xfer2.side_effect = [[0, 0, 0], [0, 3, 255]]
        state = backend.snapshot()
        self.assertEqual(state['adc'], {0: 0, 1: 1023})
        self.assertNotIn('MCP3008 CH0', state['errors'])
        backend.spi.xfer2.side_effect = None
        backend.spi.xfer2.return_value = []
        self.assertEqual(backend.snapshot()['adc'], {0: None, 1: None})

    def test_spi_lifecycle_and_failed_open(self):
        spi = Mock()
        spi.xfer2.return_value = [0, 0, 0]
        backend = HardwareBackend()
        with patch.dict(sys.modules, {'spidev': SimpleNamespace(SpiDev=lambda: spi), 'smbus2': None}), \
                patch('gpio_hardware.get_raspberry_gpio', side_effect=RuntimeError('Sin GPIO')):
            state = backend.connect()
            spi.open.assert_called_once_with(0, 0)
            self.assertEqual((spi.mode, spi.max_speed_hz), (0, 100000))
            self.assertEqual(state['adc'], {0: 0, 1: 0})
            backend.reconnect()
            self.assertEqual(spi.open.call_count, 2)
            backend.close()
            self.assertIsNone(backend.spi)
            self.assertEqual(spi.close.call_count, 2)
            spi.open.side_effect = OSError('No SPI')
            state = backend.connect()
            self.assertEqual(state['adc'], {0: None, 1: None})
            self.assertIn('SPI0', state['errors'])
            self.assertIsNone(backend.spi)

    def test_demo_channels(self):
        backend = DemoBackend()
        self.assertEqual(set(backend.snapshot()['adc']), {0, 1})
        backend.adc[0] = 1023
        self.assertEqual(backend.snapshot()['adc'][0], 1023)

    def test_display_saturation_and_clear_stale_readings(self):
        panel = GPIOPanel.__new__(GPIOPanel)
        panel.adc_labels = {0: Mock(), 1: Mock()}
        panel.render_adc({0: 1023, 1: 512})
        shown = panel.adc_labels[0].configure.call_args.kwargs
        self.assertIn('15.62 V', shown['text'])
        self.assertIn('SATURACIÓN', shown['text'])
        self.assertEqual(shown['foreground'], RED)
        panel.render_adc({0: None, 1: 0})
        self.assertEqual(panel.adc_labels[0].configure.call_args.kwargs,
                         {'text': 'SIN LECTURA', 'foreground': GRAY})
        self.assertIn('0.00 V', panel.adc_labels[1].configure.call_args.kwargs['text'])


if __name__ == '__main__':
    unittest.main()
