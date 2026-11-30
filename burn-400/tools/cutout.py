"""Background removal with BiRefNet (MIT, ONNX, CPU). Writes RGBA PNG cutouts.
usage: python3 -I tools/cutout.py <model.onnx> <src_dir> <out_dir>"""
import sys
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageFilter

model, src, out = sys.argv[1:4]
so = ort.SessionOptions()
so.enable_cpu_mem_arena = False
so.enable_mem_pattern = False
so.intra_op_num_threads = 2
sess = ort.InferenceSession(model, so, providers=["CPUExecutionProvider"])
iname = sess.get_inputs()[0].name

# name: (source photo, crop box in source px or None)
JOBS = {
    "handstand": ("6.jpg", None),
    "plank": ("5.jpg", (300, 230, 665, 800)),
    "hamstring": ("7.jpg", (90, 170, 640, 560)),
    "childpose": ("8.jpg", (30, 590, 600, 1180)),
    "forwardfold": ("9.jpg", (0, 230, 736, 1040)),
    "sneakers": ("7.jpg", (112, 486, 372, 642)),
    "bottle": ("5.jpg", (205, 470, 315, 750)),
    "roller": ("8.jpg", (430, 830, 580, 1180)),
}

def mask_of(im):
    x = np.asarray(im.convert("RGB").resize((1024, 1024), Image.BILINEAR), np.float32) / 255.0
    x = (x - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    y = sess.run(None, {iname: x})[-1][0, 0]
    y = 1 / (1 + np.exp(-y)) if y.min() < 0 or y.max() > 1 else y
    m = Image.fromarray((np.clip(y, 0, 1) * 255).astype(np.uint8)).resize(im.size, Image.BILINEAR)
    return m

only = set(sys.argv[4].split(",")) if len(sys.argv) > 4 else None
for name, (fn, box) in JOBS.items():
    if only and name not in only:
        continue
    im = Image.open(f"{src}/{fn}").convert("RGB")
    if box:
        im = im.crop(box)
    m = mask_of(im).filter(ImageFilter.GaussianBlur(0.6))
    rgba = im.copy()
    rgba.putalpha(m)
    bb = m.point(lambda v: 255 if v > 24 else 0).getbbox()
    if bb:
        pad = 6
        bb = (max(0, bb[0] - pad), max(0, bb[1] - pad), min(im.width, bb[2] + pad), min(im.height, bb[3] + pad))
        rgba = rgba.crop(bb)
    rgba.save(f"{out}/{name}.png")
    print(name, rgba.size)
