"""Generate the contract from current application code without a running database."""
import json,os,sys
from pathlib import Path
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'backend'))
os.environ['DATA_DIR']=str(root/'data')
from app.main import app
(root/'docs/openapi.json').write_text(json.dumps(app.openapi(),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print('OpenAPI generated from current application code')
