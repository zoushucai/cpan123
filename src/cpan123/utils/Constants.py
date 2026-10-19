## 有关授权的
AUTH_BASE = "https://open-api.123pan.com"
API_BASE = "https://open-api.123pan.com"


class API:
    """123 接口路径和方法统一管理"""

    AUTH_BASE = AUTH_BASE
    API_BASE = API_BASE

    class Oauth2:
        # 不过123,只有一个直接获取令牌的接口(采用的是JWT授权模式)
        # 下面的是 oauth2 的标准接口路径,仅作保留(现在只对企业版开放)
        AUTHORIZE = AUTH_BASE + "/api/v1/access_token"  # 授权接口
        TOKEN = AUTH_BASE + "/api/v1/access_token"  # 利用授权码换取访问令牌
        REFRESH = AUTH_BASE + "/api/v1/access_token"  # 刷新访问令牌

    class JWT:
        TOKEN = AUTH_BASE + "/api/v1/access_token"  # 获取访问令牌

    class UserPath:
        USER_INFO = API_BASE + "/api/v1/user/info"

    class File2Path:
        CREATE = API_BASE + "/upload/v2/file/create"
        UPLOAD_COMPLETE = API_BASE + "/upload/v2/file/upload_complete"
        DOMAIN = API_BASE + "/upload/v2/file/domain"
        SHA1_REUSE = API_BASE + "/upload/v2/file/sha1_reuse"

    class FilePath:
        """文件相关接口 V1 版本，包含创建文件与秒传。"""

        CREATE = API_BASE + "/upload/v1/file/create"
        # POST   域名 + /upload/v1/file/mkdir
        MKDIR = API_BASE + "/upload/v1/file/mkdir"
        # PUT 域名 + /api/v1/file/name
        NAME = API_BASE + "/api/v1/file/name"

        #  POST 域名 + /api/v1/file/rename
        RENAME = API_BASE + "/api/v1/file/rename"

        #  POST 域名 + /api/v1/file/trash
        TRASH = API_BASE + "/api/v1/file/trash"

        # POST 域名 + /api/v1/file/delete
        DELETE = API_BASE + "/api/v1/file/delete"

        # POST 域名 + /api/v1/file/recover
        RECOVER = API_BASE + "/api/v1/file/recover"

        # POST 域名 + /api/v1/file/recover/by_path
        RECOVER_BY_PATH = API_BASE + "/api/v1/file/recover/by_path"

        # GET 域名 + /api/v1/file/detail
        DETAIL = API_BASE + "/api/v1/file/detail"

        # POST 域名 + /api/v1/file/infos
        INFOS = API_BASE + "/api/v1/file/infos"
        #  GET 域名 + /api/v2/file/list
        LIST_V2 = API_BASE + "/api/v2/file/list"

        #  GET 域名 + /api/v1/file/list
        LIST = API_BASE + "/api/v1/file/list"

        # POST 域名 + /api/v1/file/move
        MOVE = API_BASE + "/api/v1/file/move"

        # POST 域名 + /api/v1/file/async/copy。
        COPY = API_BASE + "/api/v1/file/async/copy"

        # GET 域名 + /api/v1/file/async/copy/process，taskId 放在 JSON 请求体中。
        COPY_PROCESS = API_BASE + "/api/v1/file/async/copy/process"

        # GET 域名 + /api/v1/file/download_info
        DOWNLOAD_INFO = API_BASE + "/api/v1/file/download_info"

    class SharePath:
        #  POST 域名 + /api/v1/share/create
        CREATE = API_BASE + "/api/v1/share/create"

        # GET 域名 + /api/v1/share/list
        LIST = API_BASE + "/api/v1/share/list"

        # PUT 域名 + /api/v1/share/list/info
        INFO = API_BASE + "/api/v1/share/list/info"

        # POST 域名 + /api/v1/share/content-payment/create
        CONTENT_PAYMENT_CREATE = API_BASE + "/api/v1/share/content-payment/create"
        # GET 域名 + /api/v1/share/payment/list
        CONTENT_PAYMENT_LIST = API_BASE + "/api/v1/share/payment/list"
        #  PUT 域名 + /api/v1/share/list/payment/info
        CONTENT_PAYMENT_INFO = API_BASE + "/api/v1/share/list/payment/info"

    class OfflinePath:
        # POST 域名 + /api/v1/offline/download
        DOWNLOAD = API_BASE + "/api/v1/offline/download"
        # GET 域名 + /api/v1/offline/download/process
        DOWNLOAD_PROCESS = API_BASE + "/api/v1/offline/download/process"

    class DirectlinkPath:
        # 启用直链空间 POST 域名 + /api/v1/direct-link/enable
        ENABLE = API_BASE + "/api/v1/direct-link/enable"

        # 获取直链链接 GET 域名 + /api/v1/direct-link/url
        URL = API_BASE + "/api/v1/direct-link/url"

        # 禁用直链空间 API： POST 域名 + /api/v1/direct-link/disable
        DISABLE = API_BASE + "/api/v1/direct-link/disable"

        # 直链缓存刷新 POST 域名 + /api/v1/direct-link/cache/refresh
        CACHE_REFRESH = API_BASE + "/api/v1/direct-link/cache/refresh"

        # 获取直链离线日志 GET 域名 + /api/v1/direct-link/offline/logs
        LOG = API_BASE + "/api/v1/direct-link/offline/logs"

        # 获取直链流量日志 GET 域名 + /api/v1/direct-link/log, 注：此接口需要开通开发者权益，仅限查询近三天数据
        LOG_TRAFFIC = API_BASE + "/api/v1/direct-link/log"

        # 开启关闭ip黑名单 POST 域名 + /api/v1/developer/config/forbide-ip/switch（需开通开发者权益）
        IP_BLACKLIST_SWITCH = API_BASE + "/api/v1/developer/config/forbide-ip/switch"

        # 更新ip黑名单列表 POST 域名 + /api/v1/developer/config/forbide-ip/update（需开通开发者权益）
        IP_BLACKLIST_UPDATE = API_BASE + "/api/v1/developer/config/forbide-ip/update"

        # ip黑名单列表 GET 域名 + /api/v1/developer/config/forbide-ip/list（需开通开发者权益）
        IP_BLACKLIST_LIST = API_BASE + "/api/v1/developer/config/forbide-ip/list"


UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)  AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
ERROR_MAP = {}
