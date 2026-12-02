import hashlib,json,re
from pathlib import Path
r=Path('reports/pc004-2026-12-02-hdd-image'); out=Path('build/pc004-archaeology')
data=bytearray()
with (r/'disk.img').open('rb') as f:
 for line in (r/'batches.jsonl').read_text().splitlines():
  x=json.loads(line);assert x['lba']*512==len(data)
  b=f.read(x['sectors']*512);assert hashlib.sha256(b).hexdigest()==x['sha256'];data.extend(b)
(out/'prefix-cp866.img').write_bytes(data)
# CP866 Cyrillic letters, ASCII printable characters. Exclude box drawing.
pat=rb'[\x20-\x7e\x80-\xaf\xe0-\xf1]{12,}'
hits=[]
for m in re.finditer(pat,data):
 s=m.group().decode('cp866');words=re.findall('[А-Яа-яЁё]{4,}',s)
 if len(words)>=2 and sum(map(len,words))>=10:
  hits.append({'offset':m.start(),'text':s})
(out/'cp866-candidates.json').write_text(json.dumps(hits,ensure_ascii=False,indent=2))
(out/'cp866-candidates.txt').write_text('\n'.join(f"{h['offset']:08x}: {h['text']}" for h in hits))
print(json.dumps({'snapshot_bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'candidate_count':len(hits)}))
