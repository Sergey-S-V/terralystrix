"""Conservative territory matching for aggregate context discovery."""
import re

def normalize(value):
    text=str(value or '').casefold().replace('ё','е')
    text=re.sub(r'\b(?:город|г\.|г |city of)\s*','',text)
    return re.sub(r'[^\w]+',' ',text).strip()

def family(city):
    value=normalize(city)
    if value in ('ростов на дону','rostov on don','rostov na donu'):return 'rostov'
    if value in ('москва','moscow','московский','moskovsky','московский новая москва','московский и ближайшее окружение'):return 'moscow'
    return None

def context_matches(city,payload,stem):
    requested=normalize(city)
    if not requested:return False
    group=family(city)
    codes={str(row.get('territory_code','')) for row in payload.get('rows',[]) if isinstance(row,dict)}
    if group:
        allowed={'rostov':{'60000000','60701000'},'moscow':{'45000000'}}[group]
        if codes-{'','None'}:return bool(codes&allowed)
        # Only documented aliases, never a partial token such as «Ростов».
        region=normalize(payload.get('region'))
        if region in ({'rostov','ростовская область'} if group=='rostov' else {'moscow','москва'}):return True
    names=[payload.get('city'),payload.get('territory'),payload.get('territory_name')]
    names += [r.get('territory_name') for r in payload.get('rows',[]) if isinstance(r,dict)]
    if any(normalize(name)==requested for name in names if name):return True
    # Legacy prepared files may contain a verified English city slug.
    aliases={'новосибирск':'novosibirsk','казань':'kazan'}
    return normalize(stem)==aliases.get(requested,requested)
