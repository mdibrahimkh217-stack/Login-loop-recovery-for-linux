"""Admin password check through PAM directly (never sudo), so a NOPASSWD sudoers
rule can not make the check pass with a wrong password. The password is never stored."""
import ctypes
import ctypes.util
import os
import time

PAM_SUCCESS = 0
PAM_PROMPT_ECHO_OFF = 1
PAM_PROMPT_ECHO_ON = 2


class _Msg(ctypes.Structure):
    _fields_ = [("msg_style", ctypes.c_int), ("msg", ctypes.c_char_p)]


class _Resp(ctypes.Structure):
    _fields_ = [("resp", ctypes.c_void_p), ("resp_retcode", ctypes.c_int)]


_CONV = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.POINTER(_Msg)),
                         ctypes.POINTER(ctypes.POINTER(_Resp)), ctypes.c_void_p)


class _Conv(ctypes.Structure):
    _fields_ = [("conv", _CONV), ("appdata_ptr", ctypes.c_void_p)]


def _libs():
    pam = ctypes.CDLL(ctypes.util.find_library("pam") or "libpam.so.0")
    libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6")
    libc.calloc.restype = ctypes.c_void_p
    libc.calloc.argtypes = [ctypes.c_size_t, ctypes.c_size_t]
    libc.strdup.restype = ctypes.c_void_p
    libc.strdup.argtypes = [ctypes.c_char_p]
    pam.pam_start.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(_Conv),
                              ctypes.POINTER(ctypes.c_void_p)]
    pam.pam_authenticate.argtypes = [ctypes.c_void_p, ctypes.c_int]
    pam.pam_end.argtypes = [ctypes.c_void_p, ctypes.c_int]
    return pam, libc


def _pam_check(user, password, service):
    pam, libc = _libs()
    pw = password.encode("utf-8", "replace")

    def conv(n, msgs, resp, _data):
        arr = libc.calloc(n, ctypes.sizeof(_Resp))
        if not arr:
            return 5  # PAM_BUF_ERR
        out = ctypes.cast(arr, ctypes.POINTER(_Resp))
        for i in range(n):
            style = msgs[i].contents.msg_style
            if style in (PAM_PROMPT_ECHO_OFF, PAM_PROMPT_ECHO_ON):
                out[i].resp = libc.strdup(pw)
        resp[0] = out
        return PAM_SUCCESS

    cb = _CONV(conv)
    handle = ctypes.c_void_p()
    c = _Conv(cb, None)
    if pam.pam_start(service.encode(), user.encode(), ctypes.byref(c),
                     ctypes.byref(handle)) != PAM_SUCCESS:
        return False
    try:
        return pam.pam_authenticate(handle, 0) == PAM_SUCCESS
    finally:
        pam.pam_end(handle, 0)


def verify_admin(user, password):
    """True if `user` (an admin account) typed the right password.
    When not root, `user` may be None and the current user is checked."""
    if not user:
        import pwd
        user = pwd.getpwuid(os.getuid()).pw_name
    ok = False
    for service in ("login", "su", "sudo"):
        if os.path.exists("/etc/pam.d/" + service):
            try:
                ok = _pam_check(user, password, service)
            except (OSError, AttributeError):
                ok = False
            break
    if not ok:
        time.sleep(1.5)  # slow down guessing
    return ok
