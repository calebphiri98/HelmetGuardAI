"""Export a 320-pixel copy of the existing trained model; never train or overwrite the original."""
import hashlib, json, shutil, tempfile
from pathlib import Path
import cv2
import numpy as np
import onnx
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT.parent / 'models' / 'helmet_detector.pt'
PARENT_HASH = 'eb0bafac892bbe26385e57e8e006a82d95be7cb138b32230a6621863f3f73033'
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    if sha(SOURCE) != PARENT_HASH:
        raise RuntimeError('Original checkpoint fingerprint mismatch. Export cancelled.')
    with tempfile.TemporaryDirectory() as temp:
        copy = Path(temp) / 'mobile.pt'
        shutil.copy2(SOURCE, copy)
        model = YOLO(str(copy))
        if dict(model.names) != {0: 'head', 1: 'helmet'}:
            raise RuntimeError('Unexpected model classes')
        result = Path(model.export(format='onnx', imgsz=320, batch=1, dynamic=False, simplify=False, opset=12, device='cpu', nms=False))
        graph = onnx.load(str(result))
        onnx.checker.check_model(graph)
        shape = [d.dim_value for d in graph.graph.input[0].type.tensor_type.shape.dim]
        if shape != [1,3,320,320]:
            raise RuntimeError(f'Unexpected input shape: {shape}')
        net = cv2.dnn.readNetFromONNX(str(result))
        net.setInput(np.zeros((1,3,320,320), dtype=np.float32))
        out = net.forward()
        if out.shape != (1,6,2100) or not np.isfinite(out).all():
            raise RuntimeError(f'Unexpected output shape or nonfinite values: {out.shape}')
        target = ROOT / 'public' / 'models'
        target.mkdir(parents=True, exist_ok=True)
        mobile = target / 'helmet_detector_320.onnx'
        shutil.copy2(result, mobile)
        (target / 'mobile-model.json').write_text(json.dumps({'size':320,'sha256':sha(mobile),'parent_sha256':PARENT_HASH},indent=2)+'\n',encoding='utf-8')
        print('320 model exported; graph and CPU forward pass verified. No training performed.')
        print('Detection accuracy at 320 must be evaluated separately.')
if __name__ == '__main__':
    main()
