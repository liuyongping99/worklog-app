# 找出真凶——my regex 字符类 [::] 究竟含几个字符、是哪几个字符?
import re

# 测试 1: 单字符类[::] - 把 __code__ 翻出来看
src = r'(?:发货仓库)\s*[::]\s*([^\s]{1,20})'
print('字符类 [::] 源码位置 11-14 (含 [):')
for i, ch in enumerate(src[11:14]):
    print(f'  [{i}] {hex(ord(ch))} = {repr(ch)}')

# 编译然后看 pat 的 source 字段
p = re.compile(src)
print('\np.pattern:')
print(repr(p.pattern))
print()

# 列显字符类[::]各字符
print('字符类各字符的 hex 编码:')
for ch in p.pattern:
    pass
# 直接解析: 在 [...] 内出现的字符 (除了开头可能的 ^)
import re as _re
m = _re.search(r'\[(\^?)(.*?)\]', p.pattern)
if m:
    print('  negation:', repr(m.group(1)))
    for ch in m.group(2):
        print(f'  {hex(ord(ch))} = {repr(ch)}')
