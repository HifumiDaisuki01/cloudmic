"""Store cloud TTS secrets in Windows Credential Manager."""
import os

AZURE = 'CloudMicNext/Azure'
BAILIAN = 'CloudMicNext/Bailian'


def load_key(target):
    if os.name != 'nt':
        return ''
    import pywintypes
    import win32cred

    try:
        blob = win32cred.CredRead(target, win32cred.CRED_TYPE_GENERIC)['CredentialBlob']
    except pywintypes.error as exc:
        if exc.winerror != 1168:  # ERROR_NOT_FOUND
            raise RuntimeError('无法读取 Windows 凭据管理器') from None
        return ''
    return blob.decode('utf-16-le')


def save_key(target, value):
    import pywintypes
    import win32cred

    try:
        if value:
            win32cred.CredWrite({
                'Type': win32cred.CRED_TYPE_GENERIC, 'TargetName': target,
                'UserName': 'CloudMic', 'CredentialBlob': value.encode('utf-16-le'),
                'Persist': win32cred.CRED_PERSIST_LOCAL_MACHINE,
            }, 0)
        else:
            win32cred.CredDelete(target, win32cred.CRED_TYPE_GENERIC)
    except pywintypes.error as exc:
        if value or exc.winerror != 1168:
            raise RuntimeError('无法更新 Windows 凭据管理器') from None
