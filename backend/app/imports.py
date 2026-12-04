import csv
import hashlib
import io
from collections import Counter
from zipfile import ZipFile
from pyproj import Transformer
from .schemas import CandidateIn, PremisesIn
from .geoanalysis import check_point

def read_table(content: bytes, extension: str):
    if extension=='.csv':
        try: text=content.decode('utf-8-sig')
        except UnicodeDecodeError: text=content.decode('cp1251')
        try: dialect=csv.Sniffer().sniff(text[:4096], delimiters=',;\t')
        except csv.Error: dialect=csv.excel
        reader=csv.DictReader(io.StringIO(text),dialect=dialect)
        if not reader.fieldnames or len(set(reader.fieldnames))!=len(reader.fieldnames):
            raise ValueError('Пустые или повторяющиеся заголовки')
        if len(reader.fieldnames)>100: raise ValueError('Максимум 100 столбцов')
        rows=[]
        try:
            for row in reader:
                if len(rows)>=10000: raise ValueError('Максимум 10 000 строк')
                if None in row: raise ValueError('Число столбцов не совпадает с заголовками')
                if any(len(value or '')>32768 for value in row.values()): raise ValueError('Ячейка длиннее 32 768 символов')
                rows.append(row)
        except csv.Error as error: raise ValueError('Некорректный CSV: '+str(error))
        return reader.fieldnames,rows
    if extension!='.xlsx': raise ValueError('Поддерживаются CSV и XLSX без макросов')
    with ZipFile(io.BytesIO(content)) as archive:
        if sum(x.file_size for x in archive.infolist())>50*1024*1024:
            raise ValueError('Слишком большой распакованный XLSX')
        if any('vbaProject' in x.filename or 'externalLinks' in x.filename for x in archive.infolist()):
            raise ValueError('Макросы и внешние связи не допускаются')
    from openpyxl import load_workbook
    workbook=load_workbook(io.BytesIO(content), read_only=True,data_only=False)
    try:
        sheet=workbook.active
        rows=[]
        columns=None
        for index,cells in enumerate(sheet.iter_rows()):
            if index>10000: raise ValueError('Максимум 10 000 строк')
            if len(cells)>100: raise ValueError('Максимум 100 столбцов')
            if any(c.data_type=='f' for c in cells): raise ValueError(f'Формула в строке {index+1}; сохраните значения')
            values=[c.value for c in cells]
            if columns is None:
                columns=[str(v or '').strip() for v in values]
                if any(not x for x in columns) or len(set(columns))!=len(columns): raise ValueError('Некорректные заголовки')
            elif any(v is not None for v in values): rows.append(dict(zip(columns,values)))
        return columns or [],rows
    finally: workbook.close()

def validate_rows(rows,mapping,territory,kind='candidate',input_crs=4326,coordinate_overrides=None):
    allowed=set(CandidateIn.model_fields)|set(PremisesIn.model_fields)|{'premises_notes'}
    if set(mapping)-allowed: raise ValueError('Неизвестное поле сопоставления')
    if not ({'name','external_id'}&set(mapping)): raise ValueError('Сопоставьте название или внешний ID')
    if not ({'lon','lat'}<=set(mapping) or 'address' in mapping): raise ValueError('Сопоставьте координаты либо адрес для ручного подтверждения точки')
    from pyproj.exceptions import CRSError
    try: transform=Transformer.from_crs(input_crs,4326,always_xy=True) if input_crs!=4326 else None
    except CRSError as error: raise ValueError('Неизвестный исходный EPSG CRS') from error
    valid=[]; errors=[]
    for i,row in enumerate(rows,2):
        try:
            values={field:row.get(column) for field,column in mapping.items() if row.get(column) not in ('',None)}
            for key in ('name','external_id','address','notes'):
                if key in values and isinstance(values[key],(int,float)): values[key]=str(values[key])
            original={'lon':values.pop('lon',None),'lat':values.pop('lat',None),'crs':input_crs}
            correction=(coordinate_overrides or {}).get(i,(coordinate_overrides or {}).get(str(i)))
            if correction:
                if hasattr(correction,'model_dump'): correction=correction.model_dump()
                lon=float(correction['lon']);lat=float(correction['lat'])
            else:
                if original['lon'] is None or original['lat'] is None: raise ValueError('Подтвердите точку адреса: введите долготу и широту EPSG:4326')
                lon=float(str(original['lon']).replace(',','.')); lat=float(str(original['lat']).replace(',','.'))
                if transform: lon,lat=transform.transform(lon,lat)
            check_point(lon,lat,territory)
            premise={key:values.pop(key) for key in list(values) if key in PremisesIn.model_fields and key!='notes'}
            if 'premises_notes' in values: premise['notes']=values.pop('premises_notes')
            if 'rent_rub' in premise and not {'rent_unit','rent_period'}<=set(premise):
                raise ValueError('Для аренды сопоставьте единицу (total/per_m2) и период (month/year)')
            if not values.get('name'): values['name']=str(values.get('external_id',''))
            values.update(lon=lon,lat=lat,kind=kind,coordinate_source='import: user confirmed EPSG:4326; original retained' if correction else f'import EPSG:{input_crs}')
            if premise: values['premises']=premise
            if not values.get('external_id'):
                values['external_id']='import:'+hashlib.sha256(str((values['name'],lon,lat,values.get('address'))).encode()).hexdigest()[:24]
            valid.append({'row':i,'values':CandidateIn.model_validate(values).model_dump(),'original_coordinate':original,'coordinate_confirmed':bool(correction)})
        except Exception as error:
            errors.append({'row':i,'message':str(error)[:600]})
    positions=Counter((v['values']['lon'],v['values']['lat']) for v in valid)
    warnings=[{'row':v['row'],'message':'Повторяющиеся координаты: проверьте вход или центр здания'} for v in valid if positions[(v['values']['lon'],v['values']['lat'])]>1]
    return valid,errors,warnings

def safe_csv(value):
    if value is None: return ''
    if isinstance(value,(int,float)): return value
    value=str(value)
    return "'"+value if value.lstrip().startswith(('=','+','-','@','\t','\r')) else value
