"""验证异步复制的请求契约、参数边界与原始响应透传。"""

from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from cpan123.Auth import Auth
from cpan123.File import File
from cpan123.utils.Constants import API


@pytest.fixture
def auth() -> Mock:
    """提供不读取凭据、不发送真实请求的授权对象。"""
    return Mock(spec=Auth)


@pytest.mark.parametrize("target_directory", [0, 123])
def test_copy_submits_documented_body_and_returns_acceptance(auth: Mock, target_directory: int) -> None:
    """复制仅返回受理任务 ID，不伪装成已完成或自动查询进度。"""
    response = {"code": 0, "message": "ok", "data": {"taskId": 456}}
    auth.request_json.return_value = response

    result = File(auth).copy([12, 34], targetDirId=target_directory)

    assert result is response
    assert "status" not in result["data"]
    assert API.FilePath.COPY == "https://open-api.123pan.com/api/v1/file/async/copy"
    auth.request_json.assert_called_once_with(
        "POST", API.FilePath.COPY, json={"fileIds": [12, 34], "targetDirId": target_directory}
    )


def test_copy_defaults_to_root_directory(auth: Mock) -> None:
    """省略目标目录时发送根目录 ID 0。"""
    File(auth).copy([12])

    auth.request_json.assert_called_once_with("POST", API.FilePath.COPY, json={"fileIds": [12], "targetDirId": 0})


def test_copy_accepts_single_level_limit(auth: Mock) -> None:
    """单级 3000 个源文件 ID 可以一次提交。"""
    file_ids = list(range(1, 3001))

    File(auth).copy(file_ids, targetDirId=9)

    auth.request_json.assert_called_once_with("POST", API.FilePath.COPY, json={"fileIds": file_ids, "targetDirId": 9})


@pytest.mark.parametrize(
    "file_ids",
    [[], list(range(1, 3002)), [0], [-1], [True], [False], [1.5], [1.0], ["1"], [None], None],
)
def test_copy_rejects_invalid_file_ids_before_request(auth: Mock, file_ids: object) -> None:
    """文件 ID 需为正整数，禁止布尔值、小数及超出批量限制的输入。"""
    with pytest.raises(ValidationError):
        # 负向测试故意提供不满足签名的外部输入，验证边界校验。
        File(auth).copy(file_ids)  # ty: ignore[invalid-argument-type]

    auth.request_json.assert_not_called()


@pytest.mark.parametrize("target_directory", [-1, True, False, 1.5, 1.0, "1", None])
def test_copy_rejects_invalid_target_directory_before_request(auth: Mock, target_directory: object) -> None:
    """目标目录需为大于或等于零的整数。"""
    with pytest.raises(ValidationError):
        # 负向测试故意提供不满足签名的外部输入，验证边界校验。
        File(auth).copy([12], targetDirId=target_directory)  # ty: ignore[invalid-argument-type]

    auth.request_json.assert_not_called()


@pytest.mark.parametrize("status", [0, 1, 2, 3])
def test_copy_process_sends_get_json_body_and_preserves_status(auth: Mock, status: int) -> None:
    """进度接口按官方 GET 加 JSON 请求体调用，保留四种任务状态。"""
    response = {"code": 0, "data": {"taskId": 456, "status": status}}
    auth.request_json.return_value = response

    result = File(auth).copy_process(456)

    assert result is response
    assert API.FilePath.COPY_PROCESS == "https://open-api.123pan.com/api/v1/file/async/copy/process"
    auth.request_json.assert_called_once_with("GET", API.FilePath.COPY_PROCESS, json={"taskId": 456})


@pytest.mark.parametrize("task_id", [0, -1, True, False, 1.5, 1.0, "1", None])
def test_copy_process_rejects_invalid_task_id_before_request(auth: Mock, task_id: object) -> None:
    """任务 ID 需为正整数，无效输入不能触发请求。"""
    with pytest.raises(ValidationError):
        # 负向测试故意提供不满足签名的外部输入，验证边界校验。
        File(auth).copy_process(task_id)  # ty: ignore[invalid-argument-type]

    auth.request_json.assert_not_called()


@pytest.mark.parametrize("method_name", ["copy", "copy_process"])
def test_copy_methods_preserve_api_failure(auth: Mock, method_name: str) -> None:
    """接口错误原样交给调用者，不重试、不转成复制成功。"""
    response = {"code": 5000, "message": "复制任务失败", "data": None}
    auth.request_json.return_value = response
    client = File(auth)

    result = client.copy([12]) if method_name == "copy" else client.copy_process(456)

    assert result is response
    assert auth.request_json.call_count == 1
