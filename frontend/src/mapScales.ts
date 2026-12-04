import type {ExpressionSpecification} from 'maplibre-gl'
export const mapScales={
 population:{title:'Население',field:'density_people_km2_valid_area',values:[0,1000,5000],colors:['#f1f3ee','#f0c66b','#bc5944'],unit:'чел./км²',note:'Модель жителей за указанный год; не число прохожих.'},
 potential:{title:'Потенциал окружения',field:'index',values:[0,100],colors:['#e8edf7','#5d65a7'],unit:'индекс 0–100',note:'Относительный индекс по организациям; не измеренная проходимость.'},
 rent:{title:'Стоимость аренды',field:'median_rub_m2',values:[0,1000,3000],colors:['#fae8c9','#e49b4f','#9b421c'],unit:'₽/м² в месяц',note:'Медиана цен предложений в ячейке; не цена сделки.'},
 sale:{title:'Стоимость покупки',field:'median_rub_m2',values:[0,100000,300000],colors:['#f2dced','#c779a4','#68385d'],unit:'₽/м²',note:'Медиана цен предложений в ячейке; не цена сделки.'},
}
export type MapScale=keyof typeof mapScales
export function heatColor(key:MapScale):ExpressionSpecification{
 const scale=mapScales[key]
 const input:ExpressionSpecification=key==='population'?['coalesce',['get',scale.field],0]:['get',scale.field]
 const gradient:ExpressionSpecification=['interpolate',['linear'],input,...scale.values.flatMap((value,i)=>[value,scale.colors[i]])] as ExpressionSpecification
 return key==='rent'||key==='sale'?['case',['==',['get',scale.field],null],'#969696',gradient]:gradient
}
