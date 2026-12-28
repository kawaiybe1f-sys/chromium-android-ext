#!/usr/bin/env python3
"""音声と動画の対応を確かめるページを作る。  make.py <できたHTML> [Chromiumの media/test/data のフォルダ]

試験の音は、ここで作る正弦波だけ。5.1chのそれぞれに違う高さの音を入れ、どのチャンネルが聞こえたかを見分ける。
AC-4はffmpegで作れないので、フォルダを渡したときだけ、Chromiumのソースに付いている見本を入れる。
"""
import base64, json, os, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TONES = {'左': 440, '右': 550, '中央': 660, '低音': 60, '左後ろ': 770, '右後ろ': 880}
SOUND = ['-f', 'lavfi', '-i', "aevalsrc='" + '|'.join(f'0.15*sin(2*PI*{f}*t)' for f in TONES.values()) + "':c=5.1:s=48000:d=5"]
PICTURE = ['-f', 'lavfi', '-i', 'testsrc=size=320x180:rate=30:duration=5']
FRAG = ['-movflags', '+empty_moov+delay_moov+default_base_moof', '-frag_duration', '1000000']
H264 = ['-c:v', 'libx264', '-profile:v', 'main', '-pix_fmt', 'yuv420p', '-g', '30', '-crf', '30']
HEVC = ['-c:v', 'libx265', '-pix_fmt', 'yuv420p', '-crf', '32', '-tag:v', 'hvc1', '-x265-params', 'log-level=error:keyint=30']
AAC = ['-c:a', 'aac', '-b:a', '256k']
AC3, EAC3 = ['-c:a', 'ac3', '-b:a', '384k'], ['-c:a', 'eac3', '-b:a', '256k']
DTS = ['-strict', '-2', '-c:a', 'dca', '-b:a', '768k']


def make(d, name, *args):
    p = os.path.join(d, name + '.mp4')
    subprocess.run(['ffmpeg', '-v', 'error', '-y', *args, *FRAG, p], check=True)
    return open(p, 'rb').read()


def add_dolby_vision_box(data):
    """HEVCの動画に、「HEVCとしても見られるDolby Vision（8.2）」の印の箱を足す。中身の絵は変えない。"""
    box = struct.pack('>I4sBBHB19x', 32, b'dvvC', 1, 0, 8 << 9 | 1 << 3 | 0b101, 2 << 4)
    out, pos, end = bytearray(data), 0, len(data)
    path = [b'moov', b'trak', b'mdia', b'minf', b'stbl', b'stsd', b'hvc1']; starts = []
    while path:
        size, kind = struct.unpack('>I4s', data[pos:pos + 8])
        if kind == path[0]:
            starts.append(pos); end = pos + size; path.pop(0); pos += 8 + (8 if kind == b'stsd' else 0)
        else: pos += size
        if pos >= end and path: raise ValueError(f'{path[0]} がない')
    for s in starts: out[s:s + 4] = struct.pack('>I', struct.unpack('>I', data[s:s + 4])[0] + len(box))
    out[end:end] = box
    return bytes(out)


def main():
    dst, src = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None
    v, a = 'avc1.4D400D', 'hvc1.1.6.L60.90'
    with tempfile.TemporaryDirectory() as d:
        hevc = make(d, 'hevc', *PICTURE, *SOUND, *HEVC, *AAC)
        items = [
            ('aac', 'AAC（比べるため）', 'audio/mp4; codecs="mp4a.40.2"', make(d, 'aac', *SOUND, *AAC)),
            ('ac3', 'AC-3', 'audio/mp4; codecs="ac-3"', make(d, 'ac3', *SOUND, *AC3)),
            ('eac3', 'E-AC-3', 'audio/mp4; codecs="ec-3"', make(d, 'eac3', *SOUND, *EAC3)),
            ('dts', 'DTS', 'audio/mp4; codecs="mp4a.A9"', make(d, 'dts', *SOUND, *DTS)),
            ('h264-ac3', '動画 H.264 と AC-3', f'video/mp4; codecs="{v}, ac-3"', make(d, 'h264-ac3', *PICTURE, *SOUND, *H264, *AC3)),
            ('h264-eac3', '動画 H.264 と E-AC-3', f'video/mp4; codecs="{v}, ec-3"', make(d, 'h264-eac3', *PICTURE, *SOUND, *H264, *EAC3)),
            ('h264-dts', '動画 H.264 と DTS', f'video/mp4; codecs="{v}, mp4a.A9"', make(d, 'h264-dts', *PICTURE, *SOUND, *H264, *DTS)),
            ('hevc', '動画 HEVC と AAC', f'video/mp4; codecs="{a}, mp4a.40.2"', hevc),
            ('hevc-dv', '動画 HEVC と AAC（Dolby Visionの印つき）', f'video/mp4; codecs="{a}, mp4a.40.2"', add_dolby_vision_box(hevc)),
        ]
        if src:
            ac4 = open(os.path.join(src, 'ac4-only-channel-based-coding-frag.mp4'), 'rb').read()
            items.insert(3, ('ac4', 'AC-4', 'audio/mp4; codecs="ac-4.02.01.01"', ac4))
    page = open(os.path.join(HERE, 'page.html'), encoding='utf-8').read()
    data = [dict(id=i, name=n, type=t, data=base64.b64encode(b).decode()) for i, n, t, b in items]
    page = page.replace('/*ITEMS*/[]', json.dumps(data, ensure_ascii=False)).replace('/*TONES*/{}', json.dumps(TONES, ensure_ascii=False))
    open(dst, 'w', encoding='utf-8').write(page)
    print(dst, os.path.getsize(dst), {i: len(b) for i, _, _, b in items})


main()
