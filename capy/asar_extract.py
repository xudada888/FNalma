import struct, json, os, sys
src, dest = sys.argv[1], sys.argv[2]
f = open(src, 'rb')
f.seek(4); hdr_size = struct.unpack('<I', f.read(4))[0]
f.seek(8); pickle_size = struct.unpack('<I', f.read(4))[0]
f.seek(12); hdr_json_size = struct.unpack('<I', f.read(4))[0]
f.seek(16); hdr_str = f.read(hdr_json_size).decode('utf-8')
hdr = json.loads(hdr_str)
base = 8 + pickle_size + (hdr_json_size + 3) // 4 * 4 if False else 8 + pickle_size
# actual: header pickle is 8 + pickle_size; files start right after
files_start = 8 + pickle_size
def walk(node, prefix, out):
    for name, child in node.get('files', {}).items():
        p = prefix + '/' + name
        if 'files' in child or 'offset' not in child:
            os.makedirs(os.path.join(dest, p.lstrip('/')), exist_ok=True)
            walk(child, p, out)
        elif 'offset' in child:
            out.append((p, files_start + int(child['offset']), child['size']))
entries = []
walk(hdr, '', entries)
for p, off, size in entries:
    fp = os.path.join(dest, p.lstrip('/'))
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    f.seek(off)
    open(fp, 'wb').write(f.read(size))
print(f"extracted {len(entries)} files -> {dest}")
