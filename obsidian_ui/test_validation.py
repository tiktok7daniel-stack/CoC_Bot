import json, shutil, struct, tempfile, unittest, zlib
from pathlib import Path
from png_validation import valid_screenshot, SIGNATURE
from verify import native_status, source_integrity, APP

def chunk(kind, raw):
    return struct.pack('>I',len(raw))+kind+raw+struct.pack('>I',zlib.crc32(kind+raw)&0xffffffff)
def png(w=960,h=640,filter_byte=0,raw=None,extra=b''):
    header=struct.pack('>IIBBBBB',w,h,8,2,0,0,0)
    if raw is None: raw=(bytes([filter_byte])+b'\x10\x20\x30'*w)*h
    return SIGNATURE+chunk(b'IHDR',header)+chunk(b'IDAT',zlib.compress(raw)+extra)+chunk(b'IEND',b'')
CHECKS=['Root window visible','Workspace chosen','Collection loaded','Collection navigation','Search event','Detail selection','Saved preference','Settings navigation','Preferences reloaded','Command search navigation','Minimum viewport','No QML warnings','Screenshot collection','Screenshot settings','Screenshot overview-compact']
class Validation(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.p=Path(self.tmp.name)
    def check(self,data,expected):
        f=self.p/'test.png'; f.write_bytes(data); self.assertEqual(valid_screenshot(f),expected)
    def test_valid(self): self.check(png(),True)
    def test_header_only(self): self.check(SIGNATURE,False)
    def test_truncated(self): self.check(png()[:-5],False)
    def test_crc(self):
        b=bytearray(png()); b[-1]^=1; self.check(b,False)
    def test_dimensions(self): self.check(png(200,100),False)
    def test_invalid_filter(self): self.check(png(filter_byte=5),False)
    def test_short_scanlines(self): self.check(png(raw=b'\0'),False)
    def test_excess_scanlines(self): self.check(png(raw=b'\0'*(640*(960*3+1)+1)),False)
    def test_extra_zlib_data(self): self.check(png(extra=b'junk'),False)
    def test_trailing_file_data(self): self.check(png()+b'junk',False)
    def setup_report(self, duplicate=False):
        names=CHECKS+([CHECKS[0]] if duplicate else [])
        report=self.p/'native.json'; report.write_text(json.dumps({'status':'PASS','warnings':[],'checks':[{'name':x,'pass':True} for x in names]}))
        for name in ('collection','settings','overview-compact'): (self.p/(name+'.png')).write_bytes(png())
        return report
    def test_complete_native_report(self): self.assertEqual(native_status(0,self.setup_report(),self.p),'PASS')
    def test_missing_command_navigation(self):
        r=self.setup_report(); d=json.loads(r.read_text()); d['checks']=[c for c in d['checks'] if c['name']!='Command search navigation']; r.write_text(json.dumps(d)); self.assertEqual(native_status(0,r,self.p),'FAIL')
    def test_duplicate_check(self): self.assertEqual(native_status(0,self.setup_report(True),self.p),'FAIL')
    def test_fake_native_screenshot(self):
        r=self.setup_report(); (self.p/'collection.png').write_bytes(SIGNATURE); self.assertEqual(native_status(0,r,self.p),'FAIL')
    def test_source_manifest(self): self.assertTrue(source_integrity())
    def test_modified_source(self):
        dest=self.p/'app'; shutil.copytree(APP,dest); (dest/'main.py').write_text('changed'); self.assertFalse(source_integrity(dest))
    def test_modified_manifest(self):
        dest=self.p/'app'; shutil.copytree(APP,dest); (dest/'SHA256SUMS.txt').write_text(''); self.assertFalse(source_integrity(dest))
if __name__=='__main__': unittest.main()
