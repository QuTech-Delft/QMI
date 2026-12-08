"""
Instrument driver for the Tektronix 4, 5 and 6 Series MSO (mixed signal oscilloscopes), e.g. MSO44/46, MSO54/56/58
and MSO64. These instruments share the same programmatic interface.

The recommended way to connect is over LAN using the HiSLIP protocol, with the transport descriptor
"hislip:<ip_address>". The instrument also supports VXI-11 ("vxi11:<ip_address>"), and a raw socket server
("tcp:<ip_address>:<port>") if it is enabled on the instrument.

On opening, the driver switches off command headers in query responses (`HEADer OFF`), so that responses contain
only the values, and switches on long-form keywords (`VERBose ON`). The methods that return several settings at once
(`get_channel_settings()`, `get_horizontal_settings()`, `get_data_settings()`, `get_waveform_preamble()` and
`get_waveform_data()`) temporarily switch headers on, so that each value in the response can be identified by its
header instead of by its position. Waveform data is read with `CURVe?`, using the data source, encoding, width and start/stop points
set with the `set_data_*` methods. `get_waveform()` is a convenience method that also converts the raw data to
time and voltage values using the waveform preamble (`WFMOutpre`).
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import NamedTuple, TypeVar

import numpy as np

from qmi.core.context import QMI_Context
from qmi.core.exceptions import QMI_InstrumentException, QMI_UsageException
from qmi.core.instrument import QMI_Instrument, QMI_InstrumentIdentification
from qmi.core.rpc import rpc_method
from qmi.core.scpi_protocol import ScpiProtocol
from qmi.core.transport import create_transport

# Global variable holding the logger for this module.
_logger = logging.getLogger(__name__)


class Coupling(StrEnum):
    """Input coupling of an analog channel."""

    AC = "AC"
    DC = "DC"
    DCREJECT = "DCREJect"


class DataEncoding(StrEnum):
    """Encoding of the waveform data returned by `CURVe?`.

    RI/RP are signed/unsigned (positive) integers with the most significant byte first (big-endian). SRI/SRP are the
    same, but with the least significant byte first (little-endian). ASCII returns comma-separated integers.
    """

    ASCII = "ASCii"
    RIBINARY = "RIBinary"
    RPBINARY = "RPBinary"
    SRIBINARY = "SRIbinary"
    SRPBINARY = "SRPbinary"


class HorizontalMode(StrEnum):
    """Horizontal mode of the instrument.

    In AUTO mode, the instrument sets the sample rate and record length from the horizontal scale. In MANUAL mode,
    the sample rate and record length can be set directly.
    """

    AUTO = "AUTO"
    MANUAL = "MANual"


class StopAfter(StrEnum):
    """When acquisition stops after it is started with `run()`.

    RUNSTOP: Acquire continuously, until stopped with `stop()`.
    SEQUENCE: Acquire a single sequence (a single waveform record, or as many as needed for averaging or
              envelope modes), then stop.
    """

    RUNSTOP = "RUNSTop"
    SEQUENCE = "SEQuence"


_EnumT = TypeVar("_EnumT", bound=StrEnum)


class VoltageScaling(NamedTuple):
    """Factors to convert raw waveform data points to voltage: `volts = (raw - yoff) * ymult + yzero`.

    Attributes:
        ymult: Vertical scale factor per raw digitizing level (`WFMOutpre:YMUlt`).
        yoff:  Vertical position, in raw digitizing levels (`WFMOutpre:YOFf`).
        yzero: Vertical offset, in volts (`WFMOutpre:YZEro`).
    """

    ymult: float
    yoff: float
    yzero: float


@dataclass(frozen=True)
class ChannelSettings:
    """Vertical settings of an analog channel, as returned by `CH<x>?`.

    Attributes:
        scale:       Vertical scale in volts per division.
        position:    Vertical position in divisions.
        offset:      Vertical offset in volts.
        coupling:    Input coupling.
        bandwidth:   Bandwidth limit in Hz, or None if not reported.
        termination: Input termination in ohms, or None if not reported.
        deskew:      Deskew time in seconds, or None if not reported.
        label:       Channel label, or None if not reported.
    """

    scale: float
    position: float
    offset: float
    coupling: Coupling
    bandwidth: float | None
    termination: float | None
    deskew: float | None
    label: str | None


@dataclass(frozen=True)
class HorizontalSettings:
    """Horizontal settings, as returned by `HORizontal?`.

    Attributes:
        mode:          Horizontal mode.
        scale:         Horizontal scale in seconds per division.
        record_length: Record length in points.
        sample_rate:   Sample rate in samples per second.
        position:      Horizontal position in percent of the record, or None if not reported.
        delay_mode:    Whether horizontal delay is on, or None if not reported.
        delay_time:    Horizontal delay time in seconds, or None if not reported.
    """

    mode: HorizontalMode
    scale: float
    record_length: int
    sample_rate: float
    position: float | None
    delay_mode: bool | None
    delay_time: float | None


@dataclass(frozen=True)
class DataSettings:
    """Waveform data transfer settings, as returned by `DATa?`.

    Attributes:
        source:   Data source, e.g. "CH1".
        encoding: Data encoding.
        width:    Number of bytes per point for binary encodings.
        start:    First point of the record that is transferred, counting from 1.
        stop:     Last point of the record that is transferred.
    """

    source: str
    encoding: DataEncoding
    width: int
    start: int
    stop: int


@dataclass(frozen=True)
class WaveformPreamble:
    """Waveform output preamble, as returned by `WFMOutpre?`. It describes the waveform data that `CURVe?` returns
    for the current data settings.

    Attributes:
        byte_nr:          Number of bytes per point.
        bit_nr:           Number of bits per point, or None if not reported.
        encoding:         "ASCII" or "BINARY".
        binary_format:    "RI" (signed integer), "RP" (unsigned integer) or "FP" (floating point).
        byte_order:       "MSB" (most significant byte first) or "LSB" (least significant byte first).
        waveform_id:      Description of the waveform, or None if not reported.
        number_of_points: Number of points in the waveform data.
        x_unit:           Horizontal unit, normally "s".
        x_increment:      Time between points, in `x_unit`.
        x_zero:           Time of the first point relative to the trigger, in `x_unit`.
        point_offset:     Index of the point that `x_zero` refers to, or None if not reported (then 0 is used).
        y_unit:           Vertical unit, e.g. "V".
        y_multiplier:     Vertical scale factor per raw digitizing level.
        y_offset:         Vertical position, in raw digitizing levels.
        y_zero:           Vertical offset, in `y_unit`.
    """

    byte_nr: int
    bit_nr: int | None
    encoding: str
    binary_format: str
    byte_order: str
    waveform_id: str | None
    number_of_points: int
    x_unit: str
    x_increment: float
    x_zero: float
    point_offset: float | None
    y_unit: str
    y_multiplier: float
    y_offset: float
    y_zero: float

    @property
    def voltage_scaling(self) -> VoltageScaling:
        """The factors to convert raw data to vertical units."""
        return VoltageScaling(ymult=self.y_multiplier, yoff=self.y_offset, yzero=self.y_zero)


@dataclass(frozen=True, eq=False)
class Waveform:
    """Waveform data with its preamble, as returned by `WAVFrm?`.

    Attributes:
        preamble: The waveform preamble describing the data.
        raw:      The raw data points (integers, or floats for floating point data).
    """

    preamble: WaveformPreamble
    raw: np.ndarray

    @property
    def times(self) -> np.ndarray:
        """Time of each point relative to the trigger, in units of `preamble.x_unit`."""
        point_offset = self.preamble.point_offset or 0.0
        return self.preamble.x_zero + self.preamble.x_increment * (np.arange(len(self.raw)) - point_offset)

    @property
    def values(self) -> np.ndarray:
        """Value of each point in units of `preamble.y_unit`, normally volts."""
        return (self.raw - self.preamble.y_offset) * self.preamble.y_multiplier + self.preamble.y_zero


#: Settings parsed from a query response with headers, keyed by the full header path, e.g. ("CH1", "SCALE").
_Settings = dict[tuple[str, ...], str]

#: Maximum length of the text part of a `WAVFrm?` response before the curve data.
_MAX_PREAMBLE_LENGTH = 65536

_T = TypeVar("_T")


def _split_outside_quotes(text: str, separator: str) -> list[str]:
    """Split a string on a separator character, but not inside double-quoted strings."""
    parts = []
    current: list[str] = []
    in_quotes = False
    for char in text:
        if char == '"':
            in_quotes = not in_quotes
        if char == separator and not in_quotes:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)

    parts.append("".join(current))
    return parts


def _parse_settings(response: str) -> _Settings:
    """Parse a query response with headers (`HEADer ON`), e.g. ":CH1:SCALE 1.0E-1;POSITION 0.0;:CH1:PROBE:GAIN 1.0",
    into a dictionary keyed by the full header path.

    A header that starts with a colon is absolute. Otherwise it is relative to the parent node of the previous
    header, following the rules for compound commands in IEEE 488.2.
    """
    settings: _Settings = {}
    previous: tuple[str, ...] = ()
    for raw_item in _split_outside_quotes(response.strip(), ";"):
        item = raw_item.strip()
        if not item:
            continue

        header, _, value = item.partition(" ")
        nodes = tuple(node for node in header.upper().split(":") if node)
        path = nodes if header.startswith(":") or not previous else previous[:-1] + nodes
        settings[path] = value.strip()
        previous = path

    return settings


def _is_subsequence(needle: tuple[str, ...], haystack: tuple[str, ...]) -> bool:
    """Return whether the nodes of `needle` occur in `haystack` in the same order."""
    it = iter(haystack)
    return all(node in it for node in needle)


def _find_setting(settings: _Settings, *paths: tuple[str, ...]) -> str | None:
    """Look up a setting by one or more alternative header paths.

    An exact match is preferred. Otherwise, a unique setting is used whose path ends with the same node and contains
    the nodes of the requested path in order. This tolerates instruments that repeat nodes in relative headers.

    Returns:
        The value, or None if the setting is not found.
    """
    for path in paths:
        if path in settings:
            return settings[path]

    for path in paths:
        matches = [key for key in settings if key[-1] == path[-1] and _is_subsequence(path, key)]
        if len(matches) == 1:
            return settings[matches[0]]

    return None


def _get_setting(settings: _Settings, *paths: tuple[str, ...]) -> str:
    """Look up a required setting, see `_find_setting()`.

    Raises:
        QMI_InstrumentException: If the setting is not found.
    """
    value = _find_setting(settings, *paths)
    if value is None:
        raise QMI_InstrumentException(f"Setting {':'.join(paths[0])} not found in response.")

    return value


def _to_float(value: str) -> float:
    try:
        return float(value)
    except ValueError as exc:
        raise QMI_InstrumentException(f"Expected a number, got {value!r}") from exc


def _to_int(value: str) -> int:
    return int(round(_to_float(value)))


def _to_bool(value: str) -> bool:
    value = value.strip().upper()
    if value in ("1", "ON"):
        return True
    if value in ("0", "OFF"):
        return False
    raise QMI_InstrumentException(f"Expected a boolean, got {value!r}")


def _to_str(value: str) -> str:
    return value.strip().strip('"')


def _optional(value: str | None, convert: Callable[[str], _T]) -> _T | None:
    return None if value is None else convert(value)


class Tektronix_Mso456(QMI_Instrument):
    """Instrument driver for the Tektronix 4, 5 and 6 Series MSO oscilloscopes.

    Attributes:
        HORIZONTAL_DIVISIONS: Number of horizontal divisions on the screen.
        DIG_CHANNELS: The number of digital channels per analog channel. These are always in range [0..7].
        MAX_CHANNELS: The number of analog channels in the instrument. The actual number of channels depends on the
                      model (4, 6 or 8).
    """

    _rpc_constants = {"HORIZONTAL_DIVISIONS", "DIG_CHANNELS"}
    _rpc_properties = {"MAX_CHANNELS"}

    HORIZONTAL_DIVISIONS = 10
    DIG_CHANNELS = 8
    MAX_CHANNELS = 8

    def __init__(self, context: QMI_Context, name: str, transport: str, timeout: float = 5.0) -> None:
        """Initialize the instrument driver.

        Parameters:
            context:   QMI context.
            name:      Name for this instrument instance.
            transport: QMI transport descriptor to connect to the instrument, e.g. "hislip:192.168.1.10".
            timeout:   Default response timeout in seconds. Timeout less than 5 seconds might make ``reset``
                       call to fail.
        """
        super().__init__(context, name)
        self._timeout = timeout
        self._transport = create_transport(transport)
        self._scpi_protocol = ScpiProtocol(self._transport, default_timeout=timeout)

    def _check_channel(self, channel: int) -> None:
        """Check that the analog channel number is valid.

        Raises:
            QMI_UsageException: If the channel number is out of range.
        """
        if channel not in range(1, self.MAX_CHANNELS + 1):
            raise QMI_UsageException(f"Invalid channel number {channel}, expected: 1 to {self.MAX_CHANNELS}.")

    def _check_digital_channel(self, channel: int) -> None:
        """Check that the analog channel number is valid.

        Raises:
            QMI_UsageException: If the channel number is out of range.
        """
        if channel not in range(self.DIG_CHANNELS):
            raise QMI_UsageException(f"Invalid digital channel number {channel}, expected: 0 to {self.DIG_CHANNELS - 1}.")

    def _ask_float(self, cmd: str) -> float:
        """Send a query and parse the response as float."""
        resp = self._scpi_protocol.ask(cmd)
        try:
            return float(resp)
        except ValueError as exc:
            raise QMI_InstrumentException(f"Unexpected response to {cmd!r}, got {resp!r}") from exc

    def _ask_int(self, cmd: str) -> int:
        """Send a query and parse the response as integer. Some integer values are returned in NR3 notation
        (e.g. "1.0000E+6"), so the response is parsed via float."""
        return int(round(self._ask_float(cmd)))

    def _ask_bool(self, cmd: str) -> bool:
        """Send a query and parse a boolean response (`1`/`0` or `ON`/`OFF`)."""
        resp = self._scpi_protocol.ask(cmd).strip().upper()
        if resp in ("1", "ON"):
            return True
        if resp in ("0", "OFF"):
            return False
        raise QMI_InstrumentException(f"Unexpected response to {cmd!r}, got {resp!r}")

    @staticmethod
    def _parse_enum(enum_type: type[_EnumT], value: str) -> _EnumT:
        """Convert a string to an enum member, matching case-insensitively on the SCPI mnemonic (long or short
        form) or the member name."""
        value = value.strip().strip('"').upper()
        for member in enum_type:
            long_form = member.value.upper()
            short_form = "".join(c for c in member.value if not c.islower())
            if value in (long_form, short_form, member.name):
                return member

        raise QMI_UsageException(f"Invalid value {value!r} for {enum_type.__name__}.")

    def _enum_setting(self, enum_type: type[_EnumT], value: str) -> _EnumT:
        """Convert a value returned by the instrument to an enum member."""
        try:
            return self._parse_enum(enum_type, value)
        except QMI_UsageException as exc:
            raise QMI_InstrumentException(f"Unexpected {enum_type.__name__} value {value!r}") from exc

    def _ask_settings(self, cmd: str) -> _Settings:
        """Send a query with response headers switched on and parse the response into settings by header path."""
        self._scpi_protocol.write("HEADer ON")
        try:
            resp = self._scpi_protocol.ask(cmd)
        finally:
            self._scpi_protocol.write("HEADer OFF")

        return _parse_settings(resp)

    def _check_manual_mode(self, what: str) -> bool:
        """Return whether the horizontal mode is MANUAL, and log a warning that `what` is not set otherwise."""
        mode = self.get_horizontal_mode()
        if mode != HorizontalMode.MANUAL:
            _logger.warning(
                "[%s] %s not set: horizontal mode is %s, set it to %s first.",
                self._name, what, mode.name, HorizontalMode.MANUAL.name
            )
            return False

        return True

    @rpc_method
    def open(self) -> None:
        _logger.info("[%s] Opening connection to instrument", self._name)
        self._check_is_closed()
        self._transport.open()
        try:
            # Return query responses without command headers, so that they can be parsed directly, and with long-form
            # keywords, so that headers can be recognized when they are switched on temporarily.
            self._scpi_protocol.write("HEADer OFF;VERBose ON")
        except Exception:
            self._transport.close()
            raise

        super().open()

    @rpc_method
    def close(self) -> None:
        _logger.info("[%s] Closing connection to instrument", self._name)
        super().close()
        self._transport.close()

    @rpc_method
    def get_idn(self) -> QMI_InstrumentIdentification:
        """Read instrument type and version and return QMI_InstrumentIdentification instance."""
        resp = self._scpi_protocol.ask("*IDN?")
        words = resp.rstrip().split(",")
        if len(words) != 4:
            raise QMI_InstrumentException(f"Unexpected response to *IDN?, got {resp!r}")

        return QMI_InstrumentIdentification(
            vendor=words[0].strip(), model=words[1].strip(), serial=words[2].strip(), version=words[3].strip()
        )

    @rpc_method
    def is_operations_finished(self, timeout: float) -> None:
        """Check if all pending OPC operations have finished.

        Parameters:
            timeout: The allowed wait time for operations to finish.

        Raises:
            QMI_InstrumentException: The response to the query returned an unexpected value.
        """
        resp = self._scpi_protocol.ask("*OPC?", timeout=timeout)
        if resp.strip() != "1":
            raise QMI_InstrumentException(f"Unexpected response to *OPC?, got {resp!r}")

    @rpc_method
    def reset(self) -> None:
        """Reset the instrument to its default settings (`*RST`) and wait until the reset has completed."""
        self._scpi_protocol.write("*RST")  # Should not take more than 1-5 seconds
        self._scpi_protocol.ask("*OPC?")  # Using response timeout of the driver. Might fail if this is set < 5s.
        self._scpi_protocol.write("HEADer OFF;VERBose ON")

    @rpc_method
    def clear_status(self) -> None:
        """Clear the event registers and the event queue (`*CLS`)."""
        self._scpi_protocol.write("*CLS")

    # ----- Channel display and state -----

    @rpc_method
    def set_channel_display(self, channel: int, on: bool) -> None:
        """Show or hide the waveform of an analog channel (`SELect:CH<x>`). This command also resets
        the acquisition.

        Parameters:
            channel: Analog channel number.
            on:      True to show the channel, False to hide it.
        """
        self._check_channel(channel)
        self._scpi_protocol.write(f"SELect:CH{channel} {'ON' if on else 'OFF'}")

    @rpc_method
    def get_channel_display(self, channel: int) -> bool:
        """Return whether the waveform of an analog channel is shown (`SELect:CH<x>?`)."""
        self._check_channel(channel)
        return self._ask_bool(f"SELect:CH{channel}?")

    @rpc_method
    def set_channel_state(self, channel: int, on: bool) -> None:
        """Turn an analog channel on or off (`DISplay:GLObal:CH<x>:STATE`). This replaces the legacy command
        `CH<x>:STATE`. This command only works if the specified channel is added already.

        Parameters:
            channel: Analog channel number.
            on:      True to turn the channel on, False to turn it off.
        """
        self._check_channel(channel)
        self._scpi_protocol.write(f"DISplay:GLObal:CH{channel}:STATE {'ON' if on else 'OFF'}")

    @rpc_method
    def get_channel_state(self, channel: int) -> bool:
        """Return whether an analog channel is on (`DISplay:GLObal:CH<x>:STATE?`)."""
        self._check_channel(channel)
        return self._ask_bool(f"DISplay:GLObal:CH{channel}:STATE?")

    # ----- Vertical settings -----

    @rpc_method
    def set_vertical_scale(self, channel: int, scale: float) -> None:
        """Set the vertical scale of an analog channel (`CH<x>:SCAle`).

        Parameters:
            channel: Analog channel number.
            scale:   Vertical scale in volts per division.
        """
        self._check_channel(channel)
        self._scpi_protocol.write(f"CH{channel}:SCAle {scale:.6E}")

    @rpc_method
    def get_vertical_scale(self, channel: int) -> float:
        """Return the vertical scale of an analog channel in volts per division (`CH<x>:SCAle?`)."""
        self._check_channel(channel)
        return self._ask_float(f"CH{channel}:SCAle?")

    @rpc_method
    def set_vertical_position(self, channel: int, position: float) -> None:
        """Set the vertical position of an analog channel (`CH<x>:POSition`).

        Parameters:
            channel:  Analog channel number.
            position: Vertical position in divisions.
        """
        self._check_channel(channel)
        self._scpi_protocol.write(f"CH{channel}:POSition {position:.6E}")

    @rpc_method
    def get_vertical_position(self, channel: int) -> float:
        """Return the vertical position of an analog channel in divisions (`CH<x>:POSition?`)."""
        self._check_channel(channel)
        return self._ask_float(f"CH{channel}:POSition?")

    @rpc_method
    def set_vertical_offset(self, channel: int, offset: float) -> None:
        """Set the vertical offset of an analog channel (`CH<x>:OFFSet`).

        Parameters:
            channel: Analog channel number.
            offset:  Vertical offset in volts.
        """
        self._check_channel(channel)
        self._scpi_protocol.write(f"CH{channel}:OFFSet {offset:.6E}")

    @rpc_method
    def get_vertical_offset(self, channel: int) -> float:
        """Return the vertical offset of an analog channel in volts (`CH<x>:OFFSet?`)."""
        self._check_channel(channel)
        return self._ask_float(f"CH{channel}:OFFSet?")

    @rpc_method
    def set_coupling(self, channel: int, coupling: Coupling | str) -> None:
        """Set the input coupling of an analog channel (`CH<x>:COUPling`).

        Parameters:
            channel:  Analog channel number.
            coupling: Input coupling, a `Coupling` member or one of "AC", "DC", "DCREJect".
        """
        self._check_channel(channel)
        coupling = self._parse_enum(Coupling, coupling)
        self._scpi_protocol.write(f"CH{channel}:COUPling {coupling.value}")

    @rpc_method
    def get_coupling(self, channel: int) -> Coupling:
        """Return the input coupling of an analog channel (`CH<x>:COUPling?`)."""
        self._check_channel(channel)
        resp = self._scpi_protocol.ask(f"CH{channel}:COUPling?")
        try:
            return self._parse_enum(Coupling, resp)
        except QMI_UsageException as exc:
            raise QMI_InstrumentException(f"Unexpected coupling response {resp!r}") from exc

    @rpc_method
    def set_channel_impedance(self, channel: int, impedance: str) -> None:
        """Set channel input resistance (impedance).

        Parameters:
            channel:   The channel number
            impedance: The new impedance - "low" for 50 Ohm, "high" for 1,000,000 Ohm.
        """
        self._check_channel(channel)
        levels = ("low", "high")
        if impedance.lower() not in levels:
            raise QMI_UsageException(f"Unexpected impedance: {impedance}. Can only set {levels}")

        elif impedance.lower() == "low":
            value = 50.0

        else:
            value = 1e6

        self._scpi_protocol.write(f"CH{channel}:TERmination {value:.6E}")

    @rpc_method
    def get_channel_impedance(self, channel: int) -> float:
        """Return channel impedance."""
        self._check_channel(channel)
        return self._ask_float(f"CH{channel}:TERmination?")

    @rpc_method
    def get_channel_settings(self, channel: int) -> ChannelSettings:
        """Return the vertical settings of an analog channel (`CH<x>?`)."""
        self._check_channel(channel)
        settings = self._ask_settings(f"CH{channel}?")
        ch = f"CH{channel}"
        return ChannelSettings(
            scale=_to_float(_get_setting(settings, (ch, "SCALE"))),
            position=_to_float(_get_setting(settings, (ch, "POSITION"))),
            offset=_to_float(_get_setting(settings, (ch, "OFFSET"))),
            coupling=self._enum_setting(Coupling, _get_setting(settings, (ch, "COUPLING"))),
            bandwidth=_optional(_find_setting(settings, (ch, "BANDWIDTH")), _to_float),
            termination=_optional(_find_setting(settings, (ch, "TERMINATION")), _to_float),
            deskew=_optional(_find_setting(settings, (ch, "DESKEW")), _to_float),
            label=_optional(_find_setting(settings, (ch, "LABEL", "NAME"), (ch, "LABEL")), _to_str),
        )

    # ----- Horizontal settings -----

    @rpc_method
    def set_horizontal_scale(self, scale: float) -> None:
        """Set the horizontal scale (`HORizontal:SCAle`).

        Parameters:
            scale: Horizontal scale in seconds per division.
        """
        self._scpi_protocol.write(f"HORizontal:SCAle {scale:.6E}")

    @rpc_method
    def get_horizontal_scale(self) -> float:
        """Return the horizontal scale in seconds per division (`HORizontal:SCAle?`)."""
        return self._ask_float("HORizontal:SCAle?")

    @rpc_method
    def set_horizontal_mode(self, mode: HorizontalMode | str) -> None:
        """Set the horizontal mode (`HORizontal:MODe`).

        Parameters:
            mode: Horizontal mode, a `HorizontalMode` member or one of "AUTO", "MANual".
        """
        mode = self._parse_enum(HorizontalMode, mode)
        self._scpi_protocol.write(f"HORizontal:MODe {mode.value}")

    @rpc_method
    def get_horizontal_mode(self) -> HorizontalMode:
        """Return the horizontal mode (`HORizontal:MODe?`)."""
        resp = self._scpi_protocol.ask("HORizontal:MODe?")
        try:
            return self._parse_enum(HorizontalMode, resp)
        except QMI_UsageException as exc:
            raise QMI_InstrumentException(f"Unexpected horizontal mode response {resp!r}") from exc

    @rpc_method
    def set_record_length(self, record_length: int) -> bool:
        """Set the record length (`HORizontal:RECOrdlength`).

        The record length can only be set in MANUAL horizontal mode (see `set_horizontal_mode()`). In any other
        mode, the record length is not set and a warning is logged. The instrument may round the record length to a
        supported value, and may adjust the horizontal scale accordingly.

        Parameters:
            record_length: Number of points per acquired waveform record.

        Returns:
            True if the record length was set, False if it was not set because the horizontal mode is not MANUAL.
        """
        if not self._check_manual_mode("Record length"):
            return False

        if record_length < 1:
            raise QMI_UsageException(f"Invalid record length {record_length}. Must be at least 1.")

        self._scpi_protocol.write(f"HORizontal:RECOrdlength {record_length}")
        return True

    @rpc_method
    def get_record_length(self) -> int:
        """Return the record length in points (`HORizontal:RECOrdlength?`)."""
        return self._ask_int("HORizontal:RECOrdlength?")

    @rpc_method
    def set_sample_rate(self, sample_rate: float) -> bool:
        """Set the sample rate (`HORizontal:SAMPLERate`).

        The sample rate can only be set in MANUAL horizontal mode (see `set_horizontal_mode()`). In any other mode,
        the sample rate is not set and a warning is logged. The instrument may round the sample rate to a supported
        value, and may adjust the horizontal scale accordingly.

        Parameters:
            sample_rate: Sample rate in samples per second.

        Returns:
            True if the sample rate was set, False if it was not set because the horizontal mode is not MANUAL.
        """
        if not self._check_manual_mode("Sample rate"):
            return False

        self._scpi_protocol.write(f"HORizontal:SAMPLERate {sample_rate:.6E}")
        return True

    @rpc_method
    def get_sample_rate(self) -> float:
        """Return the sample rate in samples per second (`HORizontal:SAMPLERate?`)."""
        return self._ask_float("HORizontal:SAMPLERate?")

    @rpc_method
    def set_record_duration(self, duration: float, record_length: int | None = None) -> None:
        """Set the time window that one acquisition records.

        In AUTO horizontal mode, the horizontal scale is set to duration / 10 divisions, and the instrument chooses
        the sample rate and record length. In MANUAL mode, the sample rate is set to record_length / duration.

        Parameters:
            duration:      Time window in seconds.
            record_length: Optional number of points, only used in MANUAL mode. Default: keep the current length.

        Raises:
            QMI_UsageException: If the duration is not positive.
        """
        if duration <= 0:
            raise QMI_UsageException(f"Invalid record duration {duration}, must be positive.")

        if self.get_horizontal_mode() == HorizontalMode.AUTO:
            if record_length is not None:
                _logger.warning("[%s] record_length ignored in AUTO horizontal mode.", self._name)

            record_length = self.get_record_length()  # Get the actual record_length
            self.set_horizontal_scale(duration / self.HORIZONTAL_DIVISIONS)

        else:
            if record_length is not None:
                self.set_record_length(record_length)
            # Read back, the instrument may have rounded the record length.
            record_length = self.get_record_length()
            self.set_sample_rate(record_length / duration)

        sample_rate = self.get_sample_rate()
        actual = record_length / sample_rate
        if abs(actual - duration) > 0.01 * duration:
            _logger.warning("[%s] Record duration is %g s, requested %g s.", self._name, actual, duration)

    @rpc_method
    def get_record_duration(self) -> float:
        """Return the time window of one acquisition in seconds (record length / sample rate)."""
        return self.get_record_length() / self.get_sample_rate()

    @rpc_method
    def set_record_n_periods(self, frequency: float, n_periods: float, record_length: int | None = None) -> None:
        """Set the time window to record `n_periods` periods of a signal of the given frequency.

        Parameters:
            frequency:     Signal frequency in Hz.
            n_periods:     Number of periods to record.
            record_length: Optional number of points, only used in MANUAL mode (see `set_record_duration()`).

        Raises:
            QMI_UsageException: If the frequency or the number of periods is not positive.
        """
        if frequency <= 0 or n_periods <= 0:
            raise QMI_UsageException(f"Invalid frequency {frequency} or number of periods {n_periods}.")

        self.set_record_duration(n_periods / frequency, record_length)

        samples_per_period = self.get_sample_rate() / frequency
        if samples_per_period < 10:
            _logger.warning("[%s] Only %.1f samples per period, the trace may be too coarse.",
                            self._name, samples_per_period)

    @rpc_method
    def get_horizontal_settings(self) -> HorizontalSettings:
        """Return the horizontal settings (`HORizontal?`)."""
        settings = self._ask_settings("HORizontal?")
        return HorizontalSettings(
            mode=self._enum_setting(HorizontalMode, _get_setting(settings, ("HORIZONTAL", "MODE"))),
            scale=_to_float(_get_setting(
                settings, ("HORIZONTAL", "MODE", "SCALE"), ("HORIZONTAL", "SCALE")
            )),
            record_length=_to_int(_get_setting(
                settings, ("HORIZONTAL", "MODE", "RECORDLENGTH"), ("HORIZONTAL", "RECORDLENGTH")
            )),
            sample_rate=_to_float(_get_setting(
                settings, ("HORIZONTAL", "MODE", "SAMPLERATE"), ("HORIZONTAL", "SAMPLERATE")
            )),
            position=_optional(_find_setting(settings, ("HORIZONTAL", "POSITION")), _to_float),
            delay_mode=_optional(_find_setting(settings, ("HORIZONTAL", "DELAY", "MODE")), _to_bool),
            delay_time=_optional(_find_setting(settings, ("HORIZONTAL", "DELAY", "TIME")), _to_float),
        )

    # ----- Waveform preamble -----

    @staticmethod
    def _preamble_from_settings(settings: _Settings) -> WaveformPreamble:
        """Create the waveform preamble from parsed `WFMOutpre?` (or `WAVFrm?`) settings."""
        def get(name: str) -> str:
            return _get_setting(settings, ("WFMOUTPRE", name))

        def find(name: str) -> str | None:
            return _find_setting(settings, ("WFMOUTPRE", name))

        return WaveformPreamble(
            byte_nr=_to_int(get("BYT_NR")),
            bit_nr=_optional(find("BIT_NR"), _to_int),
            encoding=_to_str(get("ENCDG")).upper(),
            binary_format=_to_str(get("BN_FMT")).upper(),
            byte_order=_to_str(get("BYT_OR")).upper(),
            waveform_id=_optional(find("WFID"), _to_str),
            number_of_points=_to_int(get("NR_PT")),
            x_unit=_to_str(get("XUNIT")),
            x_increment=_to_float(get("XINCR")),
            x_zero=_to_float(get("XZERO")),
            point_offset=_optional(find("PT_OFF"), _to_float),
            y_unit=_to_str(get("YUNIT")),
            y_multiplier=_to_float(get("YMULT")),
            y_offset=_to_float(get("YOFF")),
            y_zero=_to_float(get("YZERO")),
        )

    @rpc_method
    def get_waveform_preamble(self) -> WaveformPreamble:
        """Return the waveform preamble for the current data source and data settings (`WFMOutpre?`)."""
        return self._preamble_from_settings(self._ask_settings("WFMOutpre?"))

    @rpc_method
    def get_sample_interval(self) -> float:
        """Return the time between waveform points of the data source, in units of `get_time_unit()`
        (`WFMOutpre:XINcr?`)."""
        return self._ask_float("WFMOutpre:XINcr?")

    @rpc_method
    def get_time_origin(self) -> float:
        """Return the time of the first waveform point of the data source, relative to the trigger, in units of
        `get_time_unit()` (`WFMOutpre:XZEro?`)."""
        return self._ask_float("WFMOutpre:XZEro?")

    @rpc_method
    def get_time_unit(self) -> str:
        """Return the horizontal unit of the waveform data, normally "s" (`WFMOutpre:XUNit?`)."""
        return self._scpi_protocol.ask("WFMOutpre:XUNit?").strip().strip('"')

    @rpc_method
    def get_number_of_points(self) -> int:
        """Return the number of points that `CURVe?` returns for the current data settings (`WFMOutpre:NR_Pt?`)."""
        return self._ask_int("WFMOutpre:NR_Pt?")

    @rpc_method
    def get_voltage_scaling(self) -> VoltageScaling:
        """Return the factors to convert raw waveform points of the data source to volts
        (`WFMOutpre:YMUlt?`, `WFMOutpre:YOFf?`, `WFMOutpre:YZEro?`).

        Returns:
            The scaling factors; `volts = (raw - yoff) * ymult + yzero`.
        """
        return VoltageScaling(
            ymult=self._ask_float("WFMOutpre:YMUlt?"),
            yoff=self._ask_float("WFMOutpre:YOFf?"),
            yzero=self._ask_float("WFMOutpre:YZEro?"),
        )

    # ----- Waveform data transfer -----

    @rpc_method
    def get_data_settings(self) -> DataSettings:
        """Return the waveform data transfer settings (`DATa?`)."""
        settings = self._ask_settings("DATa?")
        return DataSettings(
            source=_to_str(_get_setting(settings, ("DATA", "SOURCE"))).upper(),
            encoding=self._enum_setting(DataEncoding, _get_setting(settings, ("DATA", "ENCDG"))),
            width=_to_int(_get_setting(settings, ("DATA", "WIDTH"))),
            start=_to_int(_get_setting(settings, ("DATA", "START"))),
            stop=_to_int(_get_setting(settings, ("DATA", "STOP"))),
        )

    @rpc_method
    def set_data_source(self, channel: int) -> None:
        """Set the analog channel that `CURVe?` and the waveform preamble refer to (`DATa:SOUrce CH<x>`)."""
        self._check_channel(channel)
        self._scpi_protocol.write(f"DATa:SOUrce CH{channel}")

    @rpc_method
    def get_data_source(self) -> str:
        """Return the data source, e.g. "CH1" (`DATa:SOUrce?`)."""
        return self._scpi_protocol.ask("DATa:SOUrce?").strip()

    @rpc_method
    def set_data_encoding(self, encoding: DataEncoding | str) -> None:
        """Set the encoding of the waveform data (`DATa:ENCdg`).

        Parameters:
            encoding: A `DataEncoding` member or its SCPI mnemonic, e.g. "RIBinary".
        """
        encoding = self._parse_enum(DataEncoding, encoding)
        self._scpi_protocol.write(f"DATa:ENCdg {encoding.value}")

    @rpc_method
    def get_data_encoding(self) -> DataEncoding:
        """Return the encoding of the waveform data (`DATa:ENCdg?`)."""
        resp = self._scpi_protocol.ask("DATa:ENCdg?")
        try:
            return self._parse_enum(DataEncoding, resp)
        except QMI_UsageException as exc:
            raise QMI_InstrumentException(f"Unsupported data encoding {resp!r}") from exc

    @rpc_method
    def set_data_width(self, width: int) -> None:
        """Set the number of bytes per waveform point for binary encodings (`DATa:WIDth`).

        Parameters:
            width: 1 or 2 bytes per point.
        """
        if width not in (1, 2):
            raise QMI_UsageException(f"Invalid data width {width}, expected 1 or 2.")

        self._scpi_protocol.write(f"DATa:WIDth {width}")

    @rpc_method
    def get_data_width(self) -> int:
        """Return the number of bytes per waveform point (`DATa:WIDth?`)."""
        return self._ask_int("DATa:WIDth?")

    @rpc_method
    def set_data_start(self, start: int) -> None:
        """Set the first point of the waveform record that `CURVe?` returns (`DATa:STARt`).

        Parameters:
            start: First point, counting from 1.
        """
        if start < 1:
            raise QMI_UsageException(f"Invalid data start {start}, expected >= 1.")

        self._scpi_protocol.write(f"DATa:STARt {start}")

    @rpc_method
    def get_data_start(self) -> int:
        """Return the first point of the waveform record that `CURVe?` returns (`DATa:STARt?`)."""
        return self._ask_int("DATa:STARt?")

    @rpc_method
    def set_data_stop(self, stop: int) -> None:
        """Set the last point of the waveform record that `CURVe?` returns (`DATa:STOP`). Use a value at least
        equal to the record length to transfer up to the end of the record.

        Parameters:
            stop: Last point, counting from 1.
        """
        if stop < 1:
            raise QMI_UsageException(f"Invalid data stop {stop}, expected >= 1.")

        self._scpi_protocol.write(f"DATa:STOP {stop}")

    @rpc_method
    def get_data_stop(self) -> int:
        """Return the last point of the waveform record that `CURVe?` returns (`DATa:STOP?`)."""
        return self._ask_int("DATa:STOP?")

    @rpc_method
    def get_raw_curve(self, timeout: float | None = None) -> np.ndarray:
        """Read the raw waveform data of the data source (`CURVe?`), using the current data settings.

        Parameters:
            timeout: Response timeout in seconds. Defaults to the timeout given at construction. Long records
                     may need a longer timeout.

        Returns:
            The raw data points as integer array. Use `get_voltage_scaling()` to convert them to volts.
        """
        if timeout is None:
            timeout = self._timeout

        encoding = self.get_data_encoding()
        if encoding is DataEncoding.ASCII:
            resp = self._scpi_protocol.ask("CURVe?", timeout=timeout)
            try:
                return np.array([int(float(x)) for x in resp.split(",")], dtype=np.int64)
            except ValueError as exc:
                raise QMI_InstrumentException(f"Unexpected ASCII curve data {resp[:100]!r}") from exc

        width = self.get_data_width()
        if width not in (1, 2):
            raise QMI_InstrumentException(f"Unsupported data width {width}.")

        signed = encoding in (DataEncoding.RIBINARY, DataEncoding.SRIBINARY)
        byte_order = ">" if encoding in (DataEncoding.RIBINARY, DataEncoding.RPBINARY) else "<"
        dtype = np.dtype(f"{byte_order}{'i' if signed else 'u'}{width}")

        self._scpi_protocol.write("CURVe?")
        data = self._scpi_protocol.read_binary_data(read_terminator_flag=False, timeout=timeout)
        # Drop the message terminator after the binary block, if the instrument sent one.
        self._transport.discard_read()
        if len(data) % width != 0:
            raise QMI_InstrumentException(f"Curve data length {len(data)} is not a multiple of width {width}.")

        return np.frombuffer(data, dtype=dtype).astype(np.int64)

    def _read_waveform_text(self, timeout: float) -> tuple[str, bytes]:
        """Read the text part of a `WAVFrm?` response, up to the start of the curve data.

        Returns:
            Tuple (text, end) where `end` is b"#" if a binary block follows (the "#" has been read), b"" if the text
            includes ASCII curve data up to the end of the response, and b"\n" if the response ended without curve
            data.
        """
        chars = bytearray()
        in_quotes = False
        while len(chars) < _MAX_PREAMBLE_LENGTH:
            char = self._transport.read(1, timeout)
            if char == b'"':
                in_quotes = not in_quotes
            if not in_quotes:
                if char in (b"#", b"\n"):
                    return chars.decode("ascii", errors="replace"), char
                if char == b" " and chars.upper().endswith(b"CURVE"):
                    # The curve data follows. Look at its first byte to see whether it is a binary block.
                    first = self._transport.read(1, timeout)
                    if first == b"#":
                        return chars.decode("ascii", errors="replace"), b"#"
                    rest = first if first == b"\n" else first + self._transport.read_until(b"\n", timeout)
                    return (chars + b" " + rest).decode("ascii", errors="replace"), b""
            chars += char

        raise QMI_InstrumentException(f"No curve data found in the first {_MAX_PREAMBLE_LENGTH} bytes of WAVFrm?.")

    def _read_block_data(self, timeout: float) -> bytes:
        """Read a definite length binary block after its "#" has been read, and drop the message terminator."""
        num_digits = self._transport.read(1, timeout)
        if not num_digits.isdigit() or num_digits == b"0":
            raise QMI_InstrumentException(f"Invalid binary block header #{num_digits!r}")

        length = self._transport.read(int(num_digits), timeout)
        if not length.isdigit():
            raise QMI_InstrumentException(f"Invalid binary block length {length!r}")

        data = self._transport.read(int(length), timeout)
        # Drop the message terminator after the binary block, if the instrument sent one.
        self._transport.discard_read()
        return data

    @rpc_method
    def get_waveform_data(self, timeout: float | None = None) -> Waveform:
        """Read the waveform of the data source together with its preamble (`WAVFrm?`), using the current data
        settings. Unlike separate `WFMOutpre?` and `CURVe?` queries, the preamble is guaranteed to belong to the data.

        Parameters:
            timeout: Response timeout in seconds. Defaults to the timeout given at construction. Long records
                     may need a longer timeout.

        Returns:
            The waveform, with the raw data and the preamble. Its `times` and `values` properties give the converted
            time and voltage values.
        """
        if timeout is None:
            timeout = self._timeout

        self._scpi_protocol.write("HEADer ON")
        try:
            self._scpi_protocol.write("WAVFrm?")
            text, end = self._read_waveform_text(timeout)
            data = self._read_block_data(timeout) if end == b"#" else b""
        finally:
            self._scpi_protocol.write("HEADer OFF")

        settings = _parse_settings(text)
        preamble = self._preamble_from_settings(settings)
        if end == b"\n":
            raise QMI_InstrumentException("No curve data in WAVFrm? response.")

        if end == b"":
            values = _get_setting(settings, ("CURVE",))
            try:
                raw = np.array([float(x) for x in values.split(",")])
            except ValueError as exc:
                raise QMI_InstrumentException(f"Unexpected ASCII curve data {values[:100]!r}") from exc
            if preamble.binary_format != "FP":
                raw = raw.astype(np.int64)
            return Waveform(preamble=preamble, raw=raw)

        kind = {"RI": "i", "RP": "u", "FP": "f"}.get(preamble.binary_format)
        if kind is None or preamble.byte_nr not in (1, 2, 4, 8):
            raise QMI_InstrumentException(
                f"Unsupported binary format {preamble.binary_format} with {preamble.byte_nr} bytes per point."
            )
        if len(data) % preamble.byte_nr != 0:
            raise QMI_InstrumentException(
                f"Curve data length {len(data)} is not a multiple of {preamble.byte_nr} bytes per point."
            )

        byte_order = "<" if preamble.byte_order == "LSB" else ">"
        raw = np.frombuffer(data, dtype=np.dtype(f"{byte_order}{kind}{preamble.byte_nr}"))
        raw = raw.astype(np.float64 if kind == "f" else np.int64)
        return Waveform(preamble=preamble, raw=raw)

    @rpc_method
    def get_waveform(self, channel: int, timeout: float | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Read the waveform of an analog channel and convert it to time and voltage values.

        This sets the data source to the channel and reads the waveform with `get_waveform_data()`, using the
        current encoding, width and start/stop settings.

        Parameters:
            channel: Analog channel number.
            timeout: Response timeout in seconds for the waveform data. Defaults to the timeout given at
                     construction.

        Returns:
            Tuple (times, volts) of arrays. Times are relative to the trigger, in units of `get_time_unit()`.
        """
        self.set_data_source(channel)
        waveform = self.get_waveform_data(timeout)
        return waveform.times, waveform.values

    # ----- Acquisition control -----

    @rpc_method
    def set_stop_after(self, stop_after: StopAfter | str) -> None:
        """Set when acquisition stops after it is started with `run()` (`ACQuire:STOPAfter`).

        For a single acquisition, set `StopAfter.SEQUENCE`, call `run()` and wait for the acquisition to complete
        with `is_operations_finished()`.

        Parameters:
            stop_after: A `StopAfter` member or one of "RUNSTop", "SEQuence".
        """
        stop_after = self._parse_enum(StopAfter, stop_after)
        self._scpi_protocol.write(f"ACQuire:STOPAfter {stop_after.value}")

    @rpc_method
    def get_stop_after(self) -> StopAfter:
        """Return when acquisition stops after it is started (`ACQuire:STOPAfter?`)."""
        return self._enum_setting(StopAfter, self._scpi_protocol.ask("ACQuire:STOPAfter?"))

    @rpc_method
    def start_acquisition(self) -> None:
        """Start acquisition (`ACQuire:STATE RUN`). Whether it runs continuously or stops after a single sequence
        is set with `set_stop_after()`."""
        self._scpi_protocol.write("ACQuire:STATE RUN")

    @rpc_method
    def stop_acquisition(self) -> None:
        """Stop acquisition (`ACQuire:STATE STOP`)."""
        self._scpi_protocol.write("ACQuire:STATE STOP")

    @rpc_method
    def get_acquisition_running(self) -> bool:
        """Return whether acquisition is running (`ACQuire:STATE?`)."""
        return self._ask_bool("ACQuire:STATE?")

    @rpc_method
    def autoset(self, timeout: float = 30.0) -> None:
        """Run the instrument's own Autoset (`AUTOSet EXECute`) and wait for it to complete.

        Autoset changes the vertical, horizontal and trigger settings of the instrument, for the displayed
        channels. Apply your own horizontal and trigger settings afterwards.

        Parameters:
            timeout: Time in seconds to wait for Autoset to complete.
        """
        self._scpi_protocol.write("AUTOSet EXECute")
        self.is_operations_finished(timeout)

    # ----- Trigger commands -----

    @rpc_method
    def set_a_trigger_source_channel(self, channel: int | str, digital: int | None = None) -> None:
        """Sets the A trigger source channel.

        Parameters:
            channel: A channel number or string "LINE" or "AUX" or "AUXiliary".
            digital: Optional input to specify a digital channel number to set a digital channel source.
                     Note that, contrary to analog channels, digital channel numbers start from 0.

        Raises:
            QMI_UsageException: If the given input channel is an invalid string.
            ValueError:         If the given input channel is neither ``int`` or ``str`` type.
        """
        if isinstance(channel, int):
            self._check_channel(channel)
            ch_str = f"CH{channel}"
            if digital is not None:
                self._check_digital_channel(digital)
                ch_str += f"_D{digital}"

        elif isinstance(channel, str):
            valid_channels = ("LINE", "AUX", "AUXILIARY")
            if channel.upper() not in valid_channels:
                raise QMI_UsageException(f"Invalid trigger source channel {channel}.")

            ch_str = channel

        else:
            raise ValueError(f"Invalid input parameter type {type(channel)=}.")

        self._scpi_protocol.write(f"TRIGger:A:EDGE:SOUrce {ch_str}")

    @rpc_method
    def get_a_trigger_source_channel(self) -> str:
        """Get the A trigger source channel.

        Returns:
            The source channel as a string.
        """
        return self._scpi_protocol.ask(f"TRIGger:A:EDGE:SOUrce?").strip()
