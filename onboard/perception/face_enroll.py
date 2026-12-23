"""Stream AS2 preview and single-face observations over a private SSH pipe."""
import base64
import ctypes as ct
import json
import os
from pathlib import Path
import select
import sys

import cv2
import numpy as np


class Engine:
    """Fixed-shape TensorRT 8 engines with FP32 I/O and FP16 kernels."""

    def __init__(self, runtime, cuda, path):
        import tensorrt as trt

        self.cuda = cuda
        self.engine = engine = runtime.deserialize_cuda_engine(Path(path).read_bytes())
        if engine is None:
            raise RuntimeError(f"无法加载 {path}，请检查机载 TensorRT 版本")
        self.context = engine.create_execution_context()
        self.buffers, self.pointers = [], []
        for index in range(engine.num_bindings):
            if engine.binding_is_input(index) != (index == 0) or engine.get_binding_dtype(index) != trt.float32:
                raise ValueError(f"{path} 的输入或输出格式不兼容")
            array = np.empty(tuple(engine.get_binding_shape(index)), np.float32)
            ptr = ct.c_void_p()
            if cuda.cudaMalloc(ct.byref(ptr), ct.c_size_t(array.nbytes)):
                raise RuntimeError("无法分配人脸模型显存")
            self.buffers.append(array)
            self.pointers.append(ptr.value)

    def __call__(self, blob):
        if blob.shape != self.buffers[0].shape or blob.dtype != np.float32 or not blob.flags.c_contiguous:
            raise ValueError("输入图像与人脸模型不兼容")
        copy = self.cuda.cudaMemcpy
        if copy(ct.c_void_p(self.pointers[0]), ct.c_void_p(blob.ctypes.data), ct.c_size_t(blob.nbytes), 1):
            raise RuntimeError("无法上传推理输入")
        if not self.context.execute_v2(self.pointers):
            raise RuntimeError("人脸模型推理失败")
        for ptr, array in zip(self.pointers[1:], self.buffers[1:]):
            if copy(ct.c_void_p(array.ctypes.data), ct.c_void_p(ptr), ct.c_size_t(array.nbytes), 2):
                raise RuntimeError("无法读取推理结果")
        return self.buffers[1:]


def detect(image, detector):
    # InsightFace SCRFD defaults and two anchors per grid location.
    height, width = image.shape[:2]
    scale = 640 / max(width, height)
    resized = cv2.resize(image, (round(width * scale), round(height * scale)))
    padded = np.zeros((640, 640, 3), np.uint8)
    padded[:resized.shape[0], :resized.shape[1]] = resized
    blob = cv2.dnn.blobFromImage(padded, 1 / 128, (640, 640), (127.5,) * 3, True)
    # TensorRT can interleave scores, distances and landmarks by scale.
    outputs = {array.shape: array for array in detector(blob)}
    boxes, scores, landmarks = [], [], []
    for stride in (8, 16, 32):
        grid = 640 // stride
        count = grid * grid * 2
        confidence = outputs[count, 1][:, 0]
        for i in np.flatnonzero(confidence >= 0.5):
            row, col = divmod(i // 2, grid)
            center = np.float32([col, row]) * stride / scale
            distances = outputs[count, 4][i] * stride / scale
            x, y = np.maximum(center - distances[:2], 0)
            right, bottom = np.minimum(center + distances[2:], (width, height))
            if right <= x or bottom <= y:
                continue
            boxes.append([float(x), float(y), float(right - x), float(bottom - y)])
            scores.append(float(confidence[i]))
            landmarks.append(center + outputs[count, 10][i].reshape(5, 2) * stride / scale)
    if not boxes:
        return []
    indices = cv2.dnn.NMSBoxes(np.rint(boxes).astype(int).tolist(), scores, 0., 0.4)
    return [(dict(box=boxes[i], score=scores[i], embedding=None), landmarks[i])
            for i in np.asarray(indices).reshape(-1)]


def observe(image, detector, recognizer):
    found = detect(image, detector)
    if len(found) == 1:
        face, points = found[0]
        target = np.float32([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
                             [41.5493, 92.3655], [70.7299, 92.2041]])
        matrix, _ = cv2.estimateAffinePartial2D(points, target, method=cv2.LMEDS)
        if matrix is not None:
            crop = cv2.warpAffine(image, matrix, (112, 112))
            blob = cv2.dnn.blobFromImage(crop, 1 / 127.5, (112, 112), (127.5,) * 3, True)
            vector = recognizer(blob)[0].reshape(512)
            norm = np.linalg.norm(vector)
            if norm > 0 and np.isfinite(norm):
                face["embedding"] = (vector / norm).tolist()
    height, width = image.shape[:2]
    preview = cv2.resize(image, (640, round(height * 640 / width)))
    ok, jpeg = cv2.imencode(".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, 80])
    if not ok:
        raise RuntimeError("无法编码相机预览")
    return dict(image=base64.b64encode(jpeg).decode("ascii"), width=width, height=height,
                faces=[face for face, _ in found])


def run():
    import gi
    import tensorrt as trt
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst

    cv2.setNumThreads(1)
    logger = trt.Logger(trt.Logger.ERROR)
    runtime = trt.Runtime(logger)
    cuda = ct.CDLL("libcudart.so.11.0")
    detector = Engine(runtime, cuda, "det_10g.plan")
    recognizer = Engine(runtime, cuda, "w600k_r50.plan")
    Gst.init(None)
    pipe = Gst.parse_launch(
        "udpsrc address=230.1.1.1 port=1720 multicast-iface=eth0 "
        "! application/x-rtp,media=video,encoding-name=H264,clock-rate=90000 "
        "! rtph264depay ! h264parse ! avdec_h264 ! videoconvert ! video/x-raw,format=BGR "
        "! appsink name=frames sync=false max-buffers=1 drop=true")
    sink = pipe.get_by_name("frames")
    try:
        pipe.set_state(Gst.State.PLAYING)
        while True:
            if select.select([sys.stdin], [], [], 0)[0] and not os.read(0, 4096):
                return
            sample = sink.emit("try-pull-sample", Gst.SECOND // 10)
            if sample is None:
                if pipe.get_bus().pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS):
                    raise RuntimeError("前置相机视频流已中断")
                continue
            caps = sample.get_caps().get_structure(0)
            w, h = caps.get_value("width"), caps.get_value("height")
            buf = sample.get_buffer()
            pixels = buf.extract_dup(0, buf.get_size())
            image = np.ndarray((h, w, 3), np.uint8, pixels, strides=(len(pixels) // h, 3, 1))
            print(json.dumps(observe(image, detector, recognizer), allow_nan=False), flush=True)
    finally:
        pipe.set_state(Gst.State.NULL)


if __name__ == "__main__":
    try:
        run()
    except BrokenPipeError:
        pass
    except Exception as exc:
        print(json.dumps({"error": f"机载人脸推理失败：{exc}"}), flush=True)
        sys.exit(1)
