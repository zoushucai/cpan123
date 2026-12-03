"""验证百度目录转存的路径、空目录和明确未命中回退。"""

import hashlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from cpan123 import Pan123OpenAPI
from cpan123.Auth import Auth
from cpan123.FileList import FileList
from cpan123.Uploader import Uploader

CONTENT = b"verified payload"
MD5 = hashlib.md5(CONTENT).hexdigest()
PREUPLOAD = {
    "reuse": False,
    "preuploadID": "fixture-upload",
    "sliceSize": 8,
    "servers": ["https://openapi-upload.123pan.com"],
}


def client_fixture():
    """构造只使用模拟接口的百度和 123 客户端。"""
    auth = Mock(spec=Auth)
    client = Pan123OpenAPI.__new__(Pan123OpenAPI)
    client.filelist = FileList(auth)
    client.filelist.ensure_remote_dir = Mock(return_value=91)
    client.uploader = Mock(spec=Uploader)
    source_files = {
        "/source": [
            {"path": "/source/hit.pdf", "isdir": 0, "fs_id": 11, "size": len(CONTENT)},
            {"path": "/source/sub", "isdir": 1},
            {"path": "/source/empty", "isdir": 1},
            {"path": "/source/rejected.zip", "isdir": 0, "fs_id": 13, "size": len(CONTENT)},
        ],
        "/source/sub": [{"path": "/source/sub/miss.zip", "isdir": 0, "fs_id": 12, "size": len(CONTENT)}],
        "/source/empty": [],
    }
    source_list = Mock()
    source_list.get_file_list.side_effect = lambda **kwargs: {"errno": 0, "list": source_files[kwargs["path"]]}

    def export(data: dict, *, source_path: str, web_cookie: str | None) -> dict:
        assert source_path == "/source"
        assert web_cookie == "cookie-fixture"
        return {
            "commonPath": source_path,
            "files": [{"path": item["path"], "size": str(item["size"]), "etag": MD5} for item in data["list"]],
        }

    source_list.toshare123_v2.side_effect = export
    source = SimpleNamespace(filelist=source_list, downfile=Mock())
    return client, source, auth


def test_transfers_tree_using_prepared_task_only_on_miss() -> None:
    """秒传命中和未命中文件都落到同一目标根，拒绝响应不触发下载。"""
    client, source, auth = client_fixture()
    auth.request_json.side_effect = [
        {"code": 0, "data": {"reuse": True, "fileID": 201}},
        {"code": 403, "data": None},
        {"code": 0, "data": PREUPLOAD},
    ]
    staged = []

    def download(fs_id: int, src: str, size: int, md5: str, destination: Path, *, web_cookie: str) -> Path:
        assert (fs_id, src, size, md5, web_cookie) == (12, "/source/sub/miss.zip", len(CONTENT), MD5, "cookie-fixture")
        staged.append(destination)
        destination.write_bytes(CONTENT)
        return destination

    def upload(source_path: Path, data: dict, **kwargs) -> dict:
        assert source_path.read_bytes() == CONTENT
        assert data is PREUPLOAD
        assert kwargs == {"expected_md5": MD5, "expected_size": len(CONTENT), "show_progress": False}
        return {"fileID": 202, "completed": True}

    source.downfile.download_for_transfer.side_effect = download
    client.uploader.upload_prepared_file.side_effect = upload

    result = client.transfer_baidu_directory(
        source, "/source", "/target", web_cookie="cookie-fixture", fallback_download=True, show_progress=False
    )

    assert [call.kwargs["path"] for call in source.filelist.get_file_list.call_args_list] == [
        "/source",
        "/source/sub",
        "/source/empty",
    ]
    assert [call.kwargs["json"]["filename"] for call in auth.request_json.call_args_list] == [
        "/target/hit.pdf",
        "/target/rejected.zip",
        "/target/sub/miss.zip",
    ]
    assert all(call.kwargs["json"]["containDir"] is True for call in auth.request_json.call_args_list)
    client.filelist.ensure_remote_dir.assert_called_once_with("/target/empty", verbose=False)
    source.downfile.download_for_transfer.assert_called_once()
    client.uploader.upload_prepared_file.assert_called_once()
    assert not staged[0].exists()
    assert [item["status"] for item in result["results"]] == ["reused", "failed", "uploaded"]
    assert result["success_count"] == 2
    assert result["empty_directory_count"] == 1


def test_default_and_invalid_preupload_do_not_download() -> None:
    """未开启回退或服务端给出不完整任务时，文件正文不传输。"""
    for enabled, expected_status in ((False, "missed"), (True, "failed")):
        client, source, auth = client_fixture()
        auth.request_json.return_value = {"code": 0, "data": {"reuse": False}}

        result = client.transfer_baidu_directory(
            source, "/source", "/target", web_cookie="cookie-fixture", fallback_download=enabled
        )

        source.downfile.download_for_transfer.assert_not_called()
        client.uploader.upload_prepared_file.assert_not_called()
        assert all(item["status"] == expected_status for item in result["results"])


@pytest.mark.parametrize(
    ("delete_after_upload", "uploaded", "preexisting", "retained"),
    [
        (True, True, False, False),
        (False, True, False, True),
        (True, False, False, True),
        (True, True, True, True),
    ],
)
def test_configured_download_directory_and_cleanup(
    tmp_path: Path, delete_after_upload: bool, uploaded: bool, preexisting: bool, retained: bool
) -> None:
    """保留策略只影响本次下载的文件，且在上传确认成功后才删除。"""
    client, source, auth = client_fixture()
    auth.request_json.side_effect = [
        {"code": 0, "data": {"reuse": True, "fileID": 201}},
        {"code": 0, "data": {"reuse": True, "fileID": 202}},
        {"code": 0, "data": PREUPLOAD},
    ]
    target = tmp_path / "sub" / "miss.zip"
    if preexisting:
        target.parent.mkdir()
        target.write_bytes(CONTENT)

    def download(_fid: int, _src: str, _size: int, _md5: str, destination: Path, **_kwargs) -> Path:
        assert destination == target
        destination.write_bytes(CONTENT)
        return destination

    source.downfile.download_for_transfer.side_effect = download
    if uploaded:
        client.uploader.upload_prepared_file.return_value = {"completed": True, "fileID": 203}
    else:
        client.uploader.upload_prepared_file.side_effect = RuntimeError("simulated upload failure")

    result = client.transfer_baidu_directory(
        source,
        "/source",
        "/target",
        web_cookie="cookie-fixture",
        fallback_download=True,
        download_dir=tmp_path,
        delete_after_upload=delete_after_upload,
    )

    miss = result["results"][-1]
    assert miss["status"] == ("uploaded" if uploaded else "failed")
    assert miss.get("local_path") == (str(target) if retained else None)
    assert target.exists() is retained
    assert source.downfile.download_for_transfer.call_count == (0 if preexisting else 1)
