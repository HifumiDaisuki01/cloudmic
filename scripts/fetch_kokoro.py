"""Fetch and verify the official Kokoro INT8 model at build time."""
import hashlib
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'desktop'))
from cloudmic.kokoro import MODEL_DIR, model_path

URL = f'https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/{MODEL_DIR}.tar.bz2'
SHA256 = '259c9c8bc906d6078e4e0570421885dabb68b539c2f970fcbb890a58eeaf3e9c'


def main():
    target = model_path()
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        root = Path(directory)
        archive = root / 'model.tar.bz2'
        if len(sys.argv) == 2:
            archive = Path(sys.argv[1])
        else:
            with urllib.request.urlopen(URL, timeout=90) as response, archive.open('wb') as file:
                shutil.copyfileobj(response, file)
        with archive.open('rb') as file:
            if hashlib.file_digest(file, 'sha256').hexdigest() != SHA256:
                raise RuntimeError('Kokoro archive checksum mismatch')
        with tarfile.open(archive) as package:
            members = package.getmembers()
            for member in members:
                destination = (root / member.name).resolve()
                if not destination.is_relative_to(root / MODEL_DIR) or not (member.isdir() or member.isfile()):
                    raise RuntimeError(f'Unexpected Kokoro archive entry: {member.name}')
            package.extractall(root, members)
        if target.exists():
            shutil.rmtree(target)
        (root / MODEL_DIR).replace(target)
    license_dir = ROOT / 'desktop' / 'licenses' / 'Kokoro'
    license_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(target / 'LICENSE', license_dir / 'LICENSE')


if __name__ == '__main__':
    main()
