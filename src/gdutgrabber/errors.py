"""把底层异常翻译成用户看得懂的错误。"""

from __future__ import annotations

import logging

import httpx
from pydantic import ValidationError

logger = logging.getLogger(__name__)


class AppError(Exception):
    """带错误码、提示和操作建议的应用级异常。"""

    def __init__(self, code: str, message: str, hint: str = "") -> None:
        self.code = code
        self.message = message
        self.hint = hint
        super().__init__(message)

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "hint": self.hint}


NETWORK_HINT = (
    "请确认电脑能正常访问 jxfw.gdut.edu.cn；如果你开着 VPN 或代理，"
    "可以尝试关闭它，或把学校域名加入直连名单后重试。"
)


def to_app_error(exc: BaseException) -> AppError:
    if isinstance(exc, AppError):
        return exc

    if isinstance(exc, ValidationError):
        details = []
        for item in exc.errors()[:3]:
            location = ".".join(str(part) for part in item.get("loc", ()))
            details.append(f"{location}: {item.get('msg', '')}")
        return AppError(
            "validation_error",
            "填写的信息不符合要求。",
            "；".join(details) if details else "请检查输入内容后重试。",
        )

    if isinstance(exc, httpx.InvalidURL):
        return AppError(
            "proxy_error",
            "网络代理配置异常，程序无法创建网络连接。",
            "本机的代理/NO_PROXY 环境变量里可能有无法解析的地址（常见于 IPv6）。"
            "请检查系统代理设置并重启应用。",
        )
    if isinstance(exc, httpx.TimeoutException):
        return AppError("network_error", "连接学校系统超时。", "请检查网络或代理后重试。")
    if isinstance(exc, httpx.ProxyError):
        return AppError("proxy_error", "通过代理连接学校系统失败。", NETWORK_HINT)
    if isinstance(exc, httpx.ConnectError):
        return AppError("network_error", "连接学校系统失败。", NETWORK_HINT)
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code if exc.response is not None else "?"
        return AppError(
            "network_error",
            f"学校系统返回了异常状态（HTTP {status}）。",
            "这通常是学校服务器暂时繁忙或接口变化，请稍后重试。",
        )
    if isinstance(exc, httpx.TransportError):
        return AppError("network_error", "网络请求没有完成。", NETWORK_HINT)

    # gduter 的认证异常
    try:
        from gduter.exception import (
            AcademicLoginError,
            AccountNotActivatedError,
            GetUserConfigError,
            HTMLExtractionError,
            InvalidCredentialsError,
            LoginError,
        )
    except Exception:  # pragma: no cover - gduter 是必需依赖
        LoginError = ()  # type: ignore[assignment,misc]

    if isinstance(exc, InvalidCredentialsError):
        return AppError(
            "invalid_credentials",
            "学号或密码不正确。",
            "请检查学号和学校统一身份认证密码（不是教务系统的单独密码）。",
        )
    if isinstance(exc, AccountNotActivatedError):
        return AppError(
            "login_failed",
            "登录失败：账号可能未激活，或密码不正确。",
            "请先确认能在浏览器里登录学校统一身份认证。",
        )
    if isinstance(exc, GetUserConfigError):
        return AppError("login_failed", "登录后获取用户信息失败。", "请稍后重试；如果仍失败，请用浏览器登录确认账号状态。")
    if isinstance(exc, HTMLExtractionError):
        return AppError(
            "login_failed",
            "学校登录页面结构异常，无法完成登录。",
            "可能是学校登录系统更新或网络被劫持，请稍后重试并确认网络环境正常。",
        )
    if isinstance(exc, LoginError):
        return AppError("login_failed", "统一身份认证登录失败。", "请检查学号、密码和网络后重试。")
    if isinstance(exc, AcademicLoginError):
        return AppError(
            "login_failed",
            "登录教务系统失败。",
            "请稍后重试；如果学校要求额外验证，请先在浏览器完成验证，再回来重试。",
        )

    # 选课过程中的业务异常
    from gdutgrabber import eas

    business_errors: tuple[tuple[type[BaseException], AppError], ...] = (
        (
            eas.AlreadySelected,
            AppError("already_selected", "你已经选过这门课程。", "这门课会被视为已完成。"),
        ),
        (
            eas.CourseIsFull,
            AppError("course_full", "这门课程已经满员。", "程序会继续尝试清单里的下一门课程。"),
        ),
        (
            eas.CourseConflict,
            AppError("course_conflict", "这门课和已有课程上课时间冲突。", "程序会继续尝试清单里的下一门课程。"),
        ),
        (
            eas.NotSelectionTime,
            AppError("not_selection_time", "现在不是选课时间。", "请在教务系统公布的选课开放时间内再试。"),
        ),
        (
            eas.RequirementExceeded,
            AppError("requirement_exceeded", "超出了选课要求或门数限制。", "请检查学校选课规则后再继续。"),
        ),
        (
            eas.VerifyNeeded,
            AppError(
                "verify_needed",
                "学校要求进行额外验证。",
                "请先用浏览器登录一次教务系统并按提示完成验证，然后回到这里重试。",
            ),
        ),
        (
            eas.AuthorizationFailed,
            AppError(
                "authorization_failed",
                "登录状态失效或未授权。",
                "请在“登录账号”里重新输入密码；如果仍然失败，请先在浏览器登录一次教务系统。",
            ),
        ),
    )
    for exc_type, mapped in business_errors:
        if isinstance(exc, exc_type):
            return mapped
    if isinstance(exc, eas.CourseSelectionFailed):
        reason = getattr(exc, "reason", str(exc)) or "学校系统没有给出原因"
        return AppError("course_selection_failed", f"选课没有成功：{reason}", "可以调整课程顺序后重试。")

    logger.debug("unmapped exception: %s", type(exc).__name__)
    return AppError(
        "unexpected",
        "操作没有完成，请稍后再试。",
        "如果问题反复出现，可以在“关于”里打开日志目录，把最近的日志发给开发者。",
    )
