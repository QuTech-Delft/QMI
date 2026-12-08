"""Unit tests for the Tektronix 4/5/6 Series MSO driver."""

import logging
import struct
import unittest
from unittest.mock import MagicMock, call, patch

import numpy as np

import qmi
from qmi.core.exceptions import QMI_InstrumentException, QMI_TimeoutException, QMI_UsageException
from qmi.core.instrument import QMI_InstrumentIdentification
from qmi.instruments.tektronix import Tektronix_Mso456
from qmi.instruments.tektronix.mso456 import (
    ChannelSettings,
    Coupling,
    DataEncoding,
    DataSettings,
    HorizontalMode,
    HorizontalSettings,
    StopAfter,
    VoltageScaling,
    WaveformPreamble,
    _parse_settings,
)

PREAMBLE = (
    ':WFMOUTPRE:BYT_NR {byt_nr};BIT_NR {bit_nr};ENCDG {encdg};BN_FMT {bn_fmt};BYT_OR {byt_or};'
    'WFID "Ch1, DC coupling; 100.0mV/div, 4.000us/div, 1000 points, Sample mode";NR_PT {nr_pt};PT_FMT Y;'
    'PT_ORDER LINEAR;XUNIT "s";XINCR 1.0000E-9;XZERO -2.0000E-9;PT_OFF 0;YUNIT "V";YMULT 500.0000E-3;'
    'YOFF 10.0000;YZERO 250.0000E-3;DOMAIN TIME;WFMTYPE ANALOG'
)


def make_preamble(byt_nr=2, bit_nr=16, encdg="BINARY", bn_fmt="RI", byt_or="MSB", nr_pt=3):
    return PREAMBLE.format(byt_nr=byt_nr, bit_nr=bit_nr, encdg=encdg, bn_fmt=bn_fmt, byt_or=byt_or, nr_pt=nr_pt)


class TestParseSettings(unittest.TestCase):
    """Tests for parsing query responses with headers."""

    def test_absolute_and_relative_headers(self):
        """Relative headers are resolved against the parent of the previous header; quotes may contain ';'."""
        settings = _parse_settings(
            ':HORIZONTAL:MODE MANUAL;MODE:SCALE 1.0E-6;:HORIZONTAL:DELAY:MODE 0;TIME 0.0E+0;'
            ':CH1:LABEL:NAME "a;b";:CH1:SCALE 0.1\n'
        )

        self.assertEqual({
            ("HORIZONTAL", "MODE"): "MANUAL",
            ("HORIZONTAL", "MODE", "SCALE"): "1.0E-6",
            ("HORIZONTAL", "DELAY", "MODE"): "0",
            ("HORIZONTAL", "DELAY", "TIME"): "0.0E+0",
            ("CH1", "LABEL", "NAME"): '"a;b"',
            ("CH1", "SCALE"): "0.1",
        }, settings)



class TestTektronixMso456(unittest.TestCase):
    """Tests for Tektronix_Mso456, with the transport and SCPI protocol mocked out."""

    def setUp(self):
        # Other test modules may have disabled logging globally with `logging.disable()`, which `assertLogs`
        # does not override. Lift it for these tests, so that the warning tests can capture the log records.
        self.addCleanup(logging.disable, logging.root.manager.disable)
        logging.disable(logging.NOTSET)
        qmi.start("TestTektronixMso456", init_logging=False)
        self.transport = MagicMock()
        self.scpi = MagicMock()
        with patch("qmi.instruments.tektronix.mso456.create_transport", return_value=self.transport), patch(
            "qmi.instruments.tektronix.mso456.ScpiProtocol", return_value=self.scpi
        ):
            self.instr: Tektronix_Mso456 = qmi.make_instrument("mso", Tektronix_Mso456, "hislip:192.168.1.10")

        self.instr.open()
        self.scpi.reset_mock()

    def tearDown(self):
        self.instr.close()
        qmi.stop()

    def test_open_disables_headers(self):
        """Opening the instrument opens the transport and switches off response headers."""
        self.transport.open.assert_called_once_with()
        self.instr.close()
        self.scpi.reset_mock()

        self.instr.open()

        self.scpi.write.assert_called_once_with("HEADer OFF;VERBose ON")

    def test_open_closes_transport_on_error(self):
        """If the initial command fails, the transport is closed again and the instrument stays closed."""
        self.instr.close()
        self.transport.reset_mock()
        self.scpi.write.side_effect = QMI_TimeoutException("timeout")

        with self.assertRaises(QMI_TimeoutException):
            self.instr.open()

        self.transport.close.assert_called_once_with()
        self.assertFalse(self.instr.is_open())
        # Reopen for tearDown.
        self.scpi.write.side_effect = None
        self.instr.open()

    def test_get_idn(self):
        """get_idn() parses the *IDN? response."""
        self.scpi.ask.return_value = "TEKTRONIX,MSO58,C012345,CF:91.1CT FV:2.0.3.950\n"

        idn = self.instr.get_idn()

        self.scpi.ask.assert_called_once_with("*IDN?")
        self.assertEqual(QMI_InstrumentIdentification("TEKTRONIX", "MSO58", "C012345", "CF:91.1CT FV:2.0.3.950"), idn)

    def test_get_idn_bad_response(self):
        """get_idn() raises on a malformed response."""
        self.scpi.ask.return_value = "TEKTRONIX,MSO58"
        with self.assertRaises(QMI_InstrumentException):
            self.instr.get_idn()

    def test_reset_and_clear_status(self):
        """reset() sends *RST, waits for completion and disables headers again; clear_status() sends *CLS."""
        self.scpi.ask.return_value = "1"

        self.instr.reset()
        self.instr.clear_status()

        self.scpi.write.assert_has_calls([call("*RST"), call("HEADer OFF;VERBose ON"), call("*CLS")])
        self.scpi.ask.assert_called_once_with("*OPC?")

    def test_setters(self):
        """Setters send the expected commands."""
        cases = [
            (lambda: self.instr.set_channel_display(2, True), "SELect:CH2 ON"),
            (lambda: self.instr.set_channel_display(2, False), "SELect:CH2 OFF"),
            (lambda: self.instr.set_channel_state(3, True), "DISplay:GLObal:CH3:STATE ON"),
            (lambda: self.instr.set_channel_state(3, False), "DISplay:GLObal:CH3:STATE OFF"),
            (lambda: self.instr.set_vertical_scale(1, 0.05), "CH1:SCAle 5.000000E-02"),
            (lambda: self.instr.set_vertical_position(1, -2.5), "CH1:POSition -2.500000E+00"),
            (lambda: self.instr.set_vertical_offset(4, 0.1), "CH4:OFFSet 1.000000E-01"),
            (lambda: self.instr.set_coupling(1, Coupling.AC), "CH1:COUPling AC"),
            (lambda: self.instr.set_coupling(1, "dcreject"), "CH1:COUPling DCREJect"),
            (lambda: self.instr.set_coupling(1, "DCREJ"), "CH1:COUPling DCREJect"),
            (lambda: self.instr.set_horizontal_scale(1e-6), "HORizontal:SCAle 1.000000E-06"),
            (lambda: self.instr.set_horizontal_mode(HorizontalMode.MANUAL), "HORizontal:MODe MANual"),
            (lambda: self.instr.set_horizontal_mode("auto"), "HORizontal:MODe AUTO"),
            (lambda: self.instr.set_data_source(8), "DATa:SOUrce CH8"),
            (lambda: self.instr.set_data_encoding(DataEncoding.SRIBINARY), "DATa:ENCdg SRIbinary"),
            (lambda: self.instr.set_data_encoding("ribinary"), "DATa:ENCdg RIBinary"),
            (lambda: self.instr.set_data_width(2), "DATa:WIDth 2"),
            (lambda: self.instr.set_data_start(1), "DATa:STARt 1"),
            (lambda: self.instr.set_data_stop(5000), "DATa:STOP 5000"),
            (self.instr.stop_acquisition, "ACQuire:STATE STOP"),
        ]
        for setter, expected in cases:
            with self.subTest(expected=expected):
                self.scpi.reset_mock()
                setter()
                self.scpi.write.assert_called_once_with(expected)

    def test_getters(self):
        """Getters send the expected query and parse the response."""
        cases = [
            (lambda: self.instr.get_channel_display(2), "SELect:CH2?", "1", True),
            (lambda: self.instr.get_channel_display(2), "SELect:CH2?", "0", False),
            (lambda: self.instr.get_channel_state(3), "DISplay:GLObal:CH3:STATE?", "1", True),
            (lambda: self.instr.get_channel_state(3), "DISplay:GLObal:CH3:STATE?", "0", False),
            (lambda: self.instr.get_vertical_scale(1), "CH1:SCAle?", "5.0000E-2", 0.05),
            (lambda: self.instr.get_vertical_position(1), "CH1:POSition?", "-2.5000", -2.5),
            (lambda: self.instr.get_vertical_offset(4), "CH4:OFFSet?", "100.0000E-3", 0.1),
            (lambda: self.instr.get_coupling(1), "CH1:COUPling?", "DCREJECT", Coupling.DCREJECT),
            (self.instr.get_horizontal_scale, "HORizontal:SCAle?", "1.0000E-6", 1e-6),
            (self.instr.get_horizontal_mode, "HORizontal:MODe?", "MANUAL", HorizontalMode.MANUAL),
            (self.instr.get_horizontal_mode, "HORizontal:MODe?", "AUTO", HorizontalMode.AUTO),
            (self.instr.get_record_length, "HORizontal:RECOrdlength?", "10000", 10000),
            (self.instr.get_record_length, "HORizontal:RECOrdlength?", "1.0000E+6", 1000000),
            (self.instr.get_sample_rate, "HORizontal:SAMPLERate?", "6.2500E+9", 6.25e9),
            (self.instr.get_sample_interval, "WFMOutpre:XINcr?", "160.0000E-12", 160e-12),
            (self.instr.get_time_origin, "WFMOutpre:XZEro?", "-5.0000E-6", -5e-6),
            (self.instr.get_time_unit, "WFMOutpre:XUNit?", '"s"', "s"),
            (self.instr.get_number_of_points, "WFMOutpre:NR_Pt?", "10000", 10000),
            (self.instr.get_data_source, "DATa:SOUrce?", "CH1", "CH1"),
            (self.instr.get_data_encoding, "DATa:ENCdg?", "SRIBINARY", DataEncoding.SRIBINARY),
            (self.instr.get_data_width, "DATa:WIDth?", "2", 2),
            (self.instr.get_data_start, "DATa:STARt?", "1", 1),
            (self.instr.get_data_stop, "DATa:STOP?", "10000", 10000),
            (self.instr.get_acquisition_running, "ACQuire:STATE?", "0", False),
        ]
        for getter, query, response, expected in cases:
            with self.subTest(query=query, response=response):
                self.scpi.reset_mock()
                self.scpi.ask.return_value = response
                self.assertEqual(expected, getter())
                self.scpi.ask.assert_called_once_with(query)

    def test_set_record_length_in_manual_mode(self):
        """set_record_length() sets the record length when the horizontal mode is MANUAL."""
        self.scpi.ask.return_value = "MANUAL"

        self.assertTrue(self.instr.set_record_length(10000))

        self.scpi.ask.assert_called_once_with("HORizontal:MODe?")
        self.scpi.write.assert_called_once_with("HORizontal:RECOrdlength 10000")

    def test_set_record_length_in_auto_mode_warns(self):
        """set_record_length() does not set the record length, but logs a warning, in AUTO mode."""
        self.scpi.ask.return_value = "AUTO"

        with self.assertLogs("qmi.instruments.tektronix.mso456", level="WARNING") as logs:
            self.assertFalse(self.instr.set_record_length(10000))

        self.assertIn("horizontal mode is AUTO", logs.output[0])
        self.scpi.write.assert_not_called()

    def test_get_voltage_scaling(self):
        """get_voltage_scaling() queries the three vertical scaling factors."""
        self.scpi.ask.side_effect = ["1.5625E-3", "-128.0", "0.0E+0"]

        scaling = self.instr.get_voltage_scaling()

        self.assertEqual(VoltageScaling(ymult=1.5625e-3, yoff=-128.0, yzero=0.0), scaling)
        self.scpi.ask.assert_has_calls([call("WFMOutpre:YMUlt?"), call("WFMOutpre:YOFf?"), call("WFMOutpre:YZEro?")])

    def test_invalid_responses_raise(self):
        """Unparsable responses raise QMI_InstrumentException."""
        cases = [
            (lambda: self.instr.get_vertical_scale(1), "garbage"),
            (lambda: self.instr.get_channel_display(1), "MAYBE"),
            (lambda: self.instr.get_coupling(1), "GND"),
            (self.instr.get_data_encoding, "FPBINARY"),
            (self.instr.get_horizontal_mode, "XYZ"),
        ]
        for getter, response in cases:
            with self.subTest(response=response):
                self.scpi.ask.return_value = response
                with self.assertRaises(QMI_InstrumentException):
                    getter()

    def test_invalid_arguments_raise(self):
        """Invalid arguments raise QMI_UsageException without sending anything."""
        cases = [
            lambda: self.instr.set_vertical_scale(0, 1.0),
            lambda: self.instr.set_channel_display(9, True),
            lambda: self.instr.get_channel_state(0),
            lambda: self.instr.set_horizontal_mode("XYZ"),
            lambda: self.instr.get_coupling(-1),
            lambda: self.instr.set_coupling(1, "GND"),
            lambda: self.instr.set_data_encoding("FPBinary"),
            lambda: self.instr.set_data_width(4),
            lambda: self.instr.set_data_start(0),
            lambda: self.instr.set_data_stop(0),
        ]
        for i, setter in enumerate(cases):
            with self.subTest(case=i):
                with self.assertRaises(QMI_UsageException):
                    setter()

        self.scpi.write.assert_not_called()
        self.scpi.ask.assert_not_called()

    def test_get_raw_curve_binary(self):
        """get_raw_curve() reads a binary block and decodes it according to encoding and width."""
        values = [-32768, -1, 0, 1, 32767]
        cases = [
            ("RIBINARY", "2", struct.pack(">5h", *values), values),
            ("SRIBINARY", "2", struct.pack("<5h", *values), values),
            ("RPBINARY", "2", struct.pack(">5H", 0, 1, 2, 65534, 65535), [0, 1, 2, 65534, 65535]),
            ("SRPBINARY", "1", bytes([0, 1, 255]), [0, 1, 255]),
            ("RIBINARY", "1", bytes([0x80, 0xFF, 0, 1, 0x7F]), [-128, -1, 0, 1, 127]),
        ]
        for encoding, width, data, expected in cases:
            with self.subTest(encoding=encoding, width=width):
                self.scpi.reset_mock()
                self.transport.reset_mock()
                self.scpi.ask.side_effect = [encoding, width]
                self.scpi.read_binary_data.return_value = data

                raw = self.instr.get_raw_curve(timeout=3.0)

                np.testing.assert_array_equal(np.array(expected), raw)
                self.scpi.write.assert_called_once_with("CURVe?")
                self.scpi.read_binary_data.assert_called_once_with(read_terminator_flag=False, timeout=3.0)
                self.transport.discard_read.assert_called_once_with()

    def test_get_raw_curve_ascii(self):
        """get_raw_curve() parses comma-separated values for ASCII encoding."""
        self.scpi.ask.side_effect = ["ASCII", "-5,0,12,127"]

        raw = self.instr.get_raw_curve()

        np.testing.assert_array_equal(np.array([-5, 0, 12, 127]), raw)
        self.scpi.ask.assert_has_calls([call("DATa:ENCdg?"), call("CURVe?", timeout=5.0)])

    def test_get_raw_curve_odd_length_raises(self):
        """get_raw_curve() raises if the data length does not match the width."""
        self.scpi.ask.side_effect = ["RIBINARY", "2"]
        self.scpi.read_binary_data.return_value = b"\x00\x01\x02"

        with self.assertRaises(QMI_InstrumentException):
            self.instr.get_raw_curve()

    def _set_stream(self, data: bytes):
        """Let the mocked transport return `data` for read(), read_until() and discard_read()."""
        stream = {"data": data}

        def read(nbytes, timeout):
            ret, stream["data"] = stream["data"][:nbytes], stream["data"][nbytes:]
            if len(ret) < nbytes:
                raise QMI_TimeoutException("no data")
            return ret

        def read_until(terminator, timeout):
            index = stream["data"].find(terminator)
            index = len(stream["data"]) if index < 0 else index + len(terminator)
            ret, stream["data"] = stream["data"][:index], stream["data"][index:]
            return ret

        def discard_read():
            stream["data"] = b""

        self.transport.read.side_effect = read
        self.transport.read_until.side_effect = read_until
        self.transport.discard_read.side_effect = discard_read

    def test_set_record_length_and_sample_rate_in_manual_mode(self):
        """Record length and sample rate are set when the horizontal mode is MANUAL."""
        cases = [
            (lambda: self.instr.set_record_length(10000), "HORizontal:RECOrdlength 10000"),
            (lambda: self.instr.set_sample_rate(6.25e9), f"HORizontal:SAMPLERate {6.25e9:.6E}"),
        ]
        for setter, expected in cases:
            with self.subTest(expected=expected):
                self.scpi.reset_mock()
                self.scpi.ask.return_value = "MANUAL"

                self.assertTrue(setter())

                self.scpi.ask.assert_called_once_with("HORizontal:MODe?")
                self.scpi.write.assert_called_once_with(expected)

    def test_set_record_length_and_sample_rate_in_auto_mode_warn(self):
        """Record length and sample rate are not set, but a warning is logged, in AUTO mode."""
        cases = [
            (lambda: self.instr.set_record_length(10000), "Record length"),
            (lambda: self.instr.set_sample_rate(6.25e9), "Sample rate"),
        ]
        for setter, what in cases:
            with self.subTest(what=what):
                self.scpi.reset_mock()
                self.scpi.ask.return_value = "AUTO"

                with self.assertLogs("qmi.instruments.tektronix.mso456", level="WARNING") as logs:
                    self.assertFalse(setter())

                self.assertIn(f"{what} not set: horizontal mode is AUTO", logs.output[0])
                self.scpi.write.assert_not_called()

    def test_set_record_length_invalid(self):
        """Test set_record_length() to raise with an invalid value."""
        self.scpi.ask.side_effect = ["MANUAL"]
        with self.assertRaises(QMI_UsageException):
            self.instr.set_record_length(0)

    def test_get_record_length(self):
        """get_record_length() returns an integer value."""
        record_length = 10000
        self.scpi.ask.side_effect = [f"{record_length}"]

        raw = self.instr.get_record_length()

        self.assertEqual(record_length, raw)
        self.scpi.ask.assert_called_once_with("HORizontal:RECOrdlength?")

    def test_get_sample_rate(self):
        """get_record_length() returns an integer value."""
        sample_rate = 2e7
        self.scpi.ask.side_effect = [f"{sample_rate:.6E}"]

        raw = self.instr.get_sample_rate()

        self.assertEqual(sample_rate, raw)
        self.scpi.ask.assert_called_once_with("HORizontal:SAMPLERate?")

    def test_set_record_duration_invalid_duration(self):
        """See that exception is raised at negative record duration."""
        with self.assertRaises(QMI_UsageException):
            self.instr.set_record_duration(-1.0)

    def test_set_record_duration_auto_mode_without_record_length(self):
        """In AUTO mode without record length, only the horizontal scale is set and no warning is logged."""
        duration = 1e-3
        # Mode query, then record length and sample rate read back by get_record_duration().
        self.scpi.ask.side_effect = ["AUTO", "10000", "1.000000E+07"]

        with self.assertNoLogs("qmi.instruments.tektronix.mso456", level="WARNING"):
            self.instr.set_record_duration(duration)

        self.scpi.write.assert_called_once_with(f"HORizontal:SCAle {duration / self.instr.HORIZONTAL_DIVISIONS:.6E}")
        self.scpi.ask.assert_has_calls([
            call("HORizontal:MODe?"), call("HORizontal:RECOrdlength?"), call("HORizontal:SAMPLERate?")
        ])
        self.assertEqual(3, self.scpi.ask.call_count)

    def test_set_record_duration_auto_mode_with_record_length_warns(self):
        """In AUTO mode, a given record length is ignored with a warning, and only the horizontal scale is set."""
        duration, record_length = 1e-3, 5000
        self.scpi.ask.side_effect = ["AUTO", "10000", "1.000000E+07"]

        with self.assertLogs("qmi.instruments.tektronix.mso456", level="WARNING") as logs:
            self.instr.set_record_duration(duration, record_length=record_length)

        self.assertEqual(1, len(logs.output))
        self.assertIn("record_length ignored in AUTO horizontal mode", logs.output[0])
        self.scpi.write.assert_called_once_with(f"HORizontal:SCAle {duration / 10:.6E}")
        self.assertEqual(3, self.scpi.ask.call_count)

    def test_set_record_duration_manual_mode_without_record_length(self):
        """In MANUAL mode without record length, the sample rate is set from the current record length."""
        duration, record_length = 1e-3, 10000
        expected_sample_rate = record_length / duration
        self.scpi.ask.side_effect = [
            "MANUAL",                       # get_horizontal_mode()
            f"{record_length}",             # get_record_length()
            "MANUAL",                       # set_sample_rate() mode check
            f"{expected_sample_rate:.6E}",  # get_record_duration(): sample rate
            f"{record_length}",             # get_record_duration(): record length
        ]

        with self.assertNoLogs("qmi.instruments.tektronix.mso456", level="WARNING"):
            self.instr.set_record_duration(duration)

        self.scpi.write.assert_called_once_with(f"HORizontal:SAMPLERate {expected_sample_rate:.6E}")
        self.scpi.ask.assert_has_calls([
            call("HORizontal:MODe?"),
            call("HORizontal:RECOrdlength?"),
            call("HORizontal:MODe?"),
            call("HORizontal:SAMPLERate?"),
        ])

    def test_set_record_duration_manual_mode_with_record_length(self):
        """In MANUAL mode with record length, the record length is set and the sample rate is derived from it."""
        duration, record_length = 1e-3, 5000
        expected_sample_rate = record_length / duration
        self.scpi.ask.side_effect = [
            "MANUAL",                       # get_horizontal_mode()
            "MANUAL",                       # set_record_length() mode check
            f"{record_length}",             # get_record_length() read back
            "MANUAL",                       # set_sample_rate() mode check
            f"{expected_sample_rate:.6E}",  # get_record_duration(): sample rate
            f"{record_length}",             # get_record_duration(): record length
        ]

        with self.assertNoLogs("qmi.instruments.tektronix.mso456", level="WARNING"):
            self.instr.set_record_duration(duration, record_length=record_length)

        self.scpi.write.assert_has_calls([
            call(f"HORizontal:RECOrdlength {record_length}"),
            call(f"HORizontal:SAMPLERate {expected_sample_rate:.6E}"),
        ])
        self.assertEqual(2, self.scpi.write.call_count)

    def test_set_record_duration_manual_mode_uses_rounded_record_length(self):
        """In MANUAL mode, the sample rate is derived from the record length as read back from the instrument."""
        duration, record_length, rounded_length = 1e-3, 5003, 5000
        expected_sample_rate = rounded_length / duration
        self.scpi.ask.side_effect = [
            "MANUAL", "MANUAL", f"{rounded_length}", "MANUAL", f"{rounded_length}", f"{expected_sample_rate:.6E}"
        ]

        self.instr.set_record_duration(duration, record_length=record_length)

        self.scpi.write.assert_has_calls([
            call(f"HORizontal:RECOrdlength {record_length}"),
            call(f"HORizontal:SAMPLERate {expected_sample_rate:.6E}"),
        ])

    def test_set_record_duration_mismatch_warns(self):
        """A warning is logged when the resulting record duration deviates more than 1 % from the requested one."""
        duration = 1e-3
        cases = [
            # AUTO mode: the instrument picks a record length and sample rate giving 2 ms.
            ("AUTO", None, ["AUTO", "10000", "5.000000E+06"]),
            # MANUAL mode: the instrument clips the sample rate, giving 2 ms.
            ("MANUAL", None, ["MANUAL", "10000", "MANUAL", "5.000000E+06", "10000"]),
            ("MANUAL", 10000, ["MANUAL", "MANUAL", "10000", "MANUAL", "5.000000E+06", "10000"]),
        ]
        for mode, record_length, responses in cases:
            with self.subTest(mode=mode, record_length=record_length):
                self.scpi.reset_mock()
                self.scpi.ask.side_effect = responses

                with self.assertLogs("qmi.instruments.tektronix.mso456", level="WARNING") as logs:
                    self.instr.set_record_duration(duration, record_length)

                self.assertEqual(1, len(logs.output))
                self.assertIn("Record duration is 0.002 s, requested 0.001 s", logs.output[0])

    def test_set_record_duration_auto_mode_with_record_length_and_mismatch_warns_twice(self):
        """In AUTO mode, both the ignored record length and a duration mismatch are warned about."""
        requested_duration, requested_record_length = 1e-3, 5000
        sample_rate = requested_record_length / requested_duration
        self.scpi.ask.side_effect = ["AUTO", f"{2*requested_record_length}", f"{sample_rate:.6E}"]

        with self.assertLogs("qmi.instruments.tektronix.mso456", level="WARNING") as logs:
            self.instr.set_record_duration(requested_duration, record_length=requested_record_length)

        self.assertEqual(2, len(logs.output))
        self.assertIn("record_length ignored in AUTO horizontal mode", logs.output[0])
        self.assertIn(
            f"Record duration is 0.002 s, requested {requested_duration:.3F} s", logs.output[1]
        )

    def test_set_record_n_periods_invalid_input(self):
        """set_record_n_periods() raises on a non-positive frequency or number of periods, without sending anything."""
        cases = [(0.0, 10), (-1e6, 10), (1e6, 0), (1e6, -2.5), (0.0, 0)]
        for frequency, n_periods in cases:
            with self.subTest(frequency=frequency, n_periods=n_periods):
                with self.assertRaises(QMI_UsageException):
                    self.instr.set_record_n_periods(frequency, n_periods)

        self.scpi.write.assert_not_called()
        self.scpi.ask.assert_not_called()

    def test_set_record_n_periods_auto_mode(self):
        """In AUTO mode, the horizontal scale is set to n_periods / frequency / 10, without warnings."""
        frequency, n_periods = 1e6, 10
        self.scpi.ask.side_effect = [
            "AUTO",          # set_record_duration(): get_horizontal_mode()
            "10000",         # set_record_duration(): get_record_length()
            "1.000000E+09",  # set_record_duration(): get_sample_rate()
            "1.000000E+09",  # get_sample_rate() for the samples-per-period check
        ]

        with self.assertNoLogs("qmi.instruments.tektronix.mso456", level="WARNING"):
            self.instr.set_record_n_periods(frequency, n_periods)

        self.scpi.write.assert_called_once_with(
            f"HORizontal:SCAle {n_periods / frequency / self.instr.HORIZONTAL_DIVISIONS:.6E}"
        )
        self.assertEqual(4, self.scpi.ask.call_count)
        self.assertEqual(call("HORizontal:SAMPLERate?"), self.scpi.ask.call_args)

    def test_set_record_n_periods_auto_mode_with_record_length_warns(self):
        """In AUTO mode, a given record length is ignored with a warning, and only the horizontal scale is set."""
        self.scpi.ask.side_effect = ["AUTO", "10000", "1.000000E+09", "1.000000E+09"]

        with self.assertLogs("qmi.instruments.tektronix.mso456", level="WARNING") as logs:
            self.instr.set_record_n_periods(1e6, 10, record_length=5000)

        self.assertEqual(1, len(logs.output))
        self.assertIn("record_length ignored in AUTO horizontal mode", logs.output[0])
        self.scpi.write.assert_called_once_with(f"HORizontal:SCAle {1e-6:.6E}")

    def test_set_record_n_periods_manual_mode(self):
        """In MANUAL mode, the record length (if given) and the derived sample rate are set, without warnings."""
        frequency, n_periods, record_length = 1e6, 10, 10000
        sample_rate = record_length / (n_periods / frequency)
        cases = [
            (None,
             ["MANUAL", f"{record_length}", "MANUAL"],
             [call(f"HORizontal:SAMPLERate {sample_rate:.6E}")]),
            (record_length,
             ["MANUAL", "MANUAL", f"{record_length}", "MANUAL"],
             [call(f"HORizontal:RECOrdlength {record_length}"), call(f"HORizontal:SAMPLERate {sample_rate:.6E}")]),
        ]
        for given_length, mode_and_length_responses, expected_writes in cases:
            with self.subTest(record_length=given_length):
                self.scpi.reset_mock()
                # Followed by the sample rate read back in set_record_duration() and in set_record_n_periods().
                self.scpi.ask.side_effect = mode_and_length_responses + [f"{sample_rate:.6E}", f"{sample_rate:.6E}"]

                with self.assertNoLogs("qmi.instruments.tektronix.mso456", level="WARNING"):
                    self.instr.set_record_n_periods(frequency, n_periods, given_length)

                self.assertEqual(expected_writes, self.scpi.write.call_args_list)

    def test_set_record_n_periods_coarse_sampling_warns(self):
        """A warning is logged when there are fewer than 10 samples per period."""
        frequency, n_periods = 1e6, 10
        cases = [
            # 50 points at 5 MS/s: the duration matches 10 us, but there are only 5 samples per period.
            ("AUTO", ["AUTO", "50", "5.000000E+06", "5.000000E+06"]),
            ("MANUAL", ["MANUAL", "50", "MANUAL", "5.000000E+06", "5.000000E+06"]),
        ]
        for mode, responses in cases:
            with self.subTest(mode=mode):
                self.scpi.reset_mock()
                self.scpi.ask.side_effect = responses

                with self.assertLogs("qmi.instruments.tektronix.mso456", level="WARNING") as logs:
                    self.instr.set_record_n_periods(frequency, n_periods)

                self.assertEqual(1, len(logs.output))
                self.assertIn("Only 5.0 samples per period, the trace may be too coarse", logs.output[0])

    def test_set_record_n_periods_ten_samples_per_period_does_not_warn(self):
        """Exactly 10 samples per period is fine and does not log a warning."""
        self.scpi.ask.side_effect = ["AUTO", "100", "1.000000E+07", "1.000000E+07"]

        with self.assertNoLogs("qmi.instruments.tektronix.mso456", level="WARNING"):
            self.instr.set_record_n_periods(1e6, 10)

    def test_set_record_n_periods_all_warnings(self):
        """Ignored record length, duration mismatch and coarse sampling are all warned about, in that order."""
        # Requested 10 us, actual 50 / 2.5 MS/s = 20 us; 2.5 samples per period.
        self.scpi.ask.side_effect = ["AUTO", "50", "2.500000E+06", "2.500000E+06"]

        with self.assertLogs("qmi.instruments.tektronix.mso456", level="WARNING") as logs:
            self.instr.set_record_n_periods(1e6, 10, record_length=5000)

        self.assertEqual(3, len(logs.output))
        self.assertIn("record_length ignored in AUTO horizontal mode", logs.output[0])
        self.assertIn("Record duration is 2e-05 s, requested 1e-05 s", logs.output[1])
        self.assertIn("Only 2.5 samples per period", logs.output[2])

    def test_get_record_duration(self):
        """get_record_duration() calculates record duration from record length and sample rate."""
        record_length, sample_rate = 5000, 2e7
        self.scpi.ask.side_effect = [f"{record_length}", f"{sample_rate}"]

        record_duration = self.instr.get_record_duration()

        self.assertAlmostEqual(record_length / sample_rate, record_duration, 6)
        self.scpi.ask.assert_has_calls([call("HORizontal:RECOrdlength?"), call("HORizontal:SAMPLERate?")])

    def test_get_channel_settings(self):
        """get_channel_settings() queries CH<x>? with headers and parses the response."""
        self.scpi.ask.return_value = (
            ':CH3:BANDWIDTH 1.0000E+9;COUPLING DC;DESKEW 0.0E+0;OFFSET 100.0000E-3;POSITION -1.0000;'
            'SCALE 50.0000E-3;TERMINATION 1.0000E+6;:CH3:LABEL:NAME "Probe; A";:CH3:PROBE:GAIN 1.0000\n'
        )

        settings = self.instr.get_channel_settings(3)

        self.assertEqual(ChannelSettings(
            scale=0.05, position=-1.0, offset=0.1, coupling=Coupling.DC, bandwidth=1e9, termination=1e6,
            deskew=0.0, label="Probe; A"
        ), settings)
        self.scpi.write.assert_has_calls([call("HEADer ON"), call("HEADer OFF")])
        self.scpi.ask.assert_called_once_with("CH3?")

    def test_get_channel_settings_optional_missing(self):
        """Settings that are not reported are None."""
        self.scpi.ask.return_value = ":CH1:COUPLING AC;OFFSET 0.0;POSITION 0.0;SCALE 1.0"

        settings = self.instr.get_channel_settings(1)

        self.assertEqual(ChannelSettings(1.0, 0.0, 0.0, Coupling.AC, None, None, None, None), settings)

    def test_get_channel_settings_required_missing(self):
        """A missing required setting raises, and headers are switched off again."""
        self.scpi.ask.return_value = ":CH1:COUPLING AC;OFFSET 0.0;POSITION 0.0"

        with self.assertRaises(QMI_InstrumentException):
            self.instr.get_channel_settings(1)

        self.scpi.write.assert_called_with("HEADer OFF")

    def test_headers_switched_off_after_error(self):
        """Headers are switched off again when the query fails."""
        self.scpi.ask.side_effect = QMI_TimeoutException("timeout")

        with self.assertRaises(QMI_TimeoutException):
            self.instr.get_horizontal_settings()

        self.scpi.write.assert_has_calls([call("HEADer ON"), call("HEADer OFF")])

    def test_get_horizontal_settings(self):
        """get_horizontal_settings() parses HORizontal? with its nested headers."""
        self.scpi.ask.return_value = (
            ':HORIZONTAL:DELAY:MODE 1;TIME 1.0E-6;:HORIZONTAL:MODE MANUAL;MODE:SCALE 4.0E-6;'
            ':HORIZONTAL:RECORDLENGTH 10000;:HORIZONTAL:SAMPLERATE 6.25E+9;:HORIZONTAL:POSITION 50.0'
        )

        settings = self.instr.get_horizontal_settings()

        self.assertEqual(HorizontalSettings(
            mode=HorizontalMode.MANUAL, scale=4e-6, record_length=10000, sample_rate=6.25e9, position=50.0,
            delay_mode=True, delay_time=1e-6
        ), settings)
        self.scpi.ask.assert_called_once_with("HORizontal?")

    def test_get_horizontal_settings_repeated_relative_nodes(self):
        """Settings are also found if the instrument repeats nodes in relative headers."""
        self.scpi.ask.return_value = (
            ':HORIZONTAL:MODE AUTO;MODE:SCALE 1.0E-3;MODE:RECORDLENGTH 1000;MODE:SAMPLERATE 1.0E+6'
        )

        settings = self.instr.get_horizontal_settings()

        self.assertEqual(HorizontalSettings(HorizontalMode.AUTO, 1e-3, 1000, 1e6, None, None, None), settings)

    def test_get_data_settings(self):
        """get_data_settings() parses DATa?."""
        self.scpi.ask.return_value = ':DATA:SOURCE CH2;START 1;STOP 10000;ENCDG SRIBINARY;WIDTH 2'

        settings = self.instr.get_data_settings()

        self.assertEqual(DataSettings("CH2", DataEncoding.SRIBINARY, 2, 1, 10000), settings)
        self.scpi.ask.assert_called_once_with("DATa?")

    def test_get_waveform_preamble(self):
        """get_waveform_preamble() parses WFMOutpre?."""
        self.scpi.ask.return_value = make_preamble()

        preamble = self.instr.get_waveform_preamble()

        self.assertEqual(WaveformPreamble(
            byte_nr=2, bit_nr=16, encoding="BINARY", binary_format="RI", byte_order="MSB",
            waveform_id="Ch1, DC coupling; 100.0mV/div, 4.000us/div, 1000 points, Sample mode",
            number_of_points=3, x_unit="s", x_increment=1e-9, x_zero=-2e-9, point_offset=0.0, y_unit="V",
            y_multiplier=0.5, y_offset=10.0, y_zero=0.25
        ), preamble)
        self.assertEqual(VoltageScaling(0.5, 10.0, 0.25), preamble.voltage_scaling)
        self.scpi.ask.assert_called_once_with("WFMOutpre?")

    def test_get_waveform_data_binary(self):
        """get_waveform_data() reads WAVFrm? and decodes the binary block according to the preamble."""
        cases = [
            (dict(byt_nr=2, bn_fmt="RI", byt_or="MSB"), struct.pack(">3h", 10, 12, -8), [10, 12, -8]),
            (dict(byt_nr=2, bn_fmt="RI", byt_or="LSB"), struct.pack("<3h", 10, 12, -8), [10, 12, -8]),
            (dict(byt_nr=1, bn_fmt="RP", byt_or="MSB"), bytes([10, 12, 255]), [10, 12, 255]),
            (dict(byt_nr=4, bn_fmt="FP", byt_or="LSB"), struct.pack("<3f", 10.5, 12, -8), [10.5, 12, -8]),
        ]
        for preamble, data, expected in cases:
            for terminator in (b"\n", b""):
                with self.subTest(preamble=preamble, terminator=terminator):
                    self.scpi.reset_mock()
                    length = str(len(data)).encode()
                    block = b"#" + str(len(length)).encode() + length + data
                    self._set_stream(make_preamble(**preamble).encode() + b";:CURVE " + block + terminator)

                    waveform = self.instr.get_waveform_data(timeout=3.0)

                    np.testing.assert_array_equal(expected, waveform.raw)
                    self.assertEqual(preamble["bn_fmt"], waveform.preamble.binary_format)
                    self.scpi.write.assert_has_calls([call("HEADer ON"), call("WAVFrm?"), call("HEADer OFF")])
                    # The next response must not be mixed up with the rest of this one.
                    self.assertEqual(b"", self.transport.read_until(b"\n", 0.0))

    def test_get_waveform_data_ascii(self):
        """get_waveform_data() parses ASCII curve data."""
        self._set_stream(make_preamble(byt_nr=1, encdg="ASCII").encode() + b";:CURVE -5,0,12,127\n")

        waveform = self.instr.get_waveform_data()

        np.testing.assert_array_equal([-5, 0, 12, 127], waveform.raw)

    def test_get_waveform_data_errors(self):
        """get_waveform_data() raises on a missing curve, a bad block or an odd data length."""
        cases = [
            make_preamble().encode() + b"\n",
            make_preamble().encode() + b";:CURVE #0",
            make_preamble().encode() + b";:CURVE #1A",
            make_preamble().encode() + b";:CURVE #13\x00\x01\x02\n",
            make_preamble(bn_fmt="XX").encode() + b";:CURVE #12\x00\x01\n",
        ]
        for stream in cases:
            with self.subTest(stream=stream):
                self.scpi.reset_mock()
                self._set_stream(stream)
                with self.assertRaises(QMI_InstrumentException):
                    self.instr.get_waveform_data()

                self.scpi.write.assert_called_with("HEADer OFF")

    def test_get_waveform(self):
        """get_waveform() selects the source, reads WAVFrm? and converts the data to time and voltage."""
        self._set_stream(make_preamble(byt_nr=1).encode() + b";:CURVE #13" + bytes([10, 12, 8]) + b"\n")

        times, volts = self.instr.get_waveform(2)

        self.scpi.write.assert_has_calls([call("DATa:SOUrce CH2"), call("HEADer ON"), call("WAVFrm?")])
        np.testing.assert_allclose([-2e-9, -1e-9, 0.0], times)
        np.testing.assert_allclose([0.25, 1.25, -0.75], volts)

    def test_rpc_constants(self):
        """The channel counts are available through the instrument proxy."""
        self.assertEqual(8, self.instr.MAX_CHANNELS)
        self.assertEqual(8, self.instr.DIG_CHANNELS)

    def test_is_operations_finished(self):
        """is_operations_finished() queries *OPC? with the given timeout."""
        self.scpi.ask.return_value = "1\n"

        self.instr.is_operations_finished(3.0)

        self.scpi.ask.assert_called_once_with("*OPC?", timeout=3.0)

    def test_is_operations_finished_unexpected_response(self):
        """is_operations_finished() raises on an unexpected *OPC? response."""
        self.scpi.ask.return_value = "0"
        with self.assertRaises(QMI_InstrumentException):
            self.instr.is_operations_finished(3.0)

    def test_is_operations_finished_timeout(self):
        """A timeout while waiting for *OPC? is passed on."""
        self.scpi.ask.side_effect = QMI_TimeoutException("timeout")
        with self.assertRaises(QMI_TimeoutException):
            self.instr.is_operations_finished(0.5)

    def test_set_channel_impedance(self):
        """set_channel_impedance() sets the termination to 50 ohm ("low") or 1 Mohm ("high"), case-insensitively."""
        cases = [
            (2, "low", "CH2:TERmination 5.000000E+01"),
            (2, "high", "CH2:TERmination 1.000000E+06"),
            (8, "LOW", "CH8:TERmination 5.000000E+01"),
            (1, "High", "CH1:TERmination 1.000000E+06"),
        ]
        for channel, impedance, expected in cases:
            with self.subTest(impedance=impedance):
                self.scpi.reset_mock()
                self.instr.set_channel_impedance(channel, impedance)
                self.scpi.write.assert_called_once_with(expected)

    def test_set_channel_impedance_invalid(self):
        """An invalid impedance or channel raises QMI_UsageException without sending anything."""
        cases = [(1, "medium"), (1, "50"), (0, "low"), (9, "high")]
        for channel, impedance in cases:
            with self.subTest(channel=channel, impedance=impedance):
                with self.assertRaises(QMI_UsageException):
                    self.instr.set_channel_impedance(channel, impedance)

        self.scpi.write.assert_not_called()

    def test_get_channel_impedance(self):
        """get_channel_impedance() returns the termination in ohm."""
        for response, expected in (("50.0000", 50.0), ("1.0000E+6", 1e6)):
            with self.subTest(response=response):
                self.scpi.reset_mock()
                self.scpi.ask.return_value = response

                self.assertEqual(expected, self.instr.get_channel_impedance(3))

                self.scpi.ask.assert_called_once_with("CH3:TERmination?")

        with self.assertRaises(QMI_UsageException):
            self.instr.get_channel_impedance(9)

    def test_autoset(self):
        """test autoset() function."""
        self.scpi.ask.return_value = "1"
        self.instr.autoset()
        self.scpi.ask.assert_called_once_with("*OPC?", timeout=30.0)
        self.scpi.write.assert_called_once_with("AUTOSet EXECute")

    def test_set_a_trigger_source_channel(self):
        """set_a_trigger_source_channel() sets an analog channel, a digital channel, the line or the aux input."""
        cases = [
            ((1,), {}, "TRIGger:A:EDGE:SOUrce CH1"),
            ((8,), {}, "TRIGger:A:EDGE:SOUrce CH8"),
            ((2,), {"digital": 0}, "TRIGger:A:EDGE:SOUrce CH2_D0"),
            ((2,), {"digital": 7}, "TRIGger:A:EDGE:SOUrce CH2_D7"),
            (("LINE",), {}, "TRIGger:A:EDGE:SOUrce LINE"),
            (("AUX",), {}, "TRIGger:A:EDGE:SOUrce AUX"),
            (("AUXiliary",), {}, "TRIGger:A:EDGE:SOUrce AUXiliary"),
        ]
        for args, kwargs, expected in cases:
            with self.subTest(args=args, kwargs=kwargs):
                self.scpi.reset_mock()
                self.instr.set_a_trigger_source_channel(*args, **kwargs)
                self.scpi.write.assert_called_once_with(expected)

    def test_set_a_trigger_source_channel_invalid(self):
        """An invalid source raises without sending anything."""
        cases = [
            ((0,), {}, QMI_UsageException),
            ((9,), {}, QMI_UsageException),
            ((1,), {"digital": -1}, QMI_UsageException),
            ((1,), {"digital": 8}, QMI_UsageException),
            (("CH1",), {}, QMI_UsageException),
            (("EXT",), {}, QMI_UsageException),
            ((1.0,), {}, ValueError),
        ]
        for args, kwargs, exception in cases:
            with self.subTest(args=args, kwargs=kwargs):
                with self.assertRaises(exception):
                    self.instr.set_a_trigger_source_channel(*args, **kwargs)

        self.scpi.write.assert_not_called()

    def test_get_a_trigger_source_channel(self):
        """get_a_trigger_source_channel() returns the trigger source."""
        self.scpi.ask.return_value = "CH2_D3"

        self.assertEqual("CH2_D3", self.instr.get_a_trigger_source_channel())

        self.scpi.ask.assert_called_once_with("TRIGger:A:EDGE:SOUrce?")

    def test_run(self):
        """run() starts acquisition without changing the stop-after mode."""
        self.instr.start_acquisition()
        self.scpi.write.assert_called_once_with("ACQuire:STATE RUN")

    def test_set_stop_after(self):
        """set_stop_after() accepts StopAfter members and SCPI mnemonics."""
        cases = [
            (StopAfter.SEQUENCE, "ACQuire:STOPAfter SEQuence"),
            (StopAfter.RUNSTOP, "ACQuire:STOPAfter RUNSTop"),
            ("seq", "ACQuire:STOPAfter SEQuence"),
            ("RUNSTOP", "ACQuire:STOPAfter RUNSTop"),
        ]
        for stop_after, expected in cases:
            with self.subTest(stop_after=stop_after):
                self.scpi.reset_mock()
                self.instr.set_stop_after(stop_after)
                self.scpi.write.assert_called_once_with(expected)

        self.scpi.reset_mock()
        with self.assertRaises(QMI_UsageException):
            self.instr.set_stop_after("ONCE")
        self.scpi.write.assert_not_called()

    def test_get_stop_after(self):
        """get_stop_after() parses the response."""
        for response, expected in (("SEQUENCE", StopAfter.SEQUENCE), ("RUNSTOP", StopAfter.RUNSTOP)):
            with self.subTest(response=response):
                self.scpi.reset_mock()
                self.scpi.ask.return_value = response
                self.assertEqual(expected, self.instr.get_stop_after())
                self.scpi.ask.assert_called_once_with("ACQuire:STOPAfter?")

        self.scpi.ask.return_value = "FOREVER"
        with self.assertRaises(QMI_InstrumentException):
            self.instr.get_stop_after()


if __name__ == "__main__":
    unittest.main()
