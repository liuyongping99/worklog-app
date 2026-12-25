# -*- coding: utf-8 -*-
"""生成 L3 分片清单（tests/l3_shard_1.txt … l3_shard_3.txt）。

为什么分片
----------
L3 全量单 job 实测 22 分钟，耗时高度集中在 OCR 相关的文件：
    tests/test_ocr_golden_set.py        87 条参数化 golden case   ≈ 690s
    tests/test_compare_rows_wrinkle.py  form_nolines OCR         ≈ 120s
    tests/test_detect_bg_color_v2.py    真实图背景色             ≈  61s
    其余 178 个文件合计                                        ≈ 570s
self-hosted runner 只有一台，分片后墙钟时间由**最长那个 shard** 决定，
所以要按「预计耗时」切，而不是按文件个数切。

怎么切
------
1. 先跑一次全量，收集每个测试文件的耗时（pytest --durations + 文件名归并）
2. 按耗时**降序**，用贪心装箱（把最慢的放进当前最空的那个 shard）
   → 三个 shard 的预计墙钟时间尽量接近
3. 写清单：每行一个测试文件路径（pytest 接受路径作为 nodeid）

用法
----
    # 生成（会跑一次全量采集耗时，约 20 分钟）
    python -X utf8 tools/gen_l3_shards.py

    # 用已有的耗时数据重新切（不重跑，秒级）
    python -X utf8 tools/gen_l3_shards.py --from-cache

    # 只看当前切分结果
    python -X utf8 tools/gen_l3_shards.py --show

产物
----
    tests/l3_shard_1.txt / l3_shard_2.txt / l3_shard_3.txt   三个分片清单
    tools/_l3_durations.json                                   耗时缓存（gitignore）

⚠️ 分片清单必须与代码里的用例保持同步：某文件改名后清单会失效，
   pytest 遇不存在的路径同样会 abort 整场收集。改完测试文件请重跑本脚本。
   L1 闸门的 check_ci_manifest.py 只守 L2 清单，L3 清单由本脚本自守。
"""
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, 'tests')
CACHE = os.path.join(ROOT, 'tools', '_l3_durations.json')
SHARD_COUNT = 3
# 默认权重：无法实测时的兜底估计（秒）
DEFAULT_SEC = 1.0
# 已知慢文件（实测耗时高的），用于 --from-cache 模式的兜底
KNOWN_SLOW = {
    'tests/test_ocr_golden_set.py': 690.0,
    'tests/test_compare_rows_wrinkle.py': 120.0,
    'tests/test_detect_bg_color_v2.py': 61.0,
    'tests/regression/test_form_nolines_2026_08_16.py': 30.0,
    'tests/test_rchannel_redstamp_restore.py': 15.0,
    'tests/test_voice_api.py': 50.0,
    'tests/regression/test_compare_prompt_order575.py': 35.0,
}


def setup_console():
    sys.path.insert(0, os.path.join(ROOT, 'tools'))
    try:
        from _console import setup_console as _s
        _s()
    except Exception:
        pass


def collect_durations():
    """跑一次全量，收集每个测试文件的耗时（秒）。"""
    print('[1/3] 跑全量采集耗时（约 20 分钟）…', flush=True)
    env = dict(os.environ)
    env['PYTHONIOENCODING'] = 'utf-8'
    env.pop('PYTHONPATH', None)
    env.pop('CODEBUDDY_SAFE_DELETE_BULK_GUARD', None)
    py = sys.executable
    cmd = [py, '-X', 'utf8', '-m', 'pytest', 'tests/', '-q', '--tb=no',
           '-p', 'no:warnings', '--durations=0']
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True,
                          encoding='utf-8', errors='replace')
    out = proc.stdout or ''
    # 解析 "  12.34s call tests/test_x.py::Class::test_y"
    per_file = {}
    for m in re.finditer(r'^\s*([\d.]+)s\s+(?:call|setup|teardown)\s+(\S+)', out, re.M):
        secs = float(m.group(1))
        nodeid = m.group(2)
        f = nodeid.split('::')[0]
        per_file[f] = per_file.get(f, 0.0) + secs
    print(f'      解析到 {len(per_file)} 个文件的耗时')
    return per_file


def load_cache():
    if os.path.exists(CACHE):
        with open(CACHE, encoding='utf-8') as f:
            return json.load(f)
    return None


def save_cache(per_file):
    with open(CACHE, 'w', encoding='utf-8') as f:
        json.dump(per_file, f, ensure_ascii=False, indent=2, sort_keys=True)


def list_test_files():
    """所有可交给 pytest 的测试文件（相对项目根，正斜杠）。"""
    out = []
    for dp, _dirs, fs in os.walk(TESTS):
        for fn in fs:
            if fn.startswith('test_') and fn.endswith('.py'):
                full = os.path.join(dp, fn)
                rel = os.path.relpath(full, ROOT).replace('\\', '/')
                out.append(rel)
    return sorted(out)


def greedy_split(items):
    """按耗时降序贪心装箱：每次把最慢的放进当前总耗时最小的 shard。"""
    shards = [[] for _ in range(SHARD_COUNT)]
    loads = [0.0] * SHARD_COUNT
    for path, secs in sorted(items, key=lambda x: -x[1]):
        i = loads.index(min(loads))
        shards[i].append((path, secs))
        loads[i] += secs
    return shards, loads


def write_shards(shards):
    for idx, items in enumerate(shards, start=1):
        path = os.path.join(TESTS, f'l3_shard_{idx}.txt')
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            for p, _s in sorted(items):
                f.write(p + '\n')
        print(f'      写入 {os.path.relpath(path, ROOT)}（{len(items)} 个文件）')


def main():
    setup_console()
    args = sys.argv[1:]

    if '--show' in args:
        for idx in range(1, SHARD_COUNT + 1):
            path = os.path.join(TESTS, f'l3_shard_{idx}.txt')
            if not os.path.exists(path):
                print(f'  shard {idx}: 尚未生成')
                continue
            with open(path, encoding='utf-8') as f:
                lines = [x.strip() for x in f if x.strip()]
            print(f'  shard {idx}: {len(lines)} 个文件')
        return 0

    if '--from-cache' in args:
        per_file = load_cache()
        if not per_file:
            print('没有耗时缓存，请先不带 --from-cache 跑一次')
            return 1
        print('[1/3] 用缓存的耗时数据')
    else:
        t0 = time.time()
        per_file = collect_durations()
        save_cache(per_file)
        print(f'      采集完成，耗时 {time.time() - t0:.0f}s，缓存写入 {os.path.relpath(CACHE, ROOT)}')

    print('[2/3] 切分…')
    files = list_test_files()
    items = []
    for f in files:
        secs = per_file.get(f)
        if secs is None:
            secs = KNOWN_SLOW.get(f, DEFAULT_SEC)
        items.append((f, float(secs)))
    shards, loads = greedy_split(items)

    print('[3/3] 写清单…')
    write_shards(shards)

    print()
    print('分片预计墙钟时间（按实测耗时估）：')
    for idx, (items_i, load) in enumerate(zip(shards, loads), start=1):
        slowest = max((s for _p, s in items_i), default=0)
        print(f'  shard {idx}: 合计 {load:7.1f}s  最慢单文件 {slowest:6.1f}s  文件数 {len(items_i)}')
    print(f'  → 墙钟由最慢 shard 决定：约 {max(loads):.0f}s（{max(loads) / 60:.1f} 分钟）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
