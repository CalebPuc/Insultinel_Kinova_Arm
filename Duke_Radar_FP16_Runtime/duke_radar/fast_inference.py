"""Optional ONNX Runtime inference and a latest-frame webcam reader."""

import threading
import time
import sys

import cv2
import numpy as np
from cuda_libraries import prepare_cuda_libraries


class OrtNetwork:
    def __init__(self, model, ort, provider, threads=4, device=0, tf32=False, profile=False):
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, threads)
        options.inter_op_num_threads = 1
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        options.enable_mem_pattern = provider != "DmlExecutionProvider"
        options.enable_profiling = bool(profile)
        if isinstance(profile, str):
            options.profile_file_prefix = profile
        # idle session threads should not compete with the other models and OCR
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        if provider == "CUDAExecutionProvider":
            providers = [(provider, {"device_id": device, "use_tf32": int(tf32),
                                     "cudnn_conv_algo_search": "HEURISTIC",
                                     "do_copy_in_default_stream": True,
                                     "gpu_mem_limit": 1536 * 1024**2}), "CPUExecutionProvider"]
        elif provider == "DmlExecutionProvider":
            providers = [(provider, {"device_id": device}), "CPUExecutionProvider"]
        else:
            providers = ["CPUExecutionProvider"]
        self.session = ort.InferenceSession(str(model), sess_options=options, providers=providers)
        if provider not in self.session.get_providers():
            raise RuntimeError(f"{provider} did not initialize for {model}")
        self.session.disable_fallback()
        self.input_name = self.session.get_inputs()[0].name
        self.output_name = self.session.get_outputs()[0].name
        self.input = None

    def setInput(self, value):
        self.input = np.ascontiguousarray(value, dtype=np.float32)

    def forward(self):
        return self.session.run([self.output_name], {self.input_name: self.input})[0]


class InferenceRuntime:
    def __init__(self, engine="auto", threads=4, device=0, tf32=False):
        self.engine, self.threads, self.device = engine, threads, device
        self.tf32 = tf32
        self.ort = None
        if engine != "opencv":
            try:
                import onnxruntime as ort
                self.ort = ort
            except ImportError:
                if engine != "auto":
                    raise RuntimeError("Run setup_omen_cuda.ps1 for NVIDIA, or install the ONNX Runtime build for your engine.")
        self.provider = None
        self.cuda_libraries = {}
        if self.ort:
            available = self.ort.get_available_providers()
            if engine == "cuda" or (engine == "auto" and "CUDAExecutionProvider" in available):
                if "CUDAExecutionProvider" not in available:
                    raise RuntimeError("CUDA is unavailable. Run setup_omen_cuda.ps1 and use .venv-cuda\\Scripts\\python.exe.")
                self.provider = "CUDAExecutionProvider"
                if sys.platform == "win32":
                    try:
                        self.cuda_libraries = prepare_cuda_libraries(self.ort)
                    except (OSError, RuntimeError) as error:
                        if engine != 'auto':
                            raise
                        print(f'[engine] CUDA library loading failed: {error}; using ONNX CPU', flush=True)
                        self.provider = 'CPUExecutionProvider'
            elif engine == "directml" or (engine == "auto" and "DmlExecutionProvider" in available):
                if "DmlExecutionProvider" not in available:
                    raise RuntimeError("DirectML is unavailable. Install onnxruntime-directml in this venv.")
                self.provider = "DmlExecutionProvider"
            else:
                self.provider = "CPUExecutionProvider"
        self.loaded = {}

    def load(self, model):
        if self.provider:
            try:
                network = OrtNetwork(model, self.ort, self.provider, self.threads, self.device, self.tf32)
                self.loaded[model.name] = self.provider
                print(f"[engine] {model.name}: {self.provider}, device={self.device}", flush=True)
                return network
            except Exception as error:
                if self.engine != "auto":
                    raise
                if self.provider in ("DmlExecutionProvider", "CUDAExecutionProvider"):
                    print(f"[engine] {model.name}: GPU initialization failed: {error}; trying ONNX CPU", flush=True)
                    try:
                        network = OrtNetwork(model, self.ort, "CPUExecutionProvider", self.threads)
                        self.loaded[model.name] = "CPUExecutionProvider"
                        return network
                    except Exception as cpu_error:
                        error = cpu_error
                print(f"[engine] {model.name}: {error}; using OpenCV CPU", flush=True)
        self.loaded[model.name] = "OpenCV CPU"
        return cv2.dnn.readNetFromONNX(str(model))


class LatestCapture:
    def __init__(self, capture):
        self.capture = capture
        self._condition = threading.Condition()
        self._stop = threading.Event()
        self._latest = None
        self._sequence = self._delivered = 0
        self._finished = False
        self.last_timestamp = None
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        try:
            while not self._stop.is_set():
                ok, frame = self.capture.read()
                captured = time.monotonic()
                if not ok:
                    break
                with self._condition:
                    self._sequence += 1
                    self._latest = (frame, captured)
                    self._condition.notify_all()
        finally:
            self.capture.release()
            with self._condition:
                self._finished = True
                self._condition.notify_all()

    def read(self):
        with self._condition:
            self._condition.wait_for(lambda: self._sequence != self._delivered or self._finished
                                     or self._stop.is_set(), timeout=5)
            if self._sequence == self._delivered or self._stop.is_set():
                return False, None
            self._delivered = self._sequence
            frame, self.last_timestamp = self._latest
            return True, frame

    def release(self):
        self._stop.set()
        with self._condition:
            self._condition.notify_all()
        self._thread.join(timeout=2)
