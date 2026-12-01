from importlib.util import find_spec
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import office_tools as office


@unittest.skipUnless(all(find_spec(p) for p in ('docx','openpyxl','lxml')), 'Install office-requirements.txt')
class OfficeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        ctx=patch.dict(os.environ,{'DAYBOOK_FILES_DIR':str(self.root)})
        ctx.start()
        self.addCleanup(ctx.stop)

    def test_docx_roundtrip_and_create_only(self):
        args={'path':'Brief.docx','title':'Travel brief','paragraphs':['Line one','Line two']}
        receipt=office.execute('docx_create',args)
        result=office.execute('docx_read',{'path':'Brief.docx'})
        self.assertEqual(result['paragraphs'],['Travel brief','Line one','Line two'])
        self.assertEqual(receipt['sha256'],result['sha256'])
        with self.assertRaises(FileExistsError):
            office.execute('docx_create',{**args,'paragraphs':['Replacement']})
        self.assertEqual(result,office.execute('docx_read',{'path':'Brief.docx'}))

    def test_real_word_tables(self):
        from docx import Document
        doc=Document()
        doc.add_table(rows=1,cols=1).cell(0,0).text='Cell one'
        doc.save(self.root/'Table.docx')
        self.assertIn('Cell one',office.execute('docx_read',{'path':'Table.docx'})['paragraphs'])

    def test_spreadsheet_roundtrip_and_bounded_range(self):
        from openpyxl import load_workbook
        args={'path':'Plan.xlsx','sheet':'Budget','rows':[['Expense','Amount'],['=1+1',75],['Paid',True]]}
        office.execute('xlsx_create',args)
        self.assertEqual(office.execute('xlsx_read',{'path':args['path']})['sheets'],['Budget'])
        read={'path':args['path'],'sheet':args['sheet']}
        self.assertEqual(office.execute('xlsx_read',{**read,'range':'A2:B3'})['rows'],args['rows'][1:])
        wb=load_workbook(self.root/args['path'])
        self.assertEqual(wb.active['A2'].data_type,'s')
        wb.close()
        for invalid in ['A1:A201','A1:AE1','B2:A1','B:B']:
            with self.assertRaises(ValueError):
                office.execute('xlsx_read',{**read,'range':invalid})

    def test_path_and_zip_guards(self):
        source=self.root/'external.docx'
        with ZipFile(source,'w') as z:
            z.writestr('[Content_Types].xml','<Types/>')
            z.writestr('word/document.xml','<x/>')
            z.writestr('word/_rels/document.xml.rels','<Relationships><Relationship TargetMode="External" Target="https://example.com"/></Relationships>')
        with self.assertRaisesRegex(ValueError,'relationship'):
            office.execute('docx_read',{'path':source.name})
        os.symlink(source,self.root/'linked.docx')
        with self.assertRaises(OSError):
            office.execute('docx_read',{'path':'linked.docx'})
        with self.assertRaises(ValueError):
            office.execute('docx_read',{'path':'../external.docx'})

    def test_approval_flags(self):
        self.assertEqual([t['name'] for t in office.definitions() if t['requires_approval']],['docx_create','xlsx_create'])
