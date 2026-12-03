"""验证秒传路径和创建任务的行为。"""

from unittest.mock import Mock

import pytest

from cpan123.Auth import Auth
from cpan123.FileList import FileList, resolve_destination_path
from cpan123.model.Base import Share123FileModel

_ITEM = {"etag": "0123456789abcdef0123456789abcdef", "size": "123", "path": "/来源/子目录/文件.pdf"}
_REUSED = {"code": 0, "data": {"reuse": True, "fileID": 12}}


@pytest.mark.parametrize(
    ("target", "item", "source", "expected"),
    [
        ("/目标", "/来源/文件.pdf", None, "/目标/来源/文件.pdf"),
        ("/目标", "/来源/子目录/文件.pdf", "/来源", "/目标/子目录/文件.pdf"),
        (r"\目标\书籍", r"\来源\子目录\文件.pdf", r"\来源", "/目标/书籍/子目录/文件.pdf"),
        ("/目标", "子目录/文件.pdf", "/来源/根目录", "/目标/子目录/文件.pdf"),
        ("/", "//来源/./子目录//文件.pdf", "/来源", "/子目录/文件.pdf"),
    ],
)
def test_destination_path(target: str, item: str, source: str | None, expected: str) -> None:
    """保留目标目录和源文件相对于清单根目录的层级。"""
    assert resolve_destination_path(target, item, source) == expected


@pytest.mark.parametrize(
    ("target", "item", "source"),
    [
        ("/目标", "../文件.pdf", None),
        ("/目标", r"子目录\..\文件.pdf", None),
        ("/目标/../目录", "文件.pdf", None),
        ("/目标", "/来源/文件.pdf", "/来源/../其他"),
        ("/目标", "/来源归档/文件.pdf", "/来源"),
        ("/目标", "/来源", "/来源"),
        ("/目标", "/", None),
        ("/目标", "", None),
        ("/目标", "/来源/", None),
    ],
)
def test_invalid_destination_path(target: str, item: str, source: str | None) -> None:
    """拒绝上级目录、源目录之外的绝对文件路径和空文件名。"""
    with pytest.raises(ValueError):
        resolve_destination_path(target, item, source)


@pytest.mark.parametrize("container", ["list", "data", "files"])
def test_rapid_uses_common_path(container: str) -> None:
    """三种清单格式都按 commonPath 拼接绝对条目。"""
    auth = Mock(spec=Auth)
    auth.request_json.return_value = _REUSED
    client = FileList(auth)

    result = client.rapid({container: [_ITEM], "commonPath": "/来源"}, current_path="/目标")

    assert result == {"results": [True], "success_count": 1, "failure_count": 0}
    assert auth.request_json.call_args.kwargs["json"]["filename"] == "/目标/子目录/文件.pdf"


def test_rapid_keeps_target_for_absolute_single_item() -> None:
    """单文件的绝对来源路径也必须放入指定的目标目录。"""
    auth = Mock(spec=Auth)
    auth.request_json.return_value = _REUSED
    client = FileList(auth)

    result = client.rapid(_ITEM, current_path="/目标")

    assert result == {"results": [True], "success_count": 1, "failure_count": 0}
    assert auth.request_json.call_args.kwargs["json"]["filename"] == "/目标/来源/子目录/文件.pdf"


def test_rapid_does_not_submit_path_outside_common_path() -> None:
    """源路径核对失败时不提交创建请求。"""
    auth = Mock(spec=Auth)
    client = FileList(auth)

    result = client.rapid({"list": [_ITEM], "commonPath": "/其他来源"}, current_path="/目标")

    assert result == {"results": [False], "success_count": 0, "failure_count": 1}
    auth.request_json.assert_not_called()


def test_raw_rapid_response_preserves_preupload_fields() -> None:
    """确认未秒传时，保留调用方后续处理需要的预上传信息。"""
    auth = Mock(spec=Auth)
    response = {"code": 0, "data": {"reuse": False, "preuploadID": "pending", "sliceSize": 1048576}}
    auth.request_json.return_value = response
    client = FileList(auth)
    item = Share123FileModel.model_validate(_ITEM)

    assert client._create_rapid_task(item, "/目标/文件.pdf", 1) is response
    auth.request_json.assert_called_once()


def test_raw_rapid_task_does_not_repeat_uncertain_request() -> None:
    """传输错误之后保留未知结果，不重复提交创建。"""
    auth = Mock(spec=Auth)
    auth.request_json.side_effect = TimeoutError("请求结果未明")
    client = FileList(auth)
    item = Share123FileModel.model_validate(_ITEM)

    with pytest.raises(ValueError, match="safe_create"):
        client._create_rapid_task(item, "/目标/文件.pdf", 1)

    auth.request_json.assert_called_once()
