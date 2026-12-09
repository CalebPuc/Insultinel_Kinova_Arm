"""Package current Duke radar source for another chat; omit weights and environments."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile


def collect(root):
    allowed = {'.py', '.ps1', '.md', '.txt', '.sh', '.ino', '.svg'}
    files = [p for p in root.iterdir() if p.is_file() and p.suffix.lower() in allowed]
    for folder in ('tests', 'hardware'):
        if (root / folder).exists():
            files += [p for p in (root / folder).rglob('*')
                      if p.is_file() and p.suffix.lower() in allowed
                      and '__pycache__' not in p.parts]
    for name in ('metrics.json', 'accessory_metrics.json'):
        p = root / 'models' / name
        if p.exists():
            files.append(p)
    return sorted(set(files))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    root = args.project.resolve()
    if not (root / 'duke_vision_radar.py').is_file():
        parser.error('project must contain duke_vision_radar.py')
    output = (args.output or root.parent / 'Duke_Radar_Source_For_Chat.zip').resolve()
    models = []
    for p in sorted((root / 'models').glob('*.onnx')):
        models.append({'name': p.name, 'bytes': p.stat().st_size,
                       'sha256': hashlib.sha256(p.read_bytes()).hexdigest()})
    files = collect(root)
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for p in files:
            archive.write(p, 'duke_radar/' + p.relative_to(root).as_posix())
        archive.writestr('duke_radar/MODEL_INVENTORY.json', json.dumps(models, indent=2))
        archive.writestr('READ_FIRST.txt',
            'Source-only package for code review/integration. No ONNX weights, virtual environments, '
            'videos, private SSH keys, or captured images are included. This is not a standalone '
            'runnable installation. Keep the original models and environment locally. '
            'Review included source/documentation for private details before sharing. '
            'Model hashes identify exact weights without uploading them.\n')
    print(f'Created {output}\n{output.stat().st_size:,} bytes; {len(files)} source/config files plus inventory.')


if __name__ == '__main__':
    main()
