# -*- coding: utf-8 -*-
"""產生 deskfence.ico（木柵欄圖示）。只用標準函式庫，執行一次即可。"""
import struct


def pixel(x, y, n):
    """回傳 (r, g, b, a)，座標以 0~1 計算，方便各尺寸共用。"""
    u, v = (x + 0.5) / n, (y + 0.5) / n
    # 圓角深色底
    r, m = 0.18, 0.04
    cx = min(max(u, m + r), 1 - m - r)
    cy = min(max(v, m + r), 1 - m - r)
    if (u - cx) ** 2 + (v - cy) ** 2 > r * r:
        return (0, 0, 0, 0)
    col = (0x1c, 0x2a, 0x44, 255)
    wood, dark = (0xd9, 0xa0, 0x5b, 255), (0xa8, 0x72, 0x3a, 255)
    # 兩條橫木
    if 0.42 <= v <= 0.50 or 0.66 <= v <= 0.74:
        if 0.14 <= u <= 0.86:
            col = dark
    # 三根尖頭木樁
    for px in (0.22, 0.43, 0.64):
        w = 0.14
        if px <= u <= px + w:
            mid = px + w / 2
            top = 0.20 + abs(u - mid) * 1.0
            if top <= v <= 0.84:
                col = wood
    return col


def bmp_entry(n):
    rows = []
    for y in range(n - 1, -1, -1):                     # BMP 由下往上
        for x in range(n):
            r, g, b, a = pixel(x, y, n)
            rows.append(struct.pack("BBBB", b, g, r, a))
    xor = b"".join(rows)
    mask_row = ((n + 31) // 32) * 4
    andmask = b"\0" * (mask_row * n)
    hdr = struct.pack("<IiiHHIIiiII", 40, n, n * 2, 1, 32, 0, len(xor) + len(andmask), 0, 0, 0, 0)
    return hdr + xor + andmask


def main(out="deskfence.ico"):
    sizes = [16, 20, 24, 32, 40, 48, 64, 128]
    blobs = [bmp_entry(n) for n in sizes]
    head = struct.pack("<HHH", 0, 1, len(sizes))
    off = 6 + 16 * len(sizes)
    dirs = b""
    for n, b in zip(sizes, blobs):
        dirs += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(b), off)
        off += len(b)
    with open(out, "wb") as f:
        f.write(head + dirs + b"".join(blobs))
    print("wrote", out)


if __name__ == "__main__":
    main()
