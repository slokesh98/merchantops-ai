"""CSV parsing, bounded reads, and validation-only command-line behavior."""

from dataclasses import replace
import io

import pandas as pd
import pytest

from merchantops_ai.config import load_config
from merchantops_ai.ingestion import load_csv, main
from merchantops_ai.validation import COLUMNS, DatasetValidationError


def test_bytes_path_and_stream_produce_the_same_typed_data(csv_bytes, tmp_path):
    path = tmp_path / "sample.csv"
    path.write_bytes(csv_bytes)
    expected = load_csv(csv_bytes)
    pd.testing.assert_frame_equal(load_csv(path), expected)
    pd.testing.assert_frame_equal(load_csv(io.BytesIO(csv_bytes)), expected)
    assert expected.loc[0, "region"] == "NA"
    assert expected.loc[0, "request_id"] == "000001"


def test_utf8_bom_is_supported(csv_bytes):
    assert len(load_csv(b"\xef\xbb\xbf" + csv_bytes)) == 2


def test_header_only_is_valid_but_empty_file_is_not():
    frame = load_csv((",".join(COLUMNS) + "\n").encode())
    assert frame.empty
    assert str(frame["received_at"].dtype) == "datetime64[ns, UTC]"
    with pytest.raises(DatasetValidationError, match="file is empty"):
        load_csv(b"")


@pytest.mark.parametrize("payload", [b"\xff\xfe", b"\x80invalid"])
def test_invalid_utf8_is_rejected(payload):
    with pytest.raises(DatasetValidationError, match="UTF-8"):
        load_csv(payload)


def test_duplicate_and_unexpected_headers_are_rejected_before_pandas(csv_bytes):
    with pytest.raises(DatasetValidationError, match="Duplicate column headers"):
        load_csv(csv_bytes.replace(b"failure_stage", b"error_code", 1))
    with pytest.raises(DatasetValidationError, match="Unexpected columns"):
        load_csv(csv_bytes.replace(b"failure_stage", b"extra", 1))


@pytest.mark.parametrize("bad_row", [b"one,two", b"\n", b'"unclosed', b'"quoted"trailing'])
def test_bad_csv_records_are_rejected(bad_row):
    header = (",".join(COLUMNS) + "\n").encode()
    with pytest.raises(DatasetValidationError):
        load_csv(header + bad_row)


def test_one_invalid_row_rejects_whole_dataset(csv_bytes):
    invalid = csv_bytes.replace(b",CA,MODIFY,", b",INVALID,MODIFY,")
    with pytest.raises(DatasetValidationError, match="not supported") as error:
        load_csv(invalid)
    assert error.value.issues[0].row == 3


def test_byte_limit_accepts_exact_boundary_and_rejects_next_byte(csv_bytes):
    config = load_config()
    config = replace(config, uploads=replace(config.uploads, max_bytes=len(csv_bytes)))
    assert len(load_csv(csv_bytes, config)) == 2
    with pytest.raises(DatasetValidationError, match="size limit"):
        load_csv(csv_bytes + b"\n", config)


def test_binary_stream_read_is_bounded(csv_bytes):
    class RecordingStream(io.BytesIO):
        requested = None

        def read(self, size=-1):
            self.requested = size
            return super().read(size)

    config = load_config()
    config = replace(config, uploads=replace(config.uploads, max_bytes=10))
    stream = RecordingStream(csv_bytes)
    with pytest.raises(DatasetValidationError, match="size limit"):
        load_csv(stream, config)
    assert stream.requested == 11


def test_row_limit_accepts_exact_boundary_and_rejects_extra_record(csv_bytes):
    config = load_config()
    config = replace(config, uploads=replace(config.uploads, max_rows=2))
    assert len(load_csv(csv_bytes, config)) == 2
    config = replace(config, uploads=replace(config.uploads, max_rows=1))
    with pytest.raises(DatasetValidationError, match="Maximum of 1 records"):
        load_csv(csv_bytes, config)


def test_binary_stream_short_reads_do_not_accept_a_partial_dataset(csv_bytes):
    class ChunkedStream(io.BytesIO):
        def read(self, size=-1):
            return super().read(min(size, 7))

    assert len(load_csv(ChunkedStream(csv_bytes))) == 2


def test_unreadable_file_and_text_stream_have_clear_errors(tmp_path):
    with pytest.raises(DatasetValidationError, match="Cannot read CSV source"):
        load_csv(tmp_path / "missing.csv")
    with pytest.raises(DatasetValidationError, match="text streams are not supported"):
        load_csv(io.StringIO("text"))


def test_cli_success_reports_metadata_not_records(csv_bytes, tmp_path, capsys):
    path = tmp_path / "sample.csv"
    path.write_bytes(csv_bytes)
    assert main([str(path)]) == 0
    output = capsys.readouterr()
    assert "Validated 2 records" in output.out
    assert "Receipt range (UTC):" in output.out
    assert "000042" not in output.out
    assert output.err == ""


def test_cli_invalid_dataset_is_nonzero_without_traceback(tmp_path, capsys):
    path = tmp_path / "invalid.csv"
    path.write_bytes(b"secret uploaded text")
    assert main([str(path)]) == 1
    output = capsys.readouterr()
    assert "Dataset validation failed" in output.err
    assert "secret uploaded text" not in output.err
    assert "Traceback" not in output.err
    assert output.out == ""
