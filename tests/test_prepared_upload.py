"""验证续用 123 V2 预上传会话时的校验和分片流程。"""

import hashlib
from importlib import import_module
from pathlib import Path
from unittest.mock import Mock, call

import pytest

from cpan123.Auth import Auth
from cpan123.File2 import File2
from cpan123.Uploader import Uploader, is_valid_preupload

PAYLOAD = b"abcdefghij"
EXPECTED_MD5 = "a925576942e94b2ef57a066101b48876"
TASK = {
    "reuse": False,
    "preuploadID": "prepared-123",
    "sliceSize": 4,
    "servers": ["http://openapi-upload.123242.com"],
}


@pytest.fixture
def prepared_uploader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Uploader, Mock, Path]:
    """提供固定文件和不会联网的分片接口。"""
    source = tmp_path / "transfer.bin"
    source.write_bytes(PAYLOAD)
    uploader = Uploader(Mock(spec=Auth))
    file_api = Mock(spec=File2)
    file_api.slice.return_value = {"code": 0, "message": "ok"}
    file_api.upload_complete.return_value = {"code": 0, "data": {"completed": True, "fileID": 87}}
    monkeypatch.setattr(uploader, "file2", file_api)
    monkeypatch.setattr(import_module("cpan123.Uploader").time, "sleep", Mock())
    return uploader, file_api, source


def test_prepared_upload_uses_existing_task(prepared_uploader: tuple[Uploader, Mock, Path]) -> None:
    """按服务端分片大小上传，以已有任务完成文件。"""
    uploader, file_api, source = prepared_uploader

    result = uploader.upload_prepared_file(
        source, TASK, expected_md5=EXPECTED_MD5.upper(), expected_size=len(PAYLOAD), show_progress=False
    )

    assert result == {"completed": True, "fileID": 87}
    file_api.create.assert_not_called()
    assert file_api.slice.call_args_list == [
        call(
            preuploadID="prepared-123",
            sliceNo=index,
            sliceMD5=hashlib.md5(chunk).hexdigest(),
            slice=chunk,
            upload_server="https://openapi-upload.123242.com",
        )
        for index, chunk in enumerate((b"abcd", b"efgh", b"ij"), start=1)
    ]
    file_api.upload_complete.assert_called_once_with(preuploadID="prepared-123")


def test_existing_upload_reports_progress_through_shared_chunks(
    prepared_uploader: tuple[Uploader, Mock, Path],
) -> None:
    """已有的分片上传入口仍创建任务，并按原顺序报告阶段。"""
    uploader, file_api, source = prepared_uploader
    on_status = Mock()
    file_api.create.return_value = {"code": 0, "data": TASK}
    file_api.upload_complete.side_effect = [
        {"code": 20103, "data": None},
        {"code": 0, "data": {"completed": True, "fileID": 87}},
    ]

    result = uploader.upload_file_chunked(
        source, containDir=True, remote_path="/saved/sub/file.bin", show_progress=False, status_callback=on_status
    )

    assert result == {"completed": True, "fileID": 87}
    file_api.create.assert_called_once_with(
        parentFileID=0,
        filename="/saved/sub/file.bin",
        etag=EXPECTED_MD5,
        size=len(PAYLOAD),
        duplicate=1,
        containDir=True,
    )
    assert file_api.upload_complete.call_count == 2
    progress = [(status.args[0]["stage"], status.args[0]["uploaded_parts"]) for status in on_status.call_args_list]
    assert progress == [
        ("uploading", 0),
        ("uploading", 1),
        ("uploading", 2),
        ("uploading", 3),
        ("confirming", 3),
        ("done", 3),
    ]


@pytest.mark.parametrize(
    ("expected_size", "expected_md5", "message"),
    [
        (len(PAYLOAD) + 1, EXPECTED_MD5, "大小"),
        (len(PAYLOAD), "0" * 32, "MD5"),
    ],
)
def test_prepared_upload_validates_bytes_before_request(
    prepared_uploader: tuple[Uploader, Mock, Path], expected_size: int, expected_md5: str, message: str
) -> None:
    """校验失败时不上传分片或确认任务。"""
    uploader, file_api, source = prepared_uploader
    with pytest.raises(ValueError, match=message):
        uploader.upload_prepared_file(
            source, TASK, expected_md5=expected_md5, expected_size=expected_size, show_progress=False
        )
    file_api.create.assert_not_called()
    file_api.slice.assert_not_called()
    file_api.upload_complete.assert_not_called()


def test_failed_slice_stops_prepared_upload(prepared_uploader: tuple[Uploader, Mock, Path]) -> None:
    """分片接口返回错误后停止上传和确认。"""
    uploader, file_api, source = prepared_uploader
    file_api.slice.side_effect = [{"code": 0}, {"code": 429}]
    with pytest.raises(RuntimeError, match="分片 2"):
        uploader.upload_prepared_file(
            source, TASK, expected_md5=EXPECTED_MD5, expected_size=len(PAYLOAD), show_progress=False
        )
    assert file_api.slice.call_count == 2
    file_api.create.assert_not_called()
    file_api.upload_complete.assert_not_called()


@pytest.mark.parametrize(
    "changes",
    [
        {"reuse": True},
        {"reuse": "false"},
        {"preuploadID": False},
        {"sliceSize": 0},
        {"servers": ["https://openapi-upload.123242.com.example.invalid"]},
    ],
)
def test_prepared_upload_requires_usable_miss(changes: dict[str, object]) -> None:
    """只有明确未命中且预上传字段齐全时才可继续。"""
    assert not is_valid_preupload(TASK | changes)
    assert is_valid_preupload(TASK)
