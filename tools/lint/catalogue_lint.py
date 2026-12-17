"""Stdlib-only validation for T03 content files."""
import json, re, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
LANGS=('en','hi-Latn','hi-Deva')
PAT=re.compile(r'^(?:O\|(?:R|D\.[^|]+)\|[^|]+\|\d+\|\d+\|[^|]+\|(?:A|P)|Q\|(?:R|D\.[^|]+)\|[^|]+\|\d+\|\d+\|[^|]+\|(?:FAR|STOCK|BUSY|OTHER)|F\|(?:R|D\.[^|]+)\|[^|]+\|(?:RESP|COUNT|KIDS)\|[^|]+|S\|(?:R|D\.[^|]+)\|[^|]+\|\d+\|(?:REACHED|CANTFIND|RELEASE|SOS|ARRIVED|STILLGOING)|[UILKGH]\|.*)$')
def load(p): return json.loads((ROOT/p).read_text(encoding='utf-8'))
def main():
 errors=[]; cat=load('backend/garmahat/i18n/catalogue.json')
 for key,v in cat.items():
  if any(l not in v for l in LANGS): errors.append(f'{key}: missing translation')
  sets=[set(re.findall(r'\{(\w+)\}',v.get(l,''))) for l in LANGS]
  if len(set(map(frozenset,sets)))>1 or set(v.get('vars',[]))!=sets[0]: errors.append(f'{key}: placeholder mismatch')
  if any(len(v.get(l,''))>1024 for l in LANGS):errors.append(f'{key}: body too long')
  bs=v.get('buttons',[])
  if len(bs)>3:errors.append(f'{key}: too many buttons')
  for b in bs:
   if not PAT.fullmatch(b['id']): errors.append(f'{key}: invalid payload {b["id"]}')
   if any(len(b['title'].get(l,''))>20 for l in LANGS):errors.append(f'{key}: button title too long')
 for file,count in [('backend/evals/data/triage.json',66),('backend/evals/data/bed_parser.json',40)]:
  data=load(file)
  if not isinstance(data,list) or len(data)!=count:errors.append(f'{file}: expected {count} items');continue
  for i,item in enumerate(data):
   if not all(k in item for k in ('id','input','expected')):errors.append(f'{file}[{i}]: malformed')
 if errors: print('\n'.join(errors));return 1
 print('Content lint passed');return 0
if __name__=='__main__':sys.exit(main())
