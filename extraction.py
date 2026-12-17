"""
extraction.py — measurements and quantitative extraction from a loaded study
============================================================================
Everything here is plain numpy / scipy on arrays, so it can be tested without the server.

  * regions      tumour sub-regions, or an ROI drawn in the viewer (rectangle, ellipse, circle, polygon),
                 optionally extended over neighbouring slices
  * features     first-order, shape, GLCM, GLRLM and GLSZM features (3D, all 13 directions merged),
                 defined as in the Image Biomarker Standardisation Initiative (IBSI) manual and
                 checked against its digital phantom (tools/check_features.py)
  * diameters    longest axial diameter + longest perpendicular, RANO style, from a segmentation
  * crops        the region cut out of every series, still in the patient's coordinates
  * surface      closed triangle mesh in patient millimetres, written as binary STL
  * tables       CSV for measurements, annotations and features

Slice coordinates ("row, col") are those of the 2D views: np.rot90 of the stored slice, with
integers at voxel CENTRES. Axial slices are turned so the front of the head is at the top
(axial_flip). The viewer uses the same convention.

Research use only: none of this is validated for clinical decisions.
"""
from __future__ import annotations

import csv
import io
import math
import re
from itertools import product

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import ConvexHull, QhullError
from scipy.spatial.distance import pdist, squareform

ROI_TYPES = ("RECT", "ELLIPSE", "CIRCLE", "POLYGON")

# tumour regions in the internal label scheme (1 NCR, 2 ED, 4 ET, 5 resection cavity)
REGIONS = {
    "whole": ("Whole tumor (NCR + ED + ET)", (1, 2, 4)),
    "core": ("Tumor core (NCR + ET)", (1, 4)),
    "enhancing": ("Enhancing tumor (ET)", (4,)),
    "necrotic": ("Necrotic / non-enhancing core (NCR)", (1,)),
    "edema": ("Peritumoral edema (ED)", (2,)),
    "cavity": ("Resection cavity (RC)", (5,)),
}


# --------------------------------------------------------------------------------------
# slice geometry (shared with the viewer)
# --------------------------------------------------------------------------------------
def plane_shape(shape, plane):
    """(rows, cols, slices) of a plane."""
    X, Y, Z = shape
    return {"axial": (Y, X, Z), "coronal": (Z, X, Y), "sagittal": (Z, Y, X)}[plane]


def plane_spacing(zooms, plane):
    """(row, col, slice) spacing in mm."""
    zx, zy, zz = zooms
    return {"axial": (zy, zx, zz), "coronal": (zz, zx, zy), "sagittal": (zz, zy, zx)}[plane]


def axial_flip(affine):
    """True when np.rot90 would put the back of the head (or the feet) at the top of the axial view:
    the stored rows run front to back, as in BraTS files and axial DICOM series."""
    d = np.asarray(affine, float)[:3, 1]
    a = int(np.argmax(np.abs(d)))
    return bool(a > 0 and d[a] < 0)


def to_voxel(shape, plane, index, row, col, flip=False):
    """Slice (row, col) -> voxel (i, j, k) of the stored volume."""
    X, Y, Z = shape
    if plane == "axial":
        return (col, row if flip else Y - 1 - row, index)
    if plane == "coronal":
        return (col, index, Z - 1 - row)
    return (index, col, Z - 1 - row)


def to_mm(affine, ijk):
    return (np.asarray(affine)[:3, :3] @ np.asarray(ijk, float) + np.asarray(affine)[:3, 3]).tolist()


def get_slice(vol, plane, index, flip=False):
    sl = {"axial": lambda: vol[:, :, index], "coronal": lambda: vol[:, index, :], "sagittal": lambda: vol[index, :, :]}[plane]()
    return sl.T if flip and plane == "axial" else np.rot90(sl)


# --------------------------------------------------------------------------------------
# drawn ROIs
# --------------------------------------------------------------------------------------
def roi_mask_2d(kind, pts, rows, cols, spacing=(1.0, 1.0)):
    """Voxels whose centre lies inside the drawn outline. A circle is (centre, point on the edge)
    and is round in millimetres, so it needs the (row, col) spacing."""
    p = np.asarray(pts, float)
    m = np.zeros((rows, cols), bool)
    if kind == "CIRCLE":
        rr, cc = np.ogrid[0:rows, 0:cols]
        return ((rr - p[0, 0]) * spacing[0]) ** 2 + ((cc - p[0, 1]) * spacing[1]) ** 2 <= circle_radius(p, *spacing) ** 2
    if kind in ("RECT", "ELLIPSE"):
        (r0, c0), (r1, c1) = p[:2].min(0), p[:2].max(0)
        rr, cc = np.ogrid[0:rows, 0:cols]
        if kind == "RECT":
            return (rr >= r0) & (rr <= r1) & (cc >= c0) & (cc <= c1)
        a, b = max((r1 - r0) / 2, 1e-6), max((c1 - c0) / 2, 1e-6)
        return ((rr - (r0 + r1) / 2) / a) ** 2 + ((cc - (c0 + c1) / 2) / b) ** 2 <= 1
    if kind != "POLYGON" or len(p) < 3:
        raise ValueError(f"{kind} is not an area ROI")
    q = np.roll(p, -1, axis=0)                                   # even-odd scanline fill
    for r in range(max(0, math.ceil(p[:, 0].min())), min(rows - 1, math.floor(p[:, 0].max())) + 1):
        hit = (p[:, 0] <= r) != (q[:, 0] <= r)
        if not hit.any():
            continue
        a, b = p[hit], q[hit]
        xs = np.sort(a[:, 1] + (r - a[:, 0]) / (b[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1]))
        for x0, x1 in zip(xs[0::2], xs[1::2]):
            lo, hi = max(0, math.ceil(x0)), min(cols - 1, math.floor(x1))
            if hi >= lo:
                m[r, lo:hi + 1] = True
    return m


def circle_radius(pts, rsp, csp):
    return math.hypot((pts[1][0] - pts[0][0]) * rsp, (pts[1][1] - pts[0][1]) * csp)


def roi_geometry(kind, pts, rsp, csp):
    """Exact area (mm2) and perimeter (mm) of the drawn outline."""
    if kind == "CIRCLE":
        r = circle_radius(pts, rsp, csp)
        return math.pi * r * r, 2 * math.pi * r
    p = np.asarray(pts, float) * [rsp, csp]
    if kind in ("RECT", "ELLIPSE"):
        h, w = np.abs(p[1] - p[0])
        if kind == "RECT":
            return float(h * w), float(2 * (h + w))
        a, b = h / 2, w / 2
        k = ((a - b) / max(a + b, 1e-9)) ** 2                    # Ramanujan
        return float(math.pi * a * b), float(math.pi * (a + b) * (1 + 3 * k / (10 + math.sqrt(4 - 3 * k))))
    q = np.roll(p, -1, axis=0)
    area = abs(float((p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]).sum())) / 2
    return area, float(np.linalg.norm(q - p, axis=1).sum())


def roi_stats(vol, zooms, plane, index, kind, pts, flip=False):
    rows, cols, n = plane_shape(vol.shape, plane)
    if not 0 <= index < n:
        raise ValueError("slice outside the volume")
    rsp, csp, _ = plane_spacing(zooms, plane)
    vals = get_slice(vol, plane, index, flip)[roi_mask_2d(kind, pts, rows, cols, (rsp, csp))].astype(np.float64)
    if vals.size == 0:
        raise ValueError("the ROI is too small: it contains no voxel centre")
    area, perim = roi_geometry(kind, pts, rsp, csp)
    out = {"mean": float(vals.mean()), "std": float(vals.std()), "min": float(vals.min()), "max": float(vals.max()),
           "median": float(np.median(vals)), "n": int(vals.size), "area_mm2": round(area, 2), "perimeter_mm": round(perim, 2)}
    if kind == "CIRCLE":
        out["radius_mm"] = round(circle_radius(pts, rsp, csp), 2)
    return out


def roi_mask_3d(shape, plane, index, kind, pts, depth=0, zooms=(1.0, 1.0, 1.0), flip=False):
    """The ROI as a 3D mask: its own slice, plus `depth` slices on each side."""
    rows, cols, n = plane_shape(shape, plane)
    m2 = roi_mask_2d(kind, pts, rows, cols, plane_spacing(zooms, plane)[:2])
    m2 = m2.T if flip and plane == "axial" else np.rot90(m2, -1)
    out = np.zeros(shape, bool)
    for s in range(max(0, index - depth), min(n - 1, index + depth) + 1):
        if plane == "axial":
            out[:, :, s] = m2
        elif plane == "coronal":
            out[:, s, :] = m2
        else:
            out[s, :, :] = m2
    return out


# --------------------------------------------------------------------------------------
# automatic diameters (RANO-style: longest axial diameter x longest perpendicular)
# --------------------------------------------------------------------------------------
def _edge_points(m2):
    """Midpoints between inside voxels and their outside 4-neighbours (the region's outline at +-0.5 voxel)."""
    p = np.pad(m2, 1)
    out = []
    for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        rc = np.argwhere(p & ~np.roll(p, (-dr, -dc), axis=(0, 1)))
        out.append(rc - 1 + [0.5 * dr, 0.5 * dc])
    return np.concatenate(out).astype(float)


def _slice_diameters(m2, rsp, csp):
    """(long, short, p1, p2, p3, p4) of one 2D component; points are (row, col)."""
    sp = np.array([rsp, csp])
    pts = _edge_points(m2)
    mm = pts * sp
    try:
        h = ConvexHull(mm).vertices
    except QhullError:
        return None
    d = squareform(pdist(mm[h]))
    a, b = np.unravel_index(int(np.argmax(d)), d.shape)
    A, B = mm[h[a]], mm[h[b]]
    L = float(d[a, b])
    if L <= 0:
        return None
    u = (B - A) / L
    v = np.array([-u[1], u[0]])
    t, s = (mm - A) @ u, (mm - A) @ v
    best, w = None, 0.5 * max(rsp, csp)
    for t0 in np.arange(w, L, w):                                 # widest extent across the long axis
        near = np.abs(t - t0) <= w
        if near.sum() < 2:
            continue
        s0, s1 = s[near].min(), s[near].max()
        if best is None or s1 - s0 > best[0]:
            best = (float(s1 - s0), t0, s0, s1)
    if best is None:
        return None
    W, t0, s0, s1 = best
    return L, W, A / sp, B / sp, (A + t0 * u + s0 * v) / sp, (A + t0 * u + s1 * v) / sp


def auto_diameters(mask, zooms, plane="axial", flip=False):
    """The slice (and connected part) with the largest product of perpendicular diameters."""
    rsp, csp, _ = plane_spacing(zooms, plane)
    axis = {"axial": 2, "coronal": 1, "sagittal": 0}[plane]
    per = mask.sum(axis=tuple(a for a in range(3) if a != axis))
    best = None
    for idx in np.argsort(per)[::-1]:
        if per[idx] < 4:
            break
        lab, n = ndi.label(get_slice(mask, plane, idx, flip), structure=np.ones((3, 3)))
        for c in range(1, n + 1):
            comp = lab == c
            if comp.sum() < 4:
                continue
            r = _slice_diameters(comp, rsp, csp)
            if r and (best is None or r[0] * r[1] > best[1][0] * best[1][1]):
                best = (int(idx), r)
    if best is None:
        return None
    idx, (L, W, *pts) = best
    return {"plane": plane, "sliceIndex": idx, "long_mm": round(L, 2), "short_mm": round(W, 2),
            "product_mm2": round(L * W, 1), "pts": [[round(float(x), 2) for x in p] for p in pts]}


# --------------------------------------------------------------------------------------
# surface mesh (marching cubes; the triangle table is generated, so there is no extra dependency)
# --------------------------------------------------------------------------------------
_CORNERS = np.array([[i & 1, i >> 1 & 1, i >> 2 & 1] for i in range(8)])


def _build_table():
    """For each of the 256 corner patterns: triangles as triples of cube edges (corner a, corner b).
    On every face the surface passes around each run of inside corners; neighbouring cubes see the
    same face the same way, so the mesh always closes."""
    def edge(a, b):
        return (min(a, b), max(a, b))

    def fan_area(tris):
        m = np.array([[(_CORNERS[a] + _CORNERS[b]) / 2 for a, b in t] for t in tris])
        return float(np.linalg.norm(np.cross(m[:, 1] - m[:, 0], m[:, 2] - m[:, 0]), axis=1).sum())
    faces = []
    for ax in range(3):
        u, v = (ax + 1) % 3, (ax + 2) % 3
        for side in (0, 1):
            ring = [(0, 0), (1, 0), (1, 1), (0, 1)]
            ring = ring if side else ring[::-1]
            faces.append([(side << ax) | (a << u) | (b << v) for a, b in ring])
    table = []
    for cfg in range(256):
        nxt = {}
        for f in faces:
            ins = [cfg >> c & 1 for c in f]
            for k in range(4):
                if ins[k] and not ins[k - 1]:                     # a run of inside corners starts at k
                    e = k
                    while ins[(e + 1) % 4] and (e + 1) % 4 != k:
                        e = (e + 1) % 4
                    nxt[edge(f[k - 1], f[k])] = edge(f[e], f[(e + 1) % 4])
        tris = []
        while nxt:
            start = next(iter(nxt))
            loop, cur = [start], nxt.pop(start)
            while cur != start:
                loop.append(cur)
                cur = nxt.pop(cur)
            fans = [[(lp[0], lp[i], lp[i + 1]) for i in range(1, len(lp) - 1)]
                    for lp in (loop[s:] + loop[:s] for s in range(len(loop)))]
            tris += max(fans, key=lambda f: round(fan_area(f), 9))    # any fan closes; this one gives the IBSI mesh volume
        table.append(tris)
    return table


_TABLE = None


def marching_cubes(field, iso):
    """Closed mesh of field > iso. Returns (verts in voxel coordinates, faces), outward-facing."""
    global _TABLE
    if _TABLE is None:
        _TABLE = _build_table()
    f = np.pad(np.asarray(field, np.float32), 1, constant_values=min(float(np.min(field)), iso) - 1 if np.min(field) >= iso else float(np.min(field)))
    ins = f > iso
    nx, ny, nz = f.shape
    cfg = np.zeros((nx - 1, ny - 1, nz - 1), np.uint8)
    for i, (a, b, c) in enumerate(_CORNERS):
        cfg |= ins[a:nx - 1 + a, b:ny - 1 + b, c:nz - 1 + c].astype(np.uint8) << i
    flat = cfg.ravel()
    cells = np.flatnonzero((flat > 0) & (flat < 255))
    if cells.size == 0:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    kinds = flat[cells]
    org = np.stack(np.unravel_index(cells, cfg.shape), 1)
    stride = np.array([ny * nz, nz, 1])
    out = []
    for k in np.unique(kinds):
        base = org[kinds == k] @ stride
        for tri in _TABLE[int(k)]:
            cols = []
            for a, b in tri:
                axis = int(np.flatnonzero(_CORNERS[a] != _CORNERS[b])[0])
                cols.append(3 * (base + int(_CORNERS[a] @ stride)) + axis)
            out.append(np.stack(cols, 1))
    gid = np.concatenate(out)
    ids, faces = np.unique(gid, return_inverse=True)
    faces = faces.reshape(-1, 3)
    p0 = np.stack(np.unravel_index(ids // 3, f.shape), 1)
    step = np.eye(3, dtype=int)[ids % 3]
    fa, fb = f[tuple(p0.T)], f[tuple((p0 + step).T)]
    verts = p0 + step * ((iso - fa) / (fb - fa))[:, None] - 1.0
    faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])]
    if signed_volume(verts, faces) < 0:
        faces = faces[:, ::-1]
    return verts, faces


def signed_volume(v, f):
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6)


def mesh_area(v, f):
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    return float(np.linalg.norm(np.cross(b - a, c - a), axis=1).sum() / 2)


def region_bbox(mask, pad=(0, 0, 0)):
    idx = [np.flatnonzero(mask.any(axis=tuple(a for a in range(3) if a != d))) for d in range(3)]
    if any(i.size == 0 for i in idx):
        raise ValueError("the region is empty")
    lo = [max(0, int(i[0]) - int(p)) for i, p in zip(idx, pad)]
    hi = [min(s, int(i[-1]) + 1 + int(p)) for i, p, s in zip(idx, pad, mask.shape)]
    return lo, hi


def surface(mask, affine, zooms, smooth=True):
    """Smoothed surface of a region in patient millimetres (the NIfTI / RAS world). The level is
    chosen so the smoothed shape keeps the region's voxel volume (to about 2 %)."""
    lo, hi = region_bbox(mask)
    m = np.pad(mask[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]].astype(np.float32), 4)
    n = int(mask.sum())
    iso = 0.5
    if smooth and n >= 30:
        g = ndi.gaussian_filter(m, [0.8 * min(zooms) / z for z in zooms])
        iso = float(np.partition(g.ravel(), -n - 1)[-n - 1])
        m = g
    v, f = marching_cubes(m, iso)
    v = (v - 4 + lo) @ np.asarray(affine)[:3, :3].T + np.asarray(affine)[:3, 3]
    if signed_volume(v - v.mean(0), f) < 0:                       # a mirrored affine turns triangles inside out
        f = f[:, ::-1]
    return v.astype(np.float32), f


def stl_bytes(v, f, title="NeuroMPR PACS"):
    """Binary STL in RAS millimetres ("SPACE=RAS" is the note 3D Slicer looks for)."""
    rec = np.zeros(len(f), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    tri = v[f]
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    rec["n"] = nrm / np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
    rec["v"] = tri
    head = f"{title}; SPACE=RAS; units mm; research use only".encode("ascii", "replace")[:80].ljust(80, b" ")
    return head + np.uint32(len(f)).tobytes() + rec.tobytes()


# --------------------------------------------------------------------------------------
# features
# --------------------------------------------------------------------------------------
DIRS = [d for d in product((-1, 0, 1), repeat=3) if d > (0, 0, 0)]      # 13 unique directions


def discretise(vals, bins):
    """Fixed bin number between the region's minimum and maximum: grey levels 1..bins."""
    lo, hi = float(vals.min()), float(vals.max())
    if hi <= lo:
        return np.ones(vals.shape, np.int32)
    return np.minimum(np.floor((vals - lo) / (hi - lo) * bins).astype(np.int32) + 1, bins)


def first_order(vals, levels):
    v = vals.astype(np.float64)
    mu, var = v.mean(), v.var()
    sd = math.sqrt(var)
    p10, p25, p50, p75, p90 = np.percentile(v, [10, 25, 50, 75, 90])
    core = v[(v >= p10) & (v <= p90)]
    p = np.bincount(levels)[1:] / levels.size
    p = p[p > 0]
    return {
        "Mean": mu, "Median": p50, "Standard deviation": sd, "Variance": var,
        "Minimum": v.min(), "10th percentile": p10, "90th percentile": p90, "Maximum": v.max(),
        "Range": v.max() - v.min(), "Interquartile range": p75 - p25,
        "Mean absolute deviation": np.abs(v - mu).mean(), "Robust mean absolute deviation": np.abs(core - core.mean()).mean(),
        "Skewness": ((v - mu) ** 3).mean() / sd ** 3 if sd > 0 else 0.0,
        "Excess kurtosis": ((v - mu) ** 4).mean() / var ** 2 - 3 if var > 0 else 0.0,
        "Coefficient of variation": sd / mu if mu else float("nan"),
        "Energy": (v ** 2).sum(), "Root mean square": math.sqrt((v ** 2).mean()),
        "Histogram entropy": -(p * np.log2(p)).sum(), "Histogram uniformity": (p ** 2).sum(),
    }


def shape_features(mask, zooms):
    z = np.asarray(zooms, float)
    n = int(mask.sum())
    verts, faces = marching_cubes(mask.astype(np.float32), 0.5)
    v = verts * z
    vol, area = abs(signed_volume(v - v.mean(0), faces)), mesh_area(v, faces)
    try:
        hull = v[ConvexHull(v).vertices]
    except QhullError:
        hull = v
    x = np.argwhere(mask) * z
    ev = np.sort(np.linalg.eigvalsh(np.cov(x.T)))[::-1].clip(0) if n > 1 else np.zeros(3)
    ax = 4 * np.sqrt(ev)
    dia = auto_diameters(mask, zooms)
    out = {
        "Volume, mesh (mm3)": vol, "Volume, voxels (mm3)": n * float(np.prod(z)), "Volume, voxels (mL)": n * float(np.prod(z)) / 1000,
        "Voxels": n, "Surface area (mm2)": area, "Surface to volume ratio (1/mm)": area / vol if vol else float("nan"),
        "Sphericity": (36 * math.pi * vol ** 2) ** (1 / 3) / area if area else float("nan"),
        "Maximum 3D diameter (mm)": float(pdist(hull).max()) if len(hull) > 1 else 0.0,
        "Longest axial diameter (mm)": dia["long_mm"] if dia else float("nan"),
        "Perpendicular axial diameter (mm)": dia["short_mm"] if dia else float("nan"),
        "Major axis length (mm)": ax[0], "Minor axis length (mm)": ax[1], "Least axis length (mm)": ax[2],
        "Elongation": ax[1] / ax[0] if ax[0] else float("nan"), "Flatness": ax[2] / ax[0] if ax[0] else float("nan"),
        "Separate parts": int(ndi.label(mask, structure=np.ones((3, 3, 3)))[1]),
    }
    return out


def glcm_matrix(q, ng):
    """Symmetric co-occurrence counts at distance 1, all directions merged. q: padded levels, 0 = outside."""
    M = np.zeros((ng + 1, ng + 1))
    nx, ny, nz = q.shape
    for dx, dy, dz in DIRS:
        a = q[max(0, -dx):nx - max(0, dx), max(0, -dy):ny - max(0, dy), max(0, -dz):nz - max(0, dz)]
        b = q[max(0, dx):nx - max(0, -dx), max(0, dy):ny - max(0, -dy), max(0, dz):nz - max(0, -dz)]
        ok = (a > 0) & (b > 0)
        M += np.bincount(a[ok].astype(np.int64) * (ng + 1) + b[ok], minlength=(ng + 1) ** 2).reshape(ng + 1, ng + 1)
    return (M + M.T)[1:, 1:]


def glcm_features(M):
    if M.sum() == 0:
        return {}
    P = M / M.sum()
    ng = len(P)
    i, j = np.meshgrid(np.arange(1, ng + 1), np.arange(1, ng + 1), indexing="ij")
    px = P.sum(1)
    lv = np.arange(1, ng + 1)
    mu = (px * lv).sum()
    var = (px * (lv - mu) ** 2).sum()
    nz = P > 0
    d = np.abs(i - j)
    pd_ = np.bincount(d.ravel(), P.ravel(), minlength=ng)
    ps = np.bincount((i + j).ravel(), P.ravel())
    k = np.arange(ng)
    da = (pd_ * k).sum()

    def ent(p):
        p = p[p > 0]
        return -(p * np.log2(p)).sum()
    return {
        "Contrast": (P * d ** 2).sum(), "Dissimilarity": (P * d).sum(),
        "Correlation": ((P * i * j).sum() - mu ** 2) / var if var > 0 else 1.0,
        "Joint energy (ASM)": (P ** 2).sum(), "Joint entropy": -(P[nz] * np.log2(P[nz])).sum(),
        "Joint maximum": P.max(), "Joint average": mu, "Joint variance": var,
        "Inverse difference": (P / (1 + d)).sum(), "Inverse difference moment (homogeneity)": (P / (1 + d ** 2)).sum(),
        "Difference variance": (pd_ * (k - da) ** 2).sum(), "Difference entropy": ent(pd_), "Sum entropy": ent(ps),
        "Autocorrelation": (P * i * j).sum(), "Cluster tendency": (P * (i + j - 2 * mu) ** 2).sum(),
        "Cluster shade": (P * (i + j - 2 * mu) ** 3).sum(), "Cluster prominence": (P * (i + j - 2 * mu) ** 4).sum(),
    }


def glrlm_matrix(q, ng):
    """Run counts [grey level, run length], all directions merged. q must have a border of zeros."""
    nx, ny, nz = q.shape
    flat = q.ravel()
    inside = np.flatnonzero(flat)
    R = np.zeros((ng + 1, max(q.shape) + 1))
    for dx, dy, dz in DIRS:
        off = dx * ny * nz + dy * nz + dz
        start = inside[flat[inside - off] != flat[inside]]
        lv, cur, n = flat[start], start, 1
        while cur.size:
            go = flat[cur + off] == lv
            np.add.at(R[:, n], lv[~go], 1)
            cur, lv, n = cur[go] + off, lv[go], n + 1
    return R[1:, 1:]


def glszm_matrix(q, ng):
    """Zone counts as (grey level, zone size) lists, 26-connected."""
    lv, sz = [], []
    for g in np.unique(q[q > 0]):
        lab, n = ndi.label(q == g, structure=np.ones((3, 3, 3)))
        sizes = np.bincount(lab.ravel())[1:]
        lv.append(np.full(n, g))
        sz.append(sizes)
    return np.concatenate(lv).astype(float), np.concatenate(sz).astype(float)


def _size_features(i, s, w, nvox, ndirs, names):
    """Shared formulas for run lengths and zone sizes. i grey level, s size, w count of each entry."""
    N = w.sum()
    gi, ginv = np.unique(i, return_inverse=True)
    si, sinv = np.unique(s, return_inverse=True)
    gsum, ssum = np.bincount(ginv, w), np.bincount(sinv, w)
    p = w / N
    joint = np.bincount(ginv * len(si) + sinv, w) / N
    joint = joint[joint > 0]
    mi, ms = (p * i).sum(), (p * s).sum()
    short, long_, unit, pct = names
    return {
        f"{short} emphasis": (p / s ** 2).sum(), f"{long_} emphasis": (p * s ** 2).sum(),
        "Low gray level emphasis": (p / i ** 2).sum(), "High gray level emphasis": (p * i ** 2).sum(),
        f"{short} high gray level emphasis": (p * i ** 2 / s ** 2).sum(),
        f"{long_} low gray level emphasis": (p * s ** 2 / i ** 2).sum(),
        "Gray level non-uniformity, normalised": (gsum ** 2).sum() / N ** 2,
        f"{unit} non-uniformity, normalised": (ssum ** 2).sum() / N ** 2,
        pct: N / (nvox * ndirs), "Gray level variance": (p * (i - mi) ** 2).sum(),
        f"{unit} variance": (p * (s - ms) ** 2).sum(), f"{unit} entropy": -(joint * np.log2(joint)).sum(),
    }


def glrlm_features(R, nvox):
    g, r = np.nonzero(R)
    return _size_features(g + 1.0, r + 1.0, R[g, r], nvox, len(DIRS), ("Short run", "Long run", "Run length", "Run percentage"))


def glszm_features(lv, sz, nvox):
    return _size_features(lv, sz, np.ones(len(lv)), nvox, 1, ("Small zone", "Large zone", "Zone size", "Zone percentage"))


def intensity_features(vol, mask, bins=32, levels=None):
    """First-order and texture features of one series inside a mask (already cropped to it)."""
    vals = vol[mask]
    lv = discretise(vals, bins) if levels is None else levels
    ng = int(lv.max())
    q = np.zeros(mask.shape, np.int32)
    q[mask] = lv
    q = np.pad(q, 1)
    out = {"First order": first_order(vals, lv)}
    if vals.size >= 2:
        out["Texture: GLCM"] = glcm_features(glcm_matrix(q, ng))
        out["Texture: GLRLM"] = glrlm_features(glrlm_matrix(q, ng), vals.size)
        out["Texture: GLSZM"] = glszm_features(*glszm_matrix(q, ng), vals.size)
    return out


def _num(x):
    x = float(x)
    return None if not math.isfinite(x) else (int(x) if x == int(x) and abs(x) < 1e15 else float(f"{x:.6g}"))


def extract_features(vols, mask, zooms, bins=32):
    """{"shape": {...}, "series": {key: {class: {feature: value}}}} for one region."""
    lo, hi = region_bbox(mask)
    box = tuple(slice(a, b) for a, b in zip(lo, hi))
    m = mask[box]
    if int(m.sum()) < 2:
        raise ValueError("the region has fewer than 2 voxels")
    return {"shape": {k: _num(v) for k, v in shape_features(m, zooms).items()},
            "series": {key: {cls: {k: _num(v) for k, v in d.items()} for cls, d in intensity_features(vol[box], m, bins).items()}
                       for key, vol in vols.items()}}


# --------------------------------------------------------------------------------------
# tables
# --------------------------------------------------------------------------------------
def _cell(v):
    """Text a user typed must not be run as a formula when the CSV is opened in Excel."""
    if v is None:
        return ""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") and not re.fullmatch(r"[-+\d.eE; ]+", v):
        return "'" + v
    return v


def csv_bytes(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows([_cell(c) for c in r] for r in rows)
    return buf.getvalue().encode("utf-8-sig")                     # the BOM makes Excel read accents correctly


def features_csv(res, region_name):
    series = list(res["series"])
    rows = [[region_name, "Shape", k] + [v] * len(series) for k, v in res["shape"].items()]        # one shape, repeated per series
    for cls, feats in res["series"][series[0]].items():
        for k in feats:
            rows.append([region_name, cls, k] + [res["series"][s].get(cls, {}).get(k) for s in series])
    return csv_bytes(["region", "class", "feature"] + [s.upper() for s in series], rows)


TYPE_NAMES = {"LENGTH": "Length", "POLYLINE": "Polyline length", "BIDIR": "Bidirectional", "RATIO": "Length ratio", "ANGLE": "Angle",
              "COBB": "Cobb angle", "MIDLINE": "Midline shift", "RECT": "Rectangle ROI", "ELLIPSE": "Ellipse ROI", "CIRCLE": "Circle ROI",
              "POLYGON": "Polygon ROI", "PROBE": "Probe", "ARROW": "Arrow", "TEXT": "Text",
              "PEN": "Freehand", "PIN": "Pin"}
VALUE_COLUMNS = [("length_mm", "length_mm"), ("short_mm", "perpendicular_mm"), ("product_mm2", "product_mm2"), ("second_mm", "second_length_mm"),
                 ("ratio", "ratio"), ("angle_deg", "angle_deg"), ("shift_mm", "midline_shift_mm"), ("radius_mm", "radius_mm"), ("area_mm2", "area_mm2"), ("perimeter_mm", "perimeter_mm"), ("mean", "mean"),
                 ("std", "std"), ("min", "min"), ("max", "max"), ("median", "median"), ("n", "voxels"), ("value", "value")]


def annotations_csv(items, shape, affine, authors=True):
    rows, flip = [], axial_flip(affine)
    for n, m in enumerate(items, 1):
        st = m.get("stats") or {}
        c = np.mean(np.asarray(m["pts"], float), axis=0)
        if m["plane"] == "3d":                                    # drawn in the 3D view: the points already are millimetres
            world, mm = m["pts"], [float(x) for x in (m["pts"][0] if m["type"] == "ARROW" else c)]          # an arrow: where it points
            ijk = (np.linalg.inv(np.asarray(affine, float)) @ [*mm, 1.0])[:3]
        else:
            ijk = to_voxel(shape, m["plane"], m["sliceIndex"], *c, flip)
            world = [to_mm(affine, to_voxel(shape, m["plane"], m["sliceIndex"], *p, flip)) for p in m["pts"]]
            mm = to_mm(affine, ijk)
        rows.append([n, TYPE_NAMES.get(m["type"], m["type"]), m.get("text", ""), m.get("valueText", "")]
                    + [None if st.get(k) is None else _num(st[k]) for k, _ in VALUE_COLUMNS]
                    + (["3D", ""] if m["plane"] == "3d" else [m["plane"], m["sliceIndex"] + 1]) + [(m.get("modality") or "").upper()]
                    + [round(float(x), 1) for x in ijk] + [round(x, 2) for x in mm]
                    + ["; ".join(" ".join(f"{x:.2f}" for x in p) for p in world[:200])]
                    + ([m.get("author", ""), m.get("created", "")] if authors else ["", ""]))
    return csv_bytes(["no", "type", "label", "result"] + [h for _, h in VALUE_COLUMNS]
                     + ["plane", "slice", "series", "center_i", "center_j", "center_k", "center_x_mm", "center_y_mm", "center_z_mm",
                        "points_mm_RAS", "author", "created"], rows)
