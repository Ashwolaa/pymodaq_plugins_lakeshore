from pathlib import Path
from .utils import Config
from pymodaq_utils.utils import get_version, PackageNotFoundError
from pymodaq_utils.logger import set_logger, get_module_name

config = Config()
try:
    __version__ = get_version(__package__)
except PackageNotFoundError:
    __version__ = '0.0.0dev'


from serial.tools.list_ports import comports
COM_ports = [comport.name for comport in comports()]
if 'COM5' in COM_ports:  # offer COM5 first when the computer has it
    COM_ports.insert(0, COM_ports.pop(COM_ports.index('COM5')))
config["com_ports"] = COM_ports

config.save()