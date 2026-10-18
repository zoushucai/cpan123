"""验证 V1 秒传请求、批量入口兼容性和可调 QPS。"""

import importlib
from types import SimpleNamespace
from typing import Literal
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from cpan123.Auth import Auth
from cpan123.File import File
from cpan123.FileList import FileList
from cpan123.utils.Constants import API
from cpan123.utils.RateLimiter import RateLimiter

MD5 = "0123456789abcdef0123456789abcdef"
SUCCESS = {"code": 0, "data": {"reuse": True, "fileID": 123}}
ITEM = {"etag": MD5, "size": "123", "path": "目录/文件.txt"}


class FakeClock:
    """推进虚拟时间，使限流测试不需要实际等待。"""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        """返回当前虚拟时间。"""
        return self.now

    def sleep(self, delay: float) -> None:
        """记录等待时长并推进时间。"""
        assert delay > 0
        self.sleeps.append(delay)
        self.now += delay


@pytest.fixture
def auth() -> Mock:
    """提供不会读取凭据或发起网络请求的授权对象。"""
    mocked_auth = Mock(spec=Auth)
    mocked_auth.request_json.return_value = SUCCESS
    return mocked_auth


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    """只替换限流模块的时钟，避免影响其他模块。"""
    fake_clock = FakeClock()
    module = importlib.import_module("cpan123.utils.RateLimiter")
    monkeypatch.setattr(module, "time", fake_clock)
    return fake_clock


@pytest.mark.parametrize("qps", [5, 10])
def test_v1_create_sends_documented_fields_and_returns_response(auth: Mock, qps: Literal[5, 10]) -> None:
    """V1 应提交完整字段，QPS 只在本地生效，接口响应原样返回。"""
    response = {"code": 0, "data": {"reuse": False, "preuploadID": "pending", "fileID": 0}}
    auth.request_json.return_value = response

    result = File(auth).create(7, "目录/文件.txt", MD5, 123, duplicate=2, containDir=True, qps=qps)

    assert result is response
    assert API.FilePath.CREATE == "https://open-api.123pan.com/upload/v1/file/create"
    auth.request_json.assert_called_once_with(
        "POST",
        API.FilePath.CREATE,
        json={
            "parentFileID": 7,
            "filename": "目录/文件.txt",
            "etag": MD5,
            "size": 123,
            "duplicate": 2,
            "containDir": True,
        },
    )


@pytest.mark.parametrize(
    "invalid_fields",
    [
        {"qps": 0},
        {"qps": 6},
        {"qps": 11},
        {"qps": "5"},
        {"duplicate": 3},
        {"parentFileID": -1},
        {"filename": ""},
        {"etag": "invalid"},
        {"etag": "z" * 32},
        {"size": 0},
        {"size": -1},
    ],
)
def test_v1_create_rejects_invalid_parameters_before_request(auth: Mock, invalid_fields: dict) -> None:
    """无效参数应在发送请求前被拒绝。"""
    parameters = {"parentFileID": 0, "filename": "文件.txt", "etag": MD5, "size": 123}
    parameters.update(invalid_fields)

    with pytest.raises(ValidationError):
        # 负向测试故意传入不满足静态签名的参数，以验证运行时校验。
        File(auth).create(**parameters)  # ty: ignore[invalid-argument-type]

    auth.request_json.assert_not_called()


@pytest.mark.parametrize("options", [{"qps": 6}, {"version": 3}, {"duplicate": 0}])
def test_rapid_rejects_invalid_options_before_request(auth: Mock, options: dict) -> None:
    """批量入口也应在请求前验证版本、QPS 和同名策略。"""
    with pytest.raises(ValidationError):
        FileList(auth).rapid(ITEM, **options)

    auth.request_json.assert_not_called()


def test_rapid_keeps_v2_as_default(auth: Mock) -> None:
    """旧调用省略版本时应继续使用 V2，保持返回统计兼容。"""
    result = FileList(auth).rapid(ITEM)

    assert result == {"results": [True], "success_count": 1, "failure_count": 0}
    assert auth.request_json.call_args.args == ("POST", API.File2Path.CREATE)
    assert auth.request_json.call_args.kwargs["json"]["containDir"] is True


@pytest.mark.parametrize("qps", [5, 10])
def test_rapid_v1_preserves_full_cloud_path(auth: Mock, qps: Literal[5, 10]) -> None:
    """选择 V1 时应拼接云端目录，并启用包含路径的创建方式。"""
    result = FileList(auth).rapid(ITEM, current_path="目标", duplicate=2, version=1, qps=qps)

    assert result == {"results": [True], "success_count": 1, "failure_count": 0}
    auth.request_json.assert_called_once_with(
        "POST",
        API.FilePath.CREATE,
        json={
            "parentFileID": 0,
            "filename": "/目标/目录/文件.txt",
            "etag": MD5,
            "size": 123,
            "duplicate": 2,
            "containDir": True,
        },
    )


@pytest.mark.parametrize("container", ["list", "data", "files"])
def test_rapid_accepts_existing_batch_formats(auth: Mock, container: str) -> None:
    """已有的三种批量格式都应逐项处理并汇总成功与失败。"""
    auth.request_json.side_effect = [SUCCESS, {"code": 0, "data": {"reuse": False, "fileID": 0}}]
    items = [ITEM, {**ITEM, "path": "另一个文件.txt"}]

    result = FileList(auth).rapid({container: items}, version=1)

    assert result == {"results": [True, False], "success_count": 1, "failure_count": 1}
    assert auth.request_json.call_count == 2


@pytest.mark.parametrize(
    "response",
    [
        {"code": 0, "data": {"reuse": False, "fileID": 123}},
        {"code": 0, "data": {"reuse": "true", "fileID": 123}},
        {"code": 0, "data": {"reuse": True, "fileID": 0}},
        {"code": 0, "data": {"reuse": True, "fileID": None}},
        {"code": 0, "data": {"reuse": True, "fileID": "0"}},
        {"code": 0, "data": {"reuse": True, "fileID": True}},
        {"code": 0, "data": {"reuse": True}},
        {"code": 0, "data": {}},
        {"code": 0, "data": None},
        {"code": 0},
        {"code": 400, "data": {"reuse": True, "fileID": 123}},
    ],
)
def test_rapid_counts_only_confirmed_reuse_as_success(auth: Mock, response: dict) -> None:
    """只有成功响应中的明确复用和有效文件 ID 才能计为秒传成功。"""
    auth.request_json.return_value = response

    result = FileList(auth).rapid(ITEM, version=1)

    assert result == {"results": [False], "success_count": 0, "failure_count": 1}
    auth.request_json.assert_called_once()


@pytest.mark.parametrize("qps", [5, 10])
def test_rate_limiter_enforces_configured_window(clock: FakeClock, qps: int) -> None:
    """每秒达到所选额度后，下次调用应等到窗口释放。"""
    limiter = RateLimiter()
    starts = []

    for _ in range(qps * 2 + 1):
        limiter.wait(qps)
        starts.append(clock.now)

    assert starts == [0.0] * qps + [1.0] * qps + [2.0]
    assert clock.sleeps == [1.0, 1.0]


def test_rate_limiter_keeps_history_when_reducing_qps(clock: FakeClock) -> None:
    """从 10 QPS 降到 5 QPS 时应保留最近一秒的历史。"""
    limiter = RateLimiter()
    for _ in range(10):
        limiter.wait(10)
    clock.now = 0.25

    limiter.wait(5)

    assert clock.sleeps == [0.75]
    assert clock.now == 1.0


@pytest.mark.parametrize("version", [1, 2])
def test_rapid_rate_limit_persists_across_calls(auth: Mock, clock: FakeClock, version: Literal[1, 2]) -> None:
    """同一客户端多次秒传不能通过重建调用额度绕过限流。"""
    client = FileList(auth)

    for _ in range(6):
        assert client.rapid(ITEM, version=version)["success_count"] == 1

    assert auth.request_json.call_count == 6
    assert clock.sleeps == [1.0]


def test_v1_create_rate_limit_persists_across_calls(auth: Mock, clock: FakeClock) -> None:
    """直接使用 V1 低层接口时，限流额度也应持续生效。"""
    client = File(auth)

    for _ in range(6):
        client.create(0, "文件.txt", MD5, 123)

    assert auth.request_json.call_count == 6
    assert clock.sleeps == [1.0]


def test_rapid_retry_uses_rate_limit(auth: Mock, clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    """429 后的重试也应消耗额度，不能在一秒内发送第六次请求。"""
    module = importlib.import_module("cpan123.FileList")
    retry_sleep = Mock()
    monkeypatch.setattr(module, "time", SimpleNamespace(sleep=retry_sleep))
    auth.request_json.side_effect = [SUCCESS] * 4 + [{"code": 429, "message": "限流"}, SUCCESS]
    client = FileList(auth)

    for _ in range(4):
        client.file.create(0, "文件.txt", MD5, 123)
    result = client.rapid(ITEM, version=1)

    assert result == {"results": [True], "success_count": 1, "failure_count": 0}
    assert auth.request_json.call_count == 6
    retry_sleep.assert_called_once_with(1)
    assert clock.sleeps == [1.0]
