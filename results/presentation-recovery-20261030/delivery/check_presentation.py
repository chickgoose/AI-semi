from pathlib import Path
import sys,json
sys.path.insert(0,'/tmp/a1-presentation-python')
from pptx import Presentation
import pymupdf
from PIL import Image

b=Path(__file__).resolve().parent;p=b if (b/'evidence').is_dir() else b/'delivery'
prs=Presentation(p/'REDRED_비교발표_20261030.pptx')
d=json.loads((p/'SLIDE_CONTENT.json').read_text())
pdf=pymupdf.open(p/'REDRED_비교발표_20261030.pdf')
assert len(prs.slides)==len(pdf)==len(d)==16
(p/'preview').mkdir(exist_ok=True)
for i,(s,page,sp) in enumerate(zip(prs.slides,pdf,d)):
    texts=[sh.text for sh in s.shapes if sh.has_text_frame and sh.text]
    expected=['\n'.join(e['lines']) for e in sp['items'] if e['kind']=='text']
    assert texts==expected,('text',i)
    assert sp['note'] in s.notes_slide.notes_text_frame.text,('note',i)
    for sh in s.shapes:
        assert sh.left>=0 and sh.top>=0 and sh.left+sh.width<=prs.slide_width+100 and sh.top+sh.height<=prs.slide_height+100,('bounds',i)
    assert '\ufffd' not in page.get_text(),('font',i)
    pix=page.get_pixmap(matrix=pymupdf.Matrix(1.2,1.2));pix.save(p/'preview'/f'slide_{i+1:02d}.png')
for group in range(2):
    sheet=Image.new('RGB',(1000,1160),'#dce4ec')
    for k in range(8):
        im=Image.open(p/'preview'/f'slide_{group*8+k+1:02d}.png');im.thumbnail((480,270));sheet.paste(im,(10+k%2*500,10+k//2*290))
    sheet.save(p/'preview'/f'contact_{group+1}.png')
report={'status':'PASS','slides':16,'main_slides':12,'appendix_slides':4,'planned_seconds':600,
    'pptx_text_matches_layout':True,'notes_present':True,'all_shapes_inside_slide':True,
    'pdf_pages_rendered':16,'pdf_missing_character_replacement':False,
    'rendering_note':'PDF and editable PPTX share measured layout. PDF visually inspected; PPTX XML/text/shape bounds checked, not rendered with Microsoft PowerPoint.'}
(p/'PRESENTATION_CHECK.json').write_text(json.dumps(report,indent=2)+'\n');print(report)
