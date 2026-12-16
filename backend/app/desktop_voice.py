"""Only fixed OS actions. Never interpolate request data into a command."""

import ctypes
import subprocess
import sys
from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import HTTPException

Platform = Literal["windows", "macos", "linux"]
VoiceResult = Literal["installed", "restart_required", "settings_opened"]
_action = Lock()
_install_timed_out = False


def platform() -> Platform:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


# Keep each -Command on one line, including the elevated command. The HRESULTs
# cover WinHTTP name resolution, connection, timeout, Update and download errors.
INSTALL_SCRIPT = (
    "try { $ErrorActionPreference = 'Stop'; "
    r"Import-Module ($PSHOME + '\Modules\Dism\Dism.psd1'); "
    "$result = Add-WindowsCapability -Online -Name Language.TextToSpeech~~~zh-TW~0.0.1.0; "
    "if ($null -eq $result) { exit 1 }; "
    "if ($result.RestartNeeded) { exit 3010 }; exit 0 "
    "} catch { "
    "if ($_.Exception.HResult -in -2147012889,-2147012867,-2147012894,-2145107924,-2146498298) "
    "{ exit 12029 }; exit 1 }"
)

# Escape only the fixed inner script for a PowerShell single-quoted string.
# Process.Start preserves the nested Win32Exception when UAC is cancelled.
WINDOWS_SCRIPT = (
    "$ErrorActionPreference = 'Stop'; try { "
    r"$exe = $PSHOME + '\powershell.exe'; "
    "$arguments = '-NoProfile -NonInteractive -Command " + INSTALL_SCRIPT.replace("'", "''") + "'; "
    "$psi = [Diagnostics.ProcessStartInfo]::new($exe, $arguments); "
    "$psi.WorkingDirectory = $PSHOME; $psi.Verb = 'runas'; $psi.UseShellExecute = $true; "
    "$p = [Diagnostics.Process]::Start($psi); "
    "if ($null -eq $p) { exit 1 }; $p.WaitForExit(); "
    "if ($null -eq $p.ExitCode) { exit 1 }; exit $p.ExitCode "
    "} catch { $cause = $_.Exception; while ($cause) { "
    "if ($cause.NativeErrorCode -eq 1223 -or ($cause.HResult -band 65535) -eq 1223) { exit 1223 }; "
    "$cause = $cause.InnerException }; exit 1 }"
)


def _powershell() -> str:
    if sys.platform != "win32":
        raise OSError
    directory = ctypes.create_unicode_buffer(32768)
    size = ctypes.windll.kernel32.GetSystemDirectoryW(directory, len(directory))
    if not 0 < size < len(directory):
        raise OSError
    return str(Path(directory.value) / "WindowsPowerShell" / "v1.0" / "powershell.exe")


def install() -> VoiceResult:
    global _install_timed_out
    system = platform()
    if system == "linux":
        raise HTTPException(501, "VOICE_UNSUPPORTED")
    if not _action.acquire(blocking=False):
        raise HTTPException(429, "CAPACITY")
    try:
        if _install_timed_out:
            raise HTTPException(429, "VOICE_PENDING")
        args = (
            ["/usr/bin/open", "/System/Applications/System Settings.app"]
            if system == "macos"
            else [_powershell(), "-NoProfile", "-NonInteractive", "-Command", WINDOWS_SCRIPT]
        )
        code = subprocess.run(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=15 if system == "macos" else 600, check=False,
        ).returncode
        if system == "windows":
            if code == 1223:
                raise HTTPException(409, "VOICE_CANCELLED")
            if code == 12029:
                raise HTTPException(503, "VOICE_NETWORK")
            if code == 3010:
                return "restart_required"
        if code:
            raise HTTPException(503, "VOICE_FAILED")
        return "settings_opened" if system == "macos" else "installed"
    except subprocess.TimeoutExpired:
        if system == "windows":
            # The elevated process may outlive its non-elevated parent.
            _install_timed_out = True
        raise HTTPException(504, "VOICE_TIMEOUT") from None
    except OSError:
        raise HTTPException(503, "VOICE_FAILED") from None
    finally:
        _action.release()
