"""Clean cutouts: drop stray islands from the mask, convert to an editorial B&W, save *_bw.png."""
import sys, glob, os
import numpy as np
from PIL import Image, ImageOps, ImageEnhance
from scipy import ndimage
for f in sorted(glob.glob(sys.argv[1] + "/*.png")):
    if f.endswith("_bw.png"):
        continue
    im = Image.open(f).convert("RGBA")
    a = np.asarray(im.getchannel("A"), np.float32)
    lab, n = ndimage.label(a > 40)
    if n > 1:
        sizes = ndimage.sum(np.ones_like(a), lab, range(1, n + 1))
        keep = [i + 1 for i, s in enumerate(sizes) if s >= 0.04 * sizes.max()]
        a = np.where(np.isin(lab, keep), a, 0)
        a = ndimage.gaussian_filter(a, 0.5)
    g = ImageOps.grayscale(im.convert("RGB"))
    g = ImageOps.autocontrast(g, cutoff=1)
    g = ImageEnhance.Contrast(g).enhance(1.08)
    out = Image.merge("RGBA", (g, g, g, Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))))
    bb = out.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
    out.crop(bb).save(f[:-4] + "_bw.png")
    print(os.path.basename(f), "islands", n, "->", out.crop(bb).size)
