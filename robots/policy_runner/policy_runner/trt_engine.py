"""A TensorRT engine for a one-input, one-output policy (batch 1), on the Jetson (runbooks/sim2real.md).

Needs only what JetPack installs: the `tensorrt` Python bindings, numpy and libcudart (called through ctypes for
the device buffers, so no pycuda/cupy/torch on the robot side).
"""
from __future__ import annotations

import ctypes
import os

import numpy as np

_H2D, _D2H = 1, 2  # cudaMemcpyHostToDevice, cudaMemcpyDeviceToHost
CUDART = os.environ.get("CUDART", "libcudart.so.13")


class _Cuda:
    def __init__(self, lib: str = CUDART) -> None:
        self.rt = ctypes.CDLL(lib)
        self.rt.cudaMalloc.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_size_t]
        self.rt.cudaFree.argtypes = [ctypes.c_void_p]
        self.rt.cudaMemcpyAsync.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int,
                                            ctypes.c_void_p]
        self.rt.cudaStreamCreate.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
        self.rt.cudaStreamSynchronize.argtypes = [ctypes.c_void_p]
        self.rt.cudaStreamDestroy.argtypes = [ctypes.c_void_p]

    def check(self, rc: int, what: str) -> None:
        if rc != 0:
            raise RuntimeError(f"{what} failed: cudaError {rc}")

    def malloc(self, n: int) -> ctypes.c_void_p:
        p = ctypes.c_void_p()
        self.check(self.rt.cudaMalloc(ctypes.byref(p), n), "cudaMalloc")
        return p

    def stream(self) -> ctypes.c_void_p:
        s = ctypes.c_void_p()
        self.check(self.rt.cudaStreamCreate(ctypes.byref(s)), "cudaStreamCreate")
        return s


class Engine:
    """policy(obs: float32[obs_dim]) -> float32[action_dim], from a serialized TensorRT engine (policy.plan)."""

    def __init__(self, plan: str, input_name: str = "obs", output_name: str = "actions") -> None:
        import tensorrt as trt

        self.cuda = _Cuda()
        logger = trt.Logger(trt.Logger.WARNING)
        with open(plan, "rb") as f:
            self.engine = trt.Runtime(logger).deserialize_cuda_engine(f.read())
        if self.engine is None:
            raise RuntimeError(f"can't deserialize {plan} (built by another TensorRT version or GPU?)")
        self.ctx = self.engine.create_execution_context()
        self.input_name, self.output_name = input_name, output_name
        self.in_shape = tuple(self.engine.get_tensor_shape(input_name))
        self.out_shape = tuple(self.engine.get_tensor_shape(output_name))
        if -1 in self.in_shape or -1 in self.out_shape:
            raise RuntimeError(f"dynamic shapes aren't supported here: {self.in_shape} -> {self.out_shape}")
        self.out = np.empty(self.out_shape, dtype=np.float32)
        self.d_in = self.cuda.malloc(int(np.prod(self.in_shape)) * 4)
        self.d_out = self.cuda.malloc(self.out.nbytes)
        self.ctx.set_tensor_address(input_name, self.d_in.value)
        self.ctx.set_tensor_address(output_name, self.d_out.value)
        self.stream = self.cuda.stream()

    @property
    def obs_dim(self) -> int:
        return int(self.in_shape[-1])

    def __call__(self, obs: np.ndarray) -> np.ndarray:
        x = np.ascontiguousarray(obs, dtype=np.float32).reshape(self.in_shape)
        c, s = self.cuda, self.stream
        c.check(c.rt.cudaMemcpyAsync(self.d_in, x.ctypes.data, x.nbytes, _H2D, s), "cudaMemcpyAsync H2D")
        if not self.ctx.execute_async_v3(s.value):
            raise RuntimeError("TensorRT execute_async_v3 failed")
        c.check(c.rt.cudaMemcpyAsync(self.out.ctypes.data, self.d_out, self.out.nbytes, _D2H, s), "cudaMemcpyAsync D2H")
        c.check(c.rt.cudaStreamSynchronize(s), "cudaStreamSynchronize")
        return self.out.reshape(-1).copy()

    def close(self) -> None:
        for p in (self.d_in, self.d_out):
            self.cuda.rt.cudaFree(p)
        self.cuda.rt.cudaStreamDestroy(self.stream)
