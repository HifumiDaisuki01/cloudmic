"""Fetch and verify offline speech models at build time."""
import hashlib
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'desktop'))
from cloudmic.offline import MATCHA_DIR, MATCHA_VOCODER, MODEL_DIR, model_path

SHA256 = '259c9c8bc906d6078e4e0570421885dabb68b539c2f970fcbb890a58eeaf3e9c'


MATCHA_SHA256 = '271b804af570400d3bcdcb53bf6e53cc9f75180ee763b9f13eb5eaf2b0d086ef'
VOCODER_SHA256 = 'b599142a1fb8ff03de3e84ac35ff537c619e56f4267a6fe894851a42844acf9e'
VOCODER_LICENSE_SHA256 = '8f36ba0c214d4f487ffd7ee0b8528da9b67b459bef2d115de9cd001316589f46'
RELEASE = 'https://github.com/k2-fsa/sherpa-onnx/releases/download'


def download(url, destination):
    with urllib.request.urlopen(url, timeout=90) as response, destination.open('wb') as stream:
        shutil.copyfileobj(response, stream)


def verify(path, expected):
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
            raise RuntimeError(f'Invalid checksum for {path.name}')


def install_model(model_dir, expected, archive=None):
    target = model_path(model_dir)
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        root = Path(directory)
        if archive is None:
            archive = root / (model_dir + '.tar.bz2')
            download(f'{RELEASE}/tts-models/{archive.name}', archive)
        verify(archive, expected)
        with tarfile.open(archive, mode='r|bz2') as package:
            for member in package:
                destination = (root / member.name).resolve()
                if not destination.is_relative_to(root / model_dir) or not (member.isdir() or member.isfile()):
                    raise RuntimeError(f'Unexpected model archive entry: {member.name}')
                package.extract(member, root, set_attrs=False)
        if target.exists():
            shutil.rmtree(target)
        (root / model_dir).replace(target)
    return target


def main():
    if len(sys.argv) not in (1, 4):
        raise SystemExit('Usage: fetch_offline_models.py [kokoro.tar.bz2 matcha.tar.bz2 vocos.onnx]')
    archives = [Path(name) for name in sys.argv[1:]] or [None, None, None]
    kokoro = install_model(MODEL_DIR, SHA256, archives[0])
    matcha = install_model(MATCHA_DIR, MATCHA_SHA256, archives[1])
    vocoder = matcha / MATCHA_VOCODER
    if archives[2] is None:
        download(f'{RELEASE}/vocoder-models/{MATCHA_VOCODER}', vocoder)
    else:
        shutil.copyfile(archives[2], vocoder)
    verify(vocoder, VOCODER_SHA256)
    license_root = ROOT / 'desktop' / 'licenses'
    kokoro_license = license_root / 'Kokoro'
    kokoro_license.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(kokoro / 'LICENSE', kokoro_license / 'LICENSE')
    matcha_license = license_root / 'Matcha'
    matcha_license.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(matcha / 'README.md', matcha_license / 'MODEL.md')
    shutil.copyfile(kokoro / 'LICENSE', matcha_license / 'Apache-2.0.txt')
    vocos_license = matcha_license / 'Vocos-LICENSE.txt'
    download('https://raw.githubusercontent.com/charactr-platform/vocos/main/LICENSE', vocos_license)
    verify(vocos_license, VOCODER_LICENSE_SHA256)


if __name__ == '__main__':
    main()
