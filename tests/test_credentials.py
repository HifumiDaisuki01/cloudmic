import sys
from uuid import uuid4

import pytest

from cloudmic.credentials import load_key, save_key


@pytest.mark.skipif(sys.platform != 'win32', reason='requires Windows Credential Manager')
def test_windows_credential_round_trip():
    target = f'CloudMicNext/Test/{uuid4()}'
    try:
        for value in ('test-only-first', 'test-only-替换'):
            save_key(target, value)
            assert load_key(target) == value
    finally:
        save_key(target, '')
    assert load_key(target) == ''
