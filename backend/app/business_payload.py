"""Lossless shared values for large multi-category maps; old API shape remains available."""
import json

ENCODING='business-shared-values/1'
FIELDS=('assumptions','offers','gaps','salary','decision_evidence','environment','parameter_evidence','factors','format_note','rent','competitor_evidence','construction')


def compact(result):
    if result.get('encoding')==ENCODING:return result
    values=[];lookup={};identities={};cells=[]
    for cell in result['cells']:
        categories={}
        for key,original in cell['categories'].items():
            row=dict(original);refs={}
            for field in FIELDS:
                if field not in row:continue
                value=row.pop(field);identity=id(value)
                if identity in identities:index=identities[identity]
                else:
                    canonical=json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))
                    index=lookup.get(canonical)
                    if index is None:index=len(values);values.append(value);lookup[canonical]=index
                    identities[identity]=index
                refs[field]=index
            categories[key]={**row,'shared_refs':refs}
        cells.append({**cell,'categories':categories})
    return {**result,'cells':cells,'encoding':ENCODING,'shared_values':values}


def expand(result):
    if result.get('encoding')!=ENCODING:return result
    values=result['shared_values'];cells=[]
    for cell in result['cells']:
        categories={}
        for key,row in cell['categories'].items():
            fields={k:values[index] for k,index in row['shared_refs'].items()}
            categories[key]={**{k:v for k,v in row.items() if k!='shared_refs'},**fields}
        cells.append({**cell,'categories':categories})
    return {**{k:v for k,v in result.items() if k not in ('encoding','shared_values')},'cells':cells}
