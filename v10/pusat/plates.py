"""Merapikan hasil baca plat nomor Indonesia."""
from __future__ import annotations

import re

AREAS = frozenset("A B D E F G H K L M N P R S T W Z AA AB AD AE AG BA BB BD BE BG BH BK BL BM BN BP DA DB DC DD DE DG DH DK DL DM DN DP DR DT DW "
                  "EA EB ED KB KH KT KU PA PB PG PS PT RI".split())
DIGIT = str.maketrans("OQDILZSGB", "000112568")
ALPHA = str.maketrans("01258", "OIZSB")


def _split(s: str) -> str:
    """Coba semua cara memotong teks rapat menjadi wilayah + angka + huruf; salah baca O/0, I/1, B/8 dibetulkan."""
    best = (9, "")
    for a in (2, 1):
        for d in range(4, 0, -1):
            area, num, tail = s[:a], s[a:a + d], s[a + d:]
            if not 1 <= len(tail) <= 3 or not re.search(r"\d", num) or not re.search(r"[A-Z]", tail):
                continue
            fa, fn, ft = area.translate(ALPHA), num.translate(DIGIT), tail.translate(ALPHA)
            if fa in AREAS and fn.isdigit() and fn[0] != "0" and ft.isalpha():
                cost = sum(x != y for x, y in zip(area + num + tail, fa + fn + ft))
                if cost < best[0]:
                    best = (cost, f"{fa} {fn} {ft}")
    return best[1] if best[0] <= 2 else ""


def vote(reads: list[str]) -> tuple[str, bool]:
    """Gabungkan hasil baca dari beberapa gambar. Yakin bila bacaan yang sama muncul sedikitnya dua kali dan paling sering."""
    from collections import Counter
    if not reads:
        return "", False
    top = Counter(reads).most_common(2)
    if top[0][1] >= 2 and (len(top) == 1 or top[0][1] > top[1][1]):
        return top[0][0], True
    same = [r for r in reads if len(r) == Counter(map(len, reads)).most_common(1)[0][0]]
    if len(same) >= 3:   # tiap huruf dipilih dari yang paling sering
        mix = "".join(Counter(c).most_common(1)[0][0] for c in zip(*same))
        if find_plate([mix]) == mix and all(Counter(c).most_common(1)[0][1] >= 2 for c in zip(*same)):
            return mix, True
    return top[0][0], False


def find_plate(texts: list[str]) -> str:
    lines = [re.sub(r"[^A-Z0-9 ]", " ", t.upper()).split() for t in texts]
    words = [w for l in lines for w in l]
    for l in lines:  # satu baris utuh paling dipercaya
        s = "".join(l)
        if 4 <= len(s) <= 9 and (p := _split(s)):
            return p
    for n in (3, 2, 1):  # plat terpotong menjadi beberapa kata
        for i in range(len(words) - n + 1):
            s = "".join(words[i:i + n])
            if 4 <= len(s) <= 9 and (p := _split(s)):
                return p
    return ""
