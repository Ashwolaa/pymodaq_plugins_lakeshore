pymodaq_plugins_lakeshore
#########################

.. image:: https://img.shields.io/pypi/v/pymodaq_plugins_lakeshore.svg
   :target: https://pypi.org/project/pymodaq_plugins_lakeshore/
   :alt: Latest Version

.. image:: https://readthedocs.org/projects/pymodaq/badge/?version=latest
   :target: https://pymodaq.readthedocs.io/en/stable/?badge=latest
   :alt: Documentation Status

.. image:: https://github.com/Ashwolaa/pymodaq_plugins_lakeshore/actions/workflows/Test.yml/badge.svg
    :target: https://github.com/Ashwolaa/pymodaq_plugins_lakeshore/actions/workflows/Test.yml


PyMoDAQ plugin for LakeShore temperature controllers (Model 340).

Uses `pymeasure <https://pymeasure.readthedocs.io/>`_ as the hardware communication backend.


Authors
=======

* Ashwolaa


Instruments
===========

Below is the list of instruments included in this plugin

Devices
+++++++

Capabilities devices, declared in the ``[tool.pymodaq.devices]`` table of ``pyproject.toml``
(they need a PyMoDAQ with ``pymodaq.devices``):

* **lakeshore340** (``LakeShore340``) LakeShore 340 temperature controller:

  * ``temperatures``: the inputs ticked in the ``Inputs in temperatures`` settings, on one graph; or,
    with ``temperature_layout = 'separate'`` in the configuration file, ``temperature_A`` to
    ``temperature_D`` instead (restart PyMoDAQ after changing it). Read in the unit of the
    ``Output units`` setting: kelvin, celsius or sensor (the raw signal, V or Ω)
  * ``heater_output``: heater output of loop 1, in percent
  * ``setpoint``: setpoint of loop 1, in kelvin, settling on the temperature of ``control_input``, with
    *Stop* (hold the present temperature). The loop must be
    configured in kelvin on the instrument
  * ``control_input``: the input loop 1 regulates on (A or B). Also the ``Control input`` setting, read from
    the instrument at connection and written to it when changed
  * ``heater_range``: off, 4 mW, 40 mW, 400 mW, 4 W or 40 W


The ``COM`` setting lists the favourite ports of the plugin's configuration file (``config_lakeshore.toml``)
first and preselects the first one::

    com_ports = ['/dev/lakeshore340']


Installation instructions
=========================

* PyMoDAQ >= 5.4 (with ``pymodaq.devices``)
* Install the plugin from its sources: ``pip install -e .`` (run it again after editing the devices table)
* While ``pymodaq.devices`` is unreleased, use ``pip install --no-build-isolation -e .`` in an environment
  holding your PyMoDAQ (with ``hatchling``, ``hatch-vcs``, ``toml`` and ``editables``): otherwise pip builds
  with the released ``pymodaq_utils``, which ignores the devices table
* Dependencies: ``pymeasure``, ``pyserial``
