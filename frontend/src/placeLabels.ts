const names:Record<string,string>={pharmacy:'Аптека',kindergarten:'Детский сад',school:'Школа',cafe:'Кафе',restaurant:'Ресторан',supermarket:'Супермаркет',convenience:'Продуктовый магазин',bus_stop:'Остановка автобуса',platform:'Остановочная площадка',clinic:'Клиника',hospital:'Больница',parcel_locker:'Постамат',post_office:'Почта',bank:'Банк',atm:'Банкомат',parking:'Парковка',bench:'Скамейка',toilets:'Общественный туалет',fast_food:'Быстрое питание'}
export function placeTitle(p:any):string{
 const value=String(p?.name??'').trim(),translated=names[value.toLowerCase()]
 return translated?translated+' · название не подтверждено':value||'Объект без подтверждённого названия'
}
