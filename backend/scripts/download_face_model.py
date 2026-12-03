"""Download the public buffalo_l model pack into the local ignored cache."""
from pathlib import Path
import hashlib
import shutil
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
DEST = ROOT / 'experiments' / 'face_webcam_demo' / 'models' / 'models' / 'buffalo_l'
URL = 'https://github.com/deepinsight/insightface/releases/download/model-zoo/buffalo_l.zip'
REQUIRED = {'det_10g.onnx', 'w600k_r50.onnx', '2d106det.onnx'}


def main() -> None:
    if all((DEST / name).is_file() for name in REQUIRED):
        print(f'Model already present: {DEST}')
        return
    DEST.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DEST.parent) as temporary:
        temp = Path(temporary)
        archive = temp / 'buffalo_l.zip'
        print(f'Downloading official InsightFace model pack from {URL}')
        digest = hashlib.sha256()
        with urlopen(URL, timeout=120) as response, archive.open('wb') as output:
            while block := response.read(1024 * 1024):
                digest.update(block)
                output.write(block)
        staged = temp / 'unpacked'
        staged.mkdir()
        with ZipFile(archive) as bundle:
            for member in bundle.infolist():
                path = Path(member.filename)
                if member.is_dir():
                    continue
                if path.is_absolute() or '..' in path.parts or path.name not in REQUIRED | {'1k3d68.onnx', 'genderage.onnx'}:
                    raise ValueError(f'Unexpected archive member: {member.filename}')
                with bundle.open(member) as source, (staged / path.name).open('wb') as target:
                    shutil.copyfileobj(source, target)
        missing = [name for name in REQUIRED if not (staged / name).is_file()]
        if missing:
            raise ValueError(f'Model package is incomplete: {missing}')
        DEST.mkdir(exist_ok=True)
        for source in staged.iterdir():
            source.replace(DEST / source.name)
        print(f'Model ready: {DEST}; archive SHA256: {digest.hexdigest()}')


if __name__ == '__main__':
    main()
