import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from src.universe import Graph,read,write,discover


class TestUniverse(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name)
        self.home = self.path/'collection'

    def cli(self,*args,ok=True):
        result = subprocess.run([sys.executable,'universe',*args,'--home',self.home],capture_output=True,text=True)
        self.assertEqual(result.returncode==0,ok,result.stderr)

    def test_start_empty_and_share(self):
        self.cli('init')
        self.assertEqual(read(self.home/'graph.json')['nodes'],[])
        self.cli('add','--import','examples/reading-room.json')
        self.cli('check')
        self.cli('init',ok=False)
        first = (self.home/'graph.json').read_bytes()
        self.cli('refresh')
        self.assertEqual(first,(self.home/'graph.json').read_bytes())
        self.assertNotIn(str(self.path).encode(),first)

    def test_observe(self):
        root = self.path/'projects'
        game = root/'product-line'/'One'
        write(game/'design/project.json',{'game':'Title','genres':['Action'],'entities':[
            dict(kind='character',id='character.fox',name='</script><img src=x>')]})
        lib = root/'Art-library'
        write(lib/'INDEX.json',{'assets':[dict(id='one',name='Fox',tags=['character:fox'])]})
        self.cli('init','--root',root)
        g = read(self.home/'graph.json')
        self.assertEqual(len(g['nodes']),6)
        self.assertEqual(len(g['edges']),4)
        self.assertNotIn('</script><img',(self.home/'index.html').read_text())
        self.assertEqual(list(game.iterdir()),[game/'design'])
        self.assertEqual(len(list(discover(root))),2)

    def test_failed_import_preserves_snapshot(self):
        self.cli('init')
        path = self.path/'bad.json'
        write(path,dict(version=1,nodes=[],edges=[['game.x','features','character.x']]))
        self.cli('add','--import',path,ok=False)
        self.assertEqual(read(self.home/'config.json')['sources'],[])
        self.cli('check')

    def test_conflicts_and_types(self):
        graph = Graph()
        graph.node('character.a','A')
        with self.assertRaises(ValueError):
            graph.node('character.a','B')
        graph.link('character.a','features','character.a')
        with self.assertRaises(ValueError):
            graph.export()

    def test_symlink(self):
        root = self.path/'game'
        root.mkdir()
        (root/'index.html').touch()
        (root/'assets').symlink_to(self.path,target_is_directory=True)
        self.cli('init','--game',root)
        self.assertEqual(len(read(self.home/'graph.json')['nodes']),1)
