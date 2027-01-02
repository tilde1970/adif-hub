"""ADIF knows no Wavelog status: it is written as an APP_ field."""
from adif_hub.core.adif_parser import AdifParser, AdifWriter
from adif_hub.core.qso import QSO


def test_written_with_app_prefix_and_both_names_are_read():
    text = AdifWriter.record(QSO(call="DL1AAA", wavelog_qso_upload_status="Y"))
    assert "<APP_WAVELOG_QSO_UPLOAD_STATUS:1>Y" in text.upper()
    assert "<WAVELOG_QSO" not in text.upper()
    old = "<CALL:6>DL1AAA<WAVELOG_QSO_UPLOAD_STATUS:1>Y<EOR>"   # files so far
    for adif in (text, old):
        qso = next(AdifParser.stream_string(adif))
        assert qso.wavelog_qso_upload_status == "Y" and not qso.extra
