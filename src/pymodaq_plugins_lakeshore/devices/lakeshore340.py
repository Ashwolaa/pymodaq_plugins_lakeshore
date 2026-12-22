"""The Lake Shore 340 temperature controller, as a Capabilities device.

One class replaces the former actuator and 0D viewer pair: the temperatures and the heater output are
measurements, the setpoint and the heater range are controls. Both sides used to share the serial port
through a master/slave controller; PyMoDAQ now opens one device and every consumer goes through it.

Needs PyMoDAQ with ``pymodaq.devices``.
"""
import time

import numpy as np
import serial
from serial.tools.list_ports import comports

from pymeasure.adapters import SerialAdapter
from pymeasure.instruments import Instrument
from pymeasure.instruments.generic_types import SCPIUnknownMixin
from pymeasure.instruments.lakeshore.lakeshore_base import LakeShoreTemperatureChannel, \
    LakeShoreHeaterChannel
from pymeasure.instruments.validators import strict_discrete_set

from pymodaq.devices import control, measurement
from pymodaq_data.data import DataRaw

from pymodaq_plugins_lakeshore import config

INPUTS = ('A', 'B', 'C', 'D')
CONTROL_INPUTS = ('A', 'B')  # the inputs CSET accepts for a control loop
OUTPUT_UNITS = {'kelvin': 'K', 'celsius': 'degC', 'sensor': ''}  # choice -> units of its readings
COMMAND_GAP_S = 0.05  # the manual advises 50 ms between commands, or the instrument is overloaded
HEATER_RANGES = {'off': 0, '4 mW': 1, '40 mW': 2, '400 mW': 3, '4 W': 4, '40 W': 5}
TEMPERATURE_LAYOUTS = ('combined', 'separate')  # one quantity for all the inputs, or one each
SETTLE_TIMEOUT_S = 600  # a temperature takes far longer to settle than PyMoDAQ's default allows


# ── Driver ───────────────────────────────────────────────────────────────────


class LakeShore340HeaterChannel(LakeShoreHeaterChannel):
    """Heater channel for the LakeShore 340, overriding the range command.

    The 340 uses a global RANGE command (no channel id) with values 0-5.
    """
    heater_range = Instrument.control(
        'RANGE?',
        'RANGE %i',
        """String property controlling heater range (off, 1-5).""",
        validator=strict_discrete_set,
        values=HEATER_RANGES,
        map_values=True,
    )

    output = Instrument.measurement(
        'HTR?',
        """Float property measuring the heater output, in percent.""",
    )


class PacedSerialAdapter(SerialAdapter):
    """A serial adapter leaving the instrument ``COMMAND_GAP_S`` between two commands."""
    _last_traffic = 0.0

    def write(self, command):
        time.sleep(max(0.0, self._last_traffic + COMMAND_GAP_S - time.monotonic()))
        self.connection.reset_input_buffer()  # a late reply must not answer this command
        super().write(command)
        self.connection.flush()
        self._last_traffic = time.monotonic()

    def read(self, **kwargs):
        reply = super().read(**kwargs)
        self._last_traffic = time.monotonic()
        return reply


def _number(value, what: str) -> float:
    """*value* as the number the instrument was asked for; an unanswered query gives an empty string."""
    if isinstance(value, str):
        raise ConnectionError(f'The LakeShore 340 did not answer with {what}: {value!r}')
    return float(value)


class LakeShore340Driver(SCPIUnknownMixin, Instrument):
    """The pymeasure driver: four inputs (A, B, C, D) and the heater loop 1, over RS-232."""
    input_A = Instrument.ChannelCreator(LakeShoreTemperatureChannel, 'A')
    input_B = Instrument.ChannelCreator(LakeShoreTemperatureChannel, 'B')
    input_C = Instrument.ChannelCreator(LakeShoreTemperatureChannel, 'C')
    input_D = Instrument.ChannelCreator(LakeShoreTemperatureChannel, 'D')
    output_1 = Instrument.ChannelCreator(LakeShore340HeaterChannel, 1)

    def __init__(self, port, name="Lakeshore Model 340 Temperature Controller", **kwargs):
        port = serial.Serial(port=port, baudrate=9600, dsrdtr=True, bytesize=serial.SEVENBITS,
                             parity=serial.PARITY_ODD, stopbits=serial.STOPBITS_ONE, timeout=1)
        adapter = PacedSerialAdapter(port, write_termination='\r\n', read_termination='\r\n')
        super().__init__(adapter, name, **kwargs)

    @property
    def loop_input(self) -> str:
        """The input the control loop 1 regulates on."""
        return self.ask('CSET? 1').strip().split(',')[0].strip()

    @loop_input.setter
    def loop_input(self, channel: str):
        # CSET? answers <input>,<units>,<off/on>,<powerup enable>: only the input is changed
        others = [field.strip() for field in self.ask('CSET? 1').strip().split(',')[1:]]
        self.write(','.join(['CSET 1', channel, *others]))

    def close(self):
        self.adapter.close()


# ── Device ───────────────────────────────────────────────────────────────────


def _ports() -> list[str]:
    """The favourite ports of the configuration (``com_ports``), then the other ports of this computer.

    A favourite is listed even if it is not detected, such as a udev link like /dev/lakeshore340.
    """
    return list(dict.fromkeys([*config['com_ports'], *(port.device for port in comports())]))


def _temperature_layout() -> str:
    """The configuration's ``temperature_layout``, read when the device class is declared."""
    layout = config['temperature_layout']
    if layout not in TEMPERATURE_LAYOUTS:
        raise ValueError(f'temperature_layout must be one of {TEMPERATURE_LAYOUTS}, not {layout!r}')
    return layout


def _temperature(channel: str):
    # no declared units: they follow the output_units setting, so each reading carries its own
    return measurement(label=f'Temperature {channel}')


class LakeShore340:
    """The inputs A to D, read in the ``output_units`` setting, and the heater loop 1.

    The setpoint settles on the temperature of the input the loop regulates on, ``control_input``.
    """

    _ports_found = _ports()

    params = [
        {'title': 'COM', 'name': 'com_port', 'type': 'list', 'limits': _ports_found,
         'value': _ports_found[0] if _ports_found else '', 'connection': True},
        {'title': 'Output units', 'name': 'output_units', 'type': 'list', 'limits': list(OUTPUT_UNITS),
         'value': 'kelvin', 'tip': 'What the temperatures are read in; sensor is the raw signal (V or Ω)'},
        {'title': 'Control input', 'name': 'control_input', 'type': 'list', 'limits': list(CONTROL_INPUTS),
         'value': CONTROL_INPUTS[0], 'tip': 'The input loop 1 regulates on; read from the instrument at connection'},
        {'title': 'Inputs in temperatures', 'name': 'plotted', 'type': 'group', 'children': [
            {'title': f'Input {channel}', 'name': f'input_{channel}', 'type': 'bool', 'value': True}
            for channel in INPUTS]},
    ]

    # Which of these are declared follows the configuration's temperature_layout, so a change needs a
    # restart: PyMoDAQ builds its rows from the class, before the device opens
    if _temperature_layout() == 'combined':
        temperatures = measurement(label='Temperatures')  # the ticked inputs, on one graph
    else:
        temperature_A = _temperature('A')
        temperature_B = _temperature('B')
        temperature_C = _temperature('C')
        temperature_D = _temperature('D')

    heater_output = measurement(units='%', label='Heater output', get='_read_heater_output')

    setpoint = control(units='K', lo=0, epsilon=0.05, label='Setpoint', readback=True,
                       settle_timeout=SETTLE_TIMEOUT_S, get='_read_setpoint', set='_write_setpoint',
                       stop=lambda device: device._stop())
    heater_range = control(values=list(HEATER_RANGES), label='Heater range',
                           get='_read_heater_range', set='_write_heater_range')
    control_input = control(setting='control_input', label='Control input')

    controller: LakeShore340Driver

    def open(self, settings):
        self._settings = settings
        self.controller = LakeShore340Driver(settings['com_port'])
        try:
            if not self.controller.ask('*IDN?'):
                raise ConnectionError(f"No answer from a LakeShore 340 on {settings['com_port']}")
        except Exception:
            self.controller.close()  # PyMoDAQ does not call close() when open() fails
            raise
        # the instrument's own choice: set here, so that commit_settings does not write it back
        settings.child('control_input').setValue(self.controller.loop_input)

    def commit_settings(self, param):
        if param.name() == 'control_input':
            self.controller.loop_input = param.value()

    def close(self):
        self.controller.close()

    def read(self, names=None, fresh=True):
        readings = _Readings()
        queried = {}  # quantities asking for the same value share one query to the instrument

        def query(channel: str, unit: str):
            if (channel, unit) not in queried:
                value = getattr(getattr(self.controller, f'input_{channel}'), unit)
                queried[channel, unit] = _number(value, f'the {unit} reading of input {channel}')
            return np.array([queried[channel, unit]])

        for name in names or []:
            if name == 'setpoint_readback':  # always in kelvin, as the setpoint
                readings[name] = query(self._settings['control_input'], 'kelvin')
                continue
            unit = self._settings['output_units']
            if name == 'temperatures':
                channels = [channel for channel in INPUTS if self._settings['plotted', f'input_{channel}']]
                if not channels:
                    raise ValueError('No input is ticked in the "Inputs in temperatures" settings')
            else:
                channels = (name.rsplit('_', 1)[1],)
            readings[name] = DataRaw(name, data=[query(channel, unit) for channel in channels],
                                     units=OUTPUT_UNITS[unit],
                                     labels=[f'input_{channel}' for channel in channels])
        return readings

    def _read_heater_output(self):
        return np.array([_number(self.controller.output_1.output, 'the heater output')])

    def _read_setpoint(self) -> float:
        # a number, not an array: PyMoDAQ's value box ignores an array, and would show 0 at connection
        return _number(self.controller.output_1.setpoint, 'the setpoint')

    def _write_setpoint(self, value):
        self.controller.output_1.setpoint = float(value)

    def _read_heater_range(self):
        return np.array([self.controller.output_1.heater_range])

    def _write_heater_range(self, value):
        self.controller.output_1.heater_range = value

    def _stop(self) -> float:
        """Hold the present temperature: it becomes the setpoint."""
        temperature = float(self.read(['setpoint_readback']).get_data_from_name('setpoint_readback')[0])
        self._write_setpoint(temperature)
        return temperature


class _Readings(dict):
    """What ``read()`` returns: the data of each requested quantity, looked up like a DataToExport."""

    def get_data_from_name(self, name):
        return self[name]


if __name__ == '__main__':  # open the device on its own, in PyMoDAQ's device window
    from pymodaq_gui.utils.utils import mkQApp
    from pymodaq.control_modules.devices.device_registry import DeviceKey
    from pymodaq.control_modules.devices.gui.device_window import DeviceWindow
    # the class as installed, not this script's own copy of it: the one the Dashboard knows
    from pymodaq_plugins_lakeshore.devices.lakeshore340 import LakeShore340

    app = mkQApp('LakeShore 340')
    window = DeviceWindow(DeviceKey(hardware_class=LakeShore340, controller_id=0), LakeShore340)
    window.show()
    app.exec()
