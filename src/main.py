import os, sys
if sys.stderr is None and os.environ.get("CF_START_LOG"):   # pythonw from the launcher: keep errors in a file
    try:
        sys.stderr = open(os.environ["CF_START_LOG"], "a", encoding="utf-8", buffering=1)
    except OSError:
        pass
import startup_status
startup_status.stage("Starting application…")
import nowindow
nowindow.install()   # no black CMD windows for adb & co (also in every child process)
import gpu_setup
gpu_setup.activate() # NVIDIA: the CUDA torch (if installed) before anything loads torch
import ort_gpu
ort_gpu.activate()   # the eyes on the graphics card (DirectML onnxruntime, if installed) before anything loads it
from multiprocessing import freeze_support
from launch import launch

if __name__ == "__main__":
    freeze_support()
    launch()
