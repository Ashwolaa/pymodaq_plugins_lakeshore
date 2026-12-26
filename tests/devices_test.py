"""The LakeShore 340 device, run on a fake serial port that answers as the instrument does"""
import importlib.util
import time

import numpy as np
import pytest

try:
    available = importlib.util.find_spec('pymodaq.devices') is not None
except (ModuleNotFoundError, SystemExit):  # pymodaq is missing, or exits for lack of a Qt backend
    available = False
if not available:
    pytest.skip('The Capabilities devices need a PyMoDAQ with pymodaq.devices',
                allow_module_level=True)

import serial
from qtpy import QtCore

from pymodaq.control_modules.devices.capabilities import Capabilities, apply_write
from pymodaq.control_modules.devices.declaration_check import check_device_class
from pymodaq.control_modules.devices.data_device import scalar_of
from pymodaq.control_modules.devices.device_thread import make_plugin_settings

from pymodaq_plugins_lakeshore.devices import lakeshore340
from pymodaq_plugins_lakeshore.devices.lakeshore340 import LakeShore340

KELVIN = {'A': 10.0, 'B': 20.0, 'C': 30.0, 'D': 40.0}


class FakeSerial(serial.SerialBase):
    """Input A follows the setpoint at once, the other inputs stay where they are"""
    identity = 'LSCI,MODEL340,0,0'
    cset_input = 'A'
    instances = []

    def __init__(self, *args, **kwargs):
        super().__init__()
        self.kelvin = dict(KELVIN)
        self.setpoint = 10.0
        self.range = 0
        self.cset = [self.cset_input, '1', '1', '0']
        self.sent = []
        self.times = []
        self._answer = b''
        self.is_open = True
        FakeSerial.instances.append(self)

    def open(self):
        self.is_open = True

    def close(self):
        self.is_open = False

    def flush(self):
        pass

    def reset_input_buffer(self):
        self._answer = b''

    @property
    def in_waiting(self):
        return len(self._answer)

    def write(self, data):
        command = data.decode().strip()
        self.sent.append(command)
        self.times.append(time.monotonic())
        head, _, argument = command.partition(' ')
        answer = None
        if head == '*IDN?':
            answer = self.identity
        elif head == 'KRDG?':
            answer = self.kelvin[argument]
        elif head == 'CRDG?':
            answer = self.kelvin[argument] - 273.15
        elif head == 'SRDG?':
            answer = self.kelvin[argument] / 100
        elif head == 'HTR?':
            answer = 12.5
        elif head == 'SETP?':
            answer = self.setpoint
        elif head == 'SETP':
            self.setpoint = self.kelvin['A'] = float(argument.split(',')[1])
        elif head == 'CSET?':
            answer = ','.join(self.cset)
        elif head == 'CSET':
            self.cset = argument.split(',')[1:]
        elif head == 'RANGE?':
            answer = self.range
        elif head == 'RANGE':
            self.range = int(argument)
        if answer is not None:
            self._answer = f'{answer}\r\n'.encode()
        return len(data)

    def read(self, size=1):
        chunk, self._answer = self._answer[:size], self._answer[size:]
        return chunk


@pytest.fixture(autouse=True)
def fake_serial(monkeypatch):
    FakeSerial.instances = []
    monkeypatch.setattr(lakeshore340.serial, 'Serial', FakeSerial)


@pytest.fixture
def device():
    device = LakeShore340()
    settings = make_plugin_settings(LakeShore340)
    device.open(settings)
    device.settings = settings
    yield device
    device.close()


def write(device, name, value):
    return apply_write(device, Capabilities.from_device(LakeShore340), name, value, device.settings)


def read(device, name):
    return scalar_of(device.read([name])[name])


def test_the_favourite_ports_come_first(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(lakeshore340, 'config', {'com_ports': ['/dev/lakeshore340', 'COM5']})
    monkeypatch.setattr(lakeshore340, 'comports',
                        lambda: [SimpleNamespace(device='COM1'), SimpleNamespace(device='COM5')])
    assert lakeshore340._ports() == ['/dev/lakeshore340', 'COM5', 'COM1']


def test_declarations():
    check_device_class(LakeShore340)
    caps = Capabilities.from_device(LakeShore340)
    assert {c.name for c in caps.controls} == {'setpoint', 'heater_range', 'control_input'}
    assert caps.control('setpoint').readback == 'setpoint_readback'
    assert set(caps.control('setpoint').actions) == {'stop'}


def test_inputs(device):
    assert [read(device, f'temperature_{channel}') for channel in 'ABCD'] == [10, 20, 30, 40]


@pytest.mark.parametrize('choice, value, units', [('kelvin', 30, 'K'), ('celsius', -243.15, '°C'),
                                                  ('sensor', 0.3, '')])
def test_output_units(device, choice, value, units):
    device.settings.child('output_units').setValue(choice)
    data = device.read(['temperature_C'])['temperature_C']
    assert data.value() == pytest.approx(value)
    assert data.units == units or (choice == 'celsius' and data.units == 'degC')
    assert read(device, 'setpoint_readback') == 10  # stays in kelvin


def test_all_temperatures_in_one_reading(device):
    fake = FakeSerial.instances[0]
    fake.sent.clear()
    data = device.read(['temperatures', 'temperature_B'])['temperatures']
    assert data.labels == ['input_A', 'input_B', 'input_C', 'input_D']
    assert [array[0] for array in data.data] == [10, 20, 30, 40]
    assert data.units == 'K'
    assert fake.sent == ['KRDG? A', 'KRDG? B', 'KRDG? C', 'KRDG? D']


def test_commands_are_spaced(device):
    fake = FakeSerial.instances[0]
    device.read(['temperatures'])
    write(device, 'setpoint', 50)
    device.read(['setpoint_readback'])
    assert min(np.diff(fake.times)) >= lakeshore340.COMMAND_GAP_S


def test_an_unanswered_query_is_an_error_not_a_value(device):
    FakeSerial.instances[0].kelvin['A'] = ''
    with pytest.raises(ConnectionError, match='did not answer'):
        device.read(['setpoint_readback'])


def test_only_the_ticked_inputs_are_read(device):
    fake = FakeSerial.instances[0]
    for channel in 'BD':
        device.settings.child('plotted', f'input_{channel}').setValue(False)
    fake.sent.clear()
    data = device.read(['temperatures'])['temperatures']
    assert data.labels == ['input_A', 'input_C']
    assert fake.sent == ['KRDG? A', 'KRDG? C']
    for channel in 'AC':
        device.settings.child('plotted', f'input_{channel}').setValue(False)
    with pytest.raises(ValueError, match='No input is ticked'):
        device.read(['temperatures'])


@pytest.mark.parametrize('layout, expected', [
    ('combined', {'temperatures'}),
    ('separate', {f'temperature_{channel}' for channel in 'ABCD'})])
def test_temperature_layout(monkeypatch, layout, expected):
    import pymodaq_plugins_lakeshore as package
    monkeypatch.setattr(package, 'config', {'com_ports': [], 'temperature_layout': layout})
    try:
        module = importlib.reload(lakeshore340)
        names = {q.name for q in Capabilities.from_device(module.LakeShore340).measurements}
        assert {name for name in names if name.startswith('temperature')} == expected
    finally:
        monkeypatch.undo()
        importlib.reload(lakeshore340)


def test_the_readback_follows_the_control_input(device):
    assert read(device, 'setpoint_readback') == 10
    write(device, 'control_input', 'B')
    assert FakeSerial.instances[0].cset == ['B', '1', '1', '0']  # the other loop parameters are kept
    assert read(device, 'setpoint_readback') == 20


def test_the_control_input_is_read_from_the_instrument_at_connection(monkeypatch):
    monkeypatch.setattr(FakeSerial, 'cset_input', 'D')
    settings = make_plugin_settings(LakeShore340)
    device = LakeShore340()
    device.open(settings)
    try:
        assert settings['control_input'] == 'D'
        assert not [sent for sent in FakeSerial.instances[0].sent if sent.startswith('CSET ')]  # not written back
        device.settings = settings
        assert read(device, 'setpoint_readback') == 40
    finally:
        device.close()


def test_the_control_input_is_a_setting(device):
    assert device.settings['control_input'] == 'A'
    write(device, 'control_input', 'B')
    assert device.settings['control_input'] == 'B'


def test_the_readback_and_its_temperature_are_one_query(device):
    fake = FakeSerial.instances[0]
    fake.sent.clear()
    device.read(['temperature_A', 'setpoint_readback'])
    assert fake.sent == ['KRDG? A']


def get(device, name):
    caps = Capabilities.from_device(LakeShore340)
    return next(q for q in caps.measurements + caps.controls if q.name == name).get(device)


def test_writes(device):
    fake = FakeSerial.instances[0]
    write(device, 'setpoint', 55)
    write(device, 'heater_range', '4 W')
    assert fake.setpoint == 55
    assert 'RANGE 4' in fake.sent
    assert get(device, 'heater_range') == '4 W'
    assert get(device, 'setpoint') == 55
    assert get(device, 'heater_output') == 12.5


def test_the_heater_loop_is_declared_by_the_driver():
    caps = Capabilities.from_device(LakeShore340)
    assert caps.control('heater_range').values == list(lakeshore340.HEATER_RANGES)
    assert 'setpoint' in caps.control('setpoint').docs
    assert (caps.control('setpoint').lo, caps.control('setpoint').units) == (0, 'K')


def test_an_unanswered_setpoint_query_is_an_error_not_a_value(device):
    FakeSerial.instances[0].setpoint = ''
    with pytest.raises(ValueError, match='not a number'):
        get(device, 'setpoint')


def test_stop(device):
    fake = FakeSerial.instances[0]
    write(device, 'control_input', 'B')
    actions = Capabilities.from_device(LakeShore340).control('setpoint').actions
    assert actions['stop'].callback(device) == 20
    assert fake.setpoint == 20


def test_the_setpoint_is_read_from_the_instrument(device):
    FakeSerial.instances[0].setpoint = 42  # changed on the front panel
    assert get(device, 'setpoint') == 42


def test_the_control_input_is_limited_to_A_and_B(device):
    assert Capabilities.from_device(LakeShore340).control('control_input').values == ['A', 'B']
    with pytest.raises(ValueError):
        write(device, 'control_input', 'C')


def test_a_silent_instrument_does_not_open_and_frees_the_port(monkeypatch):
    monkeypatch.setattr(FakeSerial, 'identity', '')
    device = LakeShore340()
    with pytest.raises(ConnectionError):
        device.open(make_plugin_settings(LakeShore340))
    device.close()  # as PyMoDAQ does when open() fails
    assert not FakeSerial.instances[0].is_open


def test_through_the_device_thread(qtbot):
    """As the Dashboard drives it: one device thread, a Controller, a settling write"""
    from pymodaq.control_modules.devices.device_registry import DeviceKey, DeviceRegistry

    registry = DeviceRegistry()
    try:
        controller = registry.attach(DeviceKey(hardware_class=LakeShore340, controller_id=0), LakeShore340)
        QtCore.QMetaObject.invokeMethod(controller.thread, 'ini_hardware',  # on the device thread, as the GUI does
                                        QtCore.Qt.ConnectionType.QueuedConnection)
        qtbot.waitUntil(lambda: controller.connected, timeout=3000)
        with qtbot.waitSignal(controller.settled, timeout=3000):
            controller.setpoint = 77.0
        with qtbot.waitSignal(controller.written, timeout=3000):
            controller.heater_range = '40 mW'

        readings = {}
        names = ['temperatures', 'heater_output', 'setpoint', 'heater_range']
        with qtbot.waitSignal(controller.step_done, timeout=3000):
            controller.read_step(names, lambda data, missing: readings.update(data))
        assert readings.pop('heater_range') == '40 mW'  # a plain string, as the selector shows it
        assert {name: scalar_of(data) for name, data in readings.items()} == {
            'temperatures': 77, 'heater_output': 12.5, 'setpoint': 77}

        with qtbot.waitSignal(controller.action_done, timeout=3000):
            controller.stop('setpoint')
    finally:
        registry.close_all()
