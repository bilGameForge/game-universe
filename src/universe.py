"""Read-only adapters and deterministic, portable graph snapshots."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SPEC = json.loads((HERE / 'ontology.json').read_text())
SKIP = set('node_modules target dist out build vendor tools templates examples test tests fixtures raw-specs raw-inputs input output scripts src assets static docs site game-universe'.split())
TOOLS = ('game-factory','game-pipeline','game-skills','game-tool-research','ai-audio-pipeline',
         'audio-build-subsys','blender-swarm-kit','meshy-mcps','tripo3d-build-subsys','github-hygine','org-admin')
MEDIA = {'.png','.jpg','.jpeg','.webp','.gif','.glb','.gltf','.blend','.wav','.ogg','.mp3','.svg','.zip','.aseprite','.webm'}


def slug(value):
    text = re.sub('[^a-z0-9]+','-',str(value).lower()).strip('-')
    return text or hashlib.sha256(str(value).encode()).hexdigest()[:12]


def read(path):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 16_777_216:
        raise ValueError(f'Expected regular JSON under 16 MiB: {path}')
    return json.loads(path.read_text(encoding='utf8'))


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w',dir=path.parent,delete=False,encoding='utf8') as f:
        f.write(data if isinstance(data,str) else json.dumps(data,ensure_ascii=False,indent=2,sort_keys=True)+'\n')
    os.replace(f.name,path)


class Graph:
    def __init__(self):
        self.nodes = {}
        self.edges = set()

    def node(self, id, name, **fields):
        if not re.fullmatch(r'[a-z]+\.[a-z0-9.-]+',id) or id.split('.')[0] not in SPEC['kinds']:
            raise ValueError(f'Invalid ID {id}')
        if not isinstance(name,str) or not name.strip():
            raise ValueError(f'Missing name for {id}')
        row = dict(fields,id=id,name=name)
        if id in self.nodes and self.nodes[id] != row:
            raise ValueError(f'Conflicting record {id}. Use separate namespaces.')
        self.nodes[id] = row
        return id

    def link(self, a, verb, b):
        self.edges.add((a,verb,b))

    def merge(self, doc):
        if doc.get('version') != 1:
            raise ValueError('Expected universe version 1')
        for row in doc['nodes']:
            self.node(**row)
        for edge in doc['edges']:
            self.link(*edge)

    def export(self):
        for a,v,b in sorted(self.edges):
            if a not in self.nodes or b not in self.nodes or v not in SPEC['relations']:
                raise ValueError(f'Unresolved edge {a} {v} {b}')
            left,right = SPEC['relations'][v]
            if a.split('.')[0] not in left or ('*' not in right and b.split('.')[0] not in right):
                raise ValueError(f'Invalid relation {a} {v} {b}')
        return dict(version=1,nodes=[self.nodes[k] for k in sorted(self.nodes)],edges=sorted(self.edges))


def safe(root, rel):
    path = root
    for part in Path(rel).parts:
        if part=='..' or Path(part).is_absolute():
            raise ValueError('Unsafe source path')
        path = path/part
        if path.is_symlink():
            return None
    return path if path.is_file() else None


def discover(root, depth=0):
    if depth > 3 or (root/'.universe-ignore').exists():
        return
    if safe(root,'library.json') or root.name.lower().endswith(('-library','-assets')):
        yield root,'library'
        return
    if (safe(root,"index.html") and root.name!="web") or any(safe(root,m) for m in ['design/project.json','project.godot','game/project.godot',
                                  'factory.config.json','docs/GAME-PLAN.md']) or (
        (root/'src').is_dir() and any(safe(root,m) for m in ['package.json','Cargo.toml','go.mod'])):
        yield root,'game'
        return
    for child in sorted(root.iterdir()):
        if child.name.startswith(('.',*TOOLS)) or child.name in SKIP or child.is_symlink() or not child.is_dir():
            continue
        yield from discover(child,depth+1)


def catalog(g,root,kind,key):
    def data(rel):
        file = safe(root,rel)
        return read(file) if file else {}
    plan = data('design/project.json')
    manifest = data('library.json')
    title = plan.get('game') or manifest.get('name') or root.name.replace('_',' ')
    owner = g.node(kind+'.'+key,title,source=key,license=manifest.get('license','unverified'))
    def child(k,id,name,**extra):
        return g.node(k+'.'+key+'.'+slug(id),name,source=key,**extra)
    def person(id,name,**extra):
        who = child('character',id,name,**extra)
        if kind=='game':
            g.link(owner,'features',who)
        return who
    def asset(id,name,**extra):
        item = child('asset',id,name,**extra)
        g.link(owner,'contains',item)
        return item
    for genre in plan.get('genres',[]):
        label = slug(genre)
        g.link(owner,'genre',g.node('genre.'+label,label))
    origins = ['design/project.json']
    folder = root/'game/data/ontology'
    if folder.is_dir() and not folder.is_symlink() and folder.resolve().is_relative_to(root):
        origins += [p.relative_to(root) for p in sorted(folder.glob('*.ontology.json'))]
    for path in origins:
        ids = {}
        rows = data(path).get('entities',[])
        for row in rows:
            k = row['kind']
            if k not in ('character','place','faction','beat','asset'):
                continue
            node = child(k,row['id'].split('.',1)[-1],row['name'],summary=row.get('summary',''),
                         tags=row.get('tags',[]),file=str(path),details=plan.get('details',{}).get(row['id'],{}))
            ids[row['id']] = node
            if k in ('character','beat','asset'):
                g.link(owner,'features' if k=='character' else 'contains',node)
        for row in rows:
            if row['id'] in ids:
                for verb,targets in row.get('relations',{}).items():
                    for target in targets:
                        if target in ids and verb in SPEC['relations']:
                            g.link(ids[row['id']],verb,ids[target])
    for rel in ('README.md','docs/GAME-PLAN.md','spec/README.md','docs/STORY.md','spec.md','ARCHITECTURE.md'):
        if safe(root,rel):
            g.link(owner,'contains',child('document',rel,title+' · '+rel,file=rel,status='source document'))
    roster = 'docs/site/assets/data/roster.json'
    for row in data(roster).get('fighters',[]):
        person(row['id'],row['name'],file=roster,summary=row.get('bio',''),attributes=row)
    sprites = 'assets/game/sprites/sprites.json'
    for id,row in data(sprites).get('characters',{}).items():
        who = person(id,row.get('name',id),file=sprites,poses=list(row.get('poses',{})))
        g.link(asset('sprite-'+id,row.get('name',id)+' sprite',file=sprites),'depicts',who)
    folder = root/'game/data/characters'
    if folder.is_dir() and not folder.is_symlink() and folder.resolve().is_relative_to(root):
        for p in sorted(folder.glob('*.json')):
            rel = p.relative_to(root)
            row = data(rel)
            if row.get('schema')=='character/v1':
                person(row['id'],row['id'].replace('_',' ').title(),file=str(rel),attributes=row.get('body',{}))
    indexed = False
    for path in ['INDEX.json','assets/index.json']:
        for row in data(path).get('assets',[]):
            indexed = True
            tags = row.get('tags',[])
            fields = {k:row[k] for k in ('license','author','description','hash','sha256','preview','type','tags') if k in row}
            item = asset(row['id']+'-'+hashlib.sha256(row['id'].encode()).hexdigest()[:10],row.get('name') or row['id'],file=row.get('descriptor') or row.get('path') or path,nativeId=row['id'],**fields)
            names = [t.split(':',1)[1] for t in tags if t.startswith('character:')]
            if 'character' in tags and not names:
                names = [row['name']]
            for name in names:
                g.link(item,'depicts',person(name,name.replace('-',' ').title()))
    if not indexed:
        base = root if kind=='library' else root/'assets'
        if base.is_dir() and not base.is_symlink():
            for parent,dirs,files in os.walk(base):
                dirs[:] = sorted(d for d in dirs if not d.startswith('.') and d not in SKIP-{'assets'})
                for f in sorted(files):
                    p = Path(parent)/f
                    if p.suffix.lower() in MEDIA and p.is_file() and not p.is_symlink():
                        rel = p.relative_to(root).as_posix()
                        asset(slug(rel)+'-'+hashlib.sha256(rel.encode()).hexdigest()[:10],f,file=rel)


def build(home,config):
    graph = Graph()
    sources = {}
    for entry in config['sources']:
        path = Path(entry['path']).expanduser().resolve(strict=True)
        mode = entry['mode']
        if mode=='import':
            graph.merge(read(path))
            continue
        if not path.is_dir():
            raise ValueError(f'Expected directory: {path}')
        for folder,kind in (discover(path) if mode=='root' else [(path,mode)]):
            if folder in sources.values():
                continue
            key = slug(entry.get('alias') or folder.name)
            if key in sources:
                raise ValueError(f'Duplicate {key}, use explicit --game or --library aliases')
            sources[key] = folder
            catalog(graph,folder,kind,key)
    graph.merge(read(home/'curation.json'))
    doc = graph.export()
    html = (HERE/'browse.html').read_text().replace('GRAPH_DATA',json.dumps(dict(doc,sources={k:str(v) for k,v in sources.items()})).replace('<','\\u003c'))
    write(home/'sources.json',{k:str(v) for k,v in sources.items()})
    write(home/'graph.json',doc)
    write(home/'index.html',html)
    print(' '.join(f'{k}={sum(n.startswith(k+".") for n in graph.nodes)}' for k in SPEC['kinds']))
    print(len(graph.edges),'links', (home/'index.html').as_uri())


def serve(home,port):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    class Reader(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get('Host') != f'127.0.0.1:{port}' or self.path != '/':
                self.send_error(404)
                return
            body = (home/'index.html').read_bytes()
            self.send_response(200)
            self.send_header('Content-Type','text/html; charset=utf-8')
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Frame-Options','DENY')
            self.send_header('Content-Length',str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    if not (home/'index.html').is_file():
        raise ValueError('Initialize a universe first')
    with HTTPServer(('127.0.0.1',port),Reader) as http:
        print(f'http://127.0.0.1:{port}/',flush=True)
        http.serve_forever()


def main():
    parser = argparse.ArgumentParser(description='Build a private game and character library')
    parser.add_argument('command',choices=['init','add','refresh','check','serve'])
    parser.add_argument('--home',type=Path,default=Path.home()/'.local/state/game-universe')
    for mode in ['root','game','library','import']:
        parser.add_argument('--'+mode,action='append',default=[],metavar='PATH')
    parser.add_argument('--port',type=int,default=8422)
    args = parser.parse_args()
    home = args.home.expanduser().resolve()
    config = home/'config.json'
    try:
        if args.command=='serve':
            return serve(home,args.port)
        if args.command=='init':
            if any((home/f).exists() for f in ('config.json','curation.json','graph.json','index.html','sources.json')):
                raise ValueError('Universe exists. Use add or refresh.')
            home.mkdir(mode=0o700,parents=True,exist_ok=True)
            write(home/'curation.json',dict(version=1,nodes=[],edges=[]))
            write(config,dict(sources=[]))
        cfg = read(config)
        for mode in ['root','game','library','import']:
            for value in getattr(args,mode):
                if args.command not in ['init','add']:
                    raise ValueError('Use init or add to configure sources')
                alias,sep,path = value.partition('=') if mode in ['game','library'] else ('','',value)
                entry = dict(mode=mode,path=str(Path(path if sep else value).expanduser().resolve()),alias=alias if sep else '')
                if entry not in cfg['sources']:
                    cfg['sources'].append(entry)
        if args.command=='check':
            graph = Graph()
            graph.merge(read(home/'graph.json'))
            graph.export()
            print('Graph valid')
            return
        build(home,cfg)
        if args.command in ('init','add'):
            write(config,cfg)
    except (OSError,ValueError,KeyError,AttributeError,TypeError) as error:
        sys.exit(f'universe: {error}')
