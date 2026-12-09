"""Make pip-installed CUDA 12 / cuDNN libraries visible to Windows loaders."""

import ctypes
from importlib import metadata
import json
import os
from pathlib import Path
import sys

PACKAGES = ('nvidia-cuda-runtime-cu12', 'nvidia-cublas-cu12', 'nvidia-cudnn-cu12',
            'nvidia-cuda-nvrtc-cu12', 'nvidia-nvjitlink-cu12')
_DIRECTORY_HANDLES = {}
_LIBRARY_HANDLES = {}


def discover_libraries():
    versions, directories, tensor_ir, missing = {}, [], [], []
    for name in PACKAGES:
        try:
            distribution = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        versions[name] = distribution.version
        for item in distribution.files or []:
            if not str(item).lower().endswith('.dll'):
                continue
            path = Path(distribution.locate_file(item)).resolve()
            if not path.is_file():
                missing.append({'package': name, 'file': str(path)})
                continue
            parent = str(path.parent)
            if parent not in directories:
                directories.append(parent)
            if path.name.lower() == 'cudnn_engines_tensor_ir64_9.dll':
                tensor_ir.append(str(path))
    return {'packages': versions, 'dll_directories': directories,
            'tensor_ir_files': tensor_ir, 'missing_recorded_dlls': missing}


def prepare_cuda_libraries(ort):
    if sys.platform != 'win32':
        return {'platform': sys.platform, 'windows_dll_setup': False}
    info = discover_libraries()
    if info['missing_recorded_dlls']:
        missing = info['missing_recorded_dlls'][0]
        raise RuntimeError(f"Incomplete {missing['package']} installation: {missing['file']}. "
                           'Reinstall that package using this environment\'s python -m pip.')
    # native libraries can load children later using PATH, independently of Python
    previous = os.environ.get('PATH', '').split(os.pathsep)
    new = [path for path in info['dll_directories'] if path not in previous]
    if new:
        os.environ['PATH'] = os.pathsep.join(new + previous)
    for path in info['dll_directories']:
        if path not in _DIRECTORY_HANDLES:
            # retain handles: closing one removes its directory from DLL search
            _DIRECTORY_HANDLES[path] = os.add_dll_directory(path)
    if hasattr(ort, 'preload_dlls'):
        ort.preload_dlls(directory='')
    # older ORT releases do not include this newer cuDNN sublibrary in preloading
    for path in info['tensor_ir_files']:
        if path not in _LIBRARY_HANDLES:
            try:
                _LIBRARY_HANDLES[path] = ctypes.WinDLL(path)
            except OSError as error:
                raise RuntimeError(f'Found {path}, but Windows could not load it or a dependency: {error}') from error
    info['tensor_ir_preloaded'] = bool(info['tensor_ir_files'])
    return info


if __name__ == '__main__':
    import onnxruntime

    print(json.dumps(prepare_cuda_libraries(onnxruntime), indent=2))
