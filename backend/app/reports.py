import csv,html,io,json
from pathlib import Path
from .config import settings
from .models import ReportSnapshot,AppSetting
from .imports import safe_csv

def monthly_rent(point):
    p=point.get('premises') or {}
    if p.get('rent_rub') is None or p.get('rent_period') not in ('month','year') or (p.get('rent_unit')=='per_m2' and p.get('area_m2') is None): return None
    return p['rent_rub']*(p['area_m2'] if p.get('rent_unit')=='per_m2' else 1)/(12 if p.get('rent_period')=='year' else 1)

def render_report(session,analysis):
    report=ReportSnapshot(analysis_id=analysis.id,files={})
    session.add(report); session.flush()
    config=session.get(AppSetting,'app')
    export_directory=config.value.get('export_directory','reports') if config else 'reports'
    folder=settings.data_dir/export_directory/report.id; folder.mkdir(parents=True,exist_ok=True)
    escaped=lambda v:html.escape(str(v))
    rows=[]
    csv_buffer=io.StringIO(newline='')
    writer=csv.writer(csv_buffer)
    writer.writerow(['candidate_id','name','radius_m','found_count','nearest_m','coverage_fraction','dataset_versions','observed_at','units','area_m2','rent_rub_month_total','rent_original','rent_unit','rent_period','candidate_observed_at','zone_kind','mode','minutes','graph_id','graph_boundary_partial','population_people','population_year','population_valid_coverage_fraction','population_nodata_fraction_of_covered','population_dataset_id','population_density_people_km2_valid_area','profile_version_id','score','score_status','common_weight_coverage','rank','preliminary_rank'])
    features=[]
    for candidate in analysis.result['candidates']:
        point=candidate['candidate']; quality=candidate['quality']
        premises=point.get('premises') or {}
        population=candidate.get('population') or {}
        scoring=candidate.get('scoring') or {}
        writer.writerow([safe_csv(x) for x in [point['id'],point['name'],candidate['radius_m'],candidate['count'],candidate['nearest_m'],quality['coverage_fraction'],','.join(d['id'] for d in analysis.manifest['dataset_versions']),analysis.manifest['created_at'],'meters;objects;fraction;m²;RUB/month;persons;persons/km² of valid covered area',premises.get('area_m2'),monthly_rent(point),premises.get('rent_rub'),premises.get('rent_unit'),premises.get('rent_period'),point.get('observed_at'),candidate['zone_kind'],(candidate.get('routing') or {}).get('mode'),(candidate.get('routing') or {}).get('minutes'),(candidate.get('routing') or {}).get('graph_id'),(candidate.get('routing') or {}).get('graph_boundary_partial'),population.get('people'),population.get('year'),population.get('valid_coverage_fraction'),population.get('nodata_fraction_of_covered'),population.get('dataset_id'),population.get('density_people_km2_valid_area'),analysis.manifest.get('profile_version'),scoring.get('score'),scoring.get('status'),scoring.get('common_weight_coverage'),scoring.get('rank'),scoring.get('preliminary_rank')]])
        count='Нет данных' if candidate['count'] is None else candidate['count']
        nearest='Нет найденного объекта' if candidate['nearest_m'] is None else str(candidate['nearest_m'])+' м'
        population_label='Слой не выбран' if not population else 'Нет данных' if population['people'] is None else f'{population["people"]:.1f} чел.; модель {population["year"]}; известная часть {population["valid_coverage_fraction"]:.1%}'
        score_status={'final':'итоговый','preliminary':'предварительный','blocked':'критический пропуск','insufficient_coverage':'недостаточный охват веса'}.get(scoring.get('status'),'')
        score_label='Профиль не выбран' if not scoring else ('Нет итогового балла' if scoring.get('score') is None else f'{scoring["score"]:.2f} / 100')+' · '+score_status
        rows.append(f'<tr><td>{escaped(point["name"])}</td><td>{escaped(count)}</td><td>{escaped(nearest)}</td><td>{quality["coverage_fraction"]:.1%}</td><td>{escaped(population_label)}</td><td>{escaped(score_label)}</td></tr>')
        features.append({'type':'Feature','id':point['id'],'geometry':{'type':'Point','coordinates':[point['lon'],point['lat']]},'properties':{'name':point['name'],'source':'manual candidate','geometry_revision':point['geometry_revision'],'observed_at':analysis.manifest['created_at']}})
        features.append({'type':'Feature','id':point['id']+':zone','geometry':candidate['zone'],'properties':{'kind':candidate['zone_kind'],'radius_m':candidate['radius_m'],'routing':candidate.get('routing'),'population':candidate.get('population'),'scoring':candidate.get('scoring'),'source_versions':[d['id'] for d in analysis.manifest['dataset_versions']]}})
    attribution='; '.join(d['manifest'].get('attribution',d['source_id']) for d in analysis.manifest['dataset_versions'])
    content=f'''<!doctype html><html lang="ru"><meta charset="utf-8"><title>Сравнение локаций</title><style>body{{font:16px system-ui;max-width:1100px;margin:40px auto;padding:20px;color:#172b3b}}table{{border-collapse:collapse;width:100%}}th,td{{padding:14px;border:1px solid #cbd5e1;text-align:left}}th{{background:#eff6f7}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}@media print{{body{{margin:0}}}}</style><h1>Сравнение локаций</h1><p>Снимок {escaped(analysis.created_at.isoformat())}. Расстояния по прямой; каталог показывает найденные объекты, полнота реального мира неизвестна.</p><table><tr><th>Кандидат</th><th>Найдено, объектов</th><th>Ближайший</th><th>Охват контура</th><th>Население · модель</th><th>Балл по профилю</th></tr>{''.join(rows)}</table><p>{escaped(attribution)}</p><h2>Паспорт расчёта</h2><pre>{escaped(json.dumps(analysis.manifest,ensure_ascii=False,indent=2))}</pre></html>'''
    details=''.join('<h2>'+escaped(r['candidate']['name'])+'</h2><pre>'+escaped(json.dumps({'premises':r['candidate'].get('premises'),'rent_rub_month_total':monthly_rent(r['candidate']),'category_counts':r['category_counts'],'zone_kind':r['zone_kind'],'routing':r.get('routing'),'population':r.get('population'),'scoring':r.get('scoring'),'quality':r['quality']},ensure_ascii=False,indent=2))+'</pre>' for r in analysis.result['candidates'])
    content=content.replace('</html>','<p>Карта в этот отчёт не включена. Геометрии сохранены в locations.geojson.</p>'+details+'</html>')
    (folder/'report.html').write_text(content,encoding='utf-8')
    (folder/'metrics.csv').write_text(csv_buffer.getvalue(),encoding='utf-8-sig')
    (folder/'locations.geojson').write_text(json.dumps({'type':'FeatureCollection','features':features},ensure_ascii=False),encoding='utf-8')
    (folder/'snapshot.json').write_text(json.dumps({'manifest':analysis.manifest,'result':analysis.result},ensure_ascii=False,indent=2),encoding='utf-8')
    report.files={name:str((folder/name).relative_to(settings.data_dir)) for name in ('report.html','metrics.csv','locations.geojson','snapshot.json')}
    failed=analysis.result.get('failed_candidates')
    if failed:
        content=content.replace('</html>','<h2>Не рассчитанные локации</h2><p>Сравнение неполное; пересечения всего списка и итоговые места не опубликованы.</p><pre>'+escaped(json.dumps(failed,ensure_ascii=False,indent=2))+'</pre></html>')
        (folder/'report.html').write_text(content,encoding='utf-8')
    overlaps=analysis.result.get('intersections')
    if overlaps:
        buffer=io.StringIO(newline='');writer=csv.writer(buffer)
        writer.writerow(['left_id','right_id','area_m2','fraction_of_left','fraction_of_right','fraction_of_union','population_people','population_year','population_valid_coverage_fraction'])
        for pair in overlaps['pairs']:
            population=pair.get('population') or {}
            writer.writerow([pair['left_id'],pair['right_id'],pair['area_m2'],pair['fraction_of_left'],pair['fraction_of_right'],pair['fraction_of_union'],population.get('people'),population.get('year'),population.get('valid_coverage_fraction')])
        (folder/'intersections.csv').write_text(buffer.getvalue(),encoding='utf-8-sig')
        report.files={**report.files,'intersections.csv':str((folder/'intersections.csv').relative_to(settings.data_dir))}
        intersect_features=[{'type':'Feature','geometry':row['geometry'],'properties':{k:v for k,v in row.items() if k!='geometry'}} for row in overlaps['pairs']]
        intersect_features.extend({'type':'Feature','geometry':row['geometry'],'properties':{**{k:v for k,v in row.items() if k!='geometry'},'kind':'overlap_with_union_of_other_zones'}} for row in overlaps['overlap_with_other_zones'])
        intersect_features.append({'type':'Feature','geometry':overlaps['all_zones_union']['geometry'],'properties':{**{k:v for k,v in overlaps['all_zones_union'].items() if k!='geometry'},'kind':'all_zones_union'}})
        (folder/'intersections.geojson').write_text(json.dumps({'type':'FeatureCollection','features':intersect_features},ensure_ascii=False),encoding='utf-8')
        report.files={**report.files,'intersections.geojson':str((folder/'intersections.geojson').relative_to(settings.data_dir))}
        summary={**overlaps,'pairs':[{k:v for k,v in r.items() if k!='geometry'} for r in overlaps['pairs']],'overlap_with_other_zones':[{k:v for k,v in r.items() if k!='geometry'} for r in overlaps['overlap_with_other_zones']],'all_zones_union':{k:v for k,v in overlaps['all_zones_union'].items() if k!='geometry'}}
        content=content.replace('</html>','<h2>Пересечения зон</h2><p>Площадь в м²; каждый процент имеет явный знаменатель. Пространственное перекрытие не означает потерю выручки. Геометрии: intersections.geojson.</p><pre>'+escaped(json.dumps(summary,ensure_ascii=False,indent=2))+'</pre></html>')
        (folder/'report.html').write_text(content,encoding='utf-8')
    return report
